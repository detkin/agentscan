"""`batches`: (re)write local/batches/NNN.json, the analysis input, from the human threads."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone


def register(sub):
    p = sub.add_parser("batches", help="Rewrite local/batches from the collected human threads")
    p.add_argument("--since", default="", metavar="Nd", help="only threads active in the last N days (e.g. 30d)")
    p.add_argument("--json", action="store_true", help="print one JSON document")
    p.set_defaults(func=run)


def run(args):
    from collect import batches  # noqa: PLC0415
    since = None
    if args.since:
        m = re.match(r"^(\d+)d?$", args.since.strip())
        if not m or int(m.group(1)) < 1:
            print("agentscan: --since takes a number of days, like 30d", file=sys.stderr)
            return 1
        since = datetime.now(timezone.utc) - timedelta(days=int(m.group(1)))
    summary = batches.write_batches(since)
    if args.json:
        print(json.dumps(summary, indent=1, sort_keys=True, ensure_ascii=False))
        return 0
    print("Wrote %d batch file(s) covering %d human session(s) and %d prompts, under %s" % (
        summary["batches"], summary["sessions"], summary["prompts"], summary["batches_dir"]))
    if not summary["sessions"]:
        print("No human threads to batch. Run collect first.", file=sys.stderr)
    return 0
