"""auto enable | disable | status | tick | run | notice | log: set it up once, then the data keeps flowing."""

import json
import sys

import output
from errors import UserError

TRIGGER_HELP = "who is calling: a harness name, `schedule` or `manual` (recorded in the log)"
# Which stdout a harness's hook expects (docs/HOOKS.md). Everything else gets a plain line or nothing.
SYSTEM_MESSAGE = ("claude", "codex", "gemini", "qwen")
ADDITIONAL_CONTEXT = ("copilot",)
SILENT_JSON = ("cursor", "antigravity")


def _trigger_of(rest):
    if "--trigger" in rest:
        index = rest.index("--trigger")
        if index + 1 < len(rest):
            return rest[index + 1]
    return "manual"


def _hook_stdout(trigger, line=""):
    """What a hook of this harness should print: its own JSON shape, a plain line, or nothing."""
    if trigger in SYSTEM_MESSAGE:
        return json.dumps({"systemMessage": line}) if line else ("{}" if trigger in ("gemini", "qwen") else "")
    if trigger in ADDITIONAL_CONTEXT:
        return json.dumps({"additionalContext": line} if line else {})
    if trigger in SILENT_JSON:
        return "{}"
    return line


def _say(text):
    if text:
        sys.stdout.write(text + "\n")


def _notice(trigger):
    import auto  # noqa: PLC0415
    if auto.inside_own_run():
        _say(_hook_stdout(trigger))
        return 0
    shown = trigger not in SILENT_JSON
    _say(_hook_stdout(trigger, auto.notice_line(consume=shown) if shown else ""))
    return 0


def fast(verb, rest):
    """The hook entry points, reached before the full parser is built (see agentscan.py)."""
    known = ("--trigger", "--detach", "--quiet")
    if any(arg.startswith("-") and arg not in known for arg in rest):
        return None
    trigger = _trigger_of(rest)
    if verb == "notice":
        return _notice(trigger)
    import auto  # noqa: PLC0415
    auto.detach(trigger)
    if "--quiet" not in rest:
        _say(_hook_stdout(trigger))
    return 0


# ---------------------------------------------------------------- lines for people

def _change_lines(changes, dry_run):
    lines = []
    verbs = {"create": "create", "update": "change", "delete": "delete", "unchanged": "leave as it is",
             "refused": "NOT change"}
    for change in changes:
        verb = verbs.get(change["action"], change["action"])
        lines.append("  %s: %s %s" % (change["harness"], ("would " if dry_run else "") + verb
                                      if change["action"] in ("create", "update", "delete") else verb,
                                      change["path"]))
        for entry in change["entries"]:
            lines.append("      %s: %s" % (entry["event"], entry["command"]))
        if change.get("backup"):
            lines.append("      the file as it was: %s" % change["backup"])
        if change.get("note"):
            lines += ["      " + row for row in change["note"].splitlines()]
    return lines or ["  none of the coding agents with a hook mechanism is installed on this machine"]


def _schedule_lines(found, dry_run):
    if found.get("error"):
        return ["  not installed: %s" % found["error"]]
    if "entry" not in found:
        return ["  removed (%s)" % found.get("target") if found.get("removed") else "  none was installed"]
    lines = ["  %s %s (%s), every hour at minute %02d:" % (
        ("would write" if dry_run else "wrote") if found.get("changed") else "already in",
        found["target"], found["mechanism"], found["minute"])]
    lines += ["      " + row for row in found["entry"].rstrip("\n").splitlines()]
    if found.get("replaces_weekly_collect"):
        lines.append("      this replaces the weekly collect that was installed; the tick collects too")
    return lines


def enable(args):
    import auto  # noqa: PLC0415
    result = auto.enable(args.share, args.analyze, args.harness, dry_run=args.dry_run)
    does = ["collect"] + (["analyze"] if result["analyze"] else []) + (["share"] if result["share"] else [])
    lines = ["Dry run. Nothing was written. Automatic mode would do: %s." % ", ".join(does) if args.dry_run
             else "Automatic mode is on: %s." % ", ".join(does), "", "What that means:"]
    lines += ["  " + row for row in result["explain"]]
    if result["analyze"]:
        lines.append("  Coding agent for the background analysis: %s" % (
            result["harness_used"] or "none found. " + result["harness_note"]))
    lines += ["", "Hooks in your coding agents (user level):"] + _change_lines(result["changes"], args.dry_run)
    lines += ["", "Hourly fallback:"] + _schedule_lines(result["schedule"], args.dry_run)
    output.emit(args, result, lines)
    return 0


def disable(args):
    import auto  # noqa: PLC0415
    result = auto.disable()
    lines = ["Automatic mode is off." if result["was_enabled"] else "Automatic mode was already off.",
             "Hooks removed:"] + (_change_lines(result["changes"], False) if result["changes"] else ["  none"])
    lines += ["Hourly fallback:"] + _schedule_lines(result["schedule"], False) + [result["note"]]
    output.emit(args, result, lines)
    return 0


def _last(label, record):
    if not record:
        return "%s: never" % label
    reason = " (%s)" % record["reason"] if record.get("reason") else ""
    return "%s: %s, %s%s" % (label, record.get("at"), record.get("status"), reason)


def status(args):
    import auto  # noqa: PLC0415
    result = auto.status()
    if not result["enabled"]:
        lines = ["Automatic mode is off. Turn it on with: agentscan.py auto enable"]
    else:
        does = ["collect"] + (["analyze"] if result["analyze"] else []) + (["share"] if result["share"] else [])
        lines = ["Automatic mode is on since %s: %s." % (result["consented_at"], ", ".join(does))]
        if result["analyze"]:
            lines.append("Coding agent for the background analysis: %s" % (
                result["harness_used"] or "none. " + result["harness_note"]))
    lines.append("Coding agents:")
    for row in result["harnesses"]:
        if row["state"] == "absent":
            continue
        said = {"hooked": "hooked (%s)" % ", ".join(row["events"]), "present": "installed, not hooked"}.get(
            row["state"], row["state"])
        note = row["note"]
        lines.append("  %s: %s%s" % (row["label"], said, ". " + note[0].upper() + note[1:] if note else ""))
    fallback = result["schedule"]
    lines.append("Hourly fallback: %s" % ("installed (%s)" % fallback.get("mechanism") if fallback.get("installed")
                                          else "not installed" + (": " + fallback["error"] if fallback.get("error")
                                                                  else "")))
    tick = result["last_tick"]
    lines.append("Last tick: %s%s" % ("%s (trigger %s)" % (tick.get("at"), tick.get("trigger")) if tick else "never",
                                     "; one is running now" if result["tick_running"] else ""))
    lines += [_last("Last collect", result["last_collect"]), _last("Last analysis", result["last_analysis"]),
              _last("Last publish", result["last_publish"])]
    if result["notices"]:
        lines.append("Needs you:")
        lines += ["  " + row["message"] for row in result["notices"] if not row.get("once")] or ["  nothing"]
        lines += ["For you to know: " + row["message"] for row in result["notices"]
                  if row["kind"] == "readers-changed"]
    lines += ["Waiting for: %s" % result["waiting_for"], "Log: %s" % result["log"]]
    output.emit(args, result, lines)
    return 0


def _tick(args, force):
    import auto  # noqa: PLC0415
    if getattr(args, "detach", False):
        started = auto.detach(args.trigger)
        if args.json:
            output.emit(args, started)
        elif not args.quiet:
            _say(_hook_stdout(args.trigger))
        return 0
    result = auto.tick(args.trigger, force=force)
    if args.quiet and not args.json:
        return 0
    if not result["ran"]:
        lines = ["Nothing done: %s." % result["reason"]]
    else:
        lines = ["%s: %s%s" % (name, step["status"], " (%s)" % step["reason"] if step.get("reason") else "")
                 for name, step in result["steps"].items()]
        lines += ["Needs you: " + row["message"] for row in result["notices"] if not row.get("once")]
        lines += ["For you to know: " + row["message"] for row in result["notices"]
                  if row["kind"] == "readers-changed"]
    output.emit(args, result, lines)
    return 0


def tick(args):
    return _tick(args, force=False)


def run(args):
    return _tick(args, force=True)


def notice(args):
    return _notice(args.trigger)


def log(args):
    import auto  # noqa: PLC0415
    import shareview  # noqa: PLC0415
    if args.lines < 0:
        raise UserError("--lines must be 0 or more")
    result = {"log": auto.paths.auto_log_file(), "lines": auto.log_tail(args.lines),
              "publishes": auto.publishes(args.publishes)}
    lines = list(result["lines"]) or ["The log is empty: no tick has run yet."]
    if args.publishes:
        lines += ["", "Automatic publishes (most recent last):"]
        for row in result["publishes"]:
            lines.append("%s: sent %d file(s) to %s%s" % (
                row.get("at"), row.get("files_written", 0), ", ".join(row.get("readers") or []) or "no readers",
                "; every file re-encrypted to changed keys" if row.get("reencrypted_all") else ""))
            lines += shareview.changes_lines(row.get("changes") or {"nothing": True}, "  ")
        if not result["publishes"]:
            lines.append("  none yet")
    output.emit(args, result, lines)
    return 0


def register(sub):
    import headless  # noqa: PLC0415
    parser = sub.add_parser("auto", help="automatic mode: collect, analyze and share without being asked each time")
    inner = parser.add_subparsers(dest="auto_command")
    p_enable = inner.add_parser("enable", help="install the hooks and the hourly fallback, and record your consent")
    p_enable.add_argument("--share", metavar="on|off",
                          help="publish automatically, with no per-publish yes (default off)")
    p_enable.add_argument("--analyze", metavar="on|off",
                          help="analyze new sessions by running your coding agent in the background (default on)")
    p_enable.add_argument("--harness", metavar="NAME",
                          help="which coding agent does the background analysis: %s (default: the first one "
                               "installed)" % ", ".join(headless.NAMES))
    p_enable.add_argument("--dry-run", dest="dry_run", action="store_true",
                          help="print every file that would change, with the exact entries, and change nothing")
    output.add_json_flag(p_enable)
    p_enable.set_defaults(func=enable)
    p_disable = inner.add_parser("disable", help="remove every hook and the hourly entry, and withdraw consent")
    output.add_json_flag(p_disable)
    p_disable.set_defaults(func=disable)
    p_status = inner.add_parser("status", help="what is installed, what last ran, what is waiting")
    output.add_json_flag(p_status)
    p_status.set_defaults(func=status)
    for name, func, text in (("tick", tick, "do whatever is due (what the hooks and the hourly entry run)"),
                             ("run", run, "a tick now, ignoring the minimum interval between ticks")):
        p_tick = inner.add_parser(name, help=text)
        p_tick.add_argument("--trigger", default="manual", metavar="NAME", help=TRIGGER_HELP)
        p_tick.add_argument("--quiet", action="store_true", help="print nothing (the log still gets its lines)")
        if name == "tick":
            p_tick.add_argument("--detach", action="store_true",
                                help="start the tick in the background and return at once (what hooks use)")
        output.add_json_flag(p_tick)
        p_tick.set_defaults(func=func)
    p_notice = inner.add_parser("notice", help="one line when automatic mode needs you, otherwise nothing")
    p_notice.add_argument("--trigger", default="manual", metavar="NAME", help=TRIGGER_HELP)
    p_notice.set_defaults(func=notice)
    p_log = inner.add_parser("log", help="the last lines of the automatic log, and what each publish sent")
    p_log.add_argument("--lines", type=int, default=40, metavar="N", help="how many log lines (default 40)")
    p_log.add_argument("--publishes", type=int, default=0, metavar="N",
                       help="also show what the last N automatic publishes sent")
    output.add_json_flag(p_log)
    p_log.set_defaults(func=log)
    output.add_json_flag(parser)
    parser.set_defaults(func=status)
