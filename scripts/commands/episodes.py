"""`episodes build`: merge the analysis with the threads into local/episodes.jsonl."""

import re
import sys
from datetime import datetime, timedelta, timezone

import output
from errors import UserError


def register(sub):
    p = sub.add_parser("episodes", help="Build local/episodes.jsonl from the analysis and the threads")
    inner = p.add_subparsers(dest="episodes_command")
    b = inner.add_parser("build", help="Check local/analysis/episodes.jsonl and compute each episode's numbers")
    b.add_argument("--since", default="", metavar="Nd",
                   help="report unanalyzed threads only when active in the last N days (match `batches --since`)")
    output.add_json_flag(b)
    b.set_defaults(func=run_build)
    p.set_defaults(func=lambda args: p.print_help())


def run_build(args):
    import episodes  # noqa: PLC0415
    since = None
    if args.since:
        m = re.match(r"^(\d+)d?$", args.since.strip())
        if not m or int(m.group(1)) < 1:
            raise UserError("--since takes a number of days, like 30d")
        since = datetime.now(timezone.utc) - timedelta(days=int(m.group(1)))
    doc = episodes.build(since)
    problems = doc["problems"]
    if problems:
        if args.json:
            output.emit(args, doc)
        else:
            for p in problems:
                where = "line %d" % p["line"] if p["line"] else "thread %s" % p["thread"]
                print("%s: %s" % (where, p["problem"]), file=sys.stderr)
        print("agentscan: %d problem(s) in %s; nothing was written" % (len(problems), doc["analysis_file"]),
              file=sys.stderr)
        return 1
    if doc["written"]:
        lines = ["Wrote %d episode(s) from %d session(s) to %s (%d ok, %d sensitive)" % (
            doc["episodes"], doc["threads"], doc["episodes_file"], doc["ok"], doc["sensitive"])]
    else:
        lines = ["Nothing was written: %s has no episode lines yet. %s was left as it is. Run the analyze mode "
                 "first." % (doc["analysis_file"], doc["episodes_file"])]
    if doc["unanalyzed"]:
        lines.append("%d session(s) have no analysis yet" % len(doc["unanalyzed"]))
    if doc["partial"]:
        lines.append("%d session(s) are only partly covered by episodes" % len(doc["partial"]))
    output.emit(args, doc, lines)
    return 0
