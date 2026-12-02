"""Claude Code (~/.claude/projects) and Claude Cowork (the Claude app's local agent sessions)."""

import json
import os

from collect.core import Session, blocks_to_session, home, iter_jsonl, mtime, parse_ts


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


def _fold_subagents(s, sub_dir):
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
        goal = ""
        for e in iter_jsonl(os.path.join(sub_dir, name)):
            ts = parse_ts(e.get("timestamp"))
            msg = e.get("message") if isinstance(e.get("message"), dict) else {}
            if e.get("type") == "user" and not goal:
                c = msg.get("content")
                goal = c if isinstance(c, str) else " ".join(
                    b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
            elif e.get("type") == "assistant":
                blocks_to_session(s, "assistant", msg.get("content"), ts, subagent=True)
        s.add_subagent(meta.get("agentType"), goal)


def collect_claude_code(since):
    root = os.path.join(home(), ".claude", "projects")
    out = []
    if not os.path.isdir(root):
        return out
    for proj in sorted(os.listdir(root)):
        pdir = os.path.join(root, proj)
        if not os.path.isdir(pdir):
            continue
        for name in sorted(os.listdir(pdir)):
            path = os.path.join(pdir, name)
            if not name.endswith(".jsonl") or not os.path.isfile(path) or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "claude-code")
            for e in iter_jsonl(path):
                _entry(s, e)
            _fold_subagents(s, os.path.join(pdir, name[:-6], "subagents"))
            out.append(s)
    return out


def _cowork_roots():
    h = home()
    cands = [os.path.join(h, "Library", "Application Support", "Claude", "local-agent-mode-sessions"),
             os.path.join(os.environ.get("APPDATA", ""), "Claude", "local-agent-mode-sessions"),
             os.path.join(h, ".config", "Claude", "local-agent-mode-sessions")]
    return [p for p in cands if p and os.path.isdir(p)]


def collect_cowork(since):
    out = []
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
            for e in iter_jsonl(path):
                _entry(s, e)
            s.project = "cowork"
            out.append(s)
    return out
