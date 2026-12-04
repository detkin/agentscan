"""Install, inspect and remove the user-level pieces around an app directory.

The app directory is the copy of the code this file runs from (`apppaths.APP`); `install.sh` puts
it in place and then runs `agentscan.py install`. What this module creates, and records in
`install.json` beside the app so that `uninstall` removes exactly that:

- the skill, visible to every coding agent found on the machine at user level: one entry in the
  shared `~/.agents/skills`, plus one in the own folder of each agent that needs it;
- a launcher named `agentscan` in `~/.local/bin`;
- with `--add-to-path` only, one marked line in the shell's profile.

It never writes into the folder of an agent that is not installed, never replaces a skill entry or
a launcher it did not create, and never touches the data root (except `uninstall --purge-data`).
"""

import datetime
import hashlib
import os
import shlex
import shutil
import stat
import subprocess
import sys

import agecrypt
import apppaths
import jsonio
import paths
from errors import UserError

STATE_VERSION = 1
LAUNCHER_MARK = "# agentscan launcher: written by `agentscan install`, removed by `agentscan uninstall`."
LINKED, COPIED, STALE, MISSING, FOREIGN, ABSENT = "linked", "copied", "stale", "missing", "foreign", "agent not installed"
OK = "ok"


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- state

def load_state(root=None):
    """The install record beside `root`, or None. A record that names another app is not ours."""
    path = apppaths.state_file(root)
    try:
        doc = jsonio.read_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or not _same(doc.get("app"), root or apppaths.app()):
        return None
    return doc


def _same(a, b):
    return bool(a) and bool(b) and os.path.realpath(a) == os.path.realpath(b)


def stable_install():
    """The app directory of an install that exists on this machine: this copy when it is installed,
    else the one recorded at the default location. None when there is none."""
    if load_state():
        return apppaths.app()
    try:
        doc = jsonio.read_json(apppaths.default_state_file())
    except (OSError, ValueError):
        return None
    root = doc.get("app") if isinstance(doc, dict) else None
    if root and os.path.isfile(apppaths.cli(root)) and not apppaths.unstable_reason(apppaths.cli(root)):
        return root
    return None


def git_info(root=None):
    """(branch or tag or None, commit or None) of the app directory."""
    root = root or apppaths.app()

    def git(*args):
        env = dict(os.environ, LC_ALL="C", GIT_TERMINAL_PROMPT="0")
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(name, None)
        try:
            done = subprocess.run(["git", "-C", root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  universal_newlines=True, env=env, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""

    top = git("rev-parse", "--show-toplevel")
    if not top or os.path.realpath(top) != os.path.realpath(root):
        return None, None
    ref = git("symbolic-ref", "--quiet", "--short", "HEAD") or git("describe", "--tags", "--exact-match") or None
    return ref, git("rev-parse", "HEAD") or None


# ---------------------------------------------------------------- the skill entries

def tree_hash(folder):
    """One hash over every file of a folder: names and bytes, in a fixed order."""
    digest = hashlib.sha256()
    for base, dirs, names in os.walk(folder):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(base, name)
            digest.update(os.path.relpath(path, folder).replace(os.sep, "/").encode("utf-8") + b"\0")
            with open(path, "rb") as handle:
                digest.update(handle.read() + b"\0")
    return digest.hexdigest()


def targets(only=None, copy=False):
    """Where the skill goes on this machine: one row per skills folder to write, and one row per agent.

    Returns (targets, agents). A target is written only when its agent is installed; the shared
    location is written when an installed agent reads it, or when ~/.agents already exists."""
    rows = apppaths.agents()
    known = [row["name"] for row in rows]
    if only:
        unknown = sorted(set(only) - set(known))
        if unknown:
            raise UserError("unknown coding agent(s): %s. Known: %s" % (", ".join(unknown), ", ".join(known)))
    found, people = [], []
    shared_for = []
    for row in rows:
        present = any(os.path.isdir(folder) for folder in row["detect"])
        chosen = present and (not only or row["name"] in only)
        via = []
        if chosen and row["shared"]:
            shared_for.append(row["label"])
            via.append(apppaths.SHARED)
        if chosen and row["own"]:
            found.append({"id": row["name"], "label": row["label"], "path": apppaths.skill_entry(row["own"]),
                          "method": apppaths.COPY if copy else row["method"], "serves": [row["label"]],
                          "basis": row["basis"]})
            via.append(row["name"])
        people.append({"agent": row["name"], "label": row["label"], "present": present, "selected": chosen,
                       "via": via, "basis": row["basis"]})
    if shared_for or (not only and os.path.isdir(apppaths.shared_root())):
        found.insert(0, {"id": apppaths.SHARED, "label": "shared location",
                         "path": apppaths.skill_entry(apppaths.shared_skills_dir()),
                         "method": apppaths.COPY if copy else apppaths.SYMLINK, "serves": shared_for,
                         "basis": "vendor docs"})
    return found, people


def _recorded(state, path):
    for row in (state or {}).get("links") or []:
        if row.get("path") == path:
            return row
    return None


def entry_state(target, state, source):
    """What is at a target path now: linked, copied, stale (our copy, older than the app), missing or foreign."""
    path = target["path"]
    if os.path.islink(path):
        if _same(path, source):
            return LINKED
        mine = _recorded(state, path)                # ours when it still points where we pointed it
        return STALE if mine and os.readlink(path) == mine.get("target") else FOREIGN
    if not os.path.lexists(path):
        return MISSING
    if not os.path.isdir(path):
        return FOREIGN
    current = tree_hash(path)
    if current == tree_hash(source):
        return COPIED
    mine = _recorded(state, path)
    return STALE if mine and mine.get("method") == apppaths.COPY and mine.get("sha256") == current else FOREIGN


def _remove_entry(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def _make_dirs(folder, made):
    """os.makedirs that remembers which folders it created, deepest last."""
    missing = []
    probe = folder
    while probe and not os.path.isdir(probe):
        missing.append(probe)
        probe = os.path.dirname(probe)
    os.makedirs(folder, exist_ok=True)
    made.extend(reversed(missing))


def place(target, state, source, dry_run=False):
    """Put the skill at one target. Returns the row for install.json plus `action` and `state`."""
    path, method = target["path"], target["method"]
    before = entry_state(target, state, source)
    mine = _recorded(state, path) or {}
    row = {"id": target["id"], "label": target["label"], "path": path, "method": method, "target": source,
           "serves": target["serves"], "sha256": None, "created_dirs": list(mine.get("created_dirs") or [])}
    if before == FOREIGN:
        row.update(action="skipped", state=FOREIGN, ours=False,
                   note="%s exists and was not created by this installer; it was left alone" % path)
        return row
    want_state = LINKED if method == apppaths.SYMLINK else COPIED
    is_link = os.path.islink(path)
    if before == want_state and is_link == (method == apppaths.SYMLINK):
        row.update(action="unchanged", state=want_state, ours=True)
    else:
        row.update(action="create" if before == MISSING else "update", state=want_state, ours=True)
        if not dry_run:
            _make_dirs(os.path.dirname(path), row["created_dirs"])
            _remove_entry(path)
            if method == apppaths.SYMLINK:
                os.symlink(source, path)
            else:
                shutil.copytree(source, path)
    if method == apppaths.COPY:
        row["sha256"] = tree_hash(source)
    return row


# ---------------------------------------------------------------- the launcher and PATH

def launcher_text(root=None, python=None):
    return ("#!/bin/sh\n%s\nAPP=%s\nPY=%s\nif [ ! -x \"$PY\" ]; then PY=python3; fi\n"
            "exec \"$PY\" \"$APP/scripts/agentscan.py\" \"$@\"\n"
            % (LAUNCHER_MARK, shlex.quote(root or apppaths.app()), shlex.quote(python or interpreter())))


def interpreter():
    return os.path.abspath(sys.executable)


def _read(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def launcher_state(state=None):
    """ok, stale (ours, for another app or interpreter), missing or foreign."""
    path = apppaths.launcher()
    text = _read(path)
    if text is None:
        return FOREIGN if os.path.lexists(path) else MISSING
    if LAUNCHER_MARK not in text:
        return FOREIGN
    return OK if text == launcher_text(python=(state or {}).get("python") or None) else STALE


def place_launcher(state, dry_run=False):
    path = apppaths.launcher()
    before = launcher_state(state)
    python = interpreter()
    text = launcher_text(python=python)
    row = {"path": path, "python": python, "created_dirs": list(((state or {}).get("launcher") or {}).get("created_dirs") or [])}
    if before == FOREIGN:
        row.update(action="skipped", ours=False,
                   note="%s exists and is not the agentscan launcher; it was left alone" % path)
        return row
    if _read(path) == text and os.access(path, os.X_OK):
        row.update(action="unchanged", ours=True)
        return row
    row.update(action="create" if before == MISSING else "update", ours=True)
    if not dry_run:
        _make_dirs(os.path.dirname(path), row["created_dirs"])
        tmp = "%s.tmp-%d" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
    return row


def on_path(folder=None):
    folder = os.path.realpath(folder or apppaths.bin_dir())
    return any(part and os.path.realpath(os.path.expanduser(part)) == folder
               for part in (os.environ.get("PATH") or "").split(os.pathsep))


def path_view(state=None):
    """Whether the launcher folder is on PATH, and the exact line that would put it there."""
    shell, profile, line = apppaths.profile()
    entry = (state or {}).get("path_entry") or None
    written = bool(entry and line_present(entry["file"], entry["line"]))
    return {"folder": apppaths.bin_dir(), "on_path": on_path(), "shell": shell, "profile": profile, "line": line,
            "added": written, "entry": entry if written else None}


def line_present(path, line):
    text = _read(path)
    return text is not None and line in text.split("\n")


def add_path_line(dry_run=False):
    """Append the one marked line to the shell's profile, unless it is already there."""
    _shell, profile, line = apppaths.profile()
    row = {"file": profile, "line": line, "created_file": False}
    if line_present(profile, line):
        row["action"] = "unchanged"
        return row
    text = _read(profile)
    row["action"] = "create" if text is None else "update"
    row["created_file"] = text is None
    if not dry_run:
        os.makedirs(os.path.dirname(profile), exist_ok=True)
        with open(profile, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(("" if not text or text.endswith("\n") else "\n") + line + "\n")
    return row


def remove_path_line(entry, dry_run=False):
    """Take out exactly the line an install added. True when it was there."""
    text = _read(entry["file"])
    if text is None or entry["line"] not in text.split("\n"):
        return False
    if not dry_run:
        kept = [row for row in text.split("\n") if row != entry["line"]]
        if entry.get("created_file") and not "\n".join(kept).strip():
            os.remove(entry["file"])
        else:
            with open(entry["file"], "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(kept))
    return True


# ---------------------------------------------------------------- what else the person may need

def optional_binaries():
    """`age` and `ssh-keygen` are needed for a team vault only. Reported, never installed."""
    mac = sys.platform == "darwin"
    rows = []
    for name, how in (("age", "brew install age" if mac else "a current release from %s (distribution "
                                                             "packages are often older than 1.3)" % agecrypt.RELEASES),
                      ("ssh-keygen", "it ships with macOS" if mac else "your distribution's OpenSSH client package "
                                                                       "(apt install openssh-client)")):
        found = shutil.which(name)
        problem = agecrypt.version_problem() if found and name == "age" else ""
        rows.append({"binary": name, "found": found, "needed_for": "team vaults",
                     "install": "" if found and not problem else how, "problem": problem})
    return rows


def auto_pointers():
    """Every place a hook or the scheduled job has recorded a script path, and whether it is this app's.

    [{where, path, script, here}]. Reads only."""
    import hooks  # noqa: PLC0415
    import schedule  # noqa: PLC0415
    mine = apppaths.cli()
    rows = []
    for harness in hooks.HARNESSES:
        files = [harness.path()] + ([harness.toml_path()] if hasattr(harness, "toml_path") else [])
        for path in files:
            for script in sorted(set(_scripts_in(_read(path) or ""))):
                rows.append({"where": harness.label, "path": path, "script": script, "here": _same(script, mine)})
    try:
        found = schedule.status()
    except UserError:
        found = {}
    entry = found.get("schedule") or {}
    for script in [part for part in entry.get("command") or [] if part.endswith("agentscan.py")]:
        rows.append({"where": "scheduled job (%s)" % found.get("mechanism"), "path": found.get("target"),
                     "script": script, "here": _same(script, mine)})
    return rows


def _scripts_in(text):
    """The script paths inside our command lines in a config file."""
    from hooks import base  # noqa: PLC0415
    for words in base.our_commands(text):
        for word in words:
            if word.endswith("agentscan.py") and os.path.isabs(word):
                yield word


def pointer_notes(rows):
    """What to tell the person about hooks that point at another copy."""
    elsewhere = sorted(set(row["script"] for row in rows if not row["here"]))
    if not elsewhere:
        return []
    return ["Hooks or the scheduled job on this machine run another copy of agentscan (%s). To point them at "
            "this install, run: agentscan auto repair" % ", ".join(elsewhere)]


# ---------------------------------------------------------------- install, status, uninstall

def check_layers():
    """The app and the data root never contain each other. Reads only; creates nothing."""
    data, root = paths.home(), apppaths.app()        # paths.home() refuses a data root inside the app
    if paths.inside(root, data):
        raise UserError("the app directory %s is inside the data root %s; install it somewhere else "
                        "(the default is %s)" % (root, data, apppaths.default_app()))


def install(dry_run=False, no_path=False, only=None, add_to_path=False, copy=False, ref=None, here=False):
    """Create or refresh the links, the launcher and the record. Safe to run again.

    The app is the copy this runs from. `install.sh` chose that place and says so with `here`; run
    by hand from some other checkout, the command asks first, because the record is written into
    the folder above it."""
    check_layers()
    root, source = apppaths.app(), apppaths.skill_source()
    if not os.path.isfile(apppaths.skill_file()):
        raise UserError("no skill at %s; this copy of agentscan is incomplete" % source)
    reason = apppaths.unstable_reason()
    if reason:
        raise UserError("%s, so nothing is installed from here. Run the installer, which puts the code at a "
                        "fixed place: %s" % (reason, apppaths.INSTALL_ONE_LINER))
    state = load_state()
    if not state and not here and not _same(apppaths.app(), apppaths.default_app()):
        raise UserError("this copy is at %s, which is not the app directory (%s). The usual route is `sh "
                        "install.sh --from %s`, which copies it there and leaves this checkout alone. To use "
                        "this checkout itself as the app, add --here; the record of what gets created is then "
                        "written to %s" % (apppaths.app(), apppaths.default_app(), apppaths.app(),
                                           apppaths.state_file()))
    if add_to_path and no_path:
        raise UserError("--add-to-path and --no-path do not go together")
    found, people = targets(only, copy)
    links = [place(target, state, source, dry_run) for target in found]
    # An entry of ours that is no longer wanted (the agent was deselected) stays recorded until uninstall.
    wanted = set(row["path"] for row in links)
    kept = [dict(row, action="kept") for row in (state or {}).get("links") or []
            if row["path"] not in wanted and os.path.lexists(row["path"])]
    launcher = None if no_path else place_launcher(state, dry_run)
    entry = (state or {}).get("path_entry") or None
    path_change = None
    if add_to_path:
        _shell, profile, _line = apppaths.profile()
        if entry and entry["file"] != profile:        # another shell now: the line moves, it is not doubled
            remove_path_line(entry, dry_run)
            entry = None
        path_change = add_path_line(dry_run)
        if path_change["action"] != "unchanged" or not entry:
            entry = {"file": path_change["file"], "line": path_change["line"],
                     "created_file": bool(path_change["created_file"] or (entry or {}).get("created_file"))}
    branch, commit = git_info(root)
    at = now()
    record = {"version": STATE_VERSION, "app": root, "ref": ref or branch or (state or {}).get("ref"),
              "installed_at": (state or {}).get("installed_at") or at, "updated_at": at,
              "python": interpreter(), "copy": bool(copy), "agents": sorted(only) if only else [],
              "launcher": ({"path": launcher["path"], "created_dirs": launcher["created_dirs"]}
                           if launcher and launcher["ours"] else None),
              "path_entry": entry,
              "links": [dict((key, row[key]) for key in ("id", "label", "path", "method", "target", "sha256",
                                                         "created_dirs"))
                        for row in links + kept if row.get("ours", True)]}
    if not dry_run:
        jsonio.write_json(apppaths.state_file(), record)
    pointers = auto_pointers()
    view = path_view(record)
    return {"dry_run": bool(dry_run), "app": root, "ref": record["ref"], "commit": commit,
            "state_file": apppaths.state_file(), "links": links + kept, "agents": people, "launcher": launcher,
            "path": view, "path_change": path_change, "binaries": optional_binaries(), "auto": pointers,
            "notes": pointer_notes(pointers), "installed_at": record["installed_at"]}


def refresh():
    """Re-run the link step with the choices of the last install: what `update apply` calls after a
    pull, so a copied skill is brought up to date and a newly supported agent gets its entry."""
    state = load_state()
    if not state:
        return None
    return install(no_path=state.get("launcher") is None, only=state.get("agents") or None,
                   copy=bool(state.get("copy")), ref=git_info()[0] or state.get("ref"))


def status():
    state = load_state()
    root, source = apppaths.app(), apppaths.skill_source()
    branch, commit = git_info(root)
    found, people = targets(copy=bool((state or {}).get("copy")))
    seen = set()
    links = []
    for target in found:
        seen.add(target["path"])
        links.append(dict(target, state=entry_state(target, state, source)))
    for row in (state or {}).get("links") or []:
        if row["path"] not in seen:
            links.append({"id": row["id"], "label": row["label"], "path": row["path"], "method": row["method"],
                          "serves": [], "state": entry_state(row, state, source)})
    by_id = dict((row["id"], row["state"]) for row in links)
    for person in people:
        states = [by_id.get(name, MISSING) for name in person["via"]]
        person["state"] = ABSENT if not person["present"] else (
            next((s for s in (FOREIGN, MISSING, STALE) if s in states), None)
            or (COPIED if COPIED in states else LINKED))
    pointers = auto_pointers()
    unstable = apppaths.unstable_reason()
    return {"installed": bool(state), "app": root, "stable": not unstable, "unstable_reason": unstable,
            "ref": branch or (state or {}).get("ref"), "commit": commit, "state_file": apppaths.state_file(),
            "installed_at": (state or {}).get("installed_at"), "updated_at": (state or {}).get("updated_at"),
            "launcher": {"path": apppaths.launcher(), "state": launcher_state(state)},
            "path": path_view(state), "links": links, "agents": people, "auto": pointers,
            "hooks_point_here": all(row["here"] for row in pointers), "notes": pointer_notes(pointers),
            "binaries": optional_binaries()}


def root_view():
    """What the router skill needs: which copy to use as its project root, and one line for the
    person when this copy cannot be the home of hooks and updates."""
    here = apppaths.app()
    unstable = apppaths.unstable_reason()
    stable = stable_install()
    hint = ""
    if unstable and not stable:
        hint = ("agentscan is running from a plugin cache, which moves on every update. For hooks and updates "
                "to have a stable home, run the installer once: %s" % apppaths.INSTALL_ONE_LINER)
    return {"root": stable if (unstable and stable) else here, "running_from": here, "installed": bool(load_state()),
            "stable": not unstable, "stable_install": stable, "hint": hint}


def _rmdirs(folders, dry_run):
    gone = []
    for folder in reversed(folders or []):
        try:
            if not dry_run:
                os.rmdir(folder)
            elif os.listdir(folder):
                continue
            gone.append(folder)
        except OSError:
            pass                 # not empty, or already gone: somebody else's files stay
    return gone


def uninstall(dry_run=False, purge_data=False, yes_delete=False, with_auto=False):
    """Remove exactly what install.json lists. The app directory itself stays for the person to delete."""
    state = load_state()
    if not state:
        raise UserError("no install is recorded for %s (%s does not exist or names another copy), so there "
                        "is nothing to remove" % (apppaths.app(), apppaths.state_file()))
    if purge_data and not yes_delete:
        raise UserError("--purge-data deletes your data root (%s): your collected sessions, analysis, private "
                        "reports, config and reader key. To confirm, add --yes-delete-my-data"
                        % paths.home())
    here = [row for row in auto_pointers() if row["here"]]
    auto_done = None
    if here and not with_auto and not dry_run:
        raise UserError("hooks or a scheduled job still run this install (%s). Remove them first with "
                        "`agentscan auto disable` (and `agentscan schedule remove` for a weekly collect), or "
                        "run uninstall again with --with-auto" % ", ".join(sorted(set(r["where"] for r in here))))
    if here and with_auto and not dry_run:
        import auto  # noqa: PLC0415
        import schedule  # noqa: PLC0415
        auto_done = {"auto": auto.disable(), "schedule": None}
        try:
            auto_done["schedule"] = schedule.remove()
        except UserError as exc:
            auto_done["schedule"] = {"removed": False, "error": str(exc)}
    source = apppaths.skill_source()
    removed, left = [], []
    for row in state.get("links") or []:
        current = entry_state(row, state, source)
        if current in (LINKED, COPIED, STALE):
            if not dry_run:
                _remove_entry(row["path"])
            removed.append(row["path"])
            removed += _rmdirs(row.get("created_dirs"), dry_run)
        elif current == FOREIGN:
            left.append({"path": row["path"], "why": "it changed since it was installed"})
    launcher = state.get("launcher")
    if launcher:
        if launcher_state(state) in (OK, STALE):
            if not dry_run:
                os.remove(launcher["path"])
            removed.append(launcher["path"])
            removed += _rmdirs(launcher.get("created_dirs"), dry_run)
        elif os.path.lexists(launcher["path"]):
            left.append({"path": launcher["path"], "why": "it is not the agentscan launcher any more"})
    entry = state.get("path_entry")
    path_line = None
    if entry:
        path_line = {"file": entry["file"], "line": entry["line"], "removed": remove_path_line(entry, dry_run)}
    data = {"path": paths.home(), "purged": False}
    if purge_data:
        _check_purge(data["path"])
        if not dry_run and os.path.isdir(data["path"]):
            shutil.rmtree(data["path"], onerror=_force_remove)
        data["purged"] = not dry_run
    if not dry_run:
        os.remove(apppaths.state_file())
    return {"dry_run": bool(dry_run), "app": apppaths.app(), "removed": removed, "left": left,
            "path_line": path_line, "auto": auto_done, "hooks_remaining": [] if (with_auto or not here) else here,
            "data": data, "state_file": apppaths.state_file(),
            "app_note": "The app directory was left in place. Delete it yourself when you are done: rm -rf %s"
                        % shlex.quote(apppaths.app())}


def _force_remove(func, path, _exc):
    os.chmod(path, stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)
    func(path)


def _check_purge(data):
    """Refuse to delete a data root that is not plausibly one."""
    real = os.path.realpath(data)
    home = os.path.realpath(apppaths.user_home())
    if real in (os.path.realpath(os.sep), home) or paths.inside(home, real) or paths.inside(apppaths.app(), real):
        raise UserError("refusing to delete %s: it is your home folder, contains it, or contains the app" % data)
