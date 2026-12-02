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


def _work_types():
    """The labels the analysis must use: the vault's shared list when it has one. Read from the copy of
    the vault already on this machine; no network."""
    try:
        import config  # noqa: PLC0415
        import share  # noqa: PLC0415
        from errors import UserError  # noqa: PLC0415
        try:
            labels = share.manifest_work_types(config.load())
        except UserError:
            labels = []
    except Exception:  # noqa: BLE001  (batches must work before anything is configured)
        labels = []
    return {"work_types": labels, "work_types_from": "vault" if labels else "starter-list"}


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
    summary.update(_work_types())
    if args.json:
        print(json.dumps(summary, indent=1, sort_keys=True, ensure_ascii=False))
        return 0
    print("Wrote %d batch file(s) covering %d human session(s) and %d prompts, under %s" % (
        summary["batches"], summary["sessions"], summary["prompts"], summary["batches_dir"]))
    if summary["work_types"]:
        print('Work types set by the vault (use exactly these, plus "Other"): %s' % ", ".join(summary["work_types"]))
    if not summary["sessions"]:
        print("No human threads to batch. Run collect first.", file=sys.stderr)
    return 0
