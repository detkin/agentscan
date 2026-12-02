"""A stand-in for the analyze mode over the synthetic fixture home. Everything here is invented.

The analyze mode is an agent reading batches; tests cannot run one. These two functions write
what a careful agent would have written, the same way every time, so `episodes build`,
`summary build`, `stats` and the later phases' end-to-end tests have analysis to work from.

Interface (other phases import this; do not change it):

    write_analysis(data_home) -> list of the AnalysisEpisode dicts written
        `data_home` is a data root (AGENTSCAN_HOME) already filled by `collect` over the home that
        tests/fixtures/make_fixtures.build() made. Rewrites
        {data_home}/local/analysis/episodes.jsonl with episodes covering every prompt of every
        human thread, oldest thread first. Automated threads get no lines.
          - one episode per thread, except:
          - the 95-prompt Claude Code session (native id `s-long`): three episodes, 1-40, 41-70, 71-95
          - the debugging session (`s-debug`): two episodes, 1-2 and 3-4, the second with ticket INFRA-88
          - the personal session (`s-personal`, the mortgage question): one `sensitive` episode
        The CSV export session (`s-feature`) carries ticket BILL-412. A thread the table below does
        not know gets one generic `ok` episode, so a new fixture session does not break callers.

    write_narrative(data_home, period) -> the Narrative dict written
        Writes {data_home}/local/analysis/narrative/{period}.json: two workflows, two patterns,
        two suggestions. The text is fixed and does not depend on the data.

Neither function reads AGENTSCAN_HOME; both work on the directory they are given. No objective or
summary quotes a fixture prompt, names a person or holds a path.
"""

import glob
import json
import os

SENSITIVE_SESSION = "s-personal"
LONG_SESSION = "s-long"
SPLIT_SESSION = "s-debug"
WORK_TYPES = ("Feature work", "Bug fixing", "Refactoring", "Docs", "Tooling and automation",
              "Research and prototyping", "Personal")

# native session id -> (objective, summary, work_type, activity)
_ONE = {
    "s-feature": ("Build a CSV export for a billing report",
                  "Wrote a short spec, built the export with tests, and opened a pull request.",
                  "Feature work", "coding"),
    "s-docs": ("Update an on-call runbook", "Revised the paging procedure and added a section on node maintenance.",
               "Docs", "writing"),
    "s-personal": ("Personal finance question", "A personal matter unrelated to work.", "Personal", "other"),
    "cx-1": ("Refactor billing totals into a pure function", "Restructured the calculation and kept the tests passing.",
             "Refactoring", "coding"),
    "local_S1": ("Draft a team planning document", "Drafted a planning document for a team.", "Docs", "writing"),
    "gem-json-1": ("Add retry with backoff to a download client", "Added retries to a client and ran its tests.",
                   "Feature work", "coding"),
    "gem-jsonl-2": ("Write a design note for a gateway", "Wrote a design note for a service.", "Docs", "writing"),
    "qwen-1": ("Add a latency column to an evaluation report", "Extended a report script and ran its tests.",
               "Feature work", "coding"),
    "cur-1": ("Show usage per model on a billing page", "Changed a web page, ran its tests and opened a pull request.",
              "Feature work", "coding"),
    "cur-cli-2": ("Investigate an unstable autoscaler", "Inspected cluster state with a sub-agent exploring the config.",
                  "Bug fixing", "debugging"),
    "cop-cli-1": ("Resize a node pool in infrastructure code", "Edited infrastructure code and ran a plan.",
                  "Tooling and automation", "ops"),
    "cop-vsc-2": ("Fix a flaky login test", "Ran a browser test to reproduce an intermittent failure.",
                  "Bug fixing", "testing"),
    "vs-1": ("Refactor invoice rounding", "Reworked a rounding helper and ran its tests.", "Refactoring", "coding"),
    "vs-flat": ("Understand a regular expression", "Asked for an explanation of existing code.",
                "Research and prototyping", "research"),
    "kiro-cli-1": ("Add input validation to a request handler", "Added validation and ran the tests.",
                   "Feature work", "coding"),
    "sess_abc123": ("Write a spec for a dark mode", "Wrote requirements for a user interface change.",
                    "Docs", "planning"),
    "kiro-v1-e1": ("Rename a configuration loader", "Renamed a module across a codebase.", "Refactoring", "coding"),
    "oc-root": ("Add weighted routing between two deployments",
                "Built routing weights with a sub-agent surveying the existing code, then ran the tests.",
                "Feature work", "coding"),
    "oc-v1": ("Add a JSON output flag to a command line tool", "Added an output option to a tool.",
              "Feature work", "coding"),
    "oc-file": ("Tidy a set of notes", "Worked on notes without recorded tool calls.", "Docs", "writing"),
    "goose-1": ("Fix a compile error in a library", "Fixed a build error, ran the tests and filed an issue.",
                "Bug fixing", "debugging"),
}
_GENERIC = ("Routine development task", "A short piece of development work.", "Feature work", "coding")

_LONG = ((1, 40, "Tune a latency benchmark: first sweep", "Changed a benchmark setting and reran the suite, repeatedly."),
         (41, 70, "Tune a latency benchmark: second sweep", "Continued the sweep over a narrower range."),
         (71, 95, "Tune a latency benchmark: final checks", "Confirmed the chosen setting with repeated runs."))


def _row(thread, ordinal, first, last, objective, summary, work_type, activity, sensitivity="ok", ticket=""):
    return {"thread": thread["thread"], "ordinal": ordinal, "first_prompt": first, "last_prompt": last,
            "objective": objective, "summary": summary, "sensitivity": sensitivity, "work_type": work_type,
            "activity": activity, "ticket": ticket}


def _episodes(thread):
    sid, count = thread.get("id"), len(thread.get("prompts") or [])
    if sid == LONG_SESSION and count >= _LONG[-1][0]:
        spans = [(a, b if i < len(_LONG) - 1 else count, o, s) for i, (a, b, o, s) in enumerate(_LONG)]
        return [_row(thread, i, a, b, o, s, "Research and prototyping", "testing")
                for i, (a, b, o, s) in enumerate(spans, 1)]
    if sid == SPLIT_SESSION and count >= 3:
        return [_row(thread, 1, 1, 2, "Investigate deploy timeouts on one node type",
                     "Read logs and metrics, then corrected a readiness setting.", "Bug fixing", "debugging"),
                _row(thread, 2, 3, count, "Write up a root cause in the issue tracker",
                     "Recorded the cause and the fix on the ticket.", "Docs", "writing", ticket="INFRA-88")]
    objective, summary, work_type, activity = _ONE.get(sid, _GENERIC)
    return [_row(thread, 1, 1, count, objective, summary, work_type, activity,
                 sensitivity="sensitive" if sid == SENSITIVE_SESSION else "ok",
                 ticket="BILL-412" if sid == "s-feature" else "")]


def _threads(data_home):
    out = []
    for path in sorted(glob.glob(os.path.join(data_home, "local", "threads", "*", "*.json"))):
        with open(path, encoding="utf-8") as handle:
            thread = json.load(handle)
        if isinstance(thread, dict) and thread.get("thread") and thread.get("prompts") and not thread.get("automated"):
            out.append(thread)
    out.sort(key=lambda t: (t.get("started") or "", t["thread"]))
    return out


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_analysis(data_home):
    """Rewrite {data_home}/local/analysis/episodes.jsonl for the fixture threads. Returns the rows."""
    rows = [row for thread in _threads(data_home) for row in _episodes(thread)]
    _write(os.path.join(data_home, "local", "analysis", "episodes.jsonl"),
           "".join(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n" for row in rows))
    return rows


def write_narrative(data_home, period):
    """Write {data_home}/local/analysis/narrative/{period}.json. Returns the Narrative."""
    narrative = {
        "workflows": [
            {"title": "Spec, build, test, pull request",
             "description": "Feature episodes start from a short written spec and end in a pull request.",
             "episodes": 3},
            {"title": "Benchmark sweeps", "description": "One setting is changed and the suite rerun, many times over.",
             "episodes": 3}],
        "patterns": [
            {"name": "Lets the agent check its own work",
             "evidence": "Most prompts that edit files also run a test or a build."},
            {"name": "Connects the agent to real systems",
             "evidence": "Log, metric and ticket lookups go through MCP servers in several sessions."}],
        "try_next": [
            {"title": "Turn the benchmark sweep into a command",
             "why": "The same instruction was repeated across one long session."},
            {"title": "Plan before more of the feature work", "why": "Plan mode appears in one feature episode only."}],
    }
    _write(os.path.join(data_home, "local", "analysis", "narrative", period + ".json"),
           json.dumps(narrative, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return narrative
