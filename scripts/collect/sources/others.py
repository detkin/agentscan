"""Smaller agents, one function each.

- Antigravity (Google): ~/.gemini/antigravity{,-ide,-cli}/brain/<id>/.system_generated/logs/
  transcript_full.jsonl (or transcript.jsonl); user turns are type USER_INPUT. Its .pb
  conversation files are encrypted and are not read.
- Amp (Sourcegraph): ~/.local/share/amp/threads/*.json, one thread per file.
- Factory Droid: ~/.factory/sessions/<project>/<id>.jsonl (FACTORY_DIR overrides ~/.factory).
- Goose (Block): ~/.local/share/goose/sessions/sessions.db (sessions + messages tables)."""

import itertools
import json
import os

from collect.core import (Session, SqliteSnapshot, blocks_to_session, home, iter_jsonl, mtime, parse_ts,
                  read_json, warn, xdg_data)
from collect.lineage import Lineage, own_lines


def _first_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for c in content:
            if isinstance(c, str) and c.strip():
                return c
            if isinstance(c, dict) and isinstance(c.get("text"), str):
                return c["text"]
    return ""


def collect_antigravity(since):
    out = []
    for variant, source in (("antigravity", "antigravity"), ("antigravity-ide", "antigravity"),
                            ("antigravity-cli", "antigravity-cli")):
        brain = os.path.join(home(), ".gemini", variant, "brain")
        if not os.path.isdir(brain):
            continue
        for cid in sorted(os.listdir(brain)):
            logs = os.path.join(brain, cid, ".system_generated", "logs")
            path = next((os.path.join(logs, n) for n in ("transcript_full.jsonl", "transcript.jsonl")
                         if os.path.isfile(os.path.join(logs, n))), None)
            if not path or (mtime(path) or since) < since:
                continue
            s = Session(cid, source)
            clock = mtime(path)
            for e in iter_jsonl(path):
                ts = parse_ts(e.get("timestamp") or e.get("createdAt") or e.get("created_at")) or clock
                if e.get("type") == "USER_INPUT":
                    s.add_prompt(_first_text(e.get("content")), ts)
                    continue
                calls = e.get("toolCalls") or e.get("tool_calls") or []
                if isinstance(e.get("toolCall"), dict):
                    calls = [e["toolCall"]]
                for tc in calls if isinstance(calls, list) else []:
                    if isinstance(tc, dict) and (tc.get("name") or tc.get("toolName")):
                        s.add_tool(tc.get("name") or tc.get("toolName"), tc.get("args") or tc.get("input"), ts=ts)
                s.touch(ts)
            out.append(s)
    return out


def collect_amp(since):
    out = []
    dirs = os.environ.get("AMP_DATA_DIR", "").split(",") if os.environ.get("AMP_DATA_DIR") else [xdg_data("amp")]
    for d in dirs:
        threads = os.path.join(d.strip(), "threads")
        if not os.path.isdir(threads):
            continue
        for name in sorted(os.listdir(threads)):
            path = os.path.join(threads, name)
            if not name.endswith(".json") or (mtime(path) or since) < since:
                continue
            t = read_json(path)
            if not isinstance(t, dict) or not isinstance(t.get("messages"), list):
                continue
            s = Session(t.get("id") or name[:-5], "amp")
            clock = parse_ts(t.get("created")) or mtime(path)
            s.touch(clock)
            for m in t["messages"]:
                if not isinstance(m, dict):
                    continue
                usage = m.get("usage") if isinstance(m.get("usage"), dict) else {}
                meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
                ts = parse_ts(usage.get("timestamp") or m.get("timestamp") or meta.get("sentAt")) or clock
                clock = ts or clock
                if isinstance(usage.get("model"), str) and usage["model"]:
                    s.models.add(usage["model"])
                blocks_to_session(s, m.get("role"), m.get("content"), ts)
            env = t.get("env") if isinstance(t.get("env"), dict) else {}
            trees = (env.get("initial") or {}).get("trees") if isinstance(env.get("initial"), dict) else None
            if isinstance(trees, list) and trees and isinstance(trees[0], dict):
                s.project = trees[0].get("displayName") or ""
            out.append(s)
    return out


def _droid_header(e):
    return (e.get("id") or "") if e.get("type") == "session_start" else ""


def _droid_id(path):
    for e in itertools.islice(iter_jsonl(path), 20):
        if _droid_header(e):
            return e["id"]
    return os.path.basename(path)[:-6]


def collect_droid(since):
    """A fork (/fork, --fork) duplicates its parent's messages into a new session file. When a
    file names a second session after its own, what follows is that session's copy."""
    root = os.path.join(os.environ.get("FACTORY_DIR") or os.path.join(home(), ".factory"), "sessions")
    if not os.path.isdir(root):
        return []
    paths = []
    for dirpath, _dirs, files in os.walk(root):
        paths.extend(os.path.join(dirpath, n) for n in sorted(files) if n.endswith(".jsonl"))
    lineage, path_of = Lineage(), {}
    for path in paths:
        sid = _droid_id(path)
        lineage.know(sid)
        path_of[sid] = path
    for path in paths:
        if (mtime(path) or since) < since:
            continue
        s = Session(_droid_id(path), "factory-droid", project=os.path.basename(os.path.dirname(path)))
        clock = mtime(path)
        for e, copied in own_lines(iter_jsonl(path), _droid_header, lineage, path_of):
            if copied:
                continue
            ts = parse_ts(e.get("timestamp")) or clock
            if _droid_header(e):
                s.project = e.get("cwd") or s.project
                s.touch(ts)
            elif e.get("type") == "message" and isinstance(e.get("message"), dict):
                msg = e["message"]
                blocks_to_session(s, msg.get("role"), msg.get("content"), ts)
        lineage.add(s)
    return lineage.sessions()


def _goose_db():
    if os.environ.get("GOOSE_PATH_ROOT"):
        return os.path.join(os.environ["GOOSE_PATH_ROOT"], "data", "sessions", "sessions.db")
    if os.environ.get("APPDATA"):
        p = os.path.join(os.environ["APPDATA"], "Block", "goose", "sessions", "sessions.db")
        if os.path.isfile(p):
            return p
    return xdg_data("goose", "sessions", "sessions.db")


_GOOSE_EDIT_CMDS = ("write", "str_replace", "insert", "create", "undo_edit")


def _goose_tool(s, name, args, ts):
    if name == "developer__shell":
        s.add_tool("shell", args, ts=ts)
    elif name == "developer__text_editor":
        edit = isinstance(args, dict) and args.get("command") in _GOOSE_EDIT_CMDS
        s.add_tool("edit" if edit else "view", args, ts=ts)
    elif "__" in name and not name.startswith(("developer__", "todo__", "platform__")):
        s.add_tool("mcp__" + name, args, ts=ts)  # Goose extensions are MCP servers
    else:
        s.add_tool(name.split("__")[-1], args, ts=ts)


def _goose_sessions(snap):
    """id -> (working dir, created, parent) for every session row, in or out of the window. A
    sub-agent's row (session_type sub_agent or hidden) names the session that started it."""
    cols = snap.columns("sessions")
    kind = "session_type" if "session_type" in cols else "NULL"
    parent = "parent_session_id" if "parent_session_id" in cols else "NULL"
    out = {}
    for sid, wd, created, stype, pid in snap.conn.execute(
            "SELECT id, working_dir, created_at, %s, %s FROM sessions" % (kind, parent)):
        child = stype in ("sub_agent", "hidden") or bool(pid)
        out[sid] = (wd, parse_ts(created), (pid or "") if child else "")
    return out


def collect_goose(since):
    path = _goose_db()
    if not os.path.isfile(path):
        return []
    try:
        snap = SqliteSnapshot(path)
    except Exception as exc:  # noqa: BLE001
        warn("could not open Goose store: %s" % exc)
        return []
    lineage, sessions = Lineage(), {}
    try:
        rows = _goose_sessions(snap)
        # A fork (copy_session) copies messages, with their message_id and time, into a new
        # session that names no parent: each message belongs to the oldest session holding it.
        mcol = "message_id" if "message_id" in snap.columns("messages") else "NULL"
        for sid, mid in snap.conn.execute("SELECT session_id, %s FROM messages" % mcol):
            if sid in rows:
                lineage.claim(mid, sid, rows[sid][1])
        for sid, (wd, created, parent) in rows.items():
            lineage.know(sid, parent)
            if not parent and created is not None and created < since:
                continue
            sessions[sid] = Session(sid, "goose", project=wd or "")
            sessions[sid].touch(created)
        for sid, role, content, created, mid in snap.conn.execute(
                "SELECT session_id, role, content_json, created_timestamp, %s FROM messages "
                "ORDER BY session_id, created_timestamp" % mcol):
            s = sessions.get(sid)
            if s is None or lineage.copied(lineage.owner(mid), sid):
                continue
            ts = parse_ts(created)
            try:
                items = json.loads(content) if content else []
            except ValueError:
                items = []
            if role == "user":
                text = "\n".join(i.get("text", "") for i in items if isinstance(i, dict) and i.get("type") == "text")
                s.add_prompt(text, ts)
            else:
                s.touch(ts)
                for i in items:
                    if not isinstance(i, dict) or i.get("type") != "toolRequest":
                        continue
                    call = ((i.get("toolCall") or {}).get("value") or {}) if isinstance(i.get("toolCall"), dict) else {}
                    _goose_tool(s, call.get("name") or "", call.get("arguments") or {}, ts)
        for sid, s in sessions.items():
            if rows[sid][2]:
                lineage.add_child(s, "subagent")
            else:
                lineage.add(s)
    except Exception as exc:  # noqa: BLE001
        warn("Goose store read stopped early: %s" % exc)
        return []
    finally:
        snap.close()
    return lineage.sessions()
