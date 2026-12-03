"""Deterministic questions over the reader cache. Nothing here reads the vault or orders people by a number.

Lists of people are sorted by person slug, episodes by date, usage groups by their key.
"""

import datetime
import re
import statistics

import jsonio
import paths
import reader
import teams as team_names
from errors import UserError
from vault import layout

WHATS = ("people", "coverage", "episodes", "usage", "summaries", "augmentations", "habits")
BYS = ("week", "month", "person", "source", "work_type", "activity", "team")
METRICS = ("episodes", "sessions", "tool_calls", "tokens", "active_minutes", "people")
NO_TEAM = "(no team)"
DEFAULT_LIMIT = 200
_TS = "%Y-%m-%dT%H:%M:%SZ"
_EPISODE_ONLY = ("source", "work_type", "activity")


class Filters(object):
    """What a query is restricted to. `now` is fixed once so every part of one command agrees."""

    def __init__(self, since=None, period=None, persons=None, team=None, source=None, work_type=None,
                 activity=None, now=None):
        if since and period:
            raise UserError("use --since or --period, not both")
        self.now = now or jsonio.now_iso()
        self.since_days = parse_since(since) if since else None
        if period and not re.match(r"^\d{4}-\d{2}$", period):
            raise UserError("--period must be YYYY-MM, got: %s" % period)
        self.period = period or None
        self.persons = sorted(set(paths.person_slug(p) for p in persons or [] if paths.person_slug(p)))
        self.team = team_names.stored(team) or None
        self.source = source or None
        self.work_type = work_type or None
        self.activity = activity or None
        self.cutoff = None
        if self.since_days is not None:
            start = datetime.datetime.strptime(self.now, _TS) - datetime.timedelta(days=self.since_days)
            self.cutoff = start.strftime(_TS)

    @classmethod
    def from_args(cls, args):
        return cls(since=getattr(args, "since", None), period=getattr(args, "period", None),
                   persons=getattr(args, "person", None), team=getattr(args, "team", None),
                   source=getattr(args, "source", None), work_type=getattr(args, "work_type", None),
                   activity=getattr(args, "activity", None))

    def describe(self):
        return {"since_days": self.since_days, "cutoff": self.cutoff, "period": self.period,
                "person": self.persons, "team": self.team, "source": self.source,
                "work_type": self.work_type, "activity": self.activity}

    def wants_period(self, period):
        """True when a summary period (YYYY-MM) falls inside the window."""
        if self.period:
            return period == self.period
        if self.cutoff:
            return self.cutoff[:7] <= period <= self.now[:7]
        return True

    def reject_episode_filters(self, what, names=_EPISODE_ONLY):
        for name in names:
            if getattr(self, name):
                raise UserError("--%s does not apply to `%s`" % (name.replace("_", "-"), what))


def parse_since(text):
    match = re.match(r"^(\d+)d?$", (text or "").strip())
    if not match:
        raise UserError("--since takes a number of days such as 30d, got: %s" % text)
    return int(match.group(1))


def add_filter_flags(parser, episode_filters=True):
    parser.add_argument("--since", metavar="Nd", help="last N days (episode start, coverage end)")
    parser.add_argument("--period", metavar="YYYY-MM", help="one calendar month")
    parser.add_argument("--person", action="append", metavar="P", help="person slug or email; repeatable")
    parser.add_argument("--team", metavar="T", help="only people on this team")
    if episode_filters:
        parser.add_argument("--source", metavar="S")
        parser.add_argument("--work-type", dest="work_type", metavar="LABEL")
        parser.add_argument("--activity", metavar="A")


# --- people ---

def scope(index, flt):
    """The people a query covers, by state: `published`, `unreadable`, `missing` and `readers` (people
    who are in readers.json and have published nothing). Each list is sorted by person slug."""
    known = dict((p["person"], p) for p in index["people"])
    for person in flt.persons:
        if person not in known:
            raise UserError("no person %s in the reader cache (see: agentscan.py query people)" % person)
    chosen = []
    for person in sorted(known):
        entry = known[person]
        if flt.persons and person not in flt.persons:
            continue
        if flt.team and flt.team not in team_names.stored_list(entry.get("teams")):
            continue
        chosen.append(entry)
    return reader.by_state(chosen)


def people(index, flt):
    flt.reject_episode_filters("query people")
    sc = scope(index, flt)
    wanted = set(person for listed in sc.values() for person in listed)
    rows = [dict((k, p.get(k)) for k in ("person", "name", "email", "role", "teams", "state", "periods",
                                         "last_published"))
            for p in sorted(index["people"], key=lambda p: p["person"]) if p["person"] in wanted]
    return {"people": rows, "counts": dict((name, len(listed)) for name, listed in sc.items())}


def _teams_of(index):
    return dict((p["person"], sorted(p.get("teams") or [])) for p in index["people"])


# --- rows ---

def episode_rows(index, flt, sc=None):
    """Every cached `ok` episode that passes the filters, oldest first."""
    sc = sc or scope(index, flt)
    rows = []
    for person in sc[reader.PUBLISHED]:
        for row in reader.person_rows(person, layout.REL_EPISODES_DIR):
            started = row.get("started") or ""
            if row.get("sensitivity", "ok") != "ok":
                continue
            if flt.cutoff and not flt.cutoff <= started <= flt.now:
                continue
            if flt.period and started[:7] != flt.period:
                continue
            if flt.source and row.get("source") != flt.source:
                continue
            if flt.work_type and row.get("work_type") != flt.work_type:
                continue
            if flt.activity and row.get("activity") != flt.activity:
                continue
            rows.append(dict(row, person=person))
    rows.sort(key=lambda r: (r.get("started") or "", r["person"], r.get("id") or ""))
    return rows


def coverage_rows(index, flt, sc=None):
    sc = sc or scope(index, flt)
    rows = []
    for person in sc[reader.PUBLISHED]:
        for row in reader.person_rows(person, layout.REL_COVERAGE_DIR):
            start, end = row.get("captured_start") or "", row.get("captured_end") or ""
            if flt.cutoff and end < flt.cutoff:
                continue
            if flt.period and not start[:7] <= flt.period <= end[:7]:
                continue
            if flt.source and row.get("source") != flt.source:
                continue
            rows.append(dict(row, person=person))
    rows.sort(key=lambda r: (r["person"], r.get("source") or "", r.get("captured_start") or "",
                             r.get("scanned_at") or ""))
    return rows


def summary_docs(index, flt, sc=None):
    sc = sc or scope(index, flt)
    docs = []
    for person in sc[reader.PUBLISHED]:
        for doc in reader.person_summaries(person):
            if flt.wants_period(doc.get("period") or ""):
                docs.append(dict(doc, person=person))
    docs.sort(key=lambda d: (d["person"], d.get("period") or ""))
    return docs


# --- usage ---

def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def metrics(rows):
    return {"episodes": len(rows),
            "sessions": len(set((r["person"], r.get("thread")) for r in rows)),
            "tool_calls": sum(_num(r.get("tool_calls")) for r in rows),
            "tokens": sum(_num(r.get("tokens")) for r in rows),
            "active_minutes": sum(_num(r.get("active_minutes")) for r in rows),
            "people": len(set(r["person"] for r in rows))}


def week_of(timestamp):
    """The Monday (YYYY-MM-DD) of the week a timestamp falls in."""
    day = datetime.date(int(timestamp[:4]), int(timestamp[5:7]), int(timestamp[8:10]))
    return (day - datetime.timedelta(days=day.weekday())).isoformat()


def _keys(row, by, teams):
    if by == "week":
        return [week_of(row["started"])] if re.match(r"^\d{4}-\d{2}-\d{2}", row.get("started") or "") else ["?"]
    if by == "month":
        return [(row.get("started") or "?")[:7]]
    if by == "person":
        return [row["person"]]
    if by == "team":
        return teams.get(row["person"]) or [NO_TEAM]
    return [row.get(by) or "?"]


def group(rows, by, teams):
    """Usage metrics per group, sorted by the group key. A person on two teams counts in both teams."""
    if by not in BYS:
        raise UserError("--by must be one of: %s" % ", ".join(BYS))
    buckets = {}
    for row in rows:
        for key in _keys(row, by, teams):
            buckets.setdefault(key, []).append(row)
    return [dict(metrics(buckets[key]), key=key) for key in sorted(buckets)]


def usage(index, flt, by=None):
    sc = scope(index, flt)
    rows = episode_rows(index, flt, sc)
    return {"by": by, "groups": group(rows, by, _teams_of(index)) if by else [], "totals": metrics(rows),
            "scope": sc, "filters": flt.describe()}


# --- the other queries ---

def coverage(index, flt):
    flt.reject_episode_filters("query coverage", ("work_type", "activity"))
    sc = scope(index, flt)
    return {"coverage": coverage_rows(index, flt, sc), "scope": sc, "filters": flt.describe()}


def episodes(index, flt, limit=DEFAULT_LIMIT, fields=None):
    """The most recent `limit` episodes, newest first."""
    if limit is None or limit < 0:
        raise UserError("--limit must be 0 or more")
    sc = scope(index, flt)
    rows = episode_rows(index, flt, sc)
    rows.sort(key=lambda r: (r["person"], r.get("id") or ""))
    rows.sort(key=lambda r: r.get("started") or "", reverse=True)
    total = len(rows)
    rows = rows[:limit]
    if fields:
        known = set(schema_fields())
        for name in fields:
            if name not in known:
                raise UserError("unknown episode field: %s (fields: %s)" % (name, ", ".join(sorted(known))))
        rows = [dict((name, row.get(name)) for name in fields) for row in rows]
    return {"episodes": rows, "total": total, "returned": len(rows), "truncated": len(rows) < total,
            "scope": sc, "filters": flt.describe()}


def schema_fields():
    import schema  # noqa: PLC0415
    return sorted(schema.load("episode").get("properties") or {})


def summaries(index, flt):
    flt.reject_episode_filters("query summaries")
    sc = scope(index, flt)
    return {"summaries": summary_docs(index, flt, sc), "scope": sc, "filters": flt.describe()}


def adoption(docs):
    """Skills, MCP servers and agents across summaries: calls, sessions and who uses each. Sorted by kind, name."""
    found = {}
    for doc in docs:
        for item in doc.get("augmentations") or []:
            key = (item.get("kind") or "?", item.get("name") or "?")
            entry = found.setdefault(key, {"kind": key[0], "name": key[1], "calls": 0, "sessions": 0,
                                           "people_list": set()})
            entry["calls"] += _num(item.get("calls"))
            entry["sessions"] += _num(item.get("sessions"))
            entry["people_list"].add(doc["person"])
    rows = []
    for key in sorted(found):
        entry = found[key]
        entry["people_list"] = sorted(entry["people_list"])
        entry["people"] = len(entry["people_list"])
        rows.append(entry)
    return rows


def augmentations(index, flt):
    flt.reject_episode_filters("query augmentations")
    sc = scope(index, flt)
    docs = summary_docs(index, flt, sc)
    return {"augmentations": adoption(docs), "people_total": len(set(d["person"] for d in docs)),
            "periods": sorted(set(d.get("period") or "" for d in docs)), "scope": sc, "filters": flt.describe()}


def habit_table(docs, period, published):
    """One period's habits per person (sorted by person) and the median of each numeric habit."""
    chosen = [d for d in docs if d.get("period") == period]
    names = sorted(set(name for d in chosen for name in (d.get("habits") or {})))
    rows = [{"person": d["person"], "habits": dict((n, (d.get("habits") or {}).get(n)) for n in names)}
            for d in chosen]
    medians, counted = {}, {}
    for name in names:
        values = [r["habits"][name] for r in rows
                  if isinstance(r["habits"][name], (int, float)) and not isinstance(r["habits"][name], bool)]
        counted[name] = len(values)
        medians[name] = round(statistics.median(values), 4) if values else None
    have = set(r["person"] for r in rows)
    return {"period": period, "habits": names, "people": rows, "medians": medians, "counted": counted,
            "without_summary": [p for p in published if p not in have]}


def habits(index, flt):
    """Habits for --period, or for the latest period in the window that anyone has a summary for."""
    flt.reject_episode_filters("query habits")
    sc = scope(index, flt)
    docs = summary_docs(index, flt, sc)
    periods = sorted(set(d.get("period") or "" for d in docs))
    period = flt.period or (periods[-1] if periods else None)
    table = habit_table(docs, period, sc[reader.PUBLISHED])
    table.update({"periods_available": periods, "scope": sc, "filters": flt.describe()})
    return table


# --- plain-text tables ---

def table(rows, columns):
    """A compact text table as a list of lines. `columns` is a list of keys or (key, heading) pairs."""
    cols = [(c, c) if isinstance(c, str) else c for c in columns]

    def cell(value):
        if value is None:
            return "-"
        if isinstance(value, (list, tuple)):
            return ",".join(str(v) for v in value) or "-"
        if isinstance(value, float):
            return ("%.2f" % value).rstrip("0").rstrip(".")
        return str(value)

    body = [[cell(row.get(key)) for key, _ in cols] for row in rows]
    widths = [max([len(head)] + [len(line[i]) for line in body]) for i, (_, head) in enumerate(cols)]
    lines = ["  ".join(head.ljust(widths[i]) for i, (_, head) in enumerate(cols)).rstrip()]
    lines += ["  ".join(value.ljust(widths[i]) for i, value in enumerate(line)).rstrip() for line in body]
    return lines if body else lines + ["(nothing)"]


def scope_lines(sc):
    lines = []
    if sc[reader.UNREADABLE]:
        lines.append("Not readable with your key: %s" % ", ".join(sc[reader.UNREADABLE]))
    if sc[reader.MISSING]:
        lines.append("Nothing published: %s" % ", ".join(sc[reader.MISSING]))
    if sc.get(reader.READERS):
        lines.append("Readers (read only, nothing to publish): %s" % ", ".join(sc[reader.READERS]))
    return lines
