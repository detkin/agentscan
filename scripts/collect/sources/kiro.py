"""Kiro, AWS's agentic IDE and CLI.

- CLI:         ~/.kiro/sessions/cli/<id>.jsonl (+ <id>.json with cwd and times)
- IDE (2.x):   ~/.kiro/sessions/<workspace>/sess_<id>/messages.jsonl (+ session.json)
- IDE (1.x):   <Kiro app data>/User/globalStorage/kiro.kiroagent/<workspace>/*.chat, and newer
               extensionless execution files beside them
KIRO_HOME overrides ~/.kiro."""

import os
import re

from collect.core import Session, app_data_dirs, home, iter_jsonl, mtime, parse_ts, read_json

_TOOL_USE = re.compile(r"<tool_use>\s*<name>([^<]+)</name>")
_CONVO_KEYS = ("messages", "conversation", "chat", "transcript", "entries", "events")


def _kiro_home():
    return os.environ.get("KIRO_HOME") or os.path.join(home(), ".kiro")


def _items_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for c in content:
            if isinstance(c, str):
                out.append(c)
            elif isinstance(c, dict):
                if c.get("kind") == "text" and isinstance(c.get("data"), str):
                    out.append(c["data"])
                elif isinstance(c.get("text"), str):
                    out.append(c["text"])
        return "\n".join(out)
    if isinstance(content, dict):
        return _items_text(content.get("content") or content.get("text"))
    return ""


def _cli(since):
    out = []
    root = os.path.join(_kiro_home(), "sessions", "cli")
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        if not name.endswith(".jsonl"):
            continue
        path = os.path.join(root, name)
        if (mtime(path) or since) < since:
            continue
        meta = read_json(path[:-6] + ".json") or {}
        s = Session(meta.get("session_id") or name[:-6], "kiro-cli", project=meta.get("cwd") or "")
        clock = parse_ts(meta.get("created_at")) or mtime(path)
        s.touch(clock)
        s.touch(parse_ts(meta.get("updated_at")))
        for e in iter_jsonl(path):
            kind, data = e.get("kind"), e.get("data") if isinstance(e.get("data"), dict) else {}
            if kind == "Prompt":
                m = data.get("meta") if isinstance(data.get("meta"), dict) else {}
                clock = parse_ts(m.get("timestamp")) or clock
                s.add_prompt(_items_text(data.get("content")), clock)
            elif kind == "AssistantMessage":
                for c in data.get("content") or []:
                    if isinstance(c, dict) and c.get("kind") == "toolUse" and isinstance(c.get("data"), dict):
                        td = c["data"]
                        s.add_tool(td.get("name") or "", td.get("input") or td.get("args"), ts=clock)
            elif kind == "Clear":
                s.signals["clear"] += 1
        out.append(s)
    return out


def _ide_v2(since):
    out = []
    root = os.path.join(_kiro_home(), "sessions")
    if not os.path.isdir(root):
        return out
    for ws in sorted(os.listdir(root)):
        wdir = os.path.join(root, ws)
        if ws == "cli" or not os.path.isdir(wdir):
            continue
        for sess in sorted(os.listdir(wdir)):
            path = os.path.join(wdir, sess, "messages.jsonl")
            if not sess.startswith("sess_") or not os.path.isfile(path) or (mtime(path) or since) < since:
                continue
            meta = read_json(os.path.join(wdir, sess, "session.json")) or {}
            paths = meta.get("workspacePaths") or []
            s = Session(sess, "kiro", project=paths[0] if paths else "")
            if meta.get("modelId"):
                s.models.add(meta["modelId"])
            for e in iter_jsonl(path):
                p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
                ts = parse_ts(e.get("timestamp"))
                t = p.get("type")
                if t == "user":
                    s.add_prompt(_items_text(p.get("content")), ts)
                elif t == "tool_call":
                    s.add_tool(p.get("toolName") or p.get("name") or "", p.get("input") or p.get("args"), ts=ts)
                else:
                    s.touch(ts)
            out.append(s)
    return out


def _role(m):
    for k in ("role", "type", "author"):
        if isinstance(m.get(k), str):
            return m[k].lower()
    return ""


def _ide_v1_file(path, ws):
    data = read_json(path)
    if not isinstance(data, dict):
        return None
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    start = parse_ts(meta.get("startTime") or data.get("startTime") or data.get("createdAt")) or mtime(path)
    sid = data.get("executionId") or meta.get("workflowId") or os.path.basename(path)
    s = Session(sid, "kiro", project=ws)
    if meta.get("modelId"):
        s.models.add(meta["modelId"])
    s.touch(start)
    s.touch(parse_ts(meta.get("endTime")))
    msgs = None
    for key in ("chat",) + _CONVO_KEYS:
        if isinstance(data.get(key), list):
            msgs = data[key]
            break
    if msgs is None and isinstance(data.get("context"), dict) and isinstance(data["context"].get("messages"), list):
        msgs = data["context"]["messages"]
    if not msgs:
        return None
    legacy = path.endswith(".chat")
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = _role(m)
        text = _items_text(m.get("content") if "content" in m else m.get("text"))
        ts = parse_ts(m.get("timestamp") or m.get("createdAt")) or start
        if role in ("human", "user"):
            s.add_prompt(text, ts)
        elif role in ("bot", "assistant", "ai", "model"):
            if legacy:
                # The old .chat format has no structured tool record; calls sit in the reply.
                for name in _TOOL_USE.findall(text or ""):
                    s.add_tool(name.strip(), None, ts=ts)
            for key in ("toolCalls", "tool_calls", "tools"):
                for tc in m.get(key) or []:
                    if isinstance(tc, dict):
                        s.add_tool(tc.get("name") or tc.get("toolName") or "", tc.get("input") or tc.get("args"),
                                   ts=ts)
    return s


def _ide_v1(since):
    out = []
    for base in app_data_dirs("Kiro") + [os.path.join(home(), ".kiro-server", "data")]:
        agent = os.path.join(base, "User", "globalStorage", "kiro.kiroagent")
        if not os.path.isdir(agent):
            continue
        for ws in sorted(os.listdir(agent)):
            wdir = os.path.join(agent, ws)
            if not os.path.isdir(wdir) or len(ws) != 32:
                continue
            for dirpath, _dirs, files in os.walk(wdir):
                for name in files:
                    path = os.path.join(dirpath, name)
                    if not (name.endswith(".chat") or "." not in name) or (mtime(path) or since) < since:
                        continue
                    s = _ide_v1_file(path, "")
                    if s is not None and s.prompts:
                        out.append(s)
    return out


def collect_kiro(since):
    return _cli(since) + _ide_v2(since) + _ide_v1(since)
