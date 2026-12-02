"""OpenAI Codex CLI (~/.codex/sessions, one rollout-*.jsonl per session). Token totals come from
the event_msg lines of type token_count (payload.info.total_token_usage)."""

import json
import os

from collect.core import Session, home, iter_jsonl, mtime, parse_ts


def _int(v):
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return 0


def _set_tokens(s, usage):
    """Codex reports cumulative totals, and its input_tokens include the cached ones. Store the
    uncached part as input so the numbers line up with sources that report them separately."""
    if not usage:
        return
    cached = _int(usage.get("cached_input_tokens"))
    s.tokens["input"] = max(_int(usage.get("input_tokens")) - cached, 0)
    s.tokens["cache_read"] = cached
    s.tokens["output"] = _int(usage.get("output_tokens"))


def collect_codex(since):
    root = os.environ.get("CODEX_HOME") or os.path.join(home(), ".codex")
    root = os.path.join(root, "sessions")
    out = []
    if not os.path.isdir(root):
        return out
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            if not name.endswith(".jsonl") or (mtime(path) or since) < since:
                continue
            s = Session(name[:-6], "codex")
            calls = {}  # call_id -> (tool name, work counter, kind recorded) for MCP relabelling
            usage = None  # the last cumulative token_count wins
            for e in iter_jsonl(path):
                ts = parse_ts(e.get("timestamp"))
                s.touch(ts)
                p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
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
                    else:
                        s.add_tool("mcp__%s__%s" % (server, inv.get("tool") or ""), ts=ts)
            _set_tokens(s, usage)
            out.append(s)
    return out
