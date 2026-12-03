"""OpenCode, and Kilo Code (which shares OpenCode's storage).

Three generations, read in this order and deduplicated by session id:
- 2.x SQLite: session_v2 + session_message (type, seq, data JSON)
- 1.x SQLite: session + message (data JSON with role) + part (data JSON: text, or tool + state.input)
- 1.1-era files: storage/session/<project>/<id>.json, storage/message/<session>/<msg>.json,
  storage/part/<msg>/<part>.json
Data dir: OPENCODE_DATA_DIR, else $XDG_DATA_HOME/opencode, else ~/.local/share/opencode."""

import glob
import json
import os

from collect.core import Session, SqliteSnapshot, mtime, parse_ts, read_json, warn, xdg_data
from collect.lineage import Lineage


def _loads(v):
    try:
        out = json.loads(v) if isinstance(v, (str, bytes)) else v
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _add_part(s, part, ts, is_user):
    if part.get("synthetic"):
        return
    t = part.get("type")
    if t == "text" and is_user:
        s.add_prompt(part.get("text") or "", ts)
    elif t == "tool":
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        s.add_tool(part.get("tool") or part.get("name") or "", state.get("input"), ts=ts)


class _Tree:
    """Sessions of one store: a child (sub-agent) session is folded into its parent, at any depth.
    A fork names the session it copied (fork_session_id) and holds that session's messages with
    their original times, older than the fork itself: those are left to the original."""

    def __init__(self):
        self.meta = {}      # id -> (parent, directory, created, forked from)
        self.events = {}    # id -> list of (ts, is_user, parts)

    def build(self, source, since, skip):
        lineage = Lineage()
        for sid, (parent, _d, _c, _f) in self.meta.items():
            lineage.know(sid, parent)
        for sid, (parent, directory, created, fork_of) in self.meta.items():
            if sid in skip or (not parent and created is not None and created < since):
                continue
            s = Session(sid, source, project=directory or "")
            s.touch(created)
            copied = lineage.copied(fork_of, sid) and created is not None
            for ts, is_user, parts in sorted(self.events.get(sid, []), key=lambda x: x[0] or since):
                if copied and ts is not None and ts < created:
                    continue
                s.touch(ts)
                for p in parts:
                    _add_part(s, p, ts, is_user)
            if parent:
                lineage.add_child(s, "subagent")
            else:
                lineage.add(s)
        return lineage.sessions()


def _optional(cols, name):
    return name if name in cols else "NULL"


def _from_db(path, source, since, skip):
    try:
        snap = SqliteSnapshot(path)
    except Exception as exc:  # noqa: BLE001
        warn("could not open %s: %s" % (path, exc))
        return []
    found = []
    try:
        tables = snap.tables()
        if {"session_v2", "session_message"} <= tables:
            tree = _Tree()
            cols = snap.columns("session_v2")
            for sid, parent, directory, created, fork_of in snap.conn.execute(
                    "SELECT id, %s, %s, time_created, %s FROM session_v2" % (
                        _optional(cols, "parent_id"), _optional(cols, "directory"),
                        _optional(cols, "fork_session_id"))):
                tree.meta[sid] = (parent, directory, parse_ts(created), fork_of)
            for sid, typ, created, data in snap.conn.execute(
                    "SELECT session_id, type, time_created, data FROM session_message ORDER BY session_id, seq"):
                d = _loads(data)
                ts = parse_ts(created)
                if typ == "user":
                    parts = [{"type": "text", "text": d.get("text") or ""}]
                    tree.events.setdefault(sid, []).append((ts, True, parts))
                elif typ == "assistant":
                    parts = []
                    for c in d.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool":
                            parts.append({"type": "tool", "tool": c.get("name"), "state": c.get("state")})
                    tree.events.setdefault(sid, []).append((ts, False, parts))
            found += tree.build(source, since, skip)
            skip = skip | set(tree.meta)
        if {"session", "message", "part"} <= tables:
            tree = _Tree()
            cols = snap.columns("session")
            for sid, parent, directory, created, fork_of in snap.conn.execute(
                    "SELECT id, %s, %s, time_created, %s FROM session" % (
                        _optional(cols, "parent_id"), _optional(cols, "directory"),
                        _optional(cols, "fork_session_id"))):
                if sid not in skip:
                    tree.meta[sid] = (parent, directory, parse_ts(created), fork_of)
            parts_by_msg = {}
            for mid, data in snap.conn.execute("SELECT message_id, data FROM part ORDER BY id"):
                parts_by_msg.setdefault(mid, []).append(_loads(data))
            for sid, mid, created, data in snap.conn.execute(
                    "SELECT session_id, id, time_created, data FROM message ORDER BY time_created, id"):
                if sid not in tree.meta:
                    continue
                d = _loads(data)
                tree.events.setdefault(sid, []).append(
                    (parse_ts(created), d.get("role") == "user", parts_by_msg.get(mid, [])))
            found += tree.build(source, since, skip)
    except Exception as exc:  # noqa: BLE001
        warn("%s read stopped early: %s" % (path, exc))
    finally:
        snap.close()
    return found


def _from_files(storage, source, since, skip):
    tree = _Tree()
    for path in glob.glob(os.path.join(storage, "session", "*", "*.json")):
        d = read_json(path) or {}
        sid = d.get("id") or os.path.basename(path)[:-5]
        if sid in skip or (mtime(path) or since) < since:
            continue
        t = d.get("time") if isinstance(d.get("time"), dict) else {}
        tree.meta[sid] = (d.get("parentID"), d.get("directory"), parse_ts(t.get("created")),
                          d.get("forkSessionID") or d.get("forkedFrom"))
    for sid in list(tree.meta):
        for mpath in sorted(glob.glob(os.path.join(storage, "message", sid, "*.json"))):
            m = read_json(mpath) or {}
            mid = m.get("id") or os.path.basename(mpath)[:-5]
            t = m.get("time") if isinstance(m.get("time"), dict) else {}
            parts = [read_json(p) or {} for p in sorted(glob.glob(os.path.join(storage, "part", mid, "*.json")))]
            tree.events.setdefault(sid, []).append((parse_ts(t.get("created")), m.get("role") == "user", parts))
    return tree.build(source, since, skip)


def _collect(data_dirs, prefix, source, since):
    out, seen = [], set()
    for d in data_dirs:
        if not os.path.isdir(d):
            continue
        # The live database first, so its copy of a session wins over older or channel databases.
        dbs = sorted(glob.glob(os.path.join(d, prefix + "*.db")),
                     key=lambda p: (os.path.basename(p) != prefix + ".db", -(os.path.getmtime(p))))
        for db in dbs:
            got = _from_db(db, source, since, seen)
            seen |= {s.id for s in got}
            out += got
        storage = os.path.join(d, "storage")
        if os.path.isdir(storage):
            got = _from_files(storage, source, since, seen)
            seen |= {s.id for s in got}
            out += got
    return out


def collect_opencode(since):
    dirs = [os.environ["OPENCODE_DATA_DIR"]] if os.environ.get("OPENCODE_DATA_DIR") else [xdg_data("opencode")]
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(os.path.join(os.environ["LOCALAPPDATA"], "opencode"))
    return _collect(dirs, "opencode", "opencode", since)


def collect_kilo(since):
    return _collect([xdg_data("kilo")], "kilo", "kilo-code", since)
