"""dashboard build: one static HTML file over the reader cache. No network, no ranking."""

import dashboard
import output
import reader


def build(args):
    index = reader.load_index()
    result = dashboard.build(index, since=args.since, period=args.period, team=args.team, out=args.out,
                             max_episodes=args.max_episodes)
    window, people = result["window"], result["people"]
    lines = ["Wrote %s (%d bytes)" % (result["path"], result["bytes"]),
             "Window %s to %s%s%s" % (window["start"], window["end"],
                                      " (everything published so far)" if window["all_published"] else "",
                                      ", team %s" % result["team"] if result["team"] else ""),
             "Published %d, nothing published %d, not readable %d, readers who do not publish %d; %d episodes"
             % (len(people["published"]), len(people["missing"]), len(people["unreadable"]),
                len(people["readers"]), result["episodes_total"])]
    if result["episodes_truncated"]:
        lines.append("The episode list holds the most recent %d of %d." % (result["episodes_embedded"],
                                                                         result["episodes_total"]))
    if not result["inside_reader_cache"]:
        lines.append("This path is outside the reader cache, so `sync` will not remove it. Delete it yourself.")
    lines.append("WARNING: " + result["warning"])
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("dashboard", help="reader: a static HTML dashboard over the decrypted cache")
    inner = parser.add_subparsers(dest="dashboard_command")
    p_build = inner.add_parser("build", help="write one self-contained HTML file (run sync first)")
    p_build.add_argument("--since", metavar="Nd", help="last N days (default: everything published so far)")
    p_build.add_argument("--period", metavar="YYYY-MM", help="one calendar month")
    p_build.add_argument("--team", metavar="T", help="only people on this team")
    p_build.add_argument("--out", metavar="PATH", help="where to write (default: dashboard.html in the reader cache)")
    p_build.add_argument("--max-episodes", dest="max_episodes", type=int, default=dashboard.DEFAULT_MAX_EPISODES,
                         help="most recent episodes to embed (default %d)" % dashboard.DEFAULT_MAX_EPISODES)
    output.add_json_flag(p_build)
    p_build.set_defaults(func=build)
    parser.set_defaults(func=lambda args: parser.print_help() or 0)
