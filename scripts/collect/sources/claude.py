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


def _copied(e, others):
    """True for a line a fork or branch copied from another session of the same project. Claude Code
    copies the parent's history into the new file and keeps the parent's sessionId on each line;
    the parent's own file is collected on its own, so counting the copy again would double it."""
    return e.get("sessionId") in others


def _subagent_copied(path, others):
    for e in iter_jsonl(path):
        if e.get("sessionId"):
            return _copied(e, others)
    return False


def _fold_subagents(s, sub_dir, others=frozenset()):
    if not os.path.isdir(sub_dir):
        return
    for name in sorted(os.listdir(sub_dir)):
        if not name.endswith(".jsonl") or _subagent_copied(os.path.join(sub_dir, name), others):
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
        # Every session file in the folder, in or out of the window: a copied line is dropped only
        # when the session it came from still has its own file.
        sids = {n[:-6] for n in os.listdir(pdir) if n.endswith(".jsonl")}
        for name in sorted(os.listdir(pdir)):
            path = os.path.join(pdir, name)
            if not name.endswith(".jsonl") or not os.path.isfile(path) or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "claude-code")
            others = sids - {s.id}
            for e in iter_jsonl(path):
                if not _copied(e, others):
                    _entry(s, e)
            _fold_subagents(s, os.path.join(pdir, name[:-6], "subagents"), others)
            out.append(s)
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


def _read_cowork(s, path, subagent=False):
    """Feed one audit.jsonl into `s`. Cowork writes each user line twice, the second time with
    `isReplay`; a line is counted once by its uuid. For a dispatched child, its tool calls are
    recorded as sub-agent work and its prompt (the parent's, repeated) is returned as the goal."""
    seen, goal = set(), ""
    for e in iter_jsonl(path):
        if e.get("isReplay") or (e.get("type") == "user" and e.get("uuid") and e["uuid"] in seen):
            continue
        if e.get("uuid"):
            seen.add(e["uuid"])
        if not subagent:
            _entry(s, e)
            continue
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        ts = parse_ts(e.get("timestamp") or e.get("_audit_timestamp"))
        if e.get("type") == "user" and not goal:
            c = msg.get("content")
            goal = c if isinstance(c, str) else " ".join(
                b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
        elif e.get("type") == "assistant":
            blocks_to_session(s, "assistant", msg.get("content"), ts, subagent=True)
    return goal


def collect_cowork(since):
    out, by_id, children = [], {}, []
    for root in _cowork_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            # Never read the files people uploaded or Cowork produced, or plugin payloads.
            dirnames[:] = [d for d in dirnames if d not in ("outputs", "uploads", "skills-plugin")]
            if "audit.jsonl" not in filenames or not os.path.basename(dirpath).startswith("local_"):
                continue
            path = os.path.join(dirpath, "audit.jsonl")
            if (mtime(path) or since) < since:
                continue
            parent = _cowork_meta(dirpath).get("parentSessionId")
            if parent:
                # A dispatched child repeats its parent's prompt; its work belongs to the parent.
                children.append((parent, path))
                continue
            s = Session(os.path.basename(dirpath), "claude-cowork", project="cowork")
            _read_cowork(s, path)
            s.project = "cowork"
            by_id[s.id] = s
            out.append(s)
    # A child whose parent is not collected (outside the window, or gone) is left out.
    for parent, path in children:
        s = by_id.get(parent)
        if s is not None:
            s.add_subagent("dispatch", _read_cowork(s, path, subagent=True))
    return out
