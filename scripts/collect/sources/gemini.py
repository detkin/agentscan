"""Gemini CLI (~/.gemini/tmp/<project>/chats/session-*.json|jsonl) and Qwen Code, its fork
(~/.qwen/projects/<project>/chats/*.jsonl, and the older Gemini-style ~/.qwen/tmp layout)."""

import json
import os
import re

from collect.core import Session, home, iter_jsonl, mtime, parse_ts

_HASH = re.compile(r"^[0-9a-f]{32,}$")


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return ""


def _load_gemini(path):
    """Gemini CLI up to 0.38 writes one JSON document; later versions write JSONL with a header
    line and one line per message. Try the whole file first, then line by line."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("messages"), list):
            return data
    except (OSError, ValueError):
        pass
    head, msgs = {}, []
    for obj in iter_jsonl(path):
        if "$set" in obj:
            continue
        if obj.get("sessionId") and obj.get("startTime") and not head:
            head = obj
        elif obj.get("type") and (obj.get("id") or obj.get("timestamp")):
            msgs.append(obj)
    if not head and not msgs:
        return None
    head = dict(head)
    head["messages"] = msgs
    return head


def _gemini_session(data, path, source, project):
    s = Session(data.get("sessionId") or os.path.basename(path), source, project=project)
    start = parse_ts(data.get("startTime")) or mtime(path)
    s.touch(start)
    s.touch(parse_ts(data.get("lastUpdated")))
    for m in data.get("messages") or []:
        if not isinstance(m, dict):
            continue
        ts = parse_ts(m.get("timestamp")) or start
        t = m.get("type")
        if t == "user":
            s.add_prompt(_text(m.get("content")), ts)
        elif t in ("gemini", "model", "assistant"):
            if m.get("model"):
                s.models.add(m["model"])
            s.touch(ts)
            for tc in m.get("toolCalls") or []:
                if isinstance(tc, dict):
                    s.add_tool(tc.get("name") or tc.get("displayName") or "", tc.get("args"), ts=ts)
    return s


def _project_name(dirname):
    return "" if _HASH.match(dirname) else dirname


def _collect_tmp_layout(root, since, source):
    out = []
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        chats = os.path.join(root, proj, "chats")
        if not os.path.isdir(chats):
            continue
        for name in sorted(os.listdir(chats)):
            path = os.path.join(chats, name)
            if not (name.endswith(".json") or name.endswith(".jsonl")) or not os.path.isfile(path):
                continue
            if (mtime(path) or since) < since:
                continue
            data = _load_gemini(path)
            if data:
                out.append(_gemini_session(data, path, source, _project_name(proj)))
    return out


def collect_gemini(since):
    return _collect_tmp_layout(os.path.join(home(), ".gemini", "tmp"), since, "gemini-cli")


def collect_qwen(since):
    out = _collect_tmp_layout(os.path.join(home(), ".qwen", "tmp"), since, "qwen-code")
    root = os.environ.get("QWEN_DATA_DIR") or os.path.join(home(), ".qwen", "projects")
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        chats = os.path.join(root, proj, "chats")
        if not os.path.isdir(chats):
            continue
        for name in sorted(os.listdir(chats)):
            path = os.path.join(chats, name)
            if not name.endswith(".jsonl") or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "qwen-code")
            for e in iter_jsonl(path):
                ts = parse_ts(e.get("timestamp"))
                if e.get("cwd") and not s.project:
                    s.project = e["cwd"]
                if e.get("sessionId"):
                    s.id = e["sessionId"]
                msg = e.get("message") if isinstance(e.get("message"), dict) else {}
                parts = [p for p in msg.get("parts") or [] if isinstance(p, dict)]
                if e.get("type") == "user":
                    text = "\n".join(p.get("text", "") for p in parts if p.get("text") and not p.get("thought"))
                    s.add_prompt(text, ts)
                elif e.get("type") == "assistant":
                    s.touch(ts)
                    if e.get("model"):
                        s.models.add(e["model"])
                    for p in parts:
                        fc = p.get("functionCall")
                        if isinstance(fc, dict) and fc.get("name"):
                            s.add_tool(fc["name"], fc.get("args"), ts=ts)
            if not s.project:
                s.project = proj
            out.append(s)
    return out
