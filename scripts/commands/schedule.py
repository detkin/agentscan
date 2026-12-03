"""schedule install | status | remove | run | ack: a weekly local collect. It never analyzes or publishes."""

import output
import schedule


def _when(found):
    if found and found.get("kind") == schedule.AUTO:
        return "every hour at minute %s, running `auto tick` (automatic mode)" % (
            "%02d" % found["minute"] if isinstance(found.get("minute"), int) else "?")
    if not found or found.get("weekday") is None:
        return "an entry this command could not parse"
    return "%s at %02d:00 local time, collecting the last %s days" % (
        schedule.WEEKDAY_NAMES[found["weekday"]], found["hour"], found.get("days") or "?")


def _pending_lines(doc):
    if not doc:
        return ["Pending: nothing new since you last acknowledged."]
    return ["Pending: collected on %s, %d sessions (%d human, %d automated), %d prompts. Not analyzed or shared yet."
            % (doc.get("date"), doc.get("sessions", 0), doc.get("human_sessions", 0),
               doc.get("automated_sessions", 0), doc.get("prompts", 0))]


def install(args):
    result = schedule.install(args.weekday, args.hour, args.days, dry_run=args.dry_run)
    where = result["target"]
    head = ("Dry run. Nothing was written. This would be %s:" if args.dry_run else "Installed. Wrote this to %s:")
    lines = [head % (("added to your crontab" if args.dry_run else "your crontab")
                     if result["mechanism"] == schedule.CRON else where)]
    lines += result["entry"].rstrip("\n").splitlines()
    lines += ["Runs %s." % _when(result), "Log: %s" % result["log"], schedule.RULE]
    output.emit(args, result, lines)
    return 0


def status(args):
    result = schedule.status()
    if not result["supported"]:
        lines = ["Scheduling is not available on this machine: %s." % result["unsupported_reason"]]
    elif not result["installed"]:
        lines = ["No schedule installed. Install one with: agentscan.py schedule install"]
    else:
        lines = ["Installed (%s, %s): %s." % (result["mechanism"], result["target"], _when(result["schedule"]))]
        if result["schedule"].get("loaded") is False:
            lines.append("launchd has not loaded the job; run: agentscan.py schedule install")
    last = result["last_run"]
    if not last:
        lines.append("Last run: none recorded.")
    elif last.get("ok"):
        lines.append("Last run: %s, %d sessions." % (last["at"], last.get("sessions", 0)))
    else:
        lines.append("Last run: %s failed: %s" % (last["at"], last.get("error")))
    lines += _pending_lines(result["pending"])
    lines.append(result["rule"])
    output.emit(args, result, lines)
    return 0


def remove(args):
    result = schedule.remove()
    output.emit(args, result, "Removed the schedule (%s)." % result["target"] if result["removed"]
                else "No schedule was installed.")
    return 0


def run(args):
    result, ok = schedule.run(args.days)
    if ok:
        line = "%s agentscan schedule run: collected %d sessions over %d days; wrote %s" % (
            result["at"], result["sessions"], result["days"], result["pending"])
    else:
        line = "%s agentscan schedule run: failed: %s" % (result["at"], result["error"])
    output.emit(args, result, line)
    return 0 if ok else 1


def ack(args):
    cleared = schedule.ack()
    output.emit(args, {"cleared": cleared}, "Cleared the pending note." if cleared else "Nothing was pending.")
    return 0


def register(sub):
    parser = sub.add_parser("schedule", help="a weekly local collect (never analyzes, never publishes)")
    inner = parser.add_subparsers(dest="schedule_command")
    p_install = inner.add_parser("install", help="schedule a weekly collect for this user (launchd or cron)")
    p_install.add_argument("--weekday", default=schedule.DEFAULT_WEEKDAY,
                           choices=["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    p_install.add_argument("--hour", type=int, default=schedule.DEFAULT_HOUR, metavar="H",
                           help="hour of the day, local time, 0 to 23 (default %d)" % schedule.DEFAULT_HOUR)
    p_install.add_argument("--days", type=int, default=schedule.DEFAULT_DAYS, metavar="N",
                           help="how far back each run looks (default %d)" % schedule.DEFAULT_DAYS)
    p_install.add_argument("--dry-run", dest="dry_run", action="store_true",
                           help="print what would be written and change nothing")
    output.add_json_flag(p_install)
    p_install.set_defaults(func=install)
    p_status = inner.add_parser("status", help="the installed schedule, the last run and pending data")
    output.add_json_flag(p_status)
    p_status.set_defaults(func=status)
    p_remove = inner.add_parser("remove", help="remove the schedule")
    output.add_json_flag(p_remove)
    p_remove.set_defaults(func=remove)
    p_run = inner.add_parser("run", help="what the schedule runs: collect, then write local/pending.json")
    p_run.add_argument("--days", type=int, default=schedule.DEFAULT_DAYS, metavar="N")
    output.add_json_flag(p_run)
    p_run.set_defaults(func=run)
    p_ack = inner.add_parser("ack", help="clear the pending note once the new data has been dealt with")
    output.add_json_flag(p_ack)
    p_ack.set_defaults(func=ack)
    output.add_json_flag(parser)
    parser.set_defaults(func=status)
