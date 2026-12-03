"""Merge the analyze mode's judgments with the collected threads into local/episodes.jsonl.

The mode writes one AnalysisEpisode per line to local/analysis/episodes.jsonl: which prompts of
which thread form an episode, and what the episode was about. This script checks those lines and
computes every number. It never reads meaning into prompt text and never prints it.

How the numbers are computed (the rules later phases rely on):

- `started` is the timestamp of the episode's first prompt. `ended` is the first prompt timestamp
  of the thread's next episode, or the thread's `ended` for the last one.
- `prompts`, `tool_calls`, `work_mix` are counted from the prompts in [first_prompt, last_prompt].
  `tool_calls` is the sum of every `work` count. `work_mix` folds a `sub:` prefix into the base
  kind, so `sub:read` counts as `read`.
- `tokens` is the thread's input + output tokens split by each episode's share of the thread's
  tool calls. Cache reads and cache writes are excluded on purpose: cache reads dominate the
  total and only some tools report them, which would make sources incomparable. The thread
  file keeps all four counts. When the thread recorded no tool calls the split is by prompt
  share. Shares are whole numbers handed out by largest remainder, so the episodes
  of a fully covered thread sum to the thread total exactly.
- `active_minutes` is the thread's `active_minutes` split by time weight, in tenths of a minute,
  again by largest remainder. A prompt's time weight is the gap to the next prompt (to the
  thread's end for the last prompt), capped at 15 minutes, the same idle cap the collector uses.
  Thread files carry no timestamps for tool calls, so this is the closest per-prompt timing there
  is. When no weight can be computed (missing timestamps, a one-instant thread) the split is by
  prompt share.
- Prompts no episode covers keep their share: tokens and minutes are divided over the whole
  thread, so a partly analysed thread does not have its totals pushed onto the covered part.
- `signals`: `test`, `build`, `commit`, `pr`, `subagent`, `plan_mode`, `todo` are recounted from
  the episode's work kinds. `clear` and `compact` are recounted from the episode's own slash
  commands. `interrupt`, and any `clear` or `compact` the thread recorded outside a prompt, cannot
  be placed on a prompt and go to the thread's first episode.
- `subagents` is the number of sub-agent launches in the episode's work.
- `models` is the thread's list: the thread file does not say which prompt used which model.
- `augmentations`: the skills, MCP servers and sub-agent types the episode's own prompts used,
  each with its number of calls, from each prompt's `uses`. `skills` and `mcp_servers` list the
  same names.
- A thread collected before prompts carried `uses` has names per thread only. An episode then
  gets the thread's names only when its own work includes that kind of call, with no call counts
  (`augmentations` is empty). When a sensitive episode of the same thread also made that kind of
  call the names cannot be told apart, so the `ok` episodes get an empty list (rule 6: when
  unsure, sensitive).
"""

import json
import os
import re

import config
import jsonio
import paths
import schema
from collect import run as collector
from collect.core import parse_ts

SCHEMA_VERSION = 1
SENSITIVITIES = ("ok", "sensitive")
ACTIVITIES = ("coding", "debugging", "review", "testing", "planning", "research", "writing", "data",
              "ops", "config", "other")
REQUIRED = ("thread", "ordinal", "first_prompt", "last_prompt", "objective", "summary", "sensitivity",
            "work_type", "activity")
OPTIONAL = ("ticket",)
LOCAL_ONLY = ("session_id", "first_prompt", "last_prompt")
IDLE_CAP_S = 900
TOKEN_KEYS = ("input", "output")      # cache_read and cache_create are deliberately left out
# signal name -> the work kind it is recounted from
WORK_SIGNALS = (("test", "bash:test"), ("build", "bash:build"), ("commit", "bash:commit"), ("pr", "bash:pr"),
                ("subagent", "subagent"), ("plan_mode", "plan"), ("todo", "todo"))
# A pull request opened or merged through an MCP server is recorded by the collector as this work
# kind. It counts toward the `pr` signal and, everywhere else, is an `mcp` call like any other.
MCP_PR, MCP = "mcp:pr", "mcp"
SLASH_SIGNALS = (("clear", "/clear"), ("compact", "/compact"))
THREAD_ONLY_SIGNALS = ("interrupt", "clear", "compact")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


# ---------------------------------------------------------------- small pure helpers

def fold(kind):
    """`sub:edit:code` -> `edit:code`."""
    return kind[4:] if kind.startswith("sub:") else kind


def apportion(total, weights):
    """Split the whole number `total` over `weights` (non-negative whole numbers) by largest
    remainder. The parts are whole numbers that sum to `total`; ties go to the earlier slot.
    All-zero weights give all-zero parts."""
    whole = sum(weights)
    if total <= 0 or whole <= 0:
        return [0] * len(weights)
    parts = [total * w // whole for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % whole), i))
    for i in order[:total - sum(parts)]:
        parts[i] += 1
    return parts


def thread_tokens(thread):
    """The thread's input + output tokens. Cache reads and writes are not counted."""
    tokens = thread.get("tokens") or {}
    return sum(int(tokens.get(k) or 0) for k in TOKEN_KEYS)


def prompt_calls(prompt):
    return sum((prompt.get("work") or {}).values())


def thread_tool_calls(thread):
    return sum(prompt_calls(p) for p in thread.get("prompts") or [])


def _slash(prompt):
    text = (prompt.get("text") or "").split()
    return text[0] if text and text[0].startswith("/") else ""


def time_weights(thread):
    """Whole seconds of capped activity per prompt, or one per prompt when timing is missing."""
    prompts = thread.get("prompts") or []
    stamps = [parse_ts(p.get("ts")) for p in prompts] + [parse_ts(thread.get("ended"))]
    weights = []
    for i in range(len(prompts)):
        a, b = stamps[i], stamps[i + 1]
        gap = (b - a).total_seconds() if a is not None and b is not None else 0
        weights.append(int(min(max(gap, 0), IDLE_CAP_S)))
    return weights if sum(weights) > 0 else [1] * len(prompts)


def _number(tenths):
    return tenths // 10 if tenths % 10 == 0 else tenths / 10.0


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------- reading and checking the analysis

def read_analysis(path=None):
    """The analysis file as ([(line number, object)], [problem]). A line that is not JSON is a
    problem, not an exception."""
    path = path or paths.analysis_episodes()
    rows, problems = [], []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.read().split("\n")  # not splitlines(): see jsonio.loads_jsonl
    except FileNotFoundError:
        return rows, problems
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rows.append((number, json.loads(line)))
        except ValueError:
            problems.append(_problem(number, "", "line is not valid JSON"))
    return rows, problems


def _problem(line, thread, text):
    return {"line": line, "thread": thread if isinstance(thread, str) else "", "problem": text}


def _check_line(number, row, threads):
    """Problems with one analysis line taken on its own."""
    if not isinstance(row, dict):
        return [_problem(number, "", "line is not a JSON object")]
    thread = row.get("thread")
    out = []

    def bad(text):
        out.append(_problem(number, thread, text))

    for key in sorted(set(row) - set(REQUIRED) - set(OPTIONAL)):
        bad("unknown key %r" % key)
    for key in REQUIRED:
        if key not in row:
            bad("missing key %r" % key)
    record = threads.get(thread) if isinstance(thread, str) else None
    if "thread" in row:
        if record is None:
            bad("unknown thread hash")
        elif record.get("automated"):
            bad("thread is flagged automated and is left out of the analysis")
    if "ordinal" in row and not (_is_int(row["ordinal"]) and row["ordinal"] >= 1):
        bad("ordinal must be a whole number, 1 or more")
    first, last = row.get("first_prompt"), row.get("last_prompt")
    if "first_prompt" in row and "last_prompt" in row:
        if not (_is_int(first) and _is_int(last)):
            bad("first_prompt and last_prompt must be whole numbers")
        elif first < 1 or last < first:
            bad("prompt range %d..%d is not a range starting at 1 or later" % (first, last))
        elif record is not None and last > len(record.get("prompts") or []):
            bad("prompt range %d..%d is out of range: the thread has %d prompts"
                % (first, last, len(record.get("prompts") or [])))
    if "objective" in row and not (isinstance(row["objective"], str) and row["objective"].strip()):
        bad("objective is empty")
    if "summary" in row and not isinstance(row["summary"], str):
        bad("summary must be a string")
    if "work_type" in row and not (isinstance(row["work_type"], str) and row["work_type"].strip()):
        bad("work_type is empty")
    if "sensitivity" in row and row["sensitivity"] not in SENSITIVITIES:
        bad("sensitivity must be one of: %s" % ", ".join(SENSITIVITIES))
    if "activity" in row and row["activity"] not in ACTIVITIES:
        bad("activity must be one of: %s" % ", ".join(ACTIVITIES))
    if "ticket" in row and not isinstance(row["ticket"], str):
        bad("ticket must be a string")
    return out


def _check_thread(thread, rows):
    """Problems across the lines of one thread: ordinals and overlapping ranges."""
    out = []
    ordinals = [row.get("ordinal") for _n, row in rows]
    if all(_is_int(o) and o >= 1 for o in ordinals) and sorted(ordinals) != list(range(1, len(rows) + 1)):
        out.append(_problem(rows[0][0], thread, "ordinals must run 1..%d with no gap or repeat; got %s"
                            % (len(rows), ", ".join(str(o) for o in sorted(ordinals)))))
    ranged = [(n, row) for n, row in rows
              if _is_int(row.get("first_prompt")) and _is_int(row.get("last_prompt")) and _is_int(row.get("ordinal"))]
    ranged.sort(key=lambda item: (item[1]["ordinal"], item[0]))
    for (_pn, prev), (number, row) in zip(ranged, ranged[1:]):
        if row["first_prompt"] <= prev["last_prompt"]:
            out.append(_problem(number, thread, "prompt range %d..%d overlaps or precedes %d..%d of ordinal %d"
                                % (row["first_prompt"], row["last_prompt"], prev["first_prompt"],
                                   prev["last_prompt"], prev["ordinal"])))
    return out


def check(rows, threads):
    """Every problem in the analysis lines, in line order."""
    problems, by_thread = [], {}
    for number, row in rows:
        problems.extend(_check_line(number, row, threads))
        if isinstance(row, dict) and isinstance(row.get("thread"), str) and row["thread"] in threads:
            by_thread.setdefault(row["thread"], []).append((number, row))
    for thread in sorted(by_thread):
        problems.extend(_check_thread(thread, by_thread[thread]))
    problems.sort(key=lambda p: (p["line"], p["problem"]))
    return problems, by_thread


# ---------------------------------------------------------------- building

def _stamp(value):
    return value if isinstance(value, str) and _TS.match(value) else ""


def _started(thread, first):
    """Timestamp of prompt `first`, else of the nearest earlier prompt, else the thread's own."""
    prompts = thread.get("prompts") or []
    for prompt in reversed(prompts[:first]):
        if _stamp(prompt.get("ts")):
            return prompt["ts"]
    return _stamp(thread.get("started")) or _stamp(thread.get("ended"))


def build_thread(thread, rows, person):
    """Full Episode dicts (with the local-only keys) for one thread's analysis rows."""
    prompts = thread.get("prompts") or []
    rows = sorted(rows, key=lambda row: row["ordinal"])
    spans = [prompts[row["first_prompt"] - 1:row["last_prompt"]] for row in rows]
    covered = sum(len(span) for span in spans)
    rest = [1] if covered < len(prompts) else []          # one extra slot for prompts no episode covers

    calls = [sum(prompt_calls(p) for p in span) for span in spans]
    all_calls = thread_tool_calls(thread)
    if all_calls > 0:
        token_weights = calls + [all_calls - sum(calls)] * len(rest)
    else:
        token_weights = [len(span) for span in spans] + [len(prompts) - covered] * len(rest)
    tokens = apportion(thread_tokens(thread), token_weights)

    weights = time_weights(thread)
    span_weights = [sum(weights[row["first_prompt"] - 1:row["last_prompt"]]) for row in rows]
    minutes = apportion(int(round(float(thread.get("active_minutes") or 0) * 10)),
                        span_weights + [sum(weights) - sum(span_weights)] * len(rest))

    mixes = []
    for span in spans:
        mix = {}
        for prompt in span:
            for kind, count in (prompt.get("work") or {}).items():
                mix[fold(kind)] = mix.get(fold(kind), 0) + count
        mixes.append(mix)
    mcp_prs = [mix.pop(MCP_PR, 0) for mix in mixes]
    for mix, count in zip(mixes, mcp_prs):
        if count:
            mix[MCP] = mix.get(MCP, 0) + count

    names = {"skill": sorted(thread.get("skills") or {}), "mcp": sorted(thread.get("mcp_servers") or {})}
    per_prompt = any("uses" in p for p in prompts)
    withheld = {kind: any(row["sensitivity"] == "sensitive" and mix.get(kind) for row, mix in zip(rows, mixes))
                for kind in names}
    thread_signals = thread.get("signals") or {}
    slashes = [_slash(p) for p in prompts]

    starts = [_started(thread, row["first_prompt"]) for row in rows]
    out = []
    for i, row in enumerate(rows):
        mix, span = mixes[i], spans[i]
        signals = {name: mix.get(kind, 0) for name, kind in WORK_SIGNALS}
        signals["pr"] += mcp_prs[i]
        for name, command in SLASH_SIGNALS:
            signals[name] = sum(1 for p in span if _slash(p) == command)
        if row["ordinal"] == 1:
            placed = {name: slashes.count(command) for name, command in SLASH_SIGNALS}
            for name in THREAD_ONLY_SIGNALS:
                extra = int(thread_signals.get(name) or 0) - placed.get(name, 0)
                if extra > 0:
                    signals[name] = signals.get(name, 0) + extra
        ended = starts[i + 1] if i + 1 < len(rows) else (_stamp(thread.get("ended")) or starts[i])
        uses = _uses(span)
        if per_prompt:
            listed = {kind: sorted(n for (k, n) in uses if k == kind) for kind in names}
        else:
            listed = {}
            for kind in names:
                hide = withheld[kind] and row["sensitivity"] != "sensitive"
                listed[kind] = names[kind] if mix.get(kind) and not hide else []
        out.append({
            "schema_version": SCHEMA_VERSION,
            "id": "%s:%d" % (thread["thread"], row["ordinal"]),
            "person": person,
            "source": thread.get("source") or "",
            "thread": thread["thread"],
            "ordinal": row["ordinal"],
            "objective": row["objective"].strip(),
            "summary": row["summary"].strip(),
            "sensitivity": row["sensitivity"],
            "work_type": row["work_type"].strip(),
            "activity": row["activity"],
            "ticket": (row.get("ticket") or "").strip(),
            "project": thread.get("project") or "",
            "started": starts[i],
            "ended": max(ended, starts[i]),
            "active_minutes": _number(minutes[i]),
            "prompts": len(span),
            "tool_calls": calls[i],
            "tokens": tokens[i],
            "models": sorted(m for m in thread.get("models") or [] if isinstance(m, str) and m),
            "work_mix": {kind: mix[kind] for kind in sorted(mix) if mix[kind]},
            "skills": listed["skill"],
            "mcp_servers": listed["mcp"],
            "augmentations": [{"kind": k, "name": n, "calls": uses[(k, n)]} for k, n in sorted(uses)],
            "subagents": mix.get("subagent", 0),
            "signals": {name: signals[name] for name in sorted(signals) if signals[name]},
            "session_id": str(thread.get("id") or ""),
            "first_prompt": row["first_prompt"],
            "last_prompt": row["last_prompt"],
        })
    return out


def _uses(span):
    """(kind, name) -> calls over the prompts of one episode."""
    out = {}
    for prompt in span:
        for key, count in (prompt.get("uses") or {}).items():
            kind, _, name = key.partition(":")
            if kind in ("skill", "mcp", "agent") and name:
                out[(kind, name)] = out.get((kind, name), 0) + int(count or 0)
    return out


def shareable(episode):
    """The episode without its local-only keys (the shape schemas/episode.json describes)."""
    return {k: v for k, v in episode.items() if k not in LOCAL_ONLY}


def _brief(thread, **extra):
    row = {"thread": thread["thread"], "source": thread.get("source") or "",
           "started": thread.get("started") or "", "prompts": len(thread.get("prompts") or [])}
    row.update(extra)
    return row


def coverage_gaps(threads, by_thread, since=None):
    """(unanalyzed, partial): human threads with no analysis lines, and ones whose lines leave
    prompts uncovered. `since` (an aware datetime) limits both to threads active at or after it."""
    unanalyzed, partial = [], []
    for thread in sorted(threads.values(), key=lambda t: (t.get("started") or "", t["thread"])):
        prompts = len(thread.get("prompts") or [])
        if thread.get("automated") or not prompts:
            continue
        if since is not None:
            last = parse_ts(thread.get("ended") or thread.get("started"))
            if last is not None and last < since:
                continue
        rows = by_thread.get(thread["thread"])
        if not rows:
            unanalyzed.append(_brief(thread))
            continue
        covered = set()
        for _n, row in rows:
            if _is_int(row.get("first_prompt")) and _is_int(row.get("last_prompt")):
                covered.update(range(max(row["first_prompt"], 1), min(row["last_prompt"], prompts) + 1))
        if len(covered) < prompts:
            partial.append(_brief(thread, covered=len(covered)))
    return unanalyzed, partial


def load_threads():
    """Every collected thread, automated ones included, keyed by thread hash."""
    return {t["thread"]: t for t in collector.load_threads(include_automated=True)}


def build(since=None, write=True):
    """Check the analysis and, when it is clean, write local/episodes.jsonl.

    Returns the result document. `problems` is non-empty when the analysis was rejected, and in
    that case nothing is written. Raises UserError when no identity is configured."""
    person = config.person()
    threads = load_threads()
    if write:
        # The analyze mode appends to this file and writes narratives next to it; both folders must exist.
        os.makedirs(paths.narrative_dir(), exist_ok=True)
    rows, problems = read_analysis()
    more, by_thread = check(rows, threads)
    problems = sorted(problems + more, key=lambda p: (p["line"], p["problem"]))
    unanalyzed, partial = coverage_gaps(threads, by_thread, since)
    doc = {"analysis_file": paths.analysis_episodes(), "episodes_file": paths.episodes_file(),
           "written": False, "episodes": 0, "ok": 0, "sensitive": 0, "threads": 0, "periods": [],
           "problems": problems, "unanalyzed": unanalyzed, "partial": partial}
    if problems:
        return doc
    if not rows:
        # Nothing has been analyzed (or the analysis file is empty): there is nothing to build, and an
        # episodes file from an earlier build is left as it is.
        return doc
    episodes = []
    for thread in sorted(by_thread, key=lambda h: (threads[h].get("started") or "", h)):
        built = build_thread(threads[thread], [row for _n, row in by_thread[thread]], person)
        for episode in built:
            errors = schema.validate(shareable(episode), schema.load("episode"))
            if errors:
                problems.append(_problem(0, thread, "episode %s does not fit the schema: %s"
                                         % (episode["id"], "; ".join(errors))))
        episodes.extend(built)
    if problems:
        return doc
    if write:
        jsonio.write_jsonl(paths.episodes_file(), episodes)
    doc.update({"written": bool(write), "episodes": len(episodes),
                "ok": sum(1 for e in episodes if e["sensitivity"] == "ok"),
                "sensitive": sum(1 for e in episodes if e["sensitivity"] == "sensitive"),
                "threads": len(by_thread),
                "periods": sorted({e["started"][:7] for e in episodes})})
    return doc


def load():
    """The built episodes, [] when `episodes build` has not run."""
    return jsonio.read_jsonl(paths.episodes_file())


def exists():
    return os.path.exists(paths.episodes_file())
