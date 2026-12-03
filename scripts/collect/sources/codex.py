"""OpenAI Codex CLI (~/.codex/sessions, one rollout-*.jsonl per session). Token totals come from
the event_msg lines of type token_count (payload.info.total_token_usage).

Two kinds of rollout hold more than their own session:
- A fork starts with its own session_meta, then a copy of the parent's rollout (the parent's
  session_meta first, every line re-timestamped), then its own turns. Its cumulative token totals
  carry on from the parent's. The copy is dropped when the parent's file is on disk, since the
  parent is collected on its own; the fork keeps only what came after.
- A sub-agent (session_meta.thread_source "subagent") is the agent talking to an agent it spawned.
  It is folded into the session that spawned it, as Claude Code's sub-agents are, never collected
  as a person's session."""

import itertools
import json
import os
from collections import Counter

from collect.core import Session, home, iter_jsonl, mtime, parse_ts
from collect.lineage import Lineage, own_lines

_META_SCAN_LINES = 20  # session_meta is the first line of a rollout; look no further than this


def _int(v):
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return 0


def _set_tokens(s, usage, base):
    """Codex reports cumulative totals, and its input_tokens include the cached ones. Store the
    uncached part as input so the numbers line up with sources that report them separately.
    `base` is the total a fork inherited from its parent, subtracted so the parent is not counted
    twice."""
    if not usage:
        return
    base = base or {}
    cached = max(_int(usage.get("cached_input_tokens")) - _int(base.get("cached_input_tokens")), 0)
    total_in = max(_int(usage.get("input_tokens")) - _int(base.get("input_tokens")), 0)
    s.tokens["input"] = max(total_in - cached, 0)
    s.tokens["cache_read"] = cached
    s.tokens["output"] = max(_int(usage.get("output_tokens")) - _int(base.get("output_tokens")), 0)


def _meta(path):
    """The rollout's own session_meta payload, or {}."""
    for e in itertools.islice(iter_jsonl(path), _META_SCAN_LINES):
        if e.get("type") == "session_meta" and isinstance(e.get("payload"), dict):
            return e["payload"]
    return {}


def _spawned_by(meta):
    """The id of the session that spawned this sub-agent rollout, or "" for a person's session."""
    src = meta.get("source")
    spawn = src.get("subagent") if isinstance(src, dict) else None
    if meta.get("thread_source") != "subagent" and not spawn:
        return ""
    ts = spawn.get("thread_spawn") if isinstance(spawn, dict) else None
    parent = ts.get("parent_thread_id") if isinstance(ts, dict) else ""
    return meta.get("parent_thread_id") or parent or meta.get("forked_from_id") or ""


def _header(e):
    p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
    return (p.get("id") or "") if e.get("type") == "session_meta" else ""


def _read(path, s, lineage, rollouts):
    """Feed one rollout into `s`, leaving out the history a fork copied from its parent."""
    calls = {}  # call_id -> (tool name, work counter, kind recorded) for MCP relabelling
    usage, base = None, None  # the last cumulative token_count wins
    for e, copied in own_lines(iter_jsonl(path), _header, lineage, rollouts):
        p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        if copied:
            info = p.get("info") if p.get("type") == "token_count" and isinstance(p.get("info"), dict) else {}
            if isinstance(info.get("total_token_usage"), dict):
                base = info["total_token_usage"]
            continue
        ts = parse_ts(e.get("timestamp"))
        s.touch(ts)
        et, pt = e.get("type"), p.get("type")
        if et == "session_meta":
            s.id = p.get("id") or s.id
            s.project = p.get("cwd") or s.project
        elif et == "turn_context":
            if p.get("model"):
                s.models.add(p["model"])
            s.project = p.get("cwd") or s.project
        elif pt == "token_count":
            info = p.get("info") if isinstance(p.get("info"), dict) else {}
            if isinstance(info.get("total_token_usage"), dict):
                usage = info["total_token_usage"]
        elif pt == "user_message":
            if (p.get("message") or "").strip():
                s.add_prompt(p["message"], ts)
        elif pt == "function_call" and p.get("name"):
            args = p.get("arguments")
            try:
                args = json.loads(args) if isinstance(args, str) else args
            except ValueError:
                args = {}
            res = s.add_tool(p["name"], args if isinstance(args, dict) else {}, ts=ts)
            calls[p.get("call_id") or ""] = (p["name"],) + (res or (None, ""))
        elif pt == "custom_tool_call" and p.get("name"):
            s.add_tool(p["name"], p.get("input") or "", ts=ts)
        elif pt == "mcp_tool_call_end":
            inv = p.get("invocation") or {}
            server = inv.get("server") or ""
            if not server:
                continue
            cid = p.get("call_id") or ""
            if cid in calls:
                # The function_call already counted this; relabel it as the MCP call it was.
                name, work, kind = calls.pop(cid)
                s.tools[name] -= 1
                if s.tools[name] <= 0:
                    del s.tools[name]
                if work is not None and kind:
                    work[kind] -= 1
                    if work[kind] <= 0:
                        del work[kind]
                    work["mcp"] += 1
                s.tools["mcp__%s__%s" % (server, inv.get("tool") or "")] += 1
                s.mcp[server] += 1
                s.mcp_tools.setdefault(server, Counter())[inv.get("tool") or ""] += 1
                target = s.prompt_at(ts)
                if target is not None:
                    target.setdefault("uses", Counter())["mcp:" + server] += 1
            else:
                s.add_tool("mcp__%s__%s" % (server, inv.get("tool") or ""), ts=ts)
    _set_tokens(s, usage, base)


def collect_codex(since):
    root = os.environ.get("CODEX_HOME") or os.path.join(home(), ".codex")
    root = os.path.join(root, "sessions")
    if not os.path.isdir(root):
        return []
    paths = []
    for dirpath, _dirs, files in os.walk(root):
        paths.extend(os.path.join(dirpath, n) for n in sorted(files) if n.endswith(".jsonl"))
    metas = {path: _meta(path) for path in paths}
    lineage, rollouts = Lineage(), {}
    # Every rollout on disk, in or out of the window: a parent is recognised even when it is old.
    for path, m in metas.items():
        if m.get("id"):
            lineage.know(m["id"], _spawned_by(m))
            rollouts[m["id"]] = path
    for path in paths:
        if (mtime(path) or since) < since:
            continue
        meta = metas[path]
        s = Session(os.path.basename(path)[:-6], "codex")
        _read(path, s, lineage, rollouts)
        if _spawned_by(meta):
            lineage.add_child(s, meta.get("agent_role") or meta.get("agent_nickname"), parent=_spawned_by(meta))
        else:
            lineage.add(s)
    return lineage.sessions()
