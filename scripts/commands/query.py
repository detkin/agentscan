"""query people | coverage | episodes | usage | summaries | augmentations | habits: JSON over the reader cache."""

import output
import query
import reader
from errors import UserError

_EPISODE_COLUMNS = ["started", "person", "source", "work_type", "activity", "tool_calls", "active_minutes",
                    "objective"]


def _fields(text):
    names = [name.strip() for name in (text or "").split(",") if name.strip()]
    return names or None


def run(args):
    index = reader.load_index()
    flt = query.Filters.from_args(args)
    what = args.what
    if what != "usage" and args.by:
        raise UserError("--by only applies to `query usage`")
    if what != "episodes" and (args.limit is not None or args.fields):
        raise UserError("--limit and --fields only apply to `query episodes`")
    if what == "people":
        doc = query.people(index, flt)
        lines = query.table(doc["people"], ["person", "name", "teams", "state", "periods", "last_published"])
    elif what == "coverage":
        doc = query.coverage(index, flt)
        lines = query.table(doc["coverage"], ["person", "source", "captured_start", "captured_end", "sessions",
                                              "automated_sessions"]) + query.scope_lines(doc["scope"])
    elif what == "episodes":
        fields = _fields(args.fields)
        doc = query.episodes(index, flt, query.DEFAULT_LIMIT if args.limit is None else args.limit, fields)
        lines = query.table(doc["episodes"], fields or _EPISODE_COLUMNS)
        lines.append("%d of %d episodes" % (doc["returned"], doc["total"]))
        lines += query.scope_lines(doc["scope"])
    elif what == "usage":
        doc = query.usage(index, flt, args.by)
        rows = doc["groups"] + [dict(doc["totals"], key="total")]
        lines = query.table(rows, [("key", args.by or "all")] + list(query.METRICS))
        lines += query.scope_lines(doc["scope"])
    elif what == "summaries":
        doc = query.summaries(index, flt)
        rows = [dict(d.get("totals") or {}, person=d["person"], period=d.get("period")) for d in doc["summaries"]]
        lines = query.table(rows, ["person", "period", "sessions", "episodes", "prompts", "tool_calls", "tokens",
                                   "active_minutes", "active_days"]) + query.scope_lines(doc["scope"])
    elif what == "augmentations":
        doc = query.augmentations(index, flt)
        lines = query.table(doc["augmentations"], ["kind", "name", "calls", "sessions", "people", "people_list"])
        lines.append("People with a summary in scope: %d" % doc["people_total"])
        lines += query.scope_lines(doc["scope"])
    else:
        doc = query.habits(index, flt)
        rows = [dict(p["habits"], person=p["person"]) for p in doc["people"]]
        rows.append(dict(doc["medians"], person="(median)"))
        lines = ["Period: %s" % (doc["period"] or "-")] + query.table(rows, ["person"] + doc["habits"])
        if doc["without_summary"]:
            lines.append("No summary for this period: %s" % ", ".join(doc["without_summary"]))
        lines += query.scope_lines(doc["scope"])
    output.emit(args, doc, lines)
    return 0


def register(sub):
    parser = sub.add_parser("query", help="reader: questions over the decrypted cache (run sync first)")
    parser.add_argument("what", choices=query.WHATS)
    query.add_filter_flags(parser)
    parser.add_argument("--by", choices=query.BYS, help="usage only: group by this key")
    parser.add_argument("--limit", type=int, help="episodes only: most recent N (default %d)" % query.DEFAULT_LIMIT)
    parser.add_argument("--fields", help="episodes only: comma-separated episode fields to return")
    output.add_json_flag(parser)
    parser.set_defaults(func=run)
