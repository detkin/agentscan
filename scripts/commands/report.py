"""report inputs | save | list | show | html | me."""

import calendar
import datetime

import jsonio
import output
import query
import reader
import report
import reporthtml
from errors import UserError


def inputs(args):
    index = reader.load_index()
    flt = query.Filters.from_args(args)
    doc = report.inputs(index, flt, recent=args.recent, top=args.top, summary=args.summary)
    cov, totals = doc["coverage"], doc["totals"]
    gaps = sum(cov["gap_counts"].values()) if args.summary else len(cov["gaps"])
    lines = ["Report inputs %s to %s%s" % (doc["period"]["start"], doc["period"]["end"],
                                            " (summary)" if args.summary else ""),
             "Published %d, missing %d, unreadable %d, readers who do not publish %d; %d gaps"
             % (len(cov["published"]), len(cov["missing"]), len(cov["unreadable"]), len(cov["readers"]), gaps)]
    if args.summary:
        lines += ["  team %-20s %d people, %d published" % (t["team"], len(t["people"]), t["published"])
                  for t in doc["teams"]]
    lines += query.table([totals], list(query.METRICS))
    lines.append("Use --json for the full document.")
    output.emit(args, doc, lines)
    return 0


def save(args):
    result = report.save(args.dir, team_md=args.team_md, allow_small_team=args.allow_small_team)
    lines = ["Saved report %s (%s)" % (result["id"], "replaced" if result["replaced"] else "new")]
    lines += ["  " + rel for rel in result["written"]]
    lines.append("Run `agentscan.py sync` to see it in `report list`.")
    output.emit(args, result, lines)
    return 0


def list_(args):
    index = reader.load_index()
    rows = report.listing()
    doc = {"reports": rows, "unreadable": (index.get("shared") or {}).get("reports_unreadable") or [],
           "team_md_only": reader.team_only_report_ids(), "synced_at": index.get("synced_at")}
    lines = query.table(rows, ["id", "title", "period_start", "period_end", "generated_by", "people"])
    if doc["unreadable"]:
        lines.append("Not readable with your key: %s" % ", ".join(doc["unreadable"]))
    if doc["team_md_only"]:
        lines.append("Team version readable with `report show ID`: %s" % ", ".join(doc["team_md_only"]))
    output.emit(args, doc, lines)
    return 0


def show(args):
    reader.load_index()
    found = reader.read_report(args.id)
    body = found["markdown"] or (found["team_markdown"] or "" if found["report"] is None else "")
    output.emit(args, found, body.rstrip("\n").splitlines() or ["(empty report.md)"])
    return 0


def html(args):
    result = reporthtml.reader_pages()
    lines = ["Wrote %d report page(s) and the index: %s" % (result["reports"], result["index"]), result["warning"]]
    output.emit(args, result, lines)
    return 0


def me_window(period=None, since=None, now=None):
    """(start, end, file name, title) of a private report."""
    now = now or jsonio.now_iso()
    if period and since:
        raise UserError("use --since or --period, not both")
    if period:
        query.Filters(period=period)
        year, month = int(period[:4]), int(period[5:7])
        end = "%s-%02dT23:59:59Z" % (period, calendar.monthrange(year, month)[1])
        title = datetime.date(year, month, 1).strftime("%B %Y")
        return period + "-01T00:00:00Z", min(end, now), period, title
    days = query.parse_since(since or "30d")
    start = (datetime.datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ") - datetime.timedelta(days=days))
    return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now, "last-%dd-%s" % (days, now[:10]), "Last %d days" % days


def me(args):
    start, end, name, title = me_window(args.period, args.since)
    result = reporthtml.me_page(start, end, name, title)
    lines = ["Wrote your private report (%d episodes in %d sessions): %s" % (result["episodes"], result["sessions"],
                                                                         result["path"]),
             "All your private reports: %s" % result["index"]]
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("report", help="reader: report inputs, and storing a finished report")
    inner = parser.add_subparsers(dest="report_command")
    p_inputs = inner.add_parser("inputs", help="every number the report mode needs, as one JSON document")
    query.add_filter_flags(p_inputs, episode_filters=False)
    p_inputs.add_argument("--recent", type=int, default=report.DEFAULT_RECENT,
                          help="recent episodes listed per person (default %d)" % report.DEFAULT_RECENT)
    p_inputs.add_argument("--top", type=int, default=report.DEFAULT_TOP,
                          help="augmentations listed per person (default %d)" % report.DEFAULT_TOP)
    p_inputs.add_argument("--summary", action="store_true",
                          help="the org-wide view for a large team: totals, one short line per person and "
                               "the teams to write per; no narratives, habits or recent episodes")
    output.add_json_flag(p_inputs)
    p_inputs.set_defaults(func=inputs)
    p_save = inner.add_parser("save", help="validate, encrypt and store DIR/report.json and DIR/report.md")
    p_save.add_argument("--dir", required=True)
    p_save.add_argument("--team-md", dest="team_md", action="store_true",
                        help="also store DIR/team.md unencrypted (must not name anyone)")
    p_save.add_argument("--allow-small-team", dest="allow_small_team", action="store_true",
                        help="store team.md even though fewer than %d people published in the period "
                             "(they can then be told apart)" % report.SMALL_TEAM)
    output.add_json_flag(p_save)
    p_save.set_defaults(func=save)
    p_list = inner.add_parser("list", help="reports in the reader cache")
    output.add_json_flag(p_list)
    p_list.set_defaults(func=list_)
    p_show = inner.add_parser("show", help="one report from the reader cache")
    p_show.add_argument("id")
    output.add_json_flag(p_show)
    p_show.set_defaults(func=show)
    p_html = inner.add_parser("html", help="write every cached report's page and the paginated index")
    output.add_json_flag(p_html)
    p_html.set_defaults(func=html)
    p_me = inner.add_parser("me", help="write your private report page from your own analysed data")
    p_me.add_argument("--period", metavar="YYYY-MM", help="one calendar month")
    p_me.add_argument("--since", metavar="Nd", help="last N days (default 30d)")
    output.add_json_flag(p_me)
    p_me.set_defaults(func=me)
    output.add_json_flag(parser)
    parser.set_defaults(func=list_)
