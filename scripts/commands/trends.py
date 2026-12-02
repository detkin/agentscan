"""trends add | list | set-status: trends readers record across periods."""

import output
import query
import trends


def add(args):
    result = trends.add(args.title, args.description, args.category, args.confidence, args.period_start,
                        args.period_end, trends.parse_data(args.data))
    trend = result["trend"]
    output.emit(args, result, "Recorded trend %s (confidence %s): %s" % (trend["id"], trend["confidence"],
                                                                          trend["title"]))
    return 0


def list_(args):
    rows = trends.listing(args.status, args.min_confidence)
    output.emit(args, {"trends": rows},
                query.table(rows, ["id", "status", "confidence", "category", "period_start", "period_end", "title"]))
    return 0


def set_status(args):
    result = trends.set_status(args.id, args.status)
    output.emit(args, result, "Trend %s is now %s" % (result["trend"]["id"], result["trend"]["status"]))
    return 0


def register(sub):
    parser = sub.add_parser("trends", help="reader: recorded trends (encrypted in the vault)")
    inner = parser.add_subparsers(dest="trends_command")
    p_add = inner.add_parser("add", help="record a trend")
    p_add.add_argument("--title", required=True)
    p_add.add_argument("--description", required=True)
    p_add.add_argument("--category", required=True)
    p_add.add_argument("--confidence", type=float, required=True, help="0 to 1")
    p_add.add_argument("--period-start", dest="period_start", required=True, help="YYYY-MM-DD")
    p_add.add_argument("--period-end", dest="period_end", required=True, help="YYYY-MM-DD")
    p_add.add_argument("--data", help="supporting numbers as a JSON object")
    output.add_json_flag(p_add)
    p_add.set_defaults(func=add)
    p_list = inner.add_parser("list", help="current trends")
    p_list.add_argument("--status", choices=trends.STATUSES)
    p_list.add_argument("--min-confidence", dest="min_confidence", type=float)
    output.add_json_flag(p_list)
    p_list.set_defaults(func=list_, status=None, min_confidence=None)
    p_set = inner.add_parser("set-status", help="change a trend's status")
    p_set.add_argument("id")
    p_set.add_argument("status", choices=trends.STATUSES)
    output.add_json_flag(p_set)
    p_set.set_defaults(func=set_status)
    output.add_json_flag(parser)
    parser.set_defaults(func=list_, status=None, min_confidence=None)
