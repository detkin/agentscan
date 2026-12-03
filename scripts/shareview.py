"""What `share show` prints for a person: the consent screen, written to be read in a minute.

Also works out what changed since the last publish (`share show --since-last-publish`, and the
record `auto log` keeps of every automatic publish). Nothing here touches a vault.
"""

import json

import access

import jsonio
import paths
import share
from vault import layout

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
EPISODE_BRIEF = ("id", "objective", "summary", "work_type", "activity", "source", "started", "prompts",
                 "tool_calls", "active_minutes", "tokens", "project", "ticket")


# ---------------------------------------------------------------- small formatting helpers

def plural(count, word, many=None):
    """`1 prompt`, `2 prompts`; `many` overrides the plural form."""
    return "%s %s" % (compact(count), word if count == 1 else (many or word + "s"))


def compact(number):
    """1234 -> 1.2k, 1200000 -> 1.2M; small numbers as they are."""
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return str(number)
    if isinstance(number, float) and number != int(number) and abs(number) < 1000:
        return ("%.1f" % number).rstrip("0").rstrip(".")
    number = int(round(number))
    for limit, suffix in ((1000000, "M"), (1000, "k")):
        if abs(number) >= limit:
            text = "%.1f" % (number / float(limit))
            return (text[:-2] if text.endswith(".0") else text) + suffix
    return str(number)


def duration(minutes):
    """Active minutes as `12 min` or `2h 05m`."""
    minutes = minutes or 0
    if minutes < 60:
        return "%s min" % compact(minutes)
    whole = int(round(minutes))
    return "%dh %02dm" % (whole // 60, whole % 60)


def month_name(period):
    try:
        return "%s %s" % (MONTHS[int(period[5:7]) - 1], period[:4])
    except (ValueError, IndexError, TypeError):
        return str(period)


def day(stamp):
    """`2026-11-12T10:00:00Z` -> `Nov 12`."""
    try:
        return "%s %d" % (MONTHS[int(stamp[5:7]) - 1][:3], int(stamp[8:10]))
    except (ValueError, IndexError, TypeError):
        return "?"


def day_year(stamp):
    return "%s, %s" % (day(stamp), str(stamp)[:4])


def scope_text(scopes):
    """What a reader reads, from the scopes they hold: `all`, or team names."""
    scopes = scopes if isinstance(scopes, list) else [scopes]
    if "all" in scopes:
        return "everyone in the vault"
    return "team%s %s" % ("" if len(scopes) == 1 else "s", ", ".join(str(t) for t in scopes))


def names(values, limit=12):
    values = sorted(set(v for v in values if v))
    if not values:
        return "none"
    more = len(values) - limit
    return ", ".join(values[:limit]) + (" and %d more" % more if more > 0 else "")


# ---------------------------------------------------------------- the sections

def episode_lines(episode, indent="    "):
    """One episode in two lines: the objective with its numbers, then the summary."""
    numbers = [plural(episode.get("prompts") or 0, "prompt"), plural(episode.get("tool_calls") or 0, "tool call"),
               duration(episode.get("active_minutes"))]
    if episode.get("tokens"):
        numbers.append(plural(episode["tokens"], "token"))
    where = [day(episode.get("started")), str(episode.get("activity") or "?"), str(episode.get("source") or "?")]
    if episode.get("project"):
        where.append("project %s" % episode["project"])
    if episode.get("ticket"):
        where.append("ticket %s" % episode["ticket"])
    lines = ["%s%s  (%s; %s)" % (indent, episode.get("objective"), ", ".join(where), ", ".join(numbers))]
    if episode.get("summary"):
        lines.append("%s    %s" % (indent, episode["summary"]))
    return lines


def grouped_episode_lines(episodes, indent=""):
    """Episodes by month, then by work type, two lines each."""
    lines, months = [], {}
    for episode in episodes:
        months.setdefault(str(episode.get("started") or "")[:7], []).append(episode)
    for month in sorted(months):
        rows = months[month]
        lines.append("%s%s (%s)" % (indent, month_name(month), plural(len(rows), "episode")))
        kinds = {}
        for episode in rows:
            kinds.setdefault(str(episode.get("work_type") or "(no work type)"), []).append(episode)
        for kind in sorted(kinds):
            lines.append("%s  %s (%d)" % (indent, kind, len(kinds[kind])))
            for episode in sorted(kinds[kind], key=lambda e: (str(e.get("started")), str(e.get("id")))):
                lines += episode_lines(episode, indent + "    ")
    return lines


def totals(episodes, summaries):
    months = sorted(set(str(e.get("started") or "")[:7] for e in episodes) | set(s.get("period") for s in summaries))
    return {"episodes": len(episodes), "sessions": len(set(e.get("thread") for e in episodes)),
            "prompts": sum(e.get("prompts") or 0 for e in episodes),
            "tool_calls": sum(e.get("tool_calls") or 0 for e in episodes),
            "tokens": sum(e.get("tokens") or 0 for e in episodes),
            "active_minutes": round(sum(e.get("active_minutes") or 0 for e in episodes), 1),
            "months": [m for m in months if m]}


def projects_view(cfg, sync=False):
    """Both switches of project sharing, so the screen can name the one that is off."""
    mine = (cfg.get("share") or {}).get("projects") is True
    policy = share.manifest_policy(cfg, sync).get("share_projects") is True
    return {"shared": bool(mine and policy), "your_setting": mine, "vault_policy": policy}


def projects_line(view):
    if view["shared"]:
        return ("Project and ticket names are included: your own setting and the vault's policy are both on "
                "(turn yours off with: config set --share-projects off).")
    off = []
    if not view["your_setting"]:
        off.append("your own setting is off (config set --share-projects on)")
    if not view["vault_policy"]:
        off.append("the vault's policy is off (vault policy --share-projects on, the vault owner's call)")
    return "Project and ticket names are left out: %s." % " and ".join(off)


def _summary_lines(summary):
    t = summary.get("totals") or {}
    private = summary.get("private") or {}
    lines = ["Summary for %s" % month_name(summary.get("period")),
             "  %s from %s: %s, %s, %s, %s active on %s, %s"
             % (plural(t.get("episodes", 0), "episode"), plural(t.get("sessions", 0), "session"),
                plural(t.get("prompts", 0), "prompt"), plural(t.get("tool_calls", 0), "tool call"),
                plural(t.get("tokens", 0), "token"), duration(t.get("active_minutes")),
                plural(t.get("active_days", 0), "day"), plural(t.get("projects", 0), "project"))]
    lines.append("  Held back as private (counts only): %s in %s, %s"
                 % (plural(private.get("episodes", 0), "episode"), plural(private.get("sessions", 0), "session"),
                    plural(private.get("tool_calls", 0), "tool call")))
    kinds = ["%s %s" % (row.get("label"), row.get("episodes")) for row in summary.get("work_types") or []]
    if kinds:
        lines.append("  Work types (episodes): %s" % ", ".join(kinds))
    acts = ["%s %s" % (row.get("activity"), row.get("episodes")) for row in summary.get("task_types") or []]
    if acts:
        lines.append("  Activities (episodes): %s" % ", ".join(acts))
    sources = ["%s %s (%s)" % (row.get("source"), plural(row.get("sessions", 0), "session"),
                               "tokens recorded" if row.get("has_token_data") else "no token data")
               for row in summary.get("sources") or []]
    if sources:
        lines.append("  Tools: %s" % ", ".join(sources))
    habits = summary.get("habits") or {}
    said = []
    if habits.get("tool_calls_per_prompt"):
        said.append("%s tool calls per prompt" % compact(habits["tool_calls_per_prompt"]))
    if habits.get("verified_edit_share") is not None:
        said.append("%d%% of editing prompts also ran a test or build" % round(habits["verified_edit_share"] * 100))
    for key, one, many in (("test_runs", "test run", None), ("build_runs", "build run", None),
                           ("commits", "commit", None), ("prs", "pull request", None),
                           ("plan_mode_uses", "plan-mode use", None), ("todo_uses", "to-do list use", None),
                           ("subagent_launches", "sub-agent launch", "sub-agent launches"),
                           ("interrupts", "interrupt", None), ("clears", "context clear", None),
                           ("compactions", "compaction", None)):
        if habits.get(key):
            said.append(plural(habits[key], one, many))
    if (habits.get("peak_parallel_sessions") or 0) > 1:
        said.append("up to %d sessions at once" % habits["peak_parallel_sessions"])
    if said:
        lines.append("  Habits: %s" % "; ".join(said))
    work = summary.get("work_mix") or {}
    if work:
        lines.append("  Kinds of tool call: %s" % ", ".join("%s %s" % (k, compact(work[k])) for k in sorted(work)))
    aug = ["%s %s (%s)" % (row.get("kind"), row.get("name"), plural(row.get("calls", 0), "call"))
           for row in summary.get("augmentations") or []]
    if aug:
        lines.append("  Skills, MCP servers and agents by name: %s" % ", ".join(aug))
    narrative = summary.get("narrative") or {}
    for row in narrative.get("workflows") or []:
        lines.append("  Workflow: %s (%s): %s" % (row.get("title"), plural(row.get("episodes", 0), "episode"),
                                                 row.get("description")))
    for row in narrative.get("patterns") or []:
        lines.append("  Pattern: %s: %s" % (row.get("name"), row.get("evidence")))
    for row in narrative.get("try_next") or []:
        lines.append("  Suggestion: %s: %s" % (row.get("title"), row.get("why")))
    return lines


GROUP_TOOLS_FROM = 4      # this many tools scanned over the same dates share one line


def coverage_lines(coverage):
    """Scan windows, one line per tool with the range of dates looked at. Tools scanned over exactly
    the same dates (the usual case: one collect reads them all) share a line once there are several."""
    by_source = {}
    for row in coverage:
        by_source.setdefault(str(row.get("source")), []).append(row)
    spans = {}
    for source in sorted(by_source):
        rows = by_source[source]
        latest = max(rows, key=lambda r: (str(r.get("scanned_at")), str(r.get("captured_end"))))
        automated = latest.get("automated_sessions") or 0
        found = "%s%s" % (plural(latest.get("sessions") or 0, "session"),
                          " (%d automated)" % automated if automated else "")
        key = (len(rows), min(str(r.get("captured_start")) for r in rows),
               max(str(r.get("captured_end")) for r in rows))
        spans.setdefault(key, []).append((source, found))
    lines = []
    for (scans, first, last), tools in sorted(spans.items(), key=lambda item: item[1][0][0]):
        when = "%s, %s to %s" % (plural(scans, "scan"), day_year(first), day_year(last))
        if len(tools) >= GROUP_TOOLS_FROM:
            lines.append("  %s tools, %s each; latest found: %s"
                         % (len(tools), when, ", ".join("%s %s" % tool for tool in tools)))
        else:
            lines += ["  %s: %s; latest found %s" % (source, when, found) for source, found in tools]
    return lines


def inventory_lines(inventory):
    lines = []
    for key, label in (("skills", "skills"), ("commands", "commands"), ("mcp_servers", "MCP servers")):
        for tool in sorted(inventory.get(key) or {}):
            lines.append("  %s (%s): %s" % (label, tool, names(inventory[key][tool], limit=40)))
    if inventory.get("agents"):
        lines.append("  agents: %s" % names(inventory["agents"], limit=40))
    return lines or ["  nothing installed was found"]


def reader_lines(views):
    return ["  %s <%s>, who reads %s" % (r["name"] or "?", r["email"], scope_text(r["scopes"])) for r in views]


def _where_told():
    """Where this person hears that a reader was added, said for what is installed on this machine."""
    import hooks  # noqa: PLC0415
    if hooks.notice_hooks():
        return "here and at the start of your next coding-agent session."
    return ("here, when you publish, and when you next run an agentscan mode. No session-start hook is "
            "installed, so not at session start: `agentscan.py auto enable --notices-only` adds one.")


def audience_lines(result):
    """Who can read it, and what everyone else can see."""
    vault, who = result["vault"], result["readers"]
    lines = ["Who can read it"]
    if not vault["configured"]:
        lines.append("  No vault is configured, so there are no readers yet.")
    elif result.get("publish_problem"):
        lines.append("  Nobody yet, and a publish will be refused: %s." % result["publish_problem"])
    elif who:
        lines += reader_lines(who)
        lines += ["  A key file exists for `%s`, who is not in the readers list. Ask a vault owner who that is."
                  % holder for holder in result.get("unlisted_holders") or []]
        lines.append("  Nobody else can open the files, including teammates with access to the vault.")
        lines.append("  The vault's owners can add a reader without asking you. A new reader can open everything "
                     "you have published, and you are told %s" % _where_told())
    else:
        lines.append("  No reader covers you. In this folder vault the files are stored unencrypted: anyone who "
                     "can open the folder can read them.")
    changes = result.get("reader_changes") or []
    if changes:
        lines.append("  Since you last looked:")
        lines += ["    " + access.event_text(event) for event in changes]
    if result.get("pin") in (access.BLOCKED, access.UNCONFIRMED):
        lines.append("  The keys your files would be encrypted to are not the ones you confirmed. A publish will "
                     "stop until you review them (agentscan.py readers list) and confirm:")
        lines += ["    " + access.event_text(change) for change in result.get("pin_changes") or []]
    lines.append("  Everyone with access to the vault can also see, unencrypted: that you published, when, "
                 "which months, and the number and size of your files.")
    return lines


def private_lines(result):
    held = result["sensitive_held_back"]
    lines = ["What stays on this machine",
             "  Your sessions, prompt text and file paths. They are never written to a vault."]
    if held:
        lines.append("  %s held back as sensitive: nothing about %s is shared except that count, and the scan "
                     "windows below leave out sessions that were sensitive throughout."
                     % (plural(held, "episode"), "it" if held == 1 else "them"))
    else:
        lines.append("  No episode is marked sensitive, so none is held back.")
    lines.append("  " + projects_line(result["projects"]))
    return lines


def show_lines(result):
    """The whole screen for `share show`."""
    episodes, summaries = result["episodes"], result["summaries"]
    t = result["totals"]
    title = "What would be shared for %s" % result["person"]
    if result["period"]:
        title += " (%s)" % month_name(result["period"])
    lines = [title, ""] + audience_lines(result) + [""] + private_lines(result) + ["", "Totals"]
    if episodes:
        lines.append("  %s from %s over %s (%s): %s, %s, %s active%s."
                     % (plural(t["episodes"], "episode"), plural(t["sessions"], "session"),
                        plural(len(t["months"]), "month"), ", ".join(month_name(m) for m in t["months"]),
                        plural(t["prompts"], "prompt"), plural(t["tool_calls"], "tool call"),
                        duration(t["active_minutes"]),
                        ", %s" % plural(t["tokens"], "token") if t["tokens"] else ""))
    else:
        lines.append("  No episodes.")
    lines += ["", "Episodes"]
    lines += grouped_episode_lines(episodes) or ["  none"]
    if episodes:
        lines.append("Each episode also carries, by name or as counts: models (%s), skills (%s), MCP servers (%s), "
                     "counts per kind of tool call and counts of tests, builds, commits and similar. "
                     "See every field with --json."
                     % (names(m for e in episodes for m in e.get("models") or []),
                        names(s for e in episodes for s in e.get("skills") or []),
                        names(s for e in episodes for s in e.get("mcp_servers") or [])))
    for summary in summaries:
        lines += [""] + _summary_lines(summary)
    lines += ["", "Scan windows (which tools were looked at, and when)"]
    lines += coverage_lines(result["coverage"]) or ["  none"]
    if result["inventory"] is not None:
        lines += ["", "Installed (names only)"] + inventory_lines(result["inventory"])
    return lines


# ---------------------------------------------------------------- what changed since the last publish

def _brief(episode):
    return dict((key, episode.get(key)) for key in EPISODE_BRIEF if episode.get(key) not in (None, ""))


def _published(rel):
    try:
        with open(paths.published_dir(*rel.split("/")), "rb") as handle:
            return handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _records(rel, data):
    text = data.decode("utf-8")
    return jsonio.loads_jsonl(text) if rel.endswith(".jsonl") else [json.loads(text)]


def changes():
    """What local/shared/ holds that the last publish did not send, and what it no longer holds.

    Compares with the plaintext copy the last publish kept (local/published/). A file published
    before that copy existed is compared by hash only: when it differs, its records all count as new."""
    state = share.read_state()
    now = share.publishable_files()
    doc = {"last_published": state["last_published"], "never_published": not state["files"],
           "files": {"new": [], "changed": [], "removed": []},
           "episodes": {"new": [], "changed": [], "removed": []},
           "summaries": {"new": [], "changed": [], "removed": []},
           "scan_windows": {"new": 0, "removed": 0}, "inventory_changed": False, "compared_by_hash_only": []}
    for rel in sorted(set(now) | set(state["files"])):
        before = _published(rel)
        kind = share.kind_of(rel)
        if rel not in now:
            doc["files"]["removed"].append(rel)
            old = _records(rel, before) if before is not None else []
            if kind == "episode":
                doc["episodes"]["removed"] += [str(e.get("id")) for e in old]
            elif kind == "summary":
                doc["summaries"]["removed"].append(rel.split("/")[1][:-5])
            elif kind == "coverage":
                doc["scan_windows"]["removed"] += len(old)
            continue
        if rel in state["files"] and state["files"][rel] == share.sha256(now[rel]):
            continue
        fresh = rel not in state["files"]
        doc["files"]["new" if fresh else "changed"].append(rel)
        if before is None and not fresh:
            doc["compared_by_hash_only"].append(rel)
        old = _records(rel, before) if before is not None else []
        new = _records(rel, now[rel])
        if kind == "episode":
            known = dict((str(e.get("id")), e) for e in old)
            for episode in new:
                ident = str(episode.get("id"))
                if ident not in known:
                    doc["episodes"]["new"].append(_brief(episode))
                elif known[ident] != episode:
                    doc["episodes"]["changed"].append(_brief(episode))
            ids = set(str(e.get("id")) for e in new)
            doc["episodes"]["removed"] += [ident for ident in sorted(known) if ident not in ids]
        elif kind == "summary":
            doc["summaries"]["new" if not old else "changed"].append(rel.split("/")[1][:-5])
        elif kind == "coverage":
            seen = set(jsonio.canonical_json(row) for row in old)
            kept = set(jsonio.canonical_json(row) for row in new)
            doc["scan_windows"]["new"] += len(kept - seen)
            doc["scan_windows"]["removed"] += len(seen - kept)
        elif rel == layout.REL_INVENTORY:
            doc["inventory_changed"] = True
    doc["nothing"] = not any(doc["files"].values())
    return doc


def changes_lines(doc, indent=""):
    """The change document in the same compact form as the full screen."""
    if doc.get("nothing"):
        return ["%sNothing has changed since the last publish%s."
                % (indent, " (%s)" % doc["last_published"][:10] if doc.get("last_published") else "")]
    lines = []
    eps = doc["episodes"]
    for key, label in (("new", "New episodes"), ("changed", "Episodes that changed")):
        if eps[key]:
            lines.append("%s%s (%d)" % (indent, label, len(eps[key])))
            lines += grouped_episode_lines(eps[key], indent + "  ")
    if eps["removed"]:
        lines.append("%s%s withdrawn (no longer shared)" % (indent, plural(len(eps["removed"]), "episode")))
    sums = doc["summaries"]
    for key, label in (("new", "New monthly summaries"), ("changed", "Monthly summaries that changed"),
                       ("removed", "Monthly summaries withdrawn")):
        if sums[key]:
            lines.append("%s%s: %s" % (indent, label, ", ".join(month_name(p) for p in sums[key])))
    windows = doc["scan_windows"]
    if windows["new"] or windows["removed"]:
        lines.append("%sScan windows: %d new, %d removed" % (indent, windows["new"], windows["removed"]))
    if doc.get("inventory_changed"):
        lines.append("%sThe list of installed skills, commands, agents and MCP servers changed" % indent)
    if doc.get("compared_by_hash_only"):
        lines.append("%sNo copy of the last publish is kept for %s, so everything in %s is listed as new."
                     % (indent, plural(len(doc["compared_by_hash_only"]), "file"),
                        "it" if len(doc["compared_by_hash_only"]) == 1 else "them"))
    return lines
