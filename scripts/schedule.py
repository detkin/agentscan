"""The one scheduled job, in launchd (macOS) or the user's crontab (Linux). It has two forms:

- the weekly collect (`schedule install`): it only collects. It never analyzes (that needs an
  agent), and it never publishes (that needs the person to read the plaintext and say yes). After
  collecting it writes local/pending.json so the next interactive session can say there is new data.
- the hourly tick (`auto enable`): when the person has turned automatic mode on, the same entry
  runs `auto tick` every hour instead. It is the fallback trigger for tools without a lifecycle
  hook and for a hook that did not fire. What a tick may do is decided in scripts/auto.py.

There is only ever one entry: installing one form replaces the other.

Every touch of the operating system goes through the small functions in the "OS layer" section,
so tests replace them and never reach a real crontab or launchd.
"""

import datetime
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys

import jsonio
import paths
from errors import UserError

LABEL = "io.agentscan.collect"
PLIST_NAME = LABEL + ".plist"
CRON_MARK = "# agentscan:weekly-collect (managed by `agentscan.py schedule`; edit with that command)"
CRON_MARK_AUTO = "# agentscan:auto-tick (managed by `agentscan.py auto`; change it with that command)"
WEEKLY = "weekly-collect"
AUTO = "auto-tick"
AUTO_MINUTE = 7   # minute of every hour the tick runs at; off the hour, when many other jobs fire
WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")  # index = cron and launchd weekday number
WEEKDAY_NAMES = {"sun": "Sunday", "mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
                 "fri": "Friday", "sat": "Saturday"}
DEFAULT_WEEKDAY = "mon"
DEFAULT_HOUR = 9
DEFAULT_DAYS = 8
LAUNCHD = "launchd"
CRON = "cron"
RULE = ("The schedule only collects. Analysis happens when you next run the analyze mode, "
        "and nothing is published without your explicit yes.")
AUTO_RULE = ("Automatic mode is on: this entry runs `auto tick` every hour. A tick collects, and analyzes and "
             "publishes only as far as you turned those on with `auto enable`. See: agentscan.py auto status")


# --- OS layer (tests replace these) ---

def platform_name():
    return sys.platform


def interpreter():
    """Absolute path of the Python running now; the scheduled job uses the same one."""
    return os.path.abspath(sys.executable)


def cli_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentscan.py")


def launch_agents_dir():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents")


def user_id():
    return os.getuid()


def launchctl(*args):
    """Run launchctl. Returns (exit code, combined output)."""
    try:
        done = subprocess.run(("launchctl",) + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)
    return done.returncode, (done.stdout or "").strip()


def have_crontab():
    """True when the `crontab` command is on PATH."""
    return bool(shutil.which("crontab"))


NO_CRONTAB = "the `crontab` command is not installed"


def read_crontab():
    """The user's crontab as text; "" when they have none."""
    if not have_crontab():
        raise UserError("the `crontab` command is not installed; install cron, or schedule this by hand: %s"
                        % by_hand())
    done = subprocess.run(["crontab", "-l"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if done.returncode != 0:
        if "no crontab" in (done.stderr or "").lower():
            return ""
        raise UserError("could not read your crontab: %s" % ((done.stderr or "").strip() or "crontab -l failed"))
    return done.stdout or ""


def write_crontab(text):
    done = subprocess.run(["crontab", "-"], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if done.returncode != 0:
        raise UserError("could not write your crontab: %s" % ((done.stderr or "").strip() or "crontab - failed"))


# --- what gets scheduled ---

def mechanism():
    """`launchd`, `cron`, or None on a platform this command cannot schedule on."""
    name = platform_name()
    if name == "darwin":
        return LAUNCHD
    if name.startswith("linux"):
        return CRON
    return None


def log_file():
    return paths.local("schedule.log")


def pending_file():
    return paths.local("pending.json")


def state_file():
    return paths.local("schedule.json")


def command(days=DEFAULT_DAYS):
    """The argument list the scheduled job runs."""
    return [interpreter(), cli_path(), "schedule", "run", "--days", str(days)]


def auto_command():
    """The argument list of the hourly tick."""
    return [interpreter(), cli_path(), "auto", "tick", "--trigger", "schedule", "--quiet"]


def auto_log_file():
    return paths.auto_log_file()


def by_hand(days=DEFAULT_DAYS):
    return " ".join(shlex.quote(part) for part in command(days))


def check_options(weekday, hour, days):
    weekday = (weekday or DEFAULT_WEEKDAY).strip().lower()[:3]
    if weekday not in WEEKDAYS:
        raise UserError("--weekday must be one of: mon, tue, wed, thu, fri, sat, sun")
    if hour is None:
        hour = DEFAULT_HOUR
    if not 0 <= hour <= 23:
        raise UserError("--hour must be between 0 and 23")
    if days is None:
        days = DEFAULT_DAYS
    if days < 1:
        raise UserError("--days must be 1 or more")
    return weekday, hour, days


def _days_of(argv):
    try:
        return int(argv[argv.index("--days") + 1])
    except (ValueError, IndexError):
        return None


# --- launchd ---

def plist_path():
    return os.path.join(launch_agents_dir(), PLIST_NAME)


def plist_document(weekday, hour, days, home=None):
    doc = {"Label": LABEL, "ProgramArguments": command(days),
           "StartCalendarInterval": {"Weekday": WEEKDAYS.index(weekday), "Hour": hour, "Minute": 0},
           "StandardOutPath": log_file(), "StandardErrorPath": log_file(), "RunAtLoad": False,
           "ProcessType": "Background"}
    if home:
        doc["EnvironmentVariables"] = {"AGENTSCAN_HOME": home}
    return doc


def auto_plist_text(home=None):
    doc = {"Label": LABEL, "ProgramArguments": auto_command(), "StartCalendarInterval": {"Minute": AUTO_MINUTE},
           "StandardOutPath": auto_log_file(), "StandardErrorPath": auto_log_file(), "RunAtLoad": False,
           "ProcessType": "Background"}
    if home:
        doc["EnvironmentVariables"] = {"AGENTSCAN_HOME": home}
    return plistlib.dumps(doc, sort_keys=True).decode("utf-8")


def plist_text(weekday, hour, days, home=None):
    return plistlib.dumps(plist_document(weekday, hour, days, home), sort_keys=True).decode("utf-8")


def _domain():
    return "gui/%d" % user_id()


def _launchd_loaded():
    code, _ = launchctl("print", "%s/%s" % (_domain(), LABEL))
    return code == 0


def _launchd_install(text):
    path = plist_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    launchctl("bootout", "%s/%s" % (_domain(), LABEL))  # replace a loaded job; failing when none is loaded is fine
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
    code, out = launchctl("bootstrap", _domain(), path)
    if code != 0:
        raise UserError("wrote %s but launchd did not load it (launchctl bootstrap %s: %s). "
                        "The job will not run until it is loaded. Try: launchctl bootstrap %s %s  "
                        "or remove it with: agentscan.py schedule remove"
                        % (path, _domain(), out or "exit %d" % code, _domain(), shlex.quote(path)))


def _launchd_status():
    path = plist_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as handle:
            doc = plistlib.load(handle)
    except Exception as exc:  # noqa: BLE001  (plistlib raises several unrelated types on a damaged file)
        raise UserError("%s is not a readable plist (%s); run: agentscan.py schedule remove" % (path, exc))
    when = doc.get("StartCalendarInterval") or {}
    argv = [str(a) for a in doc.get("ProgramArguments") or []]
    day = when.get("Weekday")
    return {"kind": _kind_of(argv), "minute": when.get("Minute"),
            "weekday": WEEKDAYS[day % 7] if isinstance(day, int) else None, "hour": when.get("Hour"),
            "days": _days_of(argv), "command": argv,
            "agentscan_home": (doc.get("EnvironmentVariables") or {}).get("AGENTSCAN_HOME"),
            "loaded": _launchd_loaded()}


def _launchd_remove():
    path = plist_path()
    present = os.path.isfile(path)
    code, out = launchctl("bootout", "%s/%s" % (_domain(), LABEL))
    if present:
        os.remove(path)
    if present and code != 0 and _launchd_loaded():
        raise UserError("removed %s but launchd still has the job loaded (launchctl bootout: %s). "
                        "Try: launchctl bootout %s/%s" % (path, out or "exit %d" % code, _domain(), LABEL))
    return present


# --- cron ---

def _cron_quote(text):
    """Shell-quote, then escape `%`, which cron would otherwise turn into a newline."""
    return shlex.quote(text).replace("%", "\\%")


def cron_line(weekday, hour, days, home=None):
    parts = []
    if home:
        parts.append("AGENTSCAN_HOME=" + _cron_quote(home))
    parts += [_cron_quote(part) for part in command(days)]
    return "0 %d * * %d %s >> %s 2>&1 %s" % (hour, WEEKDAYS.index(weekday), " ".join(parts),
                                            _cron_quote(log_file()), CRON_MARK)


def auto_cron_line(home=None):
    parts = []
    if home:
        parts.append("AGENTSCAN_HOME=" + _cron_quote(home))
    parts += [_cron_quote(part) for part in auto_command()]
    return "%d * * * * %s >> %s 2>&1 %s" % (AUTO_MINUTE, " ".join(parts), _cron_quote(auto_log_file()),
                                           CRON_MARK_AUTO)


def _mark_of(line):
    for mark in (CRON_MARK, CRON_MARK_AUTO):
        if line.rstrip().endswith(mark):
            return mark
    return None


def _is_ours(line):
    return _mark_of(line) is not None


def _kind_of(argv):
    """Which of the two forms a command line is."""
    return AUTO if "auto" in argv and "tick" in argv else WEEKLY


def crontab_with(existing, line):
    """`existing` with our marked line replaced by `line` (or removed when `line` is None).
    Every other line is kept exactly as it was."""
    kept = [row for row in existing.splitlines() if not _is_ours(row)]
    if line is not None:
        kept.append(line)
    return "\n".join(kept) + "\n" if kept else ""


def _cron_status():
    mine = [row for row in read_crontab().splitlines() if _is_ours(row)]
    if not mine:
        return None
    line = mine[-1]
    mark = _mark_of(line)
    body = line[:line.rindex(mark)].strip()
    match = re.match(r"^(\d+)\s+(\d+|\*)\s+\S+\s+\S+\s+(\d+|\*)\s+(.*)$", body)
    if not match:
        return {"kind": AUTO if mark == CRON_MARK_AUTO else WEEKLY, "minute": None, "weekday": None, "hour": None,
                "days": None, "command": [], "agentscan_home": None, "line": line}
    try:
        argv = shlex.split(match.group(4).split(" >> ")[0].replace("\\%", "%"))
    except ValueError:
        argv = []
    home = None
    if argv and argv[0].startswith("AGENTSCAN_HOME="):
        home = argv.pop(0)[len("AGENTSCAN_HOME="):]
    return {"kind": AUTO if mark == CRON_MARK_AUTO else WEEKLY, "minute": int(match.group(1)),
            "weekday": WEEKDAYS[int(match.group(3)) % 7] if match.group(3) != "*" else None,
            "hour": int(match.group(2)) if match.group(2) != "*" else None, "days": _days_of(argv),
            "command": argv, "agentscan_home": home, "line": line}


# --- install, remove, status ---

def unsupported():
    return UserError(
        "scheduling is built for macOS (launchd) and Linux (cron) only; this platform is `%s`. "
        "To schedule it by hand, have your system's scheduler run this once a week: %s   "
        "(set AGENTSCAN_HOME for it if you use a non-default data root)" % (platform_name(), by_hand()))


def _automatic_mode_on():
    import config  # noqa: PLC0415
    try:
        return bool(config.auto().get("enabled"))
    except UserError:
        return False


def require_stable():
    """The scheduled entry records the absolute path of the script: refuse one inside a plugin cache."""
    import apppaths  # noqa: PLC0415
    reason = apppaths.unstable_reason(cli_path())
    if reason:
        raise UserError("%s, so a scheduled job that recorded it would break. Install agentscan at a fixed "
                        "place first (%s), then run this from there: agentscan schedule install"
                        % (reason, apppaths.INSTALL_ONE_LINER))


def install_auto(dry_run=False):
    """Make the scheduled entry the hourly `auto tick`, replacing a weekly collect if there is one.
    Raises UserError where this command cannot schedule (another platform, no crontab)."""
    require_stable()
    kind = mechanism()
    by_hand_hourly = " ".join(shlex.quote(part) for part in auto_command())
    if kind is None:
        raise UserError("the hourly fallback is built for macOS (launchd) and Linux (cron) only; this platform "
                        "is `%s`. To add it by hand, have your system's scheduler run this once an hour: %s"
                        % (platform_name(), by_hand_hourly))
    if kind == CRON and not have_crontab():
        raise UserError("%s. Install cron and run `agentscan.py auto enable` again, or have another scheduler "
                        "run this once an hour: %s" % (NO_CRONTAB, by_hand_hourly))
    home = paths.home() if os.environ.get("AGENTSCAN_HOME") else None
    result = {"installed": not dry_run, "dry_run": bool(dry_run), "platform": platform_name(), "mechanism": kind,
              "kind": AUTO, "minute": AUTO_MINUTE, "command": auto_command(), "agentscan_home": home,
              "log": auto_log_file(), "rule": AUTO_RULE, "replaces_weekly_collect": False, "changed": False}
    if kind == LAUNCHD:
        entry = auto_plist_text(home)
        before = _launchd_status()
        result.update(target=plist_path(), entry=entry,
                      replaces_weekly_collect=bool(before and before.get("kind") == WEEKLY))
        current = None
        if os.path.isfile(plist_path()):
            with open(plist_path(), "r", encoding="utf-8", errors="replace") as handle:
                current = handle.read()
        result["changed"] = current != entry
        if not dry_run and (result["changed"] or not _launchd_loaded()):
            os.makedirs(os.path.dirname(auto_log_file()), exist_ok=True)
            _launchd_install(entry)
    else:
        entry = auto_cron_line(home)
        existing = read_crontab()
        updated = crontab_with(existing, entry)
        result.update(target="crontab", entry=entry, changed=updated != existing,
                      replaces_weekly_collect=any(_mark_of(row) == CRON_MARK for row in existing.splitlines()))
        if not dry_run and updated != existing:
            os.makedirs(os.path.dirname(auto_log_file()), exist_ok=True)
            write_crontab(updated)
    return result


def remove_auto():
    """Remove the scheduled entry when it is the hourly tick. A weekly collect is left alone."""
    kind = mechanism()
    if kind is None:
        return {"removed": False, "mechanism": None, "target": None}
    if kind == LAUNCHD:
        found = _launchd_status()
        if not found or found.get("kind") != AUTO:
            return {"removed": False, "mechanism": kind, "target": plist_path()}
        return {"removed": _launchd_remove(), "mechanism": kind, "target": plist_path()}
    existing = read_crontab()
    kept = [row for row in existing.splitlines() if _mark_of(row) != CRON_MARK_AUTO]
    removed = len(kept) != len(existing.splitlines())
    if removed:
        write_crontab("\n".join(kept) + "\n" if kept else "")
    return {"removed": removed, "mechanism": kind, "target": "crontab"}


def install(weekday=None, hour=None, days=None, dry_run=False):
    weekday, hour, days = check_options(weekday, hour, days)
    require_stable()
    kind = mechanism()
    if kind is None:
        raise unsupported()
    if _automatic_mode_on():
        raise UserError("automatic mode is on, so the scheduled entry runs `auto tick` every hour, which also "
                        "collects. There is one entry, and a weekly collect would replace it. To go back to the "
                        "weekly collect, turn automatic mode off first: agentscan.py auto disable")
    # Only a data root the person chose is written into the entry; the value itself comes from
    # paths.home(), so it is absolute and has passed the not-inside-the-repository check.
    home = paths.home() if os.environ.get("AGENTSCAN_HOME") else None
    result = {"installed": not dry_run, "dry_run": bool(dry_run), "platform": platform_name(), "mechanism": kind,
              "weekday": weekday, "hour": hour, "days": days, "command": command(days), "agentscan_home": home,
              "log": log_file(), "pending": pending_file(), "rule": RULE}
    if kind == LAUNCHD:
        entry = plist_text(weekday, hour, days, home)
        result.update(target=plist_path(), entry=entry)
        if not dry_run:
            os.makedirs(os.path.dirname(log_file()), exist_ok=True)
            _launchd_install(entry)
    else:
        entry = cron_line(weekday, hour, days, home)
        result.update(target="crontab", entry=entry)
        if not dry_run:
            existing = read_crontab()
            os.makedirs(os.path.dirname(log_file()), exist_ok=True)
            updated = crontab_with(existing, entry)
            if updated != existing:
                write_crontab(updated)
    return result


def remove():
    kind = mechanism()
    if kind is None:
        raise unsupported()
    if kind == LAUNCHD:
        return {"removed": _launchd_remove(), "mechanism": kind, "target": plist_path()}
    existing = read_crontab()
    updated = crontab_with(existing, None)
    removed = any(_is_ours(row) for row in existing.splitlines())
    if removed:
        write_crontab(updated)
    return {"removed": removed, "mechanism": kind, "target": "crontab"}


def _read_optional(path):
    try:
        doc = jsonio.read_json(path)
    except (FileNotFoundError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def pending():
    return _read_optional(pending_file())


def unavailable():
    """Why nothing can be scheduled on this machine, "" when something can: another platform, or
    Linux without the `crontab` command."""
    kind = mechanism()
    if kind is None:
        return "scheduling is built for macOS (launchd) and Linux (cron) only; this platform is `%s`" % platform_name()
    if kind == CRON and not have_crontab():
        return NO_CRONTAB + "; install cron to schedule on this machine"
    return ""


def status():
    kind = mechanism()
    reason = unavailable()
    if reason:
        kind = None                  # no mechanism that works here, whatever the platform would use
    found = None
    if kind == LAUNCHD:
        found = _launchd_status()
    elif kind == CRON:
        found = _cron_status()
    result = {"installed": found is not None, "supported": kind is not None, "platform": platform_name(),
              "mechanism": kind, "unsupported_reason": reason, "schedule": found,
              "target": plist_path() if kind == LAUNCHD else ("crontab" if kind == CRON else None),
              "log": auto_log_file() if found and found.get("kind") == AUTO else log_file(),
              "last_run": (_read_optional(state_file()) or {}).get("last_run"),
              "pending": pending(), "rule": AUTO_RULE if found and found.get("kind") == AUTO else RULE}
    return result


# --- the scheduled run ---

def _today_local():
    return datetime.date.today().isoformat()


def run(days=DEFAULT_DAYS, collect=None):
    """Collect, then record the run and leave pending.json. Returns (result, ok). Never publishes."""
    if days < 1:
        raise UserError("--days must be 1 or more")
    if collect is None:
        from collect import run as collector  # noqa: PLC0415
        collect = collector.collect
    at = jsonio.now_iso()
    try:
        summary = collect(days, None)
    except Exception as exc:  # noqa: BLE001  (an unattended job must record why it failed, whatever it was)
        last = {"at": at, "ok": False, "days": days, "error": "%s: %s" % (type(exc).__name__, exc)}
        jsonio.write_json(state_file(), {"schema_version": 1, "last_run": last})
        return last, False
    last = record_pending(summary, days, at)
    jsonio.write_json(state_file(), {"schema_version": 1, "last_run": last})
    return dict(last, pending=pending_file()), True


def record_pending(summary, days, at):
    """Write local/pending.json from a collector summary: collected, not yet analyzed. Counts and names
    only. Returns the run record (`last_run`)."""
    counts = dict((key, summary.get(key, 0)) for key in ("sessions", "human_sessions", "automated_sessions",
                                                         "prompts", "threads_written", "secrets_redacted"))
    sources = dict((name, row.get("sessions", 0)) for name, row in sorted((summary.get("sources") or {}).items()))
    notes = [str(note) for note in summary.get("notes") or []]
    last = dict(counts, at=at, ok=True, days=days, sources=sources, notes=notes)
    before = pending() or {}
    doc = dict(counts, schema_version=1, date=_today_local(), collected_at=at, days=days,
               captured_start=summary.get("captured_start"), captured_end=summary.get("captured_end"),
               sources=sources, notes=notes, first_collected_at=before.get("first_collected_at") or at,
               runs=int(before.get("runs") or 0) + 1)
    jsonio.write_json(pending_file(), doc)
    return last


def ack():
    """Clear pending.json once the person has dealt with the new data."""
    try:
        os.remove(pending_file())
        return True
    except FileNotFoundError:
        return False
