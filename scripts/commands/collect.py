"""`collect`: run the collector into the local layer. Prints counts and names, never prompt text."""

import json
import sys


def register(sub):
    p = sub.add_parser("collect", help="Read this machine's coding-agent sessions into local/threads")
    p.add_argument("--days", type=int, default=30, help="how far back to look (default 30)")
    p.add_argument("--sources", default="all", help="all, or a comma list of source ids (see --list-sources)")
    p.add_argument("--list-sources", action="store_true", help="print the supported sources and exit")
    p.add_argument("--json", action="store_true", help="print one JSON document")
    p.set_defaults(func=run)


def _list_sources(as_json):
    from collect.sources import SOURCES, THREAD_SOURCES, present_stores  # noqa: PLC0415
    rows = [{"id": sid, "label": label, "thread_sources": THREAD_SOURCES[sid],
             "present": bool(present_stores(sid))} for sid, label, _fn in SOURCES]
    if as_json:
        print(json.dumps({"sources": rows}, indent=1, sort_keys=True, ensure_ascii=False))
        return 0
    for r in rows:
        print("%-12s %-42s %s" % (r["id"], r["label"], "found on this machine" if r["present"] else "not found"))
    return 0


def run(args):
    from collect import run as collector  # noqa: PLC0415
    if args.list_sources:
        return _list_sources(args.json)
    if args.days < 1:
        print("agentscan: --days must be 1 or more", file=sys.stderr)
        return 1
    try:
        summary = collector.collect(args.days, args.sources)
    except (collector.UnknownSource, ValueError) as exc:
        print("agentscan: %s" % exc, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(summary, indent=1, sort_keys=True, ensure_ascii=False))
        return 0
    for note in summary["notes"]:
        print("note: " + note, file=sys.stderr)
    print("Collected the last %d days (%s to %s)." % (summary["days"], summary["captured_start"],
                                                      summary["captured_end"]))
    if summary["sources"]:
        print("%-18s %8s %6s %10s %8s" % ("source", "sessions", "human", "automated", "prompts"))
        for name, row in summary["sources"].items():
            print("%-18s %8d %6d %10d %8d" % (name, row["sessions"], row["human"], row["automated"],
                                              row["prompts"]))
    print("Sessions: %d (%d human, %d automated). Prompts: %d." % (
        summary["sessions"], summary["human_sessions"], summary["automated_sessions"], summary["prompts"]))
    print("Secrets redacted: %d. Threads written: %d, under %s" % (
        summary["secrets_redacted"], summary["threads_written"], summary["threads_dir"]))
    if not summary["sessions"]:
        print("No sessions found in this window. Try a longer one (--days 90), or --list-sources to see "
              "which tools are supported and which were found.", file=sys.stderr)
    return 0
