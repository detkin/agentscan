"""Automatic mode: set up once, then the data keeps flowing.

One function does the work, `tick()`: collect, analyze (by running the person's coding agent in the
background), build, and publish. Lifecycle hooks of the coding agents call it after a session, and
an hourly scheduled entry calls it as the fallback. What a tick may do is what the person turned
on with `auto enable`, recorded in config `auto`:

- `enabled`: ticks do anything at all;
- `analyze`: a tick may run their coding agent unattended (it uses their model quota);
- `share`: standing consent. A tick may publish without a per-publish yes.

Safeguards a tick never skips, whatever is turned on: the privacy gate runs before every publish; any
gate finding stops the publish; sensitive episodes never leave. A reader being added does not stop
a publish, and the person is told at their next session start. A rotated scope key signed by the
key before it is accepted with a notice; one that is not signed, or that changed without a new
generation, stops the publish until the person confirms. A stop is written to
local/auto-notice.json and shown at the person's next session start. It is never dropped silently
and there is no flag that bypasses it.

Nothing here prints or logs prompt text: the log and the state file hold counts, names and times.
"""

import contextlib
import datetime
import fcntl
import math
import os
import re
import subprocess

import access
import config
import episodes
import headless
import hooks
import jsonio
import notices as notice_store
import paths
import publish
import schedule
import share
import shareview
import summary
from collect import batches
from collect import run as collector
from collect.core import parse_ts
from errors import Blocked, UserError
from hooks import base as hook_base
from vault import open_vault
from vault.base import Conflict

STATE_VERSION = 1
ACTIVE_MINUTES = 30            # a session with activity this recently is still in progress
NOTICE_AFTER_FAILURES = 3      # consecutive failures before the person is told
BACKOFF_MINUTES = 60           # doubled per consecutive failure
BACKOFF_MAX_MINUTES = 24 * 60
FIRST_COLLECT_DAYS = 30
MAX_COLLECT_DAYS = 30
COLLECT_MARGIN_DAYS = 1
MIN_COLLECT_DAYS = 2
COVERAGE_EVERY_HOURS = 24      # a scan window is recorded (and so published) once a day, not once a tick
NOTICE_ORDER = notice_store.ORDER
ON_OFF = ("on", "off")


# ---------------------------------------------------------------- time (tests replace `now`)

def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _minutes_since(stamp):
    moment = parse_ts(stamp)
    return None if moment is None else (now() - moment).total_seconds() / 60.0


# ---------------------------------------------------------------- state, log, notices

def read_state():
    try:
        doc = jsonio.read_json(paths.auto_state_file())
    except (FileNotFoundError, ValueError):
        doc = None
    doc = doc if isinstance(doc, dict) else {}
    state = {"schema_version": STATE_VERSION}
    for key in ("last_tick", "collect", "analysis", "build", "publish", "hooks"):
        state[key] = doc.get(key) if isinstance(doc.get(key), dict) else {}
    return state


def write_state(state):
    jsonio.write_json(paths.auto_state_file(), state)


def log(message):
    """One line in local/auto.log. Callers pass counts, names and times only."""
    path = paths.auto_log_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write("%s %s\n" % (iso(now()), " ".join(str(message).split())))


def notices():
    return notice_store.read()


def _write_notices(rows):
    notice_store.write(rows)


def set_notice(kind, message, detail=None, once=False):
    """Record something the person has to see. Keeps the time it first appeared."""
    notice_store.put(kind, message, detail, once, since=iso(now()))


def clear_notice(*kinds):
    return notice_store.clear(*kinds)


def notice_line(consume=True):
    """At most one short line for the person, "" when there is nothing. A one-time note is dropped
    once it has been given."""
    return notice_store.line(consume)


def watch_readers():
    """What `auto notice` does before it prints: look at the vault for a change of who can read this
    person's files, whether or not automatic mode is on (access.watch: at most once an hour, a few
    seconds at most, silent when the vault cannot be reached). Never raises: a session start must
    not fail because of it."""
    try:
        if access.watch_due(config.load()):
            access.watch()
    except Exception as exc:  # noqa: BLE001  (a hook that fails would show an error at every session start)
        try:
            log("readers: the session-start look at the vault failed (%s: %s)" % (
                type(exc).__name__, (str(exc).splitlines() or [""])[0]))
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- lock and throttle

@contextlib.contextmanager
def lock():
    """Yield True when this process holds the tick lock, False when another tick has it."""
    path = paths.auto_lock_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle = open(path, "a+")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def tick_running():
    """True while another process holds the tick lock. Creates nothing."""
    if not os.path.exists(paths.auto_lock_file()):
        return False
    with lock() as free:
        return not free


def throttle_left(state, auto):
    """Minutes until the next tick may run, 0 when it may run now."""
    since = _minutes_since((state.get("last_tick") or {}).get("at"))
    if since is None or since < 0:
        return 0
    return max(0, int(math.ceil(float(auto["min_interval_minutes"]) - since)))


def inside_own_run():
    """True in the process tree of the unattended agent: its own hooks must not start another tick."""
    return bool(os.environ.get(headless.CHILD_ENV))


# ---------------------------------------------------------------- step 1: collect

def _collect(auto, state):
    past = state.get("collect") or {}
    last_ok, last_window = parse_ts(past.get("last_ok")), parse_ts(past.get("last_coverage"))
    # A scan window is written when the last one is a day old. It then reaches back to that one, so the
    # windows overlap and every session collected in between falls inside one of them.
    window = last_window is None or (now() - last_window).total_seconds() >= COVERAGE_EVERY_HOURS * 3600
    since = last_window if window else last_ok
    if since is None:
        days = FIRST_COLLECT_DAYS
    else:
        gap = max(0.0, (now() - since).total_seconds()) / 86400.0
        days = min(MAX_COLLECT_DAYS, max(MIN_COLLECT_DAYS, int(math.ceil(gap)) + COLLECT_MARGIN_DAYS))
    at = iso(now())
    try:
        found = collector.collect(days, None, record_coverage=window)
    except Exception as exc:  # noqa: BLE001  (an unattended job records why it failed, whatever it was)
        record = {"at": at, "status": "failed", "days": days, "reason": "%s: %s" % (type(exc).__name__, exc)}
        state["collect"] = dict(state.get("collect") or {}, last=record)
        return record
    record = {"at": at, "status": "ok", "days": days, "sessions": found["sessions"],
              "human_sessions": found["human_sessions"], "automated_sessions": found["automated_sessions"],
              "threads_written": found["threads_written"], "notes": len(found.get("notes") or []),
              "scan_window_recorded": window}
    state["collect"] = {"last_ok": at, "last": record,
                        "last_coverage": at if window else past.get("last_coverage") or ""}
    if not auto["analyze"]:
        schedule.record_pending(found, days, at)     # the session-start reminder still says "not analyzed yet"
    return record


# ---------------------------------------------------------------- step 2: analyze

def _last_activity(thread):
    return parse_ts(thread.get("ended") or thread.get("started"))


def analysis_plan(auto):
    """Whether an unattended analysis is due, and for which sessions. Reads thread metadata only."""
    threads = episodes.load_threads()
    rows, problems = episodes.read_analysis()
    more, by_thread = episodes.check(rows, threads)
    if problems or more:
        return {"due": False, "blocked": True, "waiting": 0, "problems": len(problems) + len(more),
                "reason": "the analysis file has %d problem(s); run the analyze mode to fix it"
                          % (len(problems) + len(more))}
    unanalyzed, partial = episodes.coverage_gaps(threads, by_thread)
    waiting = [dict(row, status="unanalyzed") for row in unanalyzed] + [dict(row, status="partial") for row in partial]
    if not waiting:
        return {"due": False, "waiting": 0, "reason": "no session is waiting for analysis"}
    current = now()
    seen = dict((row["thread"], _last_activity(threads[row["thread"]])) for row in waiting)
    busy = [t for t, last in seen.items()
            if last is not None and last > current - datetime.timedelta(minutes=ACTIVE_MINUTES)]
    if busy:
        return {"due": False, "waiting": len(waiting), "active": len(busy),
                "reason": "%d session(s) had activity in the last %d minutes; a session in progress is not "
                          "analyzed" % (len(busy), ACTIVE_MINUTES)}
    limit = current - datetime.timedelta(hours=float(auto["analyze_max_age_hours"]))
    aged = [t for t, last in seen.items() if last is None or last <= limit]
    if len(waiting) < int(auto["analyze_min_new_sessions"]) and not aged:
        return {"due": False, "waiting": len(waiting),
                "reason": "%d new session(s); analysis starts at %d, or when one is %s hours old"
                          % (len(waiting), int(auto["analyze_min_new_sessions"]), auto["analyze_max_age_hours"])}
    waiting.sort(key=lambda row: (iso(seen[row["thread"]]) if seen[row["thread"]] else "", row["thread"]))
    chosen = waiting[:max(1, int(auto["analyze_max_sessions"]))]
    return {"due": True, "waiting": len(waiting), "threads": chosen, "reason": "%d session(s) to analyze" % len(chosen)}


def _snapshot_analysis():
    """The analysis file and the narratives as they are now:
    {"episodes": bytes or None, "narratives": {period: bytes}}."""
    def read(path):
        try:
            with open(path, "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None
    folder = paths.narrative_dir()
    names = sorted(n for n in os.listdir(folder) if n.endswith(".json")) if os.path.isdir(folder) else []
    return {"episodes": read(paths.analysis_episodes()),
            "narratives": dict((name[:-5], read(paths.narrative_file(name[:-5]))) for name in names)}


def _restore(path, data):
    if data is None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def _rows_by_thread(rows):
    grouped = {}
    for _number, row in rows:
        if isinstance(row, dict):
            grouped.setdefault(str(row.get("thread")), []).append(jsonio.canonical_json(row))
    return dict((thread, sorted(lines)) for thread, lines in grouped.items())


def _judge(before, before_rows, wanted):
    """Check what the agent left behind, and undo it when it cannot be trusted.
    Returns (ok, reason, sessions analyzed, narratives rejected)."""
    threads = episodes.load_threads()
    rows, problems = episodes.read_analysis()
    more, by_thread = episodes.check(rows, threads)
    if problems or more:
        _restore(paths.analysis_episodes(), before["episodes"])
        return False, "the agent's episode lines had %d problem(s); they were discarded" % (
            len(problems) + len(more)), 0, 0
    after_rows = _rows_by_thread(rows)
    # Episodes that were already there and are not in the work order must come back unchanged: a run
    # that rewrote one (it could have turned a sensitive episode into a shareable one) is discarded.
    # Lines for a session that had none before are left alone; the checks above cover them.
    touched = [t for t in before_rows if t not in wanted and before_rows[t] != after_rows.get(t)]
    if touched:
        _restore(paths.analysis_episodes(), before["episodes"])
        return False, ("the agent changed episodes of %d session(s) outside its work order; its work was "
                       "discarded" % len(touched)), 0, 0
    unanalyzed, partial = episodes.coverage_gaps(threads, by_thread)
    left = set(row["thread"] for row in unanalyzed + partial)
    done = len([t for t in wanted if t not in left])
    rejected = 0
    after = _snapshot_analysis()["narratives"]
    for period in sorted(set(after) | set(before["narratives"])):
        if after.get(period) == before["narratives"].get(period):
            continue
        try:
            if period in after:
                summary.check_period(period)
                summary.load_narrative(period)
        except UserError:
            _restore(paths.narrative_file(period), before["narratives"].get(period))
            rejected += 1
    return True, "", done, rejected


def _backoff(failures):
    return min(BACKOFF_MAX_MINUTES, BACKOFF_MINUTES * (2 ** max(0, failures - 1)))


def _analysis_failed(state, record, reason):
    past = state.get("analysis") or {}
    failures = int(past.get("failures") or 0) + 1
    wait = _backoff(failures)
    record.update(status="failed", reason=reason, failures=failures,
                  retry_after=iso(now() + datetime.timedelta(minutes=wait)))
    state["analysis"] = dict(past, last=record, failures=failures, retry_after=record["retry_after"])
    if failures >= NOTICE_AFTER_FAILURES:
        set_notice("analysis", "automatic analysis has failed %d times in a row (%s). Details: agentscan.py auto "
                               "status. Or run the analyze mode yourself." % (failures, reason),
                   {"failures": failures})
    return record


def _analyze(cfg, auto, state):
    at = iso(now())
    record = {"at": at, "status": "skipped", "reason": ""}

    def skipped(reason, **extra):
        record.update(reason=reason, **extra)
        state["analysis"] = dict(state.get("analysis") or {}, last=record)
        return record

    if not auto["analyze"]:
        return skipped("automatic analysis is off")
    try:
        config.person(cfg)
    except UserError:
        return skipped("no identity is set (the setup mode sets it)")
    past = state.get("analysis") or {}
    retry = parse_ts(past.get("retry_after"))
    if retry is not None and now() < retry:
        return skipped("the last run failed; next attempt after %s" % past["retry_after"],
                       failures=int(past.get("failures") or 0))
    plan = analysis_plan(auto)
    if not plan["due"]:
        return skipped(plan["reason"], waiting=plan.get("waiting", 0))
    name, binary = headless.resolve(auto.get("harness") or "")
    if name is None:
        return skipped("no coding agent to run: %s" % binary, waiting=plan["waiting"])

    wanted = set(row["thread"] for row in plan["threads"])
    labels = share.manifest_work_types(cfg)
    written = batches.write_batches(only=wanted)
    os.makedirs(paths.narrative_dir(), exist_ok=True)
    jsonio.write_json(paths.auto_work_file(), {
        "schema_version": 1, "created": at,
        "threads": [{"thread": row["thread"], "source": row["source"], "prompts": row["prompts"],
                     "status": row["status"]} for row in plan["threads"]],
        "batches": written["batches"], "batches_dir": paths.batches_dir(),
        "analysis_file": paths.analysis_episodes(), "narrative_dir": paths.narrative_dir(),
        "work_types": labels, "work_types_from": "vault" if labels else "starter-list",
        "runner": headless.RUNNER, "repository": paths.REPO})
    before = _snapshot_analysis()
    before_rows = _rows_by_thread(episodes.read_analysis()[0])
    log("analysis: running %s on %d session(s), timeout %s min" % (name, len(wanted),
                                                                  auto["analyze_timeout_minutes"]))
    ran = headless.run(name, binary, paths.auto_work_file(), float(auto["analyze_timeout_minutes"]) * 60)
    record.update(harness=name, sessions=len(wanted), seconds=ran["seconds"], timed_out=ran["timed_out"],
                  exit=ran["exit"])
    ok, why, done, rejected = _judge(before, before_rows, wanted)
    record.update(sessions_analyzed=done, narratives_rejected=rejected)
    if ok and done:
        record.update(status="ok", reason="analyzed %d of %d session(s)" % (done, len(wanted)),
                      waiting=plan["waiting"] - done)
        state["analysis"] = {"last_ok": at, "last": record, "failures": 0, "threads": sorted(wanted)}
        clear_notice("analysis")
        return record
    if not ok:
        reason = why
    elif ran["error"]:
        reason = "could not start %s (%s)" % (name, ran["error"])
    elif ran["timed_out"]:
        reason = "%s timed out after %s minutes" % (name, auto["analyze_timeout_minutes"])
    else:
        reason = "%s exited with code %s and analyzed nothing" % (name, ran["exit"])
    return _analysis_failed(state, record, reason)


# ---------------------------------------------------------------- step 3: build

def _build(cfg, state, analyzed):
    at = iso(now())
    record = {"at": at, "status": "skipped", "reason": ""}

    def done(status, reason="", **extra):
        record.update(status=status, reason=reason, **extra)
        state["build"] = dict(state.get("build") or {}, last=record)
        if status == "ok":
            state["build"]["last_ok"] = at
        return record

    try:
        config.person(cfg)
    except UserError:
        return done("skipped", "no identity is set (the setup mode sets it)")
    if not os.path.exists(paths.analysis_episodes()) and not episodes.exists():
        return done("skipped", "nothing has been analyzed yet")
    try:
        built = episodes.build()
        if built["problems"]:
            return done("failed", "the analysis file has %d problem(s); run the analyze mode to fix it"
                        % len(built["problems"]))
        if not built["written"]:
            return done("skipped", "the analysis file has no episode lines yet")
        fresh = set(analyzed or [])
        touched = set(str(e.get("started") or "")[:7] for e in episodes.load() if e.get("thread") in fresh)
        periods = [p for p in built["periods"] if p in touched or not os.path.exists(paths.summary_file(p))]
        for period in periods:
            summary.build(period)
        shared = share.build()
    except UserError as exc:
        return done("failed", str(exc).splitlines()[0])
    return done("ok", episodes=built["episodes"], sensitive_held_back=shared["sensitive_held_back"],
                shared_episodes=shared["episodes"], summaries_built=periods, periods=shared["periods"])


# ---------------------------------------------------------------- step 4: publish

def _remember_publish(result, changed):
    """One line per automatic publish in local/auto-publishes.jsonl: what was sent, for `auto log`."""
    jsonio.append_jsonl(paths.auto_publishes_file(), {
        "at": result["last_published"], "consent": result["consent"], "files_written": result["files_written"],
        "files_removed": result["files_removed"], "reencrypted_all": result["reencrypted_all"],
        "periods": result["periods"], "readers": [r["email"] for r in result["readers"]], "changes": changed})


def _publish_failed(state, record, kind, reason):
    past = state.get("publish") or {}
    failures = int(past.get("failures") or 0) + 1
    record.update(status="failed", reason=reason, failures=failures)
    state["publish"] = dict(past, last=record, failures=failures)
    if kind == "conflict" or failures >= NOTICE_AFTER_FAILURES:
        set_notice(kind, "an automatic publish did not go through (%s). It will be tried again; details: "
                         "agentscan.py auto status" % reason, {"failures": failures})
    return record


def _watch_readers(cfg):
    """A tick with nothing to publish still looks at who can read the person's files, so an added
    reader or a rotated key reaches them at their next session start and not at their next publish."""
    try:
        vault = open_vault(cfg)
        vault.sync()
        access.review(vault, cfg, record=True)
    except (UserError, OSError) as exc:
        log("readers: could not check the vault (%s)" % (str(exc).splitlines() or ["?"])[0])


def _publish(cfg, auto, state, built):
    at = iso(now())
    record = {"at": at, "status": "skipped", "reason": ""}
    past = state.get("publish") or {}

    def done(status, reason, **extra):
        record.update(status=status, reason=reason, **extra)
        state["publish"] = dict(past, last=record)
        return record

    if not auto["share"]:
        return done("skipped", "automatic sharing is off; publishing waits for your yes in the share mode")
    if not (cfg.get("vault") or {}).get("type"):
        return done("skipped", "no vault is configured")
    if built["status"] != "ok":
        _watch_readers(cfg)
        return done("skipped", "nothing was built in this tick")
    since = _minutes_since(past.get("last_ok"))
    every = float(auto.get("publish_every_hours", 24)) * 60
    if since is not None and since < every:
        # Every publish is a commit in a repository the whole team pulls: batch a day's changes into one.
        _watch_readers(cfg)
        return done("skipped", "published %d minutes ago; automatic publishes happen at most every %s hours"
                    % (int(since), auto.get("publish_every_hours", 24)))
    try:
        changed = shareview.changes()
        result = publish.publish(publish.STANDING)
    except publish.ReadersChanged as exc:
        why = [line.strip() for line in str(exc).splitlines()[1:] if line.startswith("  ")]
        set_notice("readers", "automatic sharing is paused: the keys your files are encrypted to changed%s. "
                              "Review (agentscan.py readers list) and confirm (agentscan.py readers confirm); "
                              "nothing is published until you do." % (": " + "; ".join(why[:3]) if why else ""))
        return done("blocked", "the keys your files are encrypted to are not the ones you confirmed")
    except publish.GateFindings as exc:
        counts = publish.rule_counts(exc.findings)
        said = ", ".join("%s %d" % (rule, count) for rule, count in counts.items())
        set_notice("gate", "automatic sharing is paused: the privacy gate found %d problem(s) (%s). Nothing was "
                           "published. See them with: agentscan.py validate"
                   % (sum(counts.values()), said), {"rules": counts})
        return done("blocked", "the privacy gate found %d problem(s): %s" % (sum(counts.values()), said),
                    rules=counts)
    except Blocked as exc:
        return done("blocked", str(exc).splitlines()[0])
    except Conflict:
        return _publish_failed(state, record, "conflict", "the vault changed twice while writing")
    except UserError as exc:
        return _publish_failed(state, record, "publish", str(exc).splitlines()[0])
    clear_notice("readers", "gate", "conflict", "publish")
    record.update(status="ok", committed=result["committed"], files_written=result["files_written"],
                  files_removed=result["files_removed"], reencrypted_all=result["reencrypted_all"],
                  readers=len(result["readers"]), reader_changes=len(result["reader_changes"]),
                  consent=result["consent"],
                  reason="published %d file(s)" % result["files_written"] if result["committed"]
                  else "the vault already holds everything")
    state["publish"] = {"last": record, "failures": 0,
                        "last_ok": result["last_published"] if result["committed"] else past.get("last_ok", "")}
    if result["committed"]:
        _remember_publish(result, changed)
    return record


# ---------------------------------------------------------------- the tick

def tick(trigger="manual", force=False):
    """Do whatever is due. Returns a result document; never raises for something a step can record."""
    cfg = config.load()
    auto = config.auto(cfg)
    if not auto["enabled"]:
        return {"ran": False, "reason": "automatic mode is off (agentscan.py auto enable turns it on)"}
    if inside_own_run():
        return {"ran": False, "reason": "this is agentscan's own unattended analysis run"}
    with lock() as held:
        if not held:
            return {"ran": False, "reason": "another tick is running"}
        state = read_state()
        left = 0 if force else throttle_left(state, auto)
        if left:
            return {"ran": False, "reason": "the last tick was less than %s minutes ago" % auto["min_interval_minutes"],
                    "next_in_minutes": left}
        state["last_tick"] = {"at": iso(now()), "trigger": trigger, "finished": "", "steps": {}}
        write_state(state)
        log("tick: start (trigger %s)" % trigger)
        steps = {}
        for name, run in (("collect", lambda: _collect(auto, state)),
                          ("analyze", lambda: _analyze(cfg, auto, state)),
                          ("build", lambda: _build(cfg, state, (state.get("analysis") or {}).get("threads")
                                                   if steps["analyze"]["status"] == "ok" else None)),
                          ("publish", lambda: _publish(cfg, auto, state, steps["build"]))):
            try:
                steps[name] = run()
            except Exception as exc:  # noqa: BLE001  (record it; the next tick tries again)
                steps[name] = {"at": iso(now()), "status": "failed",
                               "reason": "%s: %s" % (type(exc).__name__, str(exc).splitlines()[0] if str(exc) else "")}
                state[name if name != "analyze" else "analysis"] = dict(
                    state.get(name if name != "analyze" else "analysis") or {}, last=steps[name])
            state["last_tick"]["steps"][name] = steps[name]["status"]
            write_state(state)
            log("%s: %s%s" % (name, steps[name]["status"],
                              " (%s)" % steps[name]["reason"] if steps[name].get("reason") else ""))
        state["last_tick"]["finished"] = iso(now())
        write_state(state)
        log("tick: done")
        return {"ran": True, "trigger": trigger, "at": state["last_tick"]["at"], "steps": steps,
                "notices": notices()}


def detach(trigger="manual"):
    """Start a tick as a detached background process and return at once: what a hook calls.
    Returns {"started": bool, "reason": str}. Checks that cost nothing are done here first."""
    auto = config.auto()
    if not auto["enabled"]:
        return {"started": False, "reason": "automatic mode is off"}
    if inside_own_run():
        return {"started": False, "reason": "this is agentscan's own unattended analysis run"}
    left = throttle_left(read_state(), auto)
    if left:
        return {"started": False, "reason": "throttled", "next_in_minutes": left}
    path = paths.auto_log_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    env = dict(os.environ, AGENTSCAN_HOME=paths.home())
    with open(path, "ab") as sink:
        subprocess.Popen([hook_base.interpreter(), hook_base.cli_path(), "auto", "tick", "--trigger", trigger,
                          "--quiet"], cwd=paths.REPO, env=env, stdin=subprocess.DEVNULL, stdout=sink,
                         stderr=sink, start_new_session=True, close_fds=True)
    return {"started": True, "reason": ""}


# ---------------------------------------------------------------- enable, disable, status

def _on_off(value, flag):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in ON_OFF:
        raise UserError("%s takes on or off" % flag)
    return text == "on"


def _readers_for_consent(cfg):
    """The readers who will be able to open automatic publishes. Raises UserError when sharing cannot
    be turned on yet: no identity, no vault, keys the person has not confirmed, or nobody to encrypt to."""
    config.identity(cfg)
    config.vault_settings(cfg)
    vault = open_vault(cfg)
    vault.sync()
    try:
        found = access.check(vault, cfg)
    except Blocked as exc:
        raise UserError("%s\nAutomatic sharing publishes to whoever holds those keys without asking each time, so "
                        "review them first (agentscan.py readers list), confirm (agentscan.py readers confirm), "
                        "then run this again." % exc)
    nobody = access.no_recipient_error(found, vault)
    if nobody:
        raise UserError(nobody)
    return (found["readers"] if found["encrypt_set"] else []), vault.kind


def explain(share_on, analyze_on, reader_views, harness_name):
    """What turning this on means, in plain words. The setup mode says the same before asking."""
    lines = ["Collects your coding-agent sessions after a session ends and once an hour. Raw sessions stay on "
             "this machine."]
    if analyze_on:
        lines.append("Analyzes new sessions by running your coding agent%s in the background. That uses your "
                     "model quota or tokens without you watching."
                     % (" (%s)" % harness_name if harness_name else ""))
    else:
        lines.append("Does not analyze: new sessions wait until you run the analyze mode.")
    if share_on:
        who = ", ".join("%s <%s>" % (r["name"] or "?", r["email"]) for r in reader_views) or \
            "nobody (a folder vault with no readers stores the files unencrypted)"
        lines += ["Publishes on its own, after the same privacy gate, to: %s." % who,
                  "Nobody reviews each publish. Sensitive sessions are held back by the agent's judgment, with "
                  "\"when unsure, sensitive\"; you are trusting that judgment.",
                  "The vault's owners can add a reader without asking you: a new reader can open everything you "
                  "have published, and you are told at your next session start.",
                  "A gate finding stops publishing. So does a rotated key when the vault's policy asks for your "
                  "confirmation; otherwise you are told who rotated it. A stop waits and is shown to you at your "
                  "next session start.",
                  "Teammates with access to the vault can see that you publish, and when."]
    else:
        lines.append("Does not publish: you still read `share show` and approve each publish.")
    lines.append("Turn it off any time: agentscan.py auto disable. See what was sent: agentscan.py share show, "
                 "agentscan.py auto log.")
    return lines


INSTALLED, UNAVAILABLE, NOT_INSTALLED = "installed", "unavailable", "not-installed"
NO_HOOK_NOTICE = ("Without a session-start hook you see a change of who can read your data at your next `share "
                  "show`, publish, or run of any agentscan mode (its first step runs `auto notice`).")


def _fallback_view(found, dry_run=False):
    """(`installed` or `unavailable`, the reason) for what `schedule.install_auto` returned or raised."""
    if found.get("error"):
        return UNAVAILABLE, found["error"]
    return INSTALLED, ""


def enable_notices_only(dry_run=False):
    """The fourth setup choice: off, but tell me at session start when who can read my data changes.

    Installs the session-start entry (`auto notice`) in every coding agent that can show a hook's
    line, and nothing else: no session-end entry, no hourly job. Nothing is collected, analyzed or
    published; `auto.enabled` stays false. Coming from automatic mode, this turns that off."""
    hook_base.require_stable()
    cfg = config.load()
    auto = config.auto(cfg)
    was = bool(auto["enabled"])
    changes = hooks.install_all(dry_run=dry_run, verbs=(hook_base.NOTICE,))
    hooked = hooks.installed(changes)
    fallback = {"removed": False}
    if was and not dry_run:
        try:
            fallback = schedule.remove_auto()
        except UserError as exc:
            fallback = {"removed": False, "error": str(exc)}
    warnings = []
    if not hooked:
        warnings.append("No session-start hook could be installed: %s. %s" % (
            "none of the coding agents on this machine has a hook mechanism that can show you a line"
            if not [c for c in changes if c["action"] == "refused"] else
            "the config files were left alone (see above)", NO_HOOK_NOTICE))
    explain = ["Installs one session-start entry per coding agent. It runs `agentscan.py auto notice`, which "
               "looks at the vault at most once an hour (a few seconds at most, silent when offline) and prints "
               "one line when who can read your data changed or a key needs your confirmation.",
               "Nothing is collected, analyzed or published, and no hourly job is installed.",
               "Remove it any time: agentscan.py auto disable."]
    result = {"enabled": False, "notices_only": bool(hooked) and not dry_run, "dry_run": bool(dry_run),
              "share": False, "analyze": False, "harness": "", "harness_used": None, "harness_note": "",
              "readers": [], "changes": changes, "hooked": hooked, "schedule": fallback,
              "fallback": NOT_INSTALLED, "fallback_reason": "not part of --notices-only",
              "warnings": warnings, "explain": explain, "consented_at": "", "was_enabled": was}
    if dry_run:
        return result
    cfg["auto"] = dict(auto, enabled=False, share=False, analyze=False, consented_at="",
                       notices_only=bool(hooked))
    config.save(cfg)
    state = read_state()
    made = set((state.get("hooks") or {}).get("created") or [])
    made |= set(c["path"] for c in changes if c["action"] == "create")
    state["hooks"] = {"created": sorted(made)}
    write_state(state)
    if was:
        _write_notices([row for row in notices() if _stays_after_disable(row)])
    log("notices only: session-start hooks in %s%s" % (", ".join(hooked) or "nothing",
                                                       "; automatic mode turned off" if was else ""))
    return result


def _stays_after_disable(row):
    """News about who can read stays when automatic mode goes: the one-time note, and a
    confirmation the session-start look at the vault asked for."""
    return row["kind"] == notice_store.READERS_CHANGED or (
        row["kind"] == notice_store.READERS_BLOCKED and (row.get("detail") or {}).get("source") == "watch")


def enable(share_flag=None, analyze_flag=None, harness_name=None, dry_run=False):
    hook_base.require_stable()
    cfg = config.load()
    auto = config.auto(cfg)
    share_on = _on_off(share_flag, "--share")
    analyze_on = _on_off(analyze_flag, "--analyze")
    share_on = bool(auto["share"]) if share_on is None and auto["enabled"] else bool(share_on)
    analyze_on = (bool(auto["analyze"]) if auto["enabled"] else True) if analyze_on is None else analyze_on
    if harness_name is None:
        harness_name = auto.get("harness") or ""
    if harness_name and harness_name not in headless.NAMES:
        raise UserError("no unattended adapter for `%s`. Choose one of: %s%s" % (
            harness_name, ", ".join(headless.NAMES),
            " (%s: %s)" % (harness_name, headless.NOT_BUILT[harness_name]) if harness_name in headless.NOT_BUILT
            else ""))
    reader_views, vault_kind = (_readers_for_consent(cfg) if share_on else ([], ""))
    resolved, where = headless.resolve(harness_name)
    changes = hooks.install_all(dry_run=dry_run)
    try:
        fallback = schedule.install_auto(dry_run=dry_run)
    except UserError as exc:
        fallback = {"installed": False, "dry_run": bool(dry_run), "error": str(exc)}
    hooked = hooks.installed(changes)
    state_of, reason = _fallback_view(fallback)
    without = [row["label"] for row in hooks.overview() if row["state"] == hooks.NO_MECHANISM]
    warnings = []
    if state_of == UNAVAILABLE:
        if not hooked:
            raise UserError("automatic mode cannot run on this machine: no coding agent with a hook mechanism "
                            "was found, and the hourly fallback could not be installed (%s). Nothing would "
                            "ever start a tick, so nothing was turned on%s." % (
                                reason, "" if dry_run else " and nothing was changed"))
        warnings.append("The hourly fallback is unavailable (%s). Automatic mode runs from the hooks of %s only: "
                        "sessions in tools without a hook%s are not collected until you run `agentscan.py auto "
                        "run` or the collect mode yourself, and a hook that does not fire is not made up for."
                        % (reason, ", ".join(hooks.BY_NAME[name].label for name in hooked),
                           " (on this machine: %s)" % ", ".join(without) if without else ""))
    result = {"enabled": not dry_run, "notices_only": False, "dry_run": bool(dry_run), "share": share_on,
              "analyze": analyze_on, "hooked": hooked, "fallback": state_of, "fallback_reason": reason,
              "warnings": warnings,
              "harness": harness_name, "harness_used": resolved,
              "harness_note": "" if resolved or not analyze_on else "analysis will be skipped until one is "
                                                                    "installed: %s" % where,
              "readers": reader_views, "changes": changes, "schedule": fallback,
              "explain": explain(share_on, analyze_on, reader_views, resolved or harness_name),
              "consented_at": auto.get("consented_at") or ""}
    if dry_run:
        return result
    at = iso(now())
    cfg["auto"] = dict(auto, enabled=True, share=share_on, analyze=analyze_on, consented_at=at,
                       harness=harness_name, notices_only=False)
    config.save(cfg)
    state = read_state()
    made = set((state.get("hooks") or {}).get("created") or [])
    made |= set(c["path"] for c in changes if c["action"] == "create")
    state["hooks"] = {"created": sorted(made)}
    write_state(state)
    does = ["collect"] + (["analyze"] if analyze_on else []) + (["share"] if share_on else [])
    set_notice("enabled", "automatic mode is on (%s). Status: agentscan.py auto status. Off: agentscan.py auto "
                          "disable." % ", ".join(does), once=True)
    log("enabled: %s; hooks: %s; schedule: %s" % (
        ", ".join(does), ", ".join(c["harness"] for c in changes if c["action"] != "refused") or "none",
        fallback.get("mechanism") if fallback.get("installed") else "not installed"))
    result["consented_at"] = at
    return result


def _recorded_homes(rows, entry):
    """The data roots written into the installed hook entries and the scheduled entry (None for the default)."""
    found = set()
    for row in rows:
        for words in hook_base.our_commands(hook_base.read_text(row["path"]) or ""):
            homes = [word[len("AGENTSCAN_HOME="):] for word in words if word.startswith("AGENTSCAN_HOME=")]
            found.add(homes[0] if homes else None)
    if entry:
        found.add(entry.get("agentscan_home") or None)
    return found


def repair(dry_run=False):
    """Rewrite the hook entries and the scheduled entry that are installed so that they run this copy
    with this interpreter. Changes nothing else: no hook is added where there was none, the choices
    of `auto enable` stay as they are, and nothing is collected or published."""
    hook_base.require_stable()
    cfg = config.load()
    auto = config.auto(cfg)
    verbs = (hook_base.NOTICE,) if auto.get("notices_only") and not auto["enabled"] else None
    rows = [row for row in hooks.overview(verbs=verbs) if row["state"] == hook_base.HOOKED]
    try:
        found = schedule.status()
    except UserError as exc:
        found = {"installed": False, "error": str(exc)}
    entry = found.get("schedule") if found.get("installed") else None
    mine = hook_base.data_root_for_entries()
    other = sorted(home or "the default" for home in _recorded_homes(rows, entry) if home != mine)
    if other:
        raise UserError("the installed entries use another data root (%s) than this command would write (%s). "
                        "Run repair with AGENTSCAN_HOME set the way it was when they were installed, or unset "
                        "for the default." % (", ".join(other), mine or "the default"))
    changes = []
    with hook_base.only(verbs):
        for row in rows:
            changes.append(hooks.BY_NAME[row["harness"]].install(dry_run=dry_run))
    fallback = {"changed": False, "installed": bool(entry)}
    if entry:
        before = list(entry.get("command") or [])
        try:
            if entry.get("kind") == schedule.AUTO:
                fallback = schedule.install_auto(dry_run=dry_run)
            elif entry.get("weekday") is not None:
                fallback = schedule.install(entry["weekday"], entry["hour"], entry.get("days"), dry_run=dry_run)
            fallback["changed"] = before != list(fallback.get("command") or before)
        except UserError as exc:
            fallback = {"changed": False, "installed": True, "error": str(exc)}
    repointed = [c for c in changes if c["action"] in ("create", "update")]
    if not dry_run and (repointed or fallback.get("changed")):
        log("repair: hooks of %s%s now run %s" % (", ".join(c["harness"] for c in repointed) or "nothing",
                                                 " and the scheduled entry" if fallback.get("changed") else "",
                                                 hook_base.cli_path()))
    return {"dry_run": bool(dry_run), "script": hook_base.cli_path(), "interpreter": hook_base.interpreter(),
            "changes": changes, "schedule": fallback, "repaired": bool(repointed or fallback.get("changed")),
            "nothing_installed": not rows and not entry}


def disable():
    cfg = config.load()
    auto = config.auto(cfg)
    state = read_state()
    removed = hooks.remove_all(created=set((state.get("hooks") or {}).get("created") or []))
    try:
        fallback = schedule.remove_auto()
    except UserError as exc:
        fallback = {"removed": False, "error": str(exc)}
    was = bool(auto["enabled"])
    cfg["auto"] = dict(auto, enabled=False, share=False, analyze=False, consented_at="", notices_only=False)
    config.save(cfg)
    state["hooks"] = {"created": []}
    write_state(state)
    # What automatic mode was waiting for is moot. A change of readers is news either way: keep it.
    _write_notices([row for row in notices() if _stays_after_disable(row)])
    log("disabled: removed hooks from %s; schedule %s" % (
        ", ".join(c["harness"] for c in removed) or "nothing", "removed" if fallback.get("removed") else "not present"))
    return {"enabled": False, "was_enabled": was, "was_notices_only": bool(auto.get("notices_only")),
            "changes": removed, "schedule": fallback,
            "note": "Nothing is collected, analyzed or published automatically any more. What you already "
                    "published stays in the vault, and readers who pulled it keep it.",
            "notices_note": "Every hook is gone, the session-start one included. " + NO_HOOK_NOTICE +
                            " To keep being told at session start, with nothing collected or published: "
                            "agentscan.py auto enable --notices-only"}


def waiting_for(auto, state, plan, notes):
    """The next thing automatic mode is waiting for, in one sentence."""
    if not auto["enabled"]:
        return "nothing: automatic mode is off"
    kinds = [row["kind"] for row in notes]
    if "readers" in kinds:
        return "you: confirm the keys your files are encrypted to (agentscan.py readers confirm)"
    if "gate" in kinds:
        return "you: the privacy gate found problems (agentscan.py validate)"
    retry = parse_ts((state.get("analysis") or {}).get("retry_after"))
    if auto["analyze"] and retry is not None and now() < retry and plan and plan.get("waiting"):
        return "the next analysis attempt, after %s" % state["analysis"]["retry_after"]
    if auto["analyze"] and plan and not plan["due"] and plan.get("waiting"):
        return plan["reason"]
    left = throttle_left(state, auto)
    if left:
        return "the next tick, in about %d minute(s) (or the end of a session after that)" % left
    return "the next session end or the hourly schedule"


def status():
    cfg = config.load()
    auto = config.auto(cfg)
    state = read_state()
    notes = notices()
    plan = None
    if auto["enabled"] and auto["analyze"]:
        try:
            plan = analysis_plan(auto)
        except (UserError, OSError, ValueError) as exc:
            plan = {"due": False, "waiting": 0, "reason": "could not read the local sessions: %s" % exc}
    resolved, where = headless.resolve(auto.get("harness") or "")
    try:
        fallback = schedule.status()
        kind = (fallback["schedule"] or {}).get("kind")
        fallback = {"installed": bool(fallback["installed"] and kind == schedule.AUTO),
                    "mechanism": fallback["mechanism"], "target": fallback["target"], "kind": kind,
                    "supported": fallback["supported"], "error": fallback.get("unsupported_reason") or ""}
    except UserError as exc:
        fallback = {"installed": False, "supported": False, "error": str(exc)}
    notices_only = bool(auto.get("notices_only")) and not auto["enabled"]
    rows = hooks.overview(verbs=(hook_base.NOTICE,) if notices_only else None)
    hooked = [row["label"] for row in rows if row["state"] == hook_base.HOOKED]
    without = [row["label"] for row in rows if row["state"] == hooks.NO_MECHANISM]
    if fallback["installed"]:
        fallback_state, fallback_reason = INSTALLED, ""
    elif not auto["enabled"]:
        fallback_state, fallback_reason = NOT_INSTALLED, "automatic mode is off"
    elif fallback.get("error"):
        fallback_state, fallback_reason = UNAVAILABLE, fallback["error"]
    else:
        fallback_state = NOT_INSTALLED
        fallback_reason = "automatic mode is on and the hourly entry is missing; run: agentscan.py auto enable"
    warnings = []
    if auto["enabled"] and fallback_state != INSTALLED:
        warnings.append("The hourly fallback is %s (%s). %s" % (
            "unavailable" if fallback_state == UNAVAILABLE else "not installed", fallback_reason,
            ("Automatic mode runs from the hooks of %s only: sessions in tools without a hook%s are not "
             "collected until you run `agentscan.py auto run` or the collect mode yourself."
             % (", ".join(hooked), " (on this machine: %s)" % ", ".join(without) if without else ""))
            if hooked else "No hook is installed either, so nothing starts a tick: automatic mode is on in name "
                           "only. Run `agentscan.py auto run` by hand, or `agentscan.py auto enable` again."))
    if notices_only and not [row for row in rows if row["state"] == hook_base.HOOKED and row["shows_notice"]]:
        warnings.append("Notices at session start are on, but no session-start hook is installed any more. "
                        + NO_HOOK_NOTICE + " Reinstall with: agentscan.py auto enable --notices-only")

    def last(step):
        return (state.get(step) or {}).get("last") or None

    running = tick_running()

    return {"enabled": bool(auto["enabled"]), "notices_only": notices_only, "fallback": fallback_state,
            "fallback_reason": fallback_reason, "warnings": warnings,
            "share": bool(auto["share"]), "analyze": bool(auto["analyze"]),
            "consented_at": auto.get("consented_at") or "", "harness": auto.get("harness") or "",
            "harness_used": resolved, "harness_note": "" if resolved else where,
            "settings": dict((key, auto[key]) for key in ("min_interval_minutes", "publish_every_hours", "analyze_min_new_sessions",
                                                          "analyze_max_age_hours", "analyze_max_sessions",
                                                          "analyze_timeout_minutes")),
            "harnesses": rows, "schedule": fallback, "tick_running": running,
            "last_tick": state.get("last_tick") or None, "last_collect": last("collect"),
            "last_analysis": last("analysis"), "last_build": last("build"), "last_publish": last("publish"),
            "last_published": (state.get("publish") or {}).get("last_ok") or "",
            "analysis_waiting": (plan or {}).get("waiting", 0), "notices": notes,
            "waiting_for": waiting_for(auto, state, plan, notes), "log": paths.auto_log_file()}


def log_tail(lines=40):
    try:
        with open(paths.auto_log_file(), "r", encoding="utf-8", errors="replace") as handle:
            rows = handle.read().split("\n")
    except FileNotFoundError:
        return []
    rows = [row for row in rows if row.strip()]
    return rows[-lines:] if lines else rows


def publishes(limit=10):
    """The most recent automatic publishes, newest last."""
    try:
        rows = jsonio.read_jsonl(paths.auto_publishes_file())
    except ValueError:
        return []
    return rows[-limit:] if limit else rows
