"""Smaller agents, one function each.

- Antigravity (Google): ~/.gemini/antigravity{,-ide,-cli}/brain/<id>/.system_generated/logs/
  transcript_full.jsonl (or transcript.jsonl); user turns are type USER_INPUT. Its .pb
  conversation files are encrypted and are not read.
- Amp (Sourcegraph): ~/.local/share/amp/threads/*.json, one thread per file.
- Factory Droid: ~/.factory/sessions/<project>/<id>.jsonl (FACTORY_DIR overrides ~/.factory).
- Goose (Block): ~/.local/share/goose/sessions/sessions.db (sessions + messages tables)."""

import json
import os

from collect.core import (Session, SqliteSnapshot, blocks_to_session, home, iter_jsonl, mtime, parse_ts,
                  read_json, warn, xdg_data)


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


def collect_droid(since):
    out = []
    root = os.path.join(os.environ.get("FACTORY_DIR") or os.path.join(home(), ".factory"), "sessions")
    if not os.path.isdir(root):
        return out
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            if not name.endswith(".jsonl") or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "factory-droid", project=os.path.basename(dirpath))
            clock = mtime(path)
            for e in iter_jsonl(path):
                ts = parse_ts(e.get("timestamp")) or clock
                if e.get("type") == "session_start":
                    s.id = e.get("id") or s.id
                    s.project = e.get("cwd") or s.project
                    s.touch(ts)
                elif e.get("type") == "message" and isinstance(e.get("message"), dict):
                    msg = e["message"]
                    blocks_to_session(s, msg.get("role"), msg.get("content"), ts)
            out.append(s)
    return out


def _goose_db():
    if os.environ.get("GOOSE_PATH_ROOT"):
        return os.path.join(os.environ["GOOSE_PATH_ROOT"], "data", "sessions", "sessions.db")
    if os.environ.get("APPDATA"):
        p = os.path.join(os.environ["APPDATA"], "Block", "goose", "sessions", "sessions.db")
        if os.path.isfile(p):
            return p
    return xdg_data("goose", "sessions", "sessions.db")


_GOOSE_EDIT_CMDS = ("write", "str_replace", "insert", "create", "undo_edit")


def collect_goose(since):
    out = []
    path = _goose_db()
    if not os.path.isfile(path):
        return out
    try:
        snap = SqliteSnapshot(path)
    except Exception as exc:  # noqa: BLE001
        warn("could not open Goose store: %s" % exc)
        return out
    try:
        sessions = {}
        for sid, wd, created in snap.conn.execute("SELECT id, working_dir, created_at FROM sessions"):
            ts = parse_ts(created)
            if ts is not None and ts < since:
                continue
            sessions[sid] = Session(sid, "goose", project=wd or "")
            sessions[sid].touch(ts)
        for sid, role, content, created in snap.conn.execute(
                "SELECT session_id, role, content_json, created_timestamp FROM messages "
                "ORDER BY session_id, created_timestamp"):
            s = sessions.get(sid)
            if s is None:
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
                    name, args = call.get("name") or "", call.get("arguments") or {}
                    if name == "developer__shell":
                        s.add_tool("shell", args, ts=ts)
                    elif name == "developer__text_editor":
                        edit = isinstance(args, dict) and args.get("command") in _GOOSE_EDIT_CMDS
                        s.add_tool("edit" if edit else "view", args, ts=ts)
                    elif "__" in name and not name.startswith(("developer__", "todo__", "platform__")):
                        s.add_tool("mcp__" + name, args, ts=ts)  # Goose extensions are MCP servers
                    else:
                        s.add_tool(name.split("__")[-1], args, ts=ts)
        out = list(sessions.values())
    except Exception as exc:  # noqa: BLE001
        warn("Goose store read stopped early: %s" % exc)
    finally:
        snap.close()
    return out
