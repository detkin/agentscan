"""Report inputs (every number the report mode needs, from the reader cache) and saving a finished report."""

import calendar
import json
import os
import re

import audit
import config as config_mod
import jsonio
import paths
import query
import reader
import reporthtml
import schema
import store
from errors import Blocked, UserError
from vault import layout, open_vault
from vault.base import Conflict

DEFAULT_RECENT = 5
DEFAULT_TOP = 10
SUMMARY_TOP = 3              # augmentations per person in the summary view
SUMMARY_ITEMS = 25           # org-wide augmentations in the summary view
_PRIVATE = ("episodes", "sessions", "tool_calls")


# --- inputs ---

def window(flt):
    """(start, end) timestamps of the reporting window. One of --since / --period is required."""
    if flt.period:
        year, month = int(flt.period[:4]), int(flt.period[5:7])
        if not 1 <= month <= 12:
            raise UserError("--period must be YYYY-MM, got: %s" % flt.period)
        last = calendar.monthrange(year, month)[1]
        return "%s-01T00:00:00Z" % flt.period, "%s-%02dT23:59:59Z" % (flt.period, last)
    if flt.cutoff:
        return flt.cutoff, flt.now
    raise UserError("report inputs needs --since Nd or --period YYYY-MM")


def months_between(start, end):
    year, month = int(start[:4]), int(start[5:7])
    months = []
    while "%04d-%02d" % (year, month) <= end[:7]:
        months.append("%04d-%02d" % (year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _coverage(index, sc, cov_rows, ep_rows, months, end):
    """Who is covered, per person which periods and sources, and every gap, stated as facts."""
    known = dict((p["person"], p) for p in index["people"])
    people, gaps = [], []
    for person in sorted(person for listed in sc.values() for person in listed):
        entry = known[person]
        state = entry["state"]
        row = {"person": person, "name": entry.get("name") or "", "state": state,
               "periods_published": entry.get("periods") or [], "last_published": entry.get("last_published"),
               "periods_in_window": [m for m in months if m in (entry.get("periods") or [])],
               "sources": [], "windows": []}
        if state == reader.READER:
            # In readers.json and nothing published: here to read. Listed, and not a gap.
            people.append(row)
            continue
        if state != reader.PUBLISHED:
            gaps.append({"person": person, "kind": state, "detail": ""})
            people.append(row)
            continue
        mine = [r for r in cov_rows if r["person"] == person]
        by_source = {}
        for r in mine:
            by_source.setdefault(r.get("source") or "?", []).append(r)
        for source in sorted(by_source):
            lines = by_source[source]
            row["windows"].append({"source": source,
                                   "covered_from": min(r.get("captured_start") or "" for r in lines),
                                   "covered_through": max(r.get("captured_end") or "" for r in lines),
                                   "scans": len(lines)})
        row["sources"] = sorted(set(by_source) | set(r.get("source") or "?" for r in ep_rows
                                                     if r["person"] == person))
        # A month with nothing published is a gap only when no scan window of this person reaches
        # into it. Scanned and nothing shareable found is not a publication gap; how far each scan
        # goes is reported per source below.
        scanned = set(m for m in months for r in mine
                      if (r.get("captured_start") or "")[:7] <= m <= (r.get("captured_end") or "")[:7])
        not_published = [m for m in months if m not in row["periods_in_window"] and m not in scanned]
        if not_published:
            gaps.append({"person": person, "kind": "months_not_published", "detail": ",".join(not_published)})
        if not mine:
            gaps.append({"person": person, "kind": "no_coverage_in_window", "detail": ""})
        for win in row["windows"]:
            if win["covered_through"][:10] < end[:10]:
                gaps.append({"person": person, "kind": "coverage_ends_before_period_end",
                             "detail": "%s through %s" % (win["source"], win["covered_through"][:10])})
        people.append(row)
    return {"published": sc[reader.PUBLISHED], "missing": sc[reader.MISSING],
            "unreadable": sc[reader.UNREADABLE], "readers": sc[reader.READERS], "people": people, "gaps": gaps}


def _token_data(ep_rows, docs):
    """Per source: whether any summary or episode carries token numbers."""
    flags = {}
    for doc in docs:
        for src in doc.get("sources") or []:
            name = src.get("source") or "?"
            flags[name] = flags.get(name, False) or bool(src.get("has_token_data"))
    by_key = dict((g["key"], g) for g in query.group(ep_rows, "source", {}))
    for name, grp in by_key.items():
        flags[name] = flags.get(name, False) or grp["tokens"] > 0
    rows = []
    for name in sorted(flags):
        grp = by_key.get(name) or {}
        rows.append({"source": name, "has_token_data": flags[name], "episodes": grp.get("episodes", 0),
                     "tokens": grp.get("tokens", 0)})
    return rows


def _private(docs):
    return dict((key, sum(query._num((d.get("private") or {}).get(key)) for d in docs)) for key in _PRIVATE)


def _person_section(entry, rows, docs, recent, top):
    totals = query.metrics(rows)
    del totals["people"]
    augment = query.adoption(docs)
    augment.sort(key=lambda a: (-a["calls"], a["kind"], a["name"]))
    newest = sorted(rows, key=lambda r: (r.get("started") or "", r.get("id") or ""), reverse=True)[:recent]
    return {"person": entry["person"], "name": entry.get("name") or "", "role": entry.get("role") or "",
            "teams": entry.get("teams") or [], "totals": totals,
            "work_types": query.group(rows, "work_type", {}), "activities": query.group(rows, "activity", {}),
            "sources": query.group(rows, "source", {}),
            "top_augmentations": [dict((k, a[k]) for k in ("kind", "name", "calls", "sessions"))
                                  for a in augment[:top]],
            "summary_totals": dict((d.get("period"), d.get("totals") or {}) for d in docs),
            "habits": dict((d.get("period"), d.get("habits") or {}) for d in docs),
            "narrative": dict((d.get("period"), d.get("narrative") or {}) for d in docs),
            "recent_episodes": [dict((k, r.get(k)) for k in ("id", "started", "source", "work_type", "activity",
                                                             "objective", "summary")) for r in newest],
            "private": _private(docs)}


def _counts(groups):
    """{key: episodes} from query.group() output."""
    return dict((g["key"], g["episodes"]) for g in groups)


def _person_brief(section):
    """A person's section cut to what an org-wide view needs: no narrative, habits or episodes."""
    brief = dict((k, section[k]) for k in ("person", "name", "role", "teams", "totals", "private"))
    brief["work_types"] = _counts(section["work_types"])
    brief["sources"] = _counts(section["sources"])
    brief["top_augmentations"] = [dict((k, a[k]) for k in ("kind", "name", "calls"))
                                  for a in section["top_augmentations"][:SUMMARY_TOP]]
    return brief


def _team_plan(index, sc):
    """[{team, people, published}] for every team with someone in scope: how to split the writing."""
    teams = {}
    for entry in index["people"]:
        if entry["person"] not in sc[reader.PUBLISHED] and entry["person"] not in sc[reader.MISSING]:
            continue
        for team in entry.get("teams") or ["(no team)"]:
            row = teams.setdefault(team, {"team": team, "people": [], "published": 0})
            row["people"].append(entry["person"])
            row["published"] += entry["person"] in sc[reader.PUBLISHED]
    return [teams[t] for t in sorted(teams)]


def summarize(doc, index, sc):
    """The `--summary` view of an inputs document: the org-wide numbers and one short line per person,
    sized for a team of 100. Per-person detail (narratives, habits, recent episodes) is read per team
    with `report inputs --team T`."""
    out = dict((k, doc[k]) for k in ("schema_version", "generated_at", "synced_at", "org", "period", "filters",
                                     "totals", "usage", "habits", "token_data"))
    cov = doc["coverage"]
    gap_counts = {}
    for gap in cov["gaps"]:
        gap_counts[gap["kind"]] = gap_counts.get(gap["kind"], 0) + 1
    out["view"] = "summary"
    out["coverage"] = dict((k, cov[k]) for k in ("published", "missing", "unreadable", "readers"))
    out["coverage"].update(gap_counts=gap_counts, people_with_gaps=sorted(set(g["person"] for g in cov["gaps"])))
    items = sorted(doc["augmentations"]["items"], key=lambda a: (-a["people"], -a["calls"], a["kind"], a["name"]))
    out["augmentations"] = {"people_total": doc["augmentations"]["people_total"], "items_total": len(items),
                            "items": [dict((k, a[k]) for k in ("kind", "name", "calls", "sessions", "people"))
                                      for a in items[:SUMMARY_ITEMS]]}
    out["people"] = [_person_brief(p) for p in doc["people"]]
    out["teams"] = _team_plan(index, sc)
    return out


def inputs(index, flt, recent=DEFAULT_RECENT, top=DEFAULT_TOP, summary=False):
    """One document with every number the report mode uses. People are always listed by person slug.
    With `summary`, the org-wide view (`summarize`)."""
    for name in ("source", "work_type", "activity"):
        if getattr(flt, name):
            raise UserError("report inputs takes --since or --period, --team and --person only")
    start, end = window(flt)
    months = months_between(start, end)
    sc = query.scope(index, flt)
    ep_rows = query.episode_rows(index, flt, sc)
    cov_rows = query.coverage_rows(index, flt, sc)
    docs = query.summary_docs(index, flt, sc)
    teams = dict((p["person"], sorted(p.get("teams") or [])) for p in index["people"])
    known = dict((p["person"], p) for p in index["people"])
    periods = sorted(set(d.get("period") or "" for d in docs))
    doc = {
        "schema_version": 1, "generated_at": flt.now, "synced_at": index.get("synced_at"), "org": index.get("org"),
        "period": {"start": start, "end": end, "months": months, "since_days": flt.since_days,
                   "period": flt.period},
        "filters": {"team": flt.team, "person": flt.persons},
        "coverage": _coverage(index, sc, cov_rows, ep_rows, months, end),
        "totals": query.metrics(ep_rows),
        "usage": dict(("by_" + by, query.group(ep_rows, by, teams))
                      for by in ("week", "source", "work_type", "activity", "team")),
        "people": [_person_section(known[person], [r for r in ep_rows if r["person"] == person],
                                   [d for d in docs if d["person"] == person], recent, top)
                   for person in sc[reader.PUBLISHED]],
        "augmentations": {"people_total": len(set(d["person"] for d in docs)), "items": query.adoption(docs)},
        "habits": dict((period, query.habit_table(docs, period, sc[reader.PUBLISHED])) for period in periods),
        "token_data": _token_data(ep_rows, docs),
        "private": [dict(_private([d for d in docs if d["person"] == person]), person=person)
                    for person in sc[reader.PUBLISHED]],
    }
    return summarize(doc, index, sc) if summary else doc


# --- save ---

def slug(text):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]", "-", (text or "").lower())).strip("-")


def report_id(doc):
    """`{period_end date}-{slug of title}`."""
    end = doc.get("period_end")
    if not isinstance(end, str) or not re.match(r"^\d{4}-\d{2}-\d{2}", end):
        raise Blocked("report.json needs period_end (YYYY-MM-DD or a full timestamp) to derive its id")
    return "%s-%s" % (end[:10], slug(doc.get("title") if isinstance(doc.get("title"), str) else "") or "report")


def _read_text(path, what):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        raise UserError("%s not found: %s" % (what, path))


def team_md_findings(text, manifest, persons):
    """Lines of a team.md that name a person: a roster name or name part, an email, or a person slug."""
    needles = []
    for entry in manifest.get("roster") or []:
        email = (entry.get("email") or "").strip().lower()
        name = (entry.get("name") or "").strip()
        if email:
            needles.append(("email", re.compile(re.escape(email), re.I)))
            persons = set(persons) | set([paths.person_slug(email)])
        if name:
            needles.append(("name", re.compile(r"(?<!\w)%s(?!\w)" % re.escape(name), re.I)))
            for part in name.split():
                if len(part) >= 2 and part != name:
                    needles.append(("name", re.compile(r"(?<!\w)%s(?!\w)" % re.escape(part))))
    for person in sorted(p for p in persons if p):
        needles.append(("person", re.compile(r"(?<![a-z0-9-])%s(?![a-z0-9-])" % re.escape(person), re.I)))
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for rule, pattern in needles:
            match = pattern.search(line)
            if match:
                found.append({"line": number, "rule": rule, "match": match.group(0)})
    return found


def load_dir(folder, cfg):
    """Read DIR/report.json and DIR/report.md, fill id, generated_at and generated_by, and validate."""
    raw = _read_text(os.path.join(folder, "report.json"), "report.json")
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise UserError("report.json is not valid JSON: %s" % exc)
    if not isinstance(doc, dict):
        raise Blocked("report.json must hold a JSON object")
    markdown = _read_text(os.path.join(folder, "report.md"), "report.md")
    if not markdown.strip():
        raise Blocked("report.md is empty")
    doc.setdefault("schema_version", 1)
    if not doc.get("generated_at"):
        doc["generated_at"] = jsonio.now_iso()
    if not doc.get("generated_by"):
        doc["generated_by"] = config_mod.person(cfg)
    if not doc.get("id"):
        doc["id"] = report_id(doc)
    try:
        schema.check(doc, "report")
        layout.report_dir(doc["id"])
    except ValueError as exc:
        raise Blocked(str(exc))
    return doc, markdown


SMALL_TEAM = 4


def check_team_size(doc, allow_small_team=False):
    """The unencrypted team.md needs enough people behind it that nobody can be picked out.

    Returns how many people published data in the report's period. Raises Blocked under SMALL_TEAM
    unless the reader accepts that with --allow-small-team."""
    published = len(set((doc.get("coverage") or {}).get("published") or []))
    if published < SMALL_TEAM and not allow_small_team:
        raise Blocked(
            "team.md is stored unencrypted, and only %d %s published data in this report's period. With fewer "
            "than %d, counts such as \"1 of %d\" point at individuals even when no name appears, so anyone who "
            "can clone the vault could tell who is who. Save the report without --team-md, or, if the people "
            "concerned accept that, add --allow-small-team."
            % (published, "person has" if published == 1 else "people have", SMALL_TEAM, max(published, 1)))
    return published


def save(folder, team_md=False, allow_small_team=False):
    """Encrypt and store DIR/report.json and DIR/report.md (and DIR/team.md in clear). Returns a result dict."""
    cfg = config_mod.load()
    config_mod.identity(cfg)
    folder = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        raise UserError("not a folder: %s" % folder)
    doc, markdown = load_dir(folder, cfg)
    page = reporthtml.render_report(reporthtml.team_doc(reader.load_index(), doc))
    team_text = _read_text(os.path.join(folder, "team.md"), "team.md") if team_md else None
    published = check_team_size(doc, allow_small_team) if team_md else None
    small = bool(team_md and published < SMALL_TEAM)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        manifest = reader.load_manifest(vault)
        if team_text is not None:
            found = team_md_findings(team_text, manifest, vault.list(layout.PEOPLE_DIR))
            if found:
                raise Blocked("team.md names people; it is stored unencrypted and must not. Findings:\n"
                              + "\n".join("  line %d: %s %r" % (f["line"], f["rule"], f["match"])
                                          for f in found))
        replaced = vault.exists(layout.report_json(doc["id"])) or vault.exists(
            layout.clear(layout.report_json(doc["id"])))
        changed = [store.write_shared_record(vault, cfg, layout.report_json(doc["id"]),
                                             jsonio.dumps_json(doc).encode("utf-8")),
                   store.write_shared_record(vault, cfg, layout.report_md(doc["id"]), markdown.encode("utf-8")),
                   store.write_shared_record(vault, cfg, layout.report_html(doc["id"]), page.encode("utf-8"))]
        written = list(changed)
        team_rel = layout.report_team_md(doc["id"])
        if team_text is not None:
            vault.write(team_rel, team_text.encode("utf-8"))
            written.append(team_rel)
        else:
            vault.remove(team_rel)
        # Stage both forms of every file so a form that was replaced is removed from the repository too.
        changed = sorted(set([layout.clear(c) for c in changed] + [layout.encrypted(c) for c in changed]
                             + [team_rel]))
        changed.append(audit.append(vault, "report.save", doc["id"],
                                    dict({"people": len(doc.get("people") or []), "team_md": team_text is not None},
                                         **({"small_team_accepted": True} if small else {}))))
        vault.commit("feat: report %s" % doc["id"], changed)
        state.update(written=written, replaced=replaced)

    try:
        step()
    except Conflict:
        step()
    return {"id": doc["id"], "title": doc.get("title"), "generated_at": doc["generated_at"],
            "generated_by": doc["generated_by"], "written": state["written"], "replaced": state["replaced"],
            "team_md": team_text is not None, "small_team_accepted": small,
            "recipients": len(store.shared_recipients(vault, cfg))}


# --- reading saved reports from the cache ---

def listing():
    rows = []
    for rid in reader.report_ids():
        found = reader.read_report(rid)
        doc = found["report"] if isinstance(found["report"], dict) else {}
        rows.append({"id": rid, "title": doc.get("title"), "focus": doc.get("focus"),
                     "period_start": doc.get("period_start"), "period_end": doc.get("period_end"),
                     "generated_at": doc.get("generated_at"), "generated_by": doc.get("generated_by"),
                     "people": len(doc.get("people") or []), "team_md": found["team_markdown"] is not None})
    return rows
