"""Gemini CLI (~/.gemini/tmp/<project>/chats/session-*.json|jsonl) and Qwen Code, its fork
(~/.qwen/projects/<project>/chats/*.jsonl, and the older Gemini-style ~/.qwen/tmp layout).

Gemini's JSONL only grows: a message is written again, under the same id, as its tool calls
and tokens arrive (the last copy is the message), and `{"$rewindTo": id}` drops that message and
everything after it. Resuming an old .json session continues it in a .jsonl under the same
sessionId; the one that runs later is kept. A sub-agent's chat is chats/<parent sessionId>/*.jsonl.

Qwen's /branch writes a new file whose copied lines carry `forkedFrom`, and a sub-agent's turns
sit in its parent's file marked isSidechain."""

import itertools
import json
import os
import re

from collect.core import Session, home, iter_jsonl, mtime, parse_ts
from collect.lineage import Lineage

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
    head, msgs = {}, {}  # msgs: id (or line number) -> message, in first-written order
    for n, obj in enumerate(iter_jsonl(path)):
        if "$set" in obj:
            continue
        if "$rewindTo" in obj:
            keys = list(msgs)
            if obj["$rewindTo"] in msgs:
                for k in keys[keys.index(obj["$rewindTo"]):]:
                    del msgs[k]
            continue
        if obj.get("sessionId") and obj.get("startTime") and not head:
            head = obj
        elif obj.get("type") and (obj.get("id") or obj.get("timestamp")):
            # A later copy of the same message replaces it in place, with what arrived since.
            msgs[obj.get("id") or n] = obj
    if not head and not msgs:
        return None
    head = dict(head)
    head["messages"] = list(msgs.values())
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


def _chat_files(chats):
    """(path, parent session id or "") for the chats folder: sessions, then sub-agent chats kept
    in a folder named after the session that started them."""
    for name in sorted(os.listdir(chats)):
        path = os.path.join(chats, name)
        if (name.endswith(".json") or name.endswith(".jsonl")) and os.path.isfile(path):
            yield path, ""
        elif os.path.isdir(path):
            for sub in sorted(os.listdir(path)):
                if sub.endswith(".jsonl") or sub.endswith(".json"):
                    yield os.path.join(path, sub), name


def _collect_tmp_layout(root, since, source):
    if not os.path.isdir(root):
        return []
    lineage = Lineage()
    for proj in sorted(os.listdir(root)):
        chats = os.path.join(root, proj, "chats")
        if not os.path.isdir(chats):
            continue
        for path, parent in _chat_files(chats):
            if (mtime(path) or since) < since:
                continue
            data = _load_gemini(path)
            if not data:
                continue
            s = _gemini_session(data, path, source, _project_name(proj))
            if parent:
                lineage.add_child(s, "subagent", parent=parent)
            else:
                lineage.add(s)
    return lineage.sessions()


def collect_gemini(since):
    return _collect_tmp_layout(os.path.join(home(), ".gemini", "tmp"), since, "gemini-cli")


def _qwen_id(path):
    for e in itertools.islice(iter_jsonl(path), 20):
        if e.get("sessionId"):
            return e["sessionId"]
    return os.path.basename(path)[:-6]


def _qwen_session(path, lineage):
    s = Session(_qwen_id(path), "qwen-code")
    for e in iter_jsonl(path):
        fork = e.get("forkedFrom") if isinstance(e.get("forkedFrom"), dict) else {}
        if lineage.copied(fork.get("sessionId"), s.id):
            continue
        ts = parse_ts(e.get("timestamp"))
        if e.get("cwd") and not s.project:
            s.project = e["cwd"]
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        parts = [p for p in msg.get("parts") or [] if isinstance(p, dict)]
        side = bool(e.get("isSidechain"))
        if e.get("type") == "user":
            if side:
                s.touch(ts)  # the agent instructing its sub-agent, not the person
                continue
            text = "\n".join(p.get("text", "") for p in parts if p.get("text") and not p.get("thought"))
            s.add_prompt(text, ts)
        elif e.get("type") == "assistant":
            s.touch(ts)
            if e.get("model"):
                s.models.add(e["model"])
            for p in parts:
                fc = p.get("functionCall")
                if isinstance(fc, dict) and fc.get("name"):
                    s.add_tool(fc["name"], fc.get("args"), subagent=side, ts=ts)
    return s


def collect_qwen(since):
    out = _collect_tmp_layout(os.path.join(home(), ".qwen", "tmp"), since, "qwen-code")
    root = os.environ.get("QWEN_DATA_DIR") or os.path.join(home(), ".qwen", "projects")
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        chats = os.path.join(root, proj, "chats")
        if not os.path.isdir(chats):
            continue
        files = [os.path.join(chats, n) for n in sorted(os.listdir(chats)) if n.endswith(".jsonl")]
        lineage = Lineage()
        for path in files:
            lineage.know(_qwen_id(path))
        for path in files:
            if (mtime(path) or since) < since:
                continue
            s = _qwen_session(path, lineage)
            if not s.project:
                s.project = proj
            lineage.add(s)
        out += lineage.sessions()
    return out
