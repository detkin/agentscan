"""Build one person's Summary for a period (YYYY-MM) from local/episodes.jsonl and the threads.

Rules (the ones a reader of the numbers needs):

- An episode belongs to the month of its `started`.
- Every number outside `private` counts `ok` episodes only. `private` counts the sensitive
  episodes of the period: how many, in how many sessions, with how many tool calls.
- `sessions` is the number of distinct threads with at least one counted episode in the period.
- `active_days` is the number of distinct UTC dates on which a prompt of a counted episode was
  sent (the episode's `started` date when its prompts carry no timestamps).
- `sources[].has_token_data` is true when any thread of that source with a counted episode in the
  period recorded tokens. False means "not recorded", not "none used".
- `habits.verified_edit_share`: of the prompts in counted episodes whose work includes an edit,
  the share whose work also includes a test or a build run. null when no prompt has an edit.
- `habits.peak_parallel_sessions`: the largest number of threads (those with a counted episode
  in the period) whose started..ended intervals overlap. An interval that ends at the instant
  another starts does not overlap it.
- `augmentations`: from each counted episode's own `augmentations` (the skills, MCP servers and
  sub-agent types its prompts used, with calls). `sessions` is the number of threads in the
  period with a counted episode using the name.
- A thread collected before prompts carried `uses` has names per thread only. For its episodes
  the names come from the episode's `skills` and `mcp_servers` (the withholding rule in
  episodes.py applies), `calls` is the thread's own count, counted once, in the period of its
  first counted episode listing the name, and `agent` entries are sub-agent types taken from
  threads that have no sensitive episode with sub-agent work.
- `narrative` is merged from local/analysis/narrative/{period}.json when the analyze mode wrote
  one. A malformed file is rejected and nothing is written.
"""

import os
import re

import config
import episodes as episodes_mod
import jsonio
import paths
import schema
from collect.core import parse_ts
from errors import VERSION, UserError

SCHEMA_VERSION = 1
MAX_TRY_NEXT = 3
_PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
EMPTY_NARRATIVE = {"workflows": [], "patterns": [], "try_next": []}
_NARRATIVE_TEXT = {"workflows": ("title", "description"), "patterns": ("name", "evidence"),
                   "try_next": ("title", "why")}


def check_period(period):
    if not isinstance(period, str) or not _PERIOD.match(period):
        raise UserError("--period takes a month like 2026-11")
    return period


# ---------------------------------------------------------------- narrative

def narrative_problems(doc):
    """Why `doc` is not a valid Narrative; [] when it is."""
    problems = schema.validate(doc, schema.load("summary")["properties"]["narrative"])
    if problems or not isinstance(doc, dict):
        return problems
    for section, keys in _NARRATIVE_TEXT.items():
        for index, item in enumerate(doc[section]):
            for key in keys:
                if not item[key].strip():
                    problems.append("$.%s[%d].%s: empty" % (section, index, key))
    for index, item in enumerate(doc["workflows"]):
        ids = item.get("episode_ids")
        if ids is not None and len(ids) != item["episodes"]:
            problems.append("$.workflows[%d].episode_ids: %d ids for %d episodes" % (index, len(ids), item["episodes"]))
    if len(doc["try_next"]) > MAX_TRY_NEXT:
        problems.append("$.try_next: more than %d suggestions" % MAX_TRY_NEXT)
    return problems


def load_narrative(period):
    """The period's Narrative, or empty lists when the mode wrote none. Raises UserError when
    the file is there but malformed."""
    path = paths.narrative_file(period)
    if not os.path.exists(path):
        return {key: [] for key in EMPTY_NARRATIVE}
    try:
        doc = jsonio.read_json(path)
    except ValueError as exc:
        raise UserError("narrative file %s is not valid JSON: %s" % (path, exc))
    problems = narrative_problems(doc)
    if problems:
        raise UserError("narrative file %s is malformed: %s" % (path, "; ".join(problems)))
    return {key: doc[key] for key in EMPTY_NARRATIVE}


# ---------------------------------------------------------------- helpers

def _minutes(values):
    tenths = int(round(sum(values) * 10))
    return tenths // 10 if tenths % 10 == 0 else tenths / 10.0


def _grouped(episodes, key, label):
    groups = {}
    for e in episodes:
        groups.setdefault(e[key], []).append(e)
    rows = [{label: name, "episodes": len(group), "tool_calls": sum(e["tool_calls"] for e in group),
             "active_minutes": _minutes(e["active_minutes"] for e in group)}
            for name, group in groups.items()]
    rows.sort(key=lambda row: (-row["episodes"], -row["tool_calls"], row[label]))
    return rows


def episode_prompts(episode, threads):
    """The thread prompts an episode covers ([] when the thread file is gone)."""
    thread = threads.get(episode["thread"]) or {}
    return (thread.get("prompts") or [])[episode["first_prompt"] - 1:episode["last_prompt"]]


def peak_parallel(threads):
    events = []
    for thread in threads:
        start, end = parse_ts(thread.get("started")), parse_ts(thread.get("ended"))
        if start is None:
            continue
        if end is None or end < start:
            end = start
        events.append((start, 1))
        events.append((end, 0))
    events.sort()                      # at one instant, an end (0) sorts before a start (1)
    peak = current = 0
    for _when, is_start in events:
        current += 1 if is_start else -1
        peak = max(peak, current)
    return peak


def verified_edit_share(prompts):
    edits = verified = 0
    for prompt in prompts:
        kinds = {episodes_mod.fold(k) for k, v in (prompt.get("work") or {}).items() if v}
        if any(k.startswith("edit:") for k in kinds):
            edits += 1
            if "bash:test" in kinds or "bash:build" in kinds:
                verified += 1
    return round(verified / float(edits), 3) if edits else None


def _augmentations(period, ok_all, threads):
    """See the module docstring for the counting rule."""
    per_prompt = {h for h, t in threads.items() if any("uses" in p for p in t.get("prompts") or [])}
    counted = {}       # (kind, name) -> [calls, set of threads]
    for e in ok_all:
        if e["thread"] not in per_prompt or e["started"][:7] != period:
            continue
        for a in e.get("augmentations") or []:
            row = counted.setdefault((a["kind"], a["name"]), [0, set()])
            row[0] += a["calls"]
            row[1].add(e["thread"])
    legacy = [e for e in ok_all if e["thread"] not in per_prompt]
    for row in _legacy_augmentations(period, legacy, threads):
        mine = counted.setdefault((row["kind"], row["name"]), [0, set()])
        mine[0] += row["calls"]
        mine[1].update("legacy:%d" % i for i in range(row["sessions"]))
    rows = [{"kind": k, "name": n, "calls": c, "sessions": len(t)} for (k, n), (c, t) in counted.items()]
    rows.sort(key=lambda row: (row["kind"], -row["calls"], row["name"]))
    return rows


def _legacy_augmentations(period, ok_all, threads):
    """The counting rule for threads collected before prompts carried `uses`."""
    sensitive_subagent = set()
    for e in episodes_mod.load():
        if e["sensitivity"] == "sensitive" and e["work_mix"].get("subagent"):
            sensitive_subagent.add(e["thread"])
    listed = {}        # (kind, name) -> {thread: [periods of counted episodes listing it, in order]}
    for e in sorted(ok_all, key=lambda e: (e["thread"], e["ordinal"])):
        thread = threads.get(e["thread"]) or {}
        names = [("skill", n) for n in e["skills"]] + [("mcp", n) for n in e["mcp_servers"]]
        if e["work_mix"].get("subagent") and e["thread"] not in sensitive_subagent:
            names += [("agent", a.get("type")) for a in thread.get("subagents") or [] if a.get("type")]
        for key in sorted(set(names)):
            listed.setdefault(key, {}).setdefault(e["thread"], []).append(e["started"][:7])
    rows = []
    for (kind, name), by_thread in listed.items():
        sessions = calls = 0
        for thread_hash, periods in by_thread.items():
            if period not in periods:
                continue
            sessions += 1
            if periods[0] == period:
                thread = threads.get(thread_hash) or {}
                if kind == "skill":
                    calls += int((thread.get("skills") or {}).get(name) or 0)
                elif kind == "mcp":
                    calls += int((thread.get("mcp_servers") or {}).get(name) or 0)
                else:
                    calls += sum(1 for a in thread.get("subagents") or [] if a.get("type") == name)
        if sessions:
            rows.append({"kind": kind, "name": name, "calls": calls, "sessions": sessions})
    rows.sort(key=lambda row: (row["kind"], -row["calls"], row["name"]))
    return rows


# ---------------------------------------------------------------- the summary

class Period:
    """Everything `summary build` and `stats` both need for one period."""

    def __init__(self, period):
        self.period = check_period(period)
        if not episodes_mod.exists():
            raise UserError("no episodes yet; run: agentscan.py episodes build")
        self.all_episodes = episodes_mod.load()
        self.threads = episodes_mod.load_threads()
        mine = [e for e in self.all_episodes if e["started"][:7] == period]
        self.ok = [e for e in mine if e["sensitivity"] == "ok"]
        self.sensitive = [e for e in mine if e["sensitivity"] != "ok"]
        hashes = sorted({e["thread"] for e in self.ok})
        self.ok_threads = [self.threads[h] for h in hashes if h in self.threads]
        self.prompts = [p for e in self.ok for p in episode_prompts(e, self.threads)]

    def active_dates(self):
        dates = set()
        for e in self.ok:
            stamps = [p.get("ts") for p in episode_prompts(e, self.threads) if p.get("ts")]
            dates.update(ts[:10] for ts in (stamps or [e["started"]]))
        return dates

    def summary(self):
        ok = self.ok
        sources = []
        for source in sorted({e["source"] for e in ok}):
            group = [e for e in ok if e["source"] == source]
            sources.append({
                "source": source, "sessions": len({e["thread"] for e in group}), "episodes": len(group),
                "tool_calls": sum(e["tool_calls"] for e in group), "tokens": sum(e["tokens"] for e in group),
                "has_token_data": any(episodes_mod.thread_tokens(t) > 0 for t in self.ok_threads
                                      if t.get("source") == source)})
        prompts = sum(e["prompts"] for e in ok)
        tool_calls = sum(e["tool_calls"] for e in ok)
        work_mix = {}
        for e in ok:
            for kind, count in e["work_mix"].items():
                work_mix[kind] = work_mix.get(kind, 0) + count

        def signal(name):
            return sum(e["signals"].get(name, 0) for e in ok)

        doc = {
            "schema_version": SCHEMA_VERSION, "person": config.person(), "period": self.period,
            "generated_at": jsonio.now_iso(), "scanner_version": VERSION,
            "sources": sources,
            "totals": {"sessions": len({e["thread"] for e in ok}), "episodes": len(ok), "prompts": prompts,
                       "tool_calls": tool_calls, "tokens": sum(e["tokens"] for e in ok),
                       "active_minutes": _minutes(e["active_minutes"] for e in ok),
                       "active_days": len(self.active_dates()),
                       "projects": len({e["project"] for e in ok if e["project"]})},
            "work_mix": {kind: work_mix[kind] for kind in sorted(work_mix)},
            "work_types": _grouped(ok, "work_type", "label"),
            "task_types": _grouped(ok, "activity", "activity"),
            "augmentations": _augmentations(self.period,
                                            [e for e in self.all_episodes if e["sensitivity"] == "ok"],
                                            self.threads),
            "habits": {
                "tool_calls_per_prompt": round(tool_calls / float(prompts), 2) if prompts else 0.0,
                "verified_edit_share": verified_edit_share(self.prompts),
                "plan_mode_uses": signal("plan_mode"), "todo_uses": signal("todo"),
                "subagent_launches": signal("subagent"),
                "peak_parallel_sessions": peak_parallel(self.ok_threads),
                "test_runs": signal("test"), "build_runs": signal("build"), "commits": signal("commit"),
                "prs": signal("pr"), "interrupts": signal("interrupt"), "clears": signal("clear"),
                "compactions": signal("compact")},
            "private": {"episodes": len(self.sensitive), "sessions": len({e["thread"] for e in self.sensitive}),
                        "tool_calls": sum(e["tool_calls"] for e in self.sensitive)},
            "narrative": load_narrative(self.period),
        }
        errors = schema.validate(doc, schema.load("summary"))
        if errors:
            raise UserError("the summary does not fit its schema: %s" % "; ".join(errors))
        return doc


def build(period, write=True):
    """Compute the period's Summary and, unless write is False, save it. Returns the Summary.

    `generated_at` is the time the summary last changed, not the time of the last build."""
    doc = Period(period).summary()
    if write:
        path = paths.summary_file(period)
        try:
            old = jsonio.read_json(path)
        except (FileNotFoundError, ValueError):
            old = None
        # Rebuilding from unchanged data keeps the earlier `generated_at`, so the file is byte for
        # byte the same and the next publish has nothing to send for this period.
        if (isinstance(old, dict) and old.get("generated_at")
                and dict(old, generated_at="") == dict(doc, generated_at="")):
            doc["generated_at"] = old["generated_at"]
        jsonio.write_json(path, doc)
    return doc
