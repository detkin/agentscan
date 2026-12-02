"""`summary build --period YYYY-MM`: write local/summaries/{period}.json."""

import output
import paths


def register(sub):
    p = sub.add_parser("summary", help="Build the per-period summary from local/episodes.jsonl")
    inner = p.add_subparsers(dest="summary_command")
    b = inner.add_parser("build", help="Write local/summaries/{period}.json")
    b.add_argument("--period", required=True, metavar="YYYY-MM", help="the month to summarize")
    output.add_json_flag(b)
    b.set_defaults(func=run_build)
    p.set_defaults(func=lambda args: p.print_help())


def run_build(args):
    import summary  # noqa: PLC0415
    doc = summary.build(args.period)
    path = paths.summary_file(args.period)
    totals, private = doc["totals"], doc["private"]
    narrative = doc["narrative"]
    result = {"period": doc["period"], "summary_file": path, "totals": totals, "private": private,
              "has_narrative": any(narrative[key] for key in narrative)}
    lines = ["Wrote %s: %d session(s), %d episode(s), %d prompts, %d tool calls over %d day(s)" % (
        path, totals["sessions"], totals["episodes"], totals["prompts"], totals["tool_calls"],
        totals["active_days"])]
    if private["episodes"]:
        lines.append("%d sensitive episode(s) are counted under `private` and described nowhere"
                     % private["episodes"])
    if not result["has_narrative"]:
        lines.append("No narrative file for this period; the narrative lists are empty")
    output.emit(args, result, lines)
    return 0
