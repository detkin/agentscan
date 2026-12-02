"""The deterministic numbers behind the private `me` report: the period's Summary plus detail
that is fine on the person's own machine and is never shared.

Nothing here contains prompt text. `detail.episodes` carries the objectives and summaries the
analyze mode wrote, for `ok` episodes only. Sensitive episodes appear as a count and nowhere else:
they are left out of projects, days, tools and slash commands too. Tools and slash commands are
thread-level counts over the threads that have at least one `ok` episode in the period.
"""

import jsonio
import paths
import summary as summary_mod
from episodes import check, coverage_gaps, read_analysis

TOP_TOOLS = 15
THIN_RATIO = 5      # a source is "thin" when it has fewer than one tool call per THIN_RATIO prompts


EPISODE_KEYS = ("id", "source", "objective", "summary", "work_type", "activity", "ticket", "project", "started",
                "ended", "active_minutes", "prompts", "tool_calls", "tokens", "skills", "mcp_servers", "subagents")


def episode_keys_for_stats(episode):
    return {key: episode[key] for key in EPISODE_KEYS}


def _minutes(values):
    return summary_mod._minutes(values)  # noqa: SLF001


def _projects(ok):
    groups = {}
    for e in ok:
        groups.setdefault(e["project"], []).append(e)
    rows = [{"project": name, "sessions": len({e["thread"] for e in group}), "episodes": len(group),
             "prompts": sum(e["prompts"] for e in group), "tool_calls": sum(e["tool_calls"] for e in group),
             "active_minutes": _minutes(e["active_minutes"] for e in group)}
            for name, group in groups.items()]
    rows.sort(key=lambda r: (-r["episodes"], -r["tool_calls"], r["project"]))
    return rows


def _days(period):
    days = {}
    for e in period.ok:
        stamps = [p.get("ts") for p in summary_mod.episode_prompts(e, period.threads) if p.get("ts")]
        if not stamps:
            stamps = [e["started"]] * e["prompts"]
        for ts in stamps:
            day = days.setdefault(ts[:10], {"threads": set(), "prompts": 0})
            day["threads"].add(e["thread"])
            day["prompts"] += 1
    return [{"date": date, "sessions": len(day["threads"]), "prompts": day["prompts"]}
            for date, day in sorted(days.items())]


def _counted(threads, key, label, value, limit=None):
    totals = {}
    for thread in threads:
        for name, count in (thread.get(key) or {}).items():
            totals[name] = totals.get(name, 0) + int(count or 0)
    rows = [{label: name, value: count} for name, count in totals.items() if count]
    rows.sort(key=lambda r: (-r[value], r[label]))
    return rows[:limit] if limit else rows


def _thin_sources(ok):
    rows = []
    for source in sorted({e["source"] for e in ok}):
        prompts = sum(e["prompts"] for e in ok if e["source"] == source)
        calls = sum(e["tool_calls"] for e in ok if e["source"] == source)
        if prompts and calls * THIN_RATIO < prompts:
            rows.append({"source": source, "prompts": prompts, "tool_calls": calls})
    return rows


def _in_period(thread_row, period, threads):
    thread = threads.get(thread_row["thread"]) or {}
    return period in ((thread.get("started") or "")[:7], (thread.get("ended") or "")[:7])


def _installed():
    inv = jsonio.read_json(paths.inventory_file(), default={})
    if not isinstance(inv, dict):
        inv = {}

    def flat(value):
        if isinstance(value, dict):
            return sorted({n for names in value.values() if isinstance(names, list) for n in names})
        return sorted(set(value)) if isinstance(value, list) else []

    return {key: flat(inv.get(key)) for key in ("skills", "commands", "agents", "mcp_servers")}


def _coverage(period):
    rows = [r for r in jsonio.read_jsonl(paths.coverage_file()) if isinstance(r, dict)]
    rows = [r for r in rows if (r.get("captured_start") or "")[:7] <= period <= (r.get("captured_end") or "")[:7]]
    if not rows:
        return {"captured_start": "", "captured_end": "", "sources": []}
    return {"captured_start": min(r.get("captured_start") or "" for r in rows),
            "captured_end": max(r.get("captured_end") or "" for r in rows),
            "sources": sorted({r.get("source") or "" for r in rows} - {""})}


def stats(period):
    """The stats document for one period (modes/me.md says how each part is used)."""
    data = summary_mod.Period(period)
    doc = data.summary()
    rows, _bad = read_analysis()
    _problems, by_thread = check(rows, data.threads)
    unanalyzed, partial = coverage_gaps(data.threads, by_thread)
    automated = [t for t in data.threads.values()
                 if t.get("automated") and (t.get("started") or "")[:7] == period]
    detail = {
        "episodes": [episode_keys_for_stats(e) for e in sorted(data.ok, key=lambda e: (e["started"], e["id"]))],
        "projects": _projects(data.ok),
        "days": _days(data),
        "tools": _counted(data.ok_threads, "tools", "tool", "calls", TOP_TOOLS),
        "slash_commands": _counted(data.ok_threads, "slash", "command", "uses"),
        "sensitive_episodes": len(data.sensitive),
        "unanalyzed": [r for r in unanalyzed if _in_period(r, period, data.threads)],
        "partial": [r for r in partial if _in_period(r, period, data.threads)],
        "thin_sources": _thin_sources(data.ok),
        "automated_sessions": len(automated),
        "installed": _installed(),
        "coverage": _coverage(period),
    }
    return {"period": period, "person": doc["person"], "summary": doc, "detail": detail}


def lines(doc):
    """A short plain-text view for a person at a terminal."""
    s, d = doc["summary"], doc["detail"]
    t, h = s["totals"], s["habits"]
    out = ["%s  %s" % (doc["period"], doc["person"]),
           "sessions %d  episodes %d  prompts %d  tool calls %d  active minutes %s  active days %d  projects %d"
           % (t["sessions"], t["episodes"], t["prompts"], t["tool_calls"], t["active_minutes"],
              t["active_days"], t["projects"]),
           "sources: " + (", ".join("%s %d" % (r["source"], r["sessions"]) for r in s["sources"]) or "none"),
           "types of work: " + (", ".join("%s %d" % (r["label"], r["episodes"]) for r in s["work_types"]) or "none"),
           "habits: %s tool calls per prompt, verified edit share %s, tests %d, builds %d, commits %d, PRs %d, "
           "plan mode %d, sub-agents %d, peak parallel %d"
           % (h["tool_calls_per_prompt"], "n/a" if h["verified_edit_share"] is None else h["verified_edit_share"],
              h["test_runs"], h["build_runs"], h["commits"], h["prs"], h["plan_mode_uses"],
              h["subagent_launches"], h["peak_parallel_sessions"]),
           "top tools: " + (", ".join("%s %d" % (r["tool"], r["calls"]) for r in d["tools"][:8]) or "none"),
           "sensitive episodes (counted only): %d" % d["sensitive_episodes"],
           "sessions not analysed yet: %d" % len(d["unanalyzed"])]
    if d["thin_sources"]:
        out.append("thin tool detail: " + ", ".join(r["source"] for r in d["thin_sources"]))
    return out
