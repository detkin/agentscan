"""A weekly local collect, scheduled with launchd (macOS) or the user's crontab (Linux).

The schedule only collects. It never analyzes (that needs an agent), and it never publishes
(that needs the person to read the plaintext and say yes). After collecting it writes
local/pending.json so the next interactive session can say there is new data.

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


def read_crontab():
    """The user's crontab as text; "" when they have none."""
    if not shutil.which("crontab"):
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
    return {"weekday": WEEKDAYS[day % 7] if isinstance(day, int) else None, "hour": when.get("Hour"),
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


def _is_ours(line):
    return line.rstrip().endswith(CRON_MARK)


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
    body = line[:line.rindex(CRON_MARK)].strip()
    match = re.match(r"^(\d+)\s+(\d+)\s+\S+\s+\S+\s+(\d+)\s+(.*)$", body)
    if not match:
        return {"weekday": None, "hour": None, "days": None, "command": [], "agentscan_home": None, "line": line}
    try:
        argv = shlex.split(match.group(4).split(" >> ")[0].replace("\\%", "%"))
    except ValueError:
        argv = []
    home = None
    if argv and argv[0].startswith("AGENTSCAN_HOME="):
        home = argv.pop(0)[len("AGENTSCAN_HOME="):]
    return {"weekday": WEEKDAYS[int(match.group(3)) % 7], "hour": int(match.group(2)), "days": _days_of(argv),
            "command": argv, "agentscan_home": home, "line": line}


# --- install, remove, status ---

def unsupported():
    return UserError(
        "scheduling is built for macOS (launchd) and Linux (cron) only; this platform is `%s`. "
        "To schedule it by hand, have your system's scheduler run this once a week: %s   "
        "(set AGENTSCAN_HOME for it if you use a non-default data root)" % (platform_name(), by_hand()))


def install(weekday=None, hour=None, days=None, dry_run=False):
    weekday, hour, days = check_options(weekday, hour, days)
    kind = mechanism()
    if kind is None:
        raise unsupported()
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


def status():
    kind = mechanism()
    found = None
    if kind == LAUNCHD:
        found = _launchd_status()
    elif kind == CRON:
        try:
            found = _cron_status()
        except UserError:
            if shutil.which("crontab"):
                raise
    result = {"installed": found is not None, "supported": kind is not None, "platform": platform_name(),
              "mechanism": kind, "schedule": found,
              "target": plist_path() if kind == LAUNCHD else ("crontab" if kind == CRON else None),
              "log": log_file(), "last_run": (_read_optional(state_file()) or {}).get("last_run"),
              "pending": pending(), "rule": RULE}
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
    counts = dict((key, summary.get(key, 0)) for key in ("sessions", "human_sessions", "automated_sessions",
                                                         "prompts", "threads_written", "secrets_redacted"))
    sources = dict((name, row.get("sessions", 0)) for name, row in sorted((summary.get("sources") or {}).items()))
    notes = [str(note) for note in summary.get("notes") or []]
    last = dict(counts, at=at, ok=True, days=days, sources=sources, notes=notes)
    jsonio.write_json(state_file(), {"schema_version": 1, "last_run": last})
    before = pending() or {}
    doc = dict(counts, schema_version=1, date=_today_local(), collected_at=at, days=days,
               captured_start=summary.get("captured_start"), captured_end=summary.get("captured_end"),
               sources=sources, notes=notes, first_collected_at=before.get("first_collected_at") or at,
               runs=int(before.get("runs") or 0) + 1)
    jsonio.write_json(pending_file(), doc)
    return dict(last, pending=pending_file()), True


def ack():
    """Clear pending.json once the person has dealt with the new data."""
    try:
        os.remove(pending_file())
        return True
    except FileNotFoundError:
        return False
