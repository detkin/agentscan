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

from collect.core import Session, home, iter_jsonl, mtime, parse_ts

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


def _key(e):
    return e.get("type"), json.dumps(e.get("payload"), sort_keys=True)


def _lines(path, rollouts):
    """Yield (line, copied) for a rollout. `copied` marks the history a fork copied from a parent
    whose own file is in `rollouts` (id -> path). The copy begins at the first session_meta after
    the rollout's own and ends at the first line the parent's file does not hold."""
    own_meta, parent_lines = False, None
    for e in iter_jsonl(path):
        if parent_lines is not None:
            if _key(e) in parent_lines:
                yield e, True
                continue
            parent_lines = ()  # the copy is over; nothing after it is skipped
        if e.get("type") == "session_meta":
            if not own_meta:
                own_meta = True
                yield e, False
                continue
            p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
            ppath = rollouts.get(p.get("id"))
            if parent_lines is None and ppath and ppath != path:
                parent_lines = {_key(x) for x in iter_jsonl(ppath)}
                yield e, True
            continue  # a copied session_meta never names this session
        yield e, False


def _read(path, s, rollouts, subagent=False):
    """Feed one rollout into `s`. For a sub-agent, its tool calls are recorded as sub-agent work
    and its first message is returned as the goal instead of being counted as a prompt."""
    calls = {}  # call_id -> (tool name, work counter, kind recorded) for MCP relabelling
    usage, base, goal = None, None, ""  # the last cumulative token_count wins
    mcp_kind = "sub:mcp" if subagent else "mcp"
    for e, copied in _lines(path, rollouts):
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
            if not subagent:
                s.id = p.get("id") or s.id
                s.project = p.get("cwd") or s.project
        elif et == "turn_context":
            if p.get("model"):
                s.models.add(p["model"])
            if not subagent:
                s.project = p.get("cwd") or s.project
        elif pt == "token_count":
            info = p.get("info") if isinstance(p.get("info"), dict) else {}
            if isinstance(info.get("total_token_usage"), dict):
                usage = info["total_token_usage"]
        elif pt == "user_message":
            if not (p.get("message") or "").strip():
                continue
            if subagent:
                goal = goal or p["message"]
            else:
                s.add_prompt(p["message"], ts)
        elif pt == "function_call" and p.get("name"):
            args = p.get("arguments")
            try:
                args = json.loads(args) if isinstance(args, str) else args
            except ValueError:
                args = {}
            res = s.add_tool(p["name"], args if isinstance(args, dict) else {}, subagent=subagent, ts=ts)
            calls[p.get("call_id") or ""] = (p["name"],) + (res or (None, ""))
        elif pt == "custom_tool_call" and p.get("name"):
            s.add_tool(p["name"], p.get("input") or "", subagent=subagent, ts=ts)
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
                    work[mcp_kind] += 1
                s.tools["mcp__%s__%s" % (server, inv.get("tool") or "")] += 1
                s.mcp[server] += 1
            else:
                s.add_tool("mcp__%s__%s" % (server, inv.get("tool") or ""), subagent=subagent, ts=ts)
    if not subagent:
        _set_tokens(s, usage, base)
    return goal


def collect_codex(since):
    root = os.environ.get("CODEX_HOME") or os.path.join(home(), ".codex")
    root = os.path.join(root, "sessions")
    out = []
    if not os.path.isdir(root):
        return out
    paths = []
    for dirpath, _dirs, files in os.walk(root):
        paths.extend(os.path.join(dirpath, n) for n in sorted(files) if n.endswith(".jsonl"))
    metas = {path: _meta(path) for path in paths}
    # Every rollout on disk, in or out of the window: a parent is recognised even when it is old.
    rollouts = {m["id"]: path for path, m in metas.items() if m.get("id")}
    by_id, subagents = {}, []
    for path in paths:
        if (mtime(path) or since) < since:
            continue
        meta = metas[path]
        if _spawned_by(meta):
            subagents.append(path)
            continue
        s = Session(os.path.basename(path)[:-6], "codex")
        _read(path, s, rollouts)
        by_id[str(s.id)] = s
        out.append(s)
    # A sub-agent whose session is not collected (outside the window, or gone) is left out.
    for path in subagents:
        meta = metas[path]
        parent = by_id.get(_spawned_by(meta))
        if parent is not None:
            goal = _read(path, parent, rollouts, subagent=True)
            parent.add_subagent(meta.get("agent_role") or meta.get("agent_nickname") or "subagent", goal)
    return out
