"""The report document: what the HTML report (templates/report.html) renders, for one person or for many.

Everything here is counted from episode, summary and coverage records; the only text that is not is
what a report's author wrote (`authored`): the comparison, the recommendations, each person's role
category and the work type descriptions. The same shape serves a person's private report (`me`) and a
reader's team report, which only adds people, team and role sections.

Shares are weighted by tool calls, or by episodes when the records hold no tool calls at all.

Each episode is written once, in the top-level `episodes` table; every card's `evidence` lists ids into
it, and the team and role sections carry only their own counts and card lists. The page stays the size
of the data it shows rather than growing with every section that shows the same episode.
"""

import datetime

DOC_VERSION = 1
EVIDENCE_LIMIT = 25
RICH_SOURCES = ("claude-code", "claude-cowork", "codex")
WORK_LABELS = {
    "edit:code": "Editing code", "edit:docs": "Writing docs", "edit:config": "Editing config",
    "edit:data": "Editing data", "edit:other": "Editing other files", "bash": "Running commands",
    "bash:test": "Running tests", "bash:build": "Building", "bash:commit": "Committing", "bash:pr": "Pull requests",
    "read": "Reading and searching", "mcp": "Using MCP tools", "skill": "Using skills", "subagent": "Starting sub-agents",
    "plan": "Planning", "todo": "Tracking todos", "other": "Other",
}
_TS = "%Y-%m-%dT%H:%M:%SZ"


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _sessions(rows):
    return len(set((r.get("person"), r.get("thread")) for r in rows))


def _metrics(rows):
    return {"episodes": len(rows), "sessions": _sessions(rows), "tokens": int(sum(_num(r.get("tokens")) for r in rows)),
            "tool_calls": int(sum(_num(r.get("tool_calls")) for r in rows))}


def _ep_ref(row, names):
    return {"id": row.get("id") or "", "objective": row.get("objective") or "", "summary": row.get("summary") or "",
            "activity": row.get("activity") or "", "work_type": row.get("work_type") or "",
            "project": row.get("project") or "", "source": row.get("source") or "",
            "author": names.get(row.get("person"), row.get("person") or ""), "date": row.get("started") or "",
            "tool_calls": int(_num(row.get("tool_calls"))), "tokens": int(_num(row.get("tokens")))}


def _evidence(rows, names):
    """The ids of the newest episodes behind a card, and how many more there are."""
    newest = sorted(rows, key=lambda r: r.get("started") or "", reverse=True)
    return [r.get("id") or "" for r in newest[:EVIDENCE_LIMIT]], max(0, len(newest) - EVIDENCE_LIMIT)


def _uses(row):
    """(kind, name) -> calls for one episode, from `augmentations`, else from its name lists."""
    found = {}
    for a in row.get("augmentations") or []:
        found[(a.get("kind"), a.get("name"))] = found.get((a.get("kind"), a.get("name")), 0) + _num(a.get("calls"))
    if not found:
        for name in row.get("skills") or []:
            found[("skill", name)] = 0
        for name in row.get("mcp_servers") or []:
            found[("mcp", name)] = 0
    return found


def _names(rows, kind):
    return sorted(set(name for r in rows for (k, name) in _uses(r) if k == kind and name))


def _projects(rows):
    return sorted(set(r.get("project") for r in rows if r.get("project")))


def _people_shares(rows, names):
    by = {}
    for r in rows:
        by[r.get("person")] = by.get(r.get("person"), 0) + int(_num(r.get("tokens")))
    return [{"name": names.get(p, p), "tokens": t} for p, t in sorted(by.items(), key=lambda kv: (-kv[1], kv[0] or ""))]


def _card(rows, names, extra):
    evidence, more = _evidence(rows, names)
    card = dict(extra)
    card.update(_metrics(rows))
    card.update({"days": len(set((r.get("started") or "")[:10] for r in rows if r.get("started"))),
                 "activities": sorted(set(r.get("activity") for r in rows if r.get("activity"))),
                 "skills": _names(rows, "skill"), "mcp_servers": _names(rows, "mcp"), "projects": _projects(rows),
                 "people": _people_shares(rows, names), "evidence": evidence, "evidence_more": more})
    return card


def _group(rows, key):
    out = {}
    for r in rows:
        out.setdefault(r.get(key) or "", []).append(r)
    return out


def _weight(item):
    return (-item["tool_calls"], -item["episodes"])


def workflows(rows, narratives, names):
    """One card per workflow title across every person's narratives. Episodes come from the
    narratives' `episode_ids`; a workflow without them keeps its stated count and no drill-down."""
    by_id = dict((r.get("id"), r) for r in rows)
    merged = {}
    for narrative in narratives:
        for wf in narrative.get("workflows") or []:
            entry = merged.setdefault(wf["title"], {"description": wf.get("description") or "", "ids": [], "stated": 0})
            entry["ids"].extend(wf.get("episode_ids") or [])
            entry["stated"] += _num(wf.get("episodes"))
    cards = []
    for title, entry in merged.items():
        members = [by_id[i] for i in dict.fromkeys(entry["ids"]) if i in by_id]
        card = _card(members, names, {"title": title, "description": entry["description"],
                                      "recurring": True})
        if not members:
            card["episodes"] = int(entry["stated"])
        cards.append(card)
    return sorted(cards, key=lambda c: (_weight(c), c["title"]))


def work_types(rows, names, descriptions=None):
    cards = [_card(group, names, {"label": label, "description": (descriptions or {}).get(label, ""), "private": False})
             for label, group in _group(rows, "work_type").items() if label]
    return sorted(cards, key=lambda c: (_weight(c), c["label"]))


def augmentations(rows, names):
    by = {}
    for r in rows:
        for (kind, name), calls in _uses(r).items():
            if kind and name:
                by.setdefault((kind, name), []).append((r, calls))
    out = []
    for (kind, name), uses in by.items():
        members = [r for r, _c in uses]
        evidence, more = _evidence(members, names)
        per = {}
        for r, calls in uses:
            per[r.get("person")] = per.get(r.get("person"), 0) + calls
        out.append({"kind": kind, "name": name, "calls": int(sum(c for _r, c in uses)), "sessions": _sessions(members),
                    "people": [{"name": names.get(p, p), "calls": int(c)}
                               for p, c in sorted(per.items(), key=lambda kv: (-kv[1], kv[0] or ""))],
                    "evidence": evidence, "evidence_more": more})
    return sorted(out, key=lambda a: (-a["calls"], a["kind"], a["name"]))


def work_mix(rows):
    calls = {}
    for r in rows:
        for kind, count in (r.get("work_mix") or {}).items():
            calls[kind] = calls.get(kind, 0) + _num(count)
    bands = [{"kind": k, "label": WORK_LABELS.get(k, k), "calls": int(c)} for k, c in calls.items() if c]
    return sorted(bands, key=lambda b: (-b["calls"], b["kind"]))


def projects(rows):
    cards = [dict(_metrics(group), name=name, private=False) for name, group in _group(rows, "project").items() if name]
    return sorted(cards, key=lambda c: (_weight(c), c["name"]))


def task_types(rows):
    cards = [dict(_metrics(group), activity=a) for a, group in _group(rows, "activity").items() if a]
    return sorted(cards, key=lambda c: (_weight(c), c["activity"]))


def sources(rows, thin=()):
    cards = []
    for source, group in _group(rows, "source").items():
        tier = "thin" if source in thin else ("rich" if source in RICH_SOURCES else "medium")
        cards.append(dict(_metrics(group), source=source, tier=tier))
    return sorted(cards, key=lambda c: (_weight(c), c["source"]))


def private(summaries):
    out = {"sessions": 0, "episodes": 0, "tokens": 0, "tool_calls": 0}
    for s in summaries:
        for key in ("sessions", "episodes", "tool_calls"):
            out[key] += int(_num((s.get("private") or {}).get(key)))
    return out


def doc(rows, summaries, names, window_days, thin=(), descriptions=None):
    """One subject's document: a person's, a team's, or everyone's."""
    return {
        "schema_version": DOC_VERSION, "window_days": window_days,
        "sources": sources(rows, thin),
        "totals": dict(_metrics(rows), projects=len(_projects(rows)),
                       wall_time_seconds=int(round(sum(_num(r.get("active_minutes")) for r in rows) * 60))),
        "workflows": workflows(rows, [s.get("narrative") or {} for s in summaries], names),
        "augmentations": augmentations(rows, names), "work_mix": work_mix(rows), "projects": projects(rows),
        "work_types": work_types(rows, names, descriptions), "task_types": task_types(rows),
        "private": private(summaries),
        "quality": {"ok": True, "unclassified_episodes": 0, "unclassified_tool_calls": 0, "problems": []},
    }


def coverage(lines, start, end):
    """Per source, the spans the scan windows cover inside [start, end], merged."""
    by = {}
    for line in lines:
        s, e = max(line.get("captured_start") or "", start), min(line.get("captured_end") or "", end)
        if s and e and s <= e:
            by.setdefault(line.get("source") or "", []).append([s, e])
    out = []
    for source, spans in sorted(by.items()):
        spans.sort()
        merged = [spans[0]]
        for s, e in spans[1:]:
            if s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        out.append({"source": source, "covered": [{"start": s, "end": e} for s, e in merged]})
    return {"period_start": start, "period_end": end, "sources": out}


def window_days(start, end):
    try:
        a, b = datetime.datetime.strptime(start, _TS), datetime.datetime.strptime(end, _TS)
    except (TypeError, ValueError):
        return 0
    return max(1, (b - a).days)


def report(meta, people, rows, summaries, coverage_lines, authored=None, thin=()):
    """The whole page: everyone's document plus a section per person, team and role category.

    `people`: [{person, name, role, teams}]; `rows`: ok episodes with `person`; `summaries`: summary
    docs with `person`; `authored`: {comparison, recommendations, roles, work_type_descriptions}."""
    authored = authored or {}
    names = dict((p["person"], p.get("name") or p["person"]) for p in people)
    roles = authored.get("roles") or {}
    descriptions = authored.get("work_type_descriptions") or {}
    days = window_days(meta["period_start"], meta["period_end"])

    def subset(persons):
        chosen = set(persons)
        return ([r for r in rows if r.get("person") in chosen], [s for s in summaries if s.get("person") in chosen])

    sections = []
    for p in people:
        mine, sums = subset([p["person"]])
        sections.append({"person": p["person"], "name": names[p["person"]], "role": p.get("role") or "",
                         "role_category": roles.get(p["person"], ""), "teams": list(p.get("teams") or []),
                         "doc": doc(mine, sums, names, days, thin, descriptions)})
    teams = sorted(set(t for p in people for t in p.get("teams") or []))
    team_sections = []
    for team in teams:
        members = [p["person"] for p in people if team in (p.get("teams") or [])]
        mine, sums = subset(members)
        team_sections.append({"name": team, "people": [names[m] for m in members],
                              "doc": doc(mine, sums, names, days, thin, descriptions)})
    role_sections = []
    for category in sorted(set(c for c in roles.values() if c)):
        members = [p["person"] for p in people if roles.get(p["person"]) == category]
        mine, sums = subset(members)
        role_sections.append({"category": category, "people": [names[m] for m in members],
                              "doc": doc(mine, sums, names, days, thin, descriptions)})
    out = doc(rows, summaries, names, days, thin, descriptions)
    out.update({"meta": meta, "episodes": dict((r.get("id") or "", _ep_ref(r, names)) for r in rows),
                "people": sections, "team_sections": team_sections, "role_sections": role_sections,
                "comparison": _comparison(authored.get("comparison"), names),
                "recommendations": _recommendations(authored.get("recommendations"), names),
                "coverage": coverage(coverage_lines, meta["period_start"], meta["period_end"])})
    return out


def _comparison(comp, names):
    if not isinstance(comp, dict):
        return None
    assessments = []
    for a in comp.get("assessments") or []:
        if isinstance(a, dict):
            assessments.append({"name": names.get(a.get("name"), a.get("name") or ""), "pattern": a.get("pattern") or "",
                                "assessment": a.get("assessment") or "", "strengths": list(a.get("strengths") or []),
                                "growth_areas": list(a.get("growth_areas") or [])})
    return {"summary": comp.get("summary") or "", "highlights": list(comp.get("highlights") or []),
            "assessments": assessments, "problems": list(comp.get("problems") or [])}


def _recommendations(recs, names):
    if not isinstance(recs, list):
        return None
    items = []
    for r in recs:
        if isinstance(r, str):  # a report saved before recommendations had a structure
            items.append({"title": r, "person": "", "what": "", "how": "", "examples": [], "tools": [],
                          "evidence": "", "adopters": []})
        elif isinstance(r, dict):
            items.append({"title": r.get("title") or "", "person": names.get(r.get("person"), r.get("person") or ""),
                          "what": r.get("what") or "", "how": r.get("how") or "", "examples": list(r.get("examples") or []),
                          "tools": [t for t in r.get("tools") or [] if isinstance(t, dict)],
                          "evidence": r.get("evidence") or "",
                          "adopters": [dict(a, name=names.get(a.get("name"), a.get("name") or ""))
                                       for a in r.get("adopters") or [] if isinstance(a, dict)]})
    return {"items": items, "problems": []}
