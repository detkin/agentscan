"""update check | apply: see whether the tool's own checkout is behind its origin, and fast-forward it.

This works on the copy of the tool the command runs from: the installed app directory when it is
started through the `agentscan` launcher, a contributor's clone when it is started there. It never
reads or writes the data root. `AGENTSCAN_REPO` points it at another checkout (tests use that; so
can someone who keeps the tool elsewhere).

After `apply`, when that copy is an installed app (an `install.json` beside it names it), the
updated code's own `install` runs once more: a copied skill is refreshed and a coding agent that
became supported gets its entry.
"""

import json
import os
import shutil
import subprocess
import sys

import output
from errors import UserError

HERE_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REMOTE = "origin"
FETCH_TIMEOUT = 60
MAX_INCOMING = 50

UP_TO_DATE, BEHIND, AHEAD, DIVERGED = "up_to_date", "behind", "ahead", "diverged"
NO_REMOTE, OFFLINE, NOT_GIT, NO_UPSTREAM, DETACHED = "no_remote", "offline", "not_a_git_checkout", "no_upstream", "detached"

EXPLAIN = {
    UP_TO_DATE: "Up to date with origin.",
    BEHIND: "origin has newer commits.",
    AHEAD: "This checkout has commits origin does not; nothing to pull.",
    DIVERGED: "This checkout and origin have both moved; a fast-forward is not possible. Resolve it with git by hand.",
    NO_REMOTE: "This checkout has no `origin` remote, so there is nothing to compare with.",
    OFFLINE: "Could not reach origin (offline, or no access). The comparison uses what was fetched last time.",
    NOT_GIT: "This copy of agentscan is not a git checkout (a plugin install or an archive); update it the way it was installed.",
    NO_UPSTREAM: "origin has no branch with this checkout's branch name.",
    DETACHED: "This checkout is not on a branch (detached HEAD); switch to a branch to update.",
}


def repo_root():
    return os.path.abspath(os.path.expanduser(os.environ.get("AGENTSCAN_REPO") or HERE_REPO))


def tool_version():
    import errors  # noqa: PLC0415
    found = getattr(errors, "VERSION", None)
    if not found:
        import agentscan  # noqa: PLC0415
        found = agentscan.VERSION
    return found


def git(repo, *args, **kwargs):
    """Run git in `repo`. Returns (exit code, stdout, stderr). Never prompts for credentials."""
    env = dict(os.environ, LC_ALL="C", GIT_TERMINAL_PROMPT="0")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    try:
        done = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=env, timeout=kwargs.get("timeout"))
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as exc:
        return 127, "", str(exc)
    return done.returncode, (done.stdout or "").strip("\n"), (done.stderr or "").strip()


def _log(repo, spec):
    code, out, _ = git(repo, "log", "--format=%h%x09%cs%x09%s", "-n", str(MAX_INCOMING), spec)
    rows = []
    for line in out.splitlines() if code == 0 else []:
        parts = line.split("\t", 2)
        if len(parts) == 3:
            rows.append({"commit": parts[0], "date": parts[1], "subject": parts[2]})
    return rows


def check(repo=None, fetch=True):
    """Describe the checkout and how it compares with origin. Raises nothing for offline or no remote."""
    repo = repo or repo_root()
    result = {"version": tool_version(), "repo": repo, "branch": None, "commit": None, "commit_short": None,
              "clean": None, "changed_files": [], "untracked": 0, "remote": None, "upstream": None,
              "fetched": False, "fetch_error": None, "state": NOT_GIT, "behind": 0, "ahead": 0, "incoming": [],
              "can_apply": False}

    def done(state):
        result["state"] = state
        result["explain"] = EXPLAIN[state]
        result["can_apply"] = bool(state == BEHIND and result["clean"])
        if state == BEHIND and not result["clean"]:
            result["explain"] += " The working tree has uncommitted changes, so `update apply` will refuse."
        return result

    if not shutil.which("git"):
        raise UserError("the `git` binary is not installed")
    code, top, _ = git(repo, "rev-parse", "--show-toplevel")
    if code != 0 or os.path.realpath(top) != os.path.realpath(repo):
        return done(NOT_GIT)
    _, result["commit"], _ = git(repo, "rev-parse", "HEAD")
    result["commit_short"] = result["commit"][:7] or None
    _, status, _ = git(repo, "status", "--porcelain")
    tracked = [line for line in status.splitlines() if not line.startswith("??")]
    result["changed_files"] = [line[3:] for line in tracked]
    result["untracked"] = sum(1 for line in status.splitlines() if line.startswith("??"))
    result["clean"] = not tracked
    code, branch, _ = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    result["branch"] = branch if code == 0 and branch else None
    code, url, _ = git(repo, "remote", "get-url", REMOTE)
    if code != 0:
        return done(NO_REMOTE)
    result["remote"] = url
    if not result["branch"]:
        return done(DETACHED)
    offline = False
    if fetch:
        code, _, err = git(repo, "fetch", "--quiet", REMOTE, timeout=FETCH_TIMEOUT)
        result["fetched"] = code == 0
        if code != 0:
            offline = True
            result["fetch_error"] = (err.splitlines() or ["git fetch failed"])[-1]
    upstream = "%s/%s" % (REMOTE, result["branch"])
    code, _, _ = git(repo, "rev-parse", "--verify", "--quiet", "refs/remotes/" + upstream)
    if code != 0:
        return done(OFFLINE if offline else NO_UPSTREAM)
    result["upstream"] = upstream
    code, counts, _ = git(repo, "rev-list", "--left-right", "--count", "HEAD...%s" % upstream)
    if code == 0 and len(counts.split()) == 2:
        result["ahead"], result["behind"] = int(counts.split()[0]), int(counts.split()[1])
    if result["behind"]:
        result["incoming"] = _log(repo, "HEAD..%s" % upstream)
    if offline:
        return done(OFFLINE)
    if result["ahead"] and result["behind"]:
        return done(DIVERGED)
    return done(BEHIND if result["behind"] else (AHEAD if result["ahead"] else UP_TO_DATE))


def run_doctor(repo):
    """Run the updated checkout's own doctor in a fresh process. Returns its JSON, or a note when it cannot run."""
    script = os.path.join(repo, "scripts", "agentscan.py")
    if not os.path.isfile(script):
        return {"ran": False, "ok": None, "detail": "no scripts/agentscan.py in %s" % repo}
    try:
        done = subprocess.run([sys.executable, script, "doctor", "--json"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=300)
        doc = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"ran": False, "ok": None, "detail": "doctor did not run: %s" % exc}
    return {"ran": True, "ok": bool(doc.get("ok")), "checks": doc.get("checks") or []}


def refresh_install(repo):
    """Re-run the link step of an installed app with the code now on disk. None for a plain checkout."""
    import apppaths  # noqa: PLC0415
    script = apppaths.cli(repo)
    try:
        with open(apppaths.state_file(repo), "r", encoding="utf-8") as handle:
            recorded = json.load(handle).get("app")
    except (OSError, ValueError, AttributeError):
        return None
    if not recorded or os.path.realpath(recorded) != os.path.realpath(repo) or not os.path.isfile(script):
        return None
    try:
        done = subprocess.run([sys.executable, script, "install", "--refresh", "--json"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        doc = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"ran": False, "detail": "the install was not refreshed: %s" % exc, "links": []}
    return {"ran": True, "detail": "", "links": [dict((key, row.get(key)) for key in ("path", "method", "action"))
                                                 for row in doc.get("links") or []]}


def version_on_disk(repo):
    script = os.path.join(repo, "scripts", "agentscan.py")
    if not os.path.isfile(script):
        return None
    try:
        done = subprocess.run([sys.executable, script, "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (done.stdout or "").strip() or None


def apply(repo=None):
    """Fast-forward a clean checkout to origin, then run doctor. Refuses anything that is not a fast-forward."""
    repo = repo or repo_root()
    before = check(repo)
    state = before["state"]
    if state in (NOT_GIT, NO_REMOTE, NO_UPSTREAM, DETACHED, DIVERGED):
        raise UserError("cannot update: %s" % EXPLAIN[state])
    if state == OFFLINE:
        raise UserError("cannot update: could not reach origin (%s)" % (before["fetch_error"] or "fetch failed"))
    if state == BEHIND and not before["clean"]:
        raise UserError("cannot update: the working tree has uncommitted changes (%s). Commit, stash or discard "
                        "them yourself, then run update apply again." % ", ".join(before["changed_files"][:5]))
    result = {"updated": False, "repo": repo, "branch": before["branch"], "from": before["commit_short"],
              "to": before["commit_short"], "commits": [], "version_before": before["version"],
              "version_after": before["version"], "doctor": None, "install": None}
    if state == BEHIND:
        code, _, err = git(repo, "pull", "--ff-only", "--quiet", REMOTE, before["branch"], timeout=FETCH_TIMEOUT)
        if code != 0:
            raise UserError("git pull --ff-only failed: %s" % ((err.splitlines() or ["no message"])[-1]))
        _, head, _ = git(repo, "rev-parse", "HEAD")
        result.update(updated=True, to=head[:7], commits=before["incoming"],
                      version_after=version_on_disk(repo) or before["version"])
    result["install"] = refresh_install(repo)
    result["doctor"] = run_doctor(repo)
    return result


# --- commands ---

def check_cmd(args):
    result = check()
    lines = ["agentscan %s at %s" % (result["version"], result["repo"])]
    if result["state"] != NOT_GIT:
        lines.append("Branch %s, commit %s, working tree %s" % (
            result["branch"] or "(none)", result["commit_short"],
            "clean" if result["clean"] else "has uncommitted changes (%d files)" % len(result["changed_files"])))
    lines.append(result["explain"])
    if result["fetch_error"]:
        lines.append("git said: %s" % result["fetch_error"])
    if result["incoming"]:
        lines.append("Incoming (%d):" % result["behind"])
        lines += ["  %s %s %s" % (c["commit"], c["date"], c["subject"]) for c in result["incoming"]]
    if result["can_apply"]:
        lines.append("Apply with: agentscan.py update apply")
    output.emit(args, result, lines)
    return 0


def apply_cmd(args):
    result = apply()
    doctor = result["doctor"]
    if result["updated"]:
        lines = ["Updated %s to %s (%d commits). Version %s." % (result["from"], result["to"],
                                                               len(result["commits"]), result["version_after"])]
    else:
        lines = ["Already up to date at %s. Nothing was pulled." % result["to"]]
    refreshed = result["install"]
    if refreshed and not refreshed["ran"]:
        lines.append("Install: %s" % refreshed["detail"])
    elif refreshed:
        changed = [row for row in refreshed["links"] if row["action"] in ("create", "update")]
        lines.append("Install: %s." % ("refreshed %s" % ", ".join(row["path"] for row in changed) if changed
                                       else "skill entries and launcher are current"))
    if not doctor["ran"]:
        lines.append("Doctor: %s" % doctor["detail"])
    else:
        lines += ["[%-4s] %-18s %s" % (c["status"], c["check"], c["detail"]) for c in doctor["checks"]]
        lines.append("Doctor: all checks passed." if doctor["ok"] else "Doctor: at least one check failed.")
    output.emit(args, result, lines)
    return 1 if doctor["ran"] and not doctor["ok"] else 0


def register(sub):
    parser = sub.add_parser("update", help="check the tool's own checkout against origin, and fast-forward it")
    inner = parser.add_subparsers(dest="update_command")
    p_check = inner.add_parser("check", help="version, commit, clean or not, and whether origin is ahead")
    output.add_json_flag(p_check)
    p_check.set_defaults(func=check_cmd)
    p_apply = inner.add_parser("apply", help="git pull --ff-only when the tree is clean, then run doctor")
    output.add_json_flag(p_apply)
    p_apply.set_defaults(func=apply_cmd)
    output.add_json_flag(parser)
    parser.set_defaults(func=check_cmd)
