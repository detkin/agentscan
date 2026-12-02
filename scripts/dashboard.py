"""Build the reader's static dashboard: one self-contained HTML file over the decrypted cache.

Every number comes from `report.inputs` and `query.episodes`; nothing here counts from files.
The page makes no network request: CSS, JS and data are inline, and a Content-Security-Policy
meta tag forbids everything else. The file holds decrypted content, so it is as sensitive as
the reader cache it is written into by default.
"""

import datetime
import html
import json
import os

import jsonio
import paths
import query
import report
from errors import UserError

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(REPO, "templates", "dashboard.html")
DEFAULT_NAME = "dashboard.html"
DEFAULT_MAX_EPISODES = 5000
EPISODE_FIELDS = ("id", "person", "source", "work_type", "activity", "started", "objective", "summary",
                  "active_minutes", "prompts", "tool_calls", "tokens")
PERSON_FIELDS = ("person", "name", "role", "teams", "state", "periods", "last_published")
WARNING = ("This file holds decrypted episode text and per-person numbers. It is as sensitive as the reader "
           "cache: do not commit it, attach it, or share it with anyone who is not a reader of this vault.")
_DATA_SLOT = "/*AGENTSCAN_DATA*/"
_TITLE_SLOT = "<!--AGENTSCAN_TITLE-->"
_TS = "%Y-%m-%dT%H:%M:%SZ"


def tool_version():
    import errors  # noqa: PLC0415
    found = getattr(errors, "VERSION", None)
    if not found:
        import agentscan  # noqa: PLC0415
        found = agentscan.VERSION
    return found


def default_path():
    return paths.reader_cache(DEFAULT_NAME)


def _inside(child, parent):
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def _first_published(index):
    """00:00 on the first day of the earliest month anyone has published, or None."""
    periods = sorted(p for person in index["people"] for p in person.get("periods") or []
                     if isinstance(p, str) and len(p) == 7)
    try:
        return datetime.datetime(int(periods[0][:4]), int(periods[0][5:7]), 1) if periods else None
    except ValueError:
        return None


def filters(index, since=None, period=None, team=None):
    """The window to show. With neither --since nor --period: everything published so far."""
    if since or period:
        return query.Filters(since=since, period=period, team=team), False
    now = jsonio.now_iso()
    first = _first_published(index)
    if first is None:
        return query.Filters(since="30d", team=team, now=now), False
    days = max(1, (datetime.datetime.strptime(now, _TS) - first).days + 1)
    flt = query.Filters(since="%dd" % days, team=team, now=now)
    flt.cutoff = first.strftime(_TS)  # start at the month boundary, not at this time of day N days ago
    return flt, True


def build_data(index, since=None, period=None, team=None, max_episodes=DEFAULT_MAX_EPISODES):
    """The JSON document embedded in the page. People are listed by person slug everywhere."""
    if max_episodes is None or max_episodes < 0:
        raise UserError("--max-episodes must be 0 or more")
    flt, everything = filters(index, since, period, team)
    inputs = report.inputs(index, flt, recent=0, top=0)
    listed = query.episodes(index, flt, limit=max_episodes, fields=list(EPISODE_FIELDS))
    roster = query.people(index, query.Filters(team=team, now=flt.now))
    window = dict(inputs["period"], all_published=everything)
    return {
        "schema_version": 1, "tool_version": tool_version(), "generated_at": inputs["generated_at"],
        "synced_at": inputs["synced_at"], "org": inputs["org"] or "", "window": window, "team": team or None,
        "people": [dict((key, row.get(key)) for key in PERSON_FIELDS) for row in roster["people"]],
        "coverage": inputs["coverage"], "totals": inputs["totals"], "usage": inputs["usage"],
        "augmentations": inputs["augmentations"], "habits": inputs["habits"], "token_data": inputs["token_data"],
        "held_back": inputs["private"],
        "episodes": listed["episodes"], "episodes_total": listed["total"], "episodes_truncated": listed["truncated"],
    }


def embed_json(doc):
    """JSON text that is safe inside a <script> element: no `<`, `>`, `&`, U+2028 or U+2029 survives raw."""
    text = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    for char, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"),
                          (" ", "\\u2029")):
        text = text.replace(char, escaped)
    return text


def render(data):
    try:
        with open(TEMPLATE, "r", encoding="utf-8") as handle:
            template = handle.read()
    except FileNotFoundError:
        raise UserError("the dashboard template is missing: %s" % TEMPLATE)
    if template.count(_DATA_SLOT) != 1 or _TITLE_SLOT not in template:
        raise UserError("the dashboard template is damaged: %s" % TEMPLATE)
    title = html.escape("%s: agentscan dashboard" % data["org"] if data["org"] else "agentscan dashboard", quote=True)
    head, tail = template.split(_DATA_SLOT)
    return head.replace(_TITLE_SLOT, title) + embed_json(data) + tail


def resolve_out(out):
    if not out:
        return default_path()
    path = os.path.abspath(os.path.expanduser(out))
    if os.path.isdir(path):
        path = os.path.join(path, DEFAULT_NAME)
    if _inside(path, REPO):
        raise UserError("refusing to write the dashboard inside the agentscan repository (%s): it holds decrypted "
                        "data and could be committed. Choose a path outside it." % REPO)
    return path


def build(index, since=None, period=None, team=None, out=None, max_episodes=DEFAULT_MAX_EPISODES):
    """Write the dashboard. Returns the result document the command prints."""
    path = resolve_out(out)
    data = build_data(index, since, period, team, max_episodes)
    page = render(data)
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        raise UserError("the folder %s does not exist" % parent)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(page)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    cov = data["coverage"]
    return {"path": path, "bytes": len(page.encode("utf-8")),
            "inside_reader_cache": _inside(path, paths.reader_cache()),
            "generated_at": data["generated_at"], "synced_at": data["synced_at"], "org": data["org"],
            "window": data["window"], "team": data["team"],
            "people": {"published": cov["published"], "missing": cov["missing"], "unreadable": cov["unreadable"],
                       "readers": cov["readers"]},
            "totals": data["totals"], "episodes_embedded": len(data["episodes"]),
            "episodes_total": data["episodes_total"], "episodes_truncated": data["episodes_truncated"],
            "warning": WARNING}
