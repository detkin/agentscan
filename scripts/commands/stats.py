"""`stats --period YYYY-MM`: print the deterministic numbers the private `me` report uses."""

import output


def register(sub):
    p = sub.add_parser("stats", help="Print the numbers behind the private report (no prompt text)")
    p.add_argument("--period", required=True, metavar="YYYY-MM", help="the month to report on")
    output.add_json_flag(p)
    p.set_defaults(func=run)


def run(args):
    import stats  # noqa: PLC0415
    doc = stats.stats(args.period)
    output.emit(args, doc, stats.lines(doc))
    return 0
