"""Claude Code (~/.claude/projects) and Claude Cowork (the Claude app's local agent sessions)."""

import json
import os

from collect.core import Session, blocks_to_session, home, iter_jsonl, mtime, parse_ts
from collect.lineage import Lineage


_USAGE_KEYS = (("input", "input_tokens"), ("output", "output_tokens"),
               ("cache_read", "cache_read_input_tokens"), ("cache_create", "cache_creation_input_tokens"))


def _entry(s, e):
    ts = parse_ts(e.get("timestamp") or e.get("_audit_timestamp"))
    if ts is None or e.get("isSidechain"):
        return  # inlined sub-agent lines; sub-agents are folded from their own files
    s.touch(ts)
    if e.get("cwd") and not s.project:
        s.project = e["cwd"]
    if e.get("isCompactSummary") or e.get("type") == "summary":
        s.signals["compact"] += 1
    msg = e.get("message")
    if not isinstance(msg, dict):
        return
    if e.get("type") == "user" and msg.get("role") == "user" and not e.get("isMeta"):
        blocks_to_session(s, "user", msg.get("content"), ts)
    elif e.get("type") == "assistant":
        if msg.get("model"):
            s.models.add(msg["model"])
        mid = msg.get("id") or ""
        if mid and mid not in s.seen_ids:
            s.seen_ids.add(mid)
            u = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
            for key, native in _USAGE_KEYS:
                try:
                    s.tokens[key] += int(u.get(native) or 0)
                except (TypeError, ValueError):
                    pass
        blocks_to_session(s, "assistant", msg.get("content"), ts)


def _once(lines):
    """Each line once by its uuid. After some compactions Claude Code writes part of the
    transcript into the file again, every line under the uuid it had the first time."""
    seen = set()
    for e in lines:
        uid = e.get("uuid")
        if uid:
            if uid in seen:
                continue
            seen.add(uid)
        yield e


def _subagent_session(path, meta):
    """A sub-agent transcript as a child Session: its first user line is the instruction it was
    given, its assistant lines are its work. Lines are marked isSidechain, which _entry skips."""
    s = Session(os.path.splitext(os.path.basename(path))[0], "claude-code")
    origin = ""
    for e in iter_jsonl(path):
        origin = origin or e.get("sessionId") or ""
        ts = parse_ts(e.get("timestamp"))
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        if e.get("type") == "user" and not s.prompts:
            blocks_to_session(s, "user", msg.get("content"), ts)
        elif e.get("type") == "assistant":
            blocks_to_session(s, "assistant", msg.get("content"), ts)
    return s, origin, meta.get("agentType")


def _subagents(sid, sub_dir):
    """(child Session, the session it was written by, agent type) per sub-agent file."""
    if not os.path.isdir(sub_dir):
        return
    for name in sorted(os.listdir(sub_dir)):
        if not name.endswith(".jsonl"):
            continue
        meta = {}
        try:
            with open(os.path.join(sub_dir, name[:-6] + ".meta.json"), encoding="utf-8") as f:
                meta = json.load(f) or {}
        except (OSError, ValueError):
            pass
        child, origin, agent_type = _subagent_session(os.path.join(sub_dir, name), meta)
        child.id = "%s/%s" % (sid, child.id)
        yield child, origin, agent_type


def collect_claude_code(since):
    """A fork or branch starts its file with a copy of the parent's lines (and sub-agent files),
    each still carrying the parent's sessionId: those belong to the parent's own file."""
    root = os.path.join(home(), ".claude", "projects")
    out = []
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        pdir = os.path.join(root, proj)
        if not os.path.isdir(pdir):
            continue
        lineage = Lineage()
        for n in os.listdir(pdir):
            if n.endswith(".jsonl"):
                lineage.know(n[:-6])
        for name in sorted(os.listdir(pdir)):
            path = os.path.join(pdir, name)
            if not name.endswith(".jsonl") or not os.path.isfile(path) or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "claude-code")
            for e in _once(iter_jsonl(path)):
                if not lineage.copied(e.get("sessionId"), s.id):
                    _entry(s, e)
            lineage.add(s)
            for child, origin, agent_type in _subagents(s.id, os.path.join(pdir, name[:-6], "subagents")):
                if not lineage.copied(origin, s.id):
                    lineage.add_child(child, agent_type, parent=s.id)
        out += lineage.sessions()
    return out


def _cowork_roots():
    h = home()
    cands = [os.path.join(h, "Library", "Application Support", "Claude", "local-agent-mode-sessions"),
             os.path.join(os.environ.get("APPDATA", ""), "Claude", "local-agent-mode-sessions"),
             os.path.join(h, ".config", "Claude", "local-agent-mode-sessions")]
    return [p for p in cands if p and os.path.isdir(p)]


def _cowork_meta(dirpath):
    """The session's metadata file, `local_<id>.json` beside its folder, or {}."""
    try:
        with open(dirpath + ".json", encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _read_cowork(s, path):
    """Feed one audit.jsonl into `s`. Cowork writes each user line twice, the second time with
    `isReplay`."""
    for e in _once(iter_jsonl(path)):
        if not e.get("isReplay"):
            _entry(s, e)


def collect_cowork(since):
    """A dispatched child (its metadata names a parentSessionId) repeats its parent's prompt and
    does the work: it is folded into the parent."""
    lineage = Lineage()
    for root in _cowork_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            # Never read the files people uploaded or Cowork produced, or plugin payloads.
            dirnames[:] = [d for d in dirnames if d not in ("outputs", "uploads", "skills-plugin")]
            if "audit.jsonl" not in filenames or not os.path.basename(dirpath).startswith("local_"):
                continue
            path = os.path.join(dirpath, "audit.jsonl")
            if (mtime(path) or since) < since:
                continue
            s = Session(os.path.basename(dirpath), "claude-cowork", project="cowork")
            _read_cowork(s, path)
            s.project = "cowork"
            parent = _cowork_meta(dirpath).get("parentSessionId")
            if parent:
                lineage.add_child(s, "dispatch", parent=parent)
            else:
                lineage.add(s)
    return lineage.sessions()
