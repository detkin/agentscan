"""What every harness hook module shares: the command lines, JSON config editing and backups.

A harness module exposes one object with the small interface of `Harness`:

    present()                 the tool's config directory exists on this machine
    install(dry_run=False)    add our entries; returns a change record
    remove()                  take our entries out again, and nothing else
    status()                  "hooked", "present" (not hooked) or "absent"

Rules every module follows:

- JSON config is parsed and written back whole, every other key kept and key order preserved. A file
  that is not plain JSON (comments, trailing commas) is never rewritten: the change record says what
  to add by hand.
- Our entries are recognizable by their command line (`agentscan.py auto tick|notice`), so removal
  takes out exactly those. Nothing depends on a key the tool's own schema might reject.
- The first time a file that already exists is modified, a timestamped copy is made beside it.
- Installing twice changes nothing the second time.

Every path is built from `home()`, so a test (or a dry run) with HOME pointed elsewhere never
touches the real machine.
"""

import datetime
import glob
import json
import os
import re
import shlex
import sys

import paths

BACKUP_TAG = ".agentscan-backup-"
OURS = re.compile(r"agentscan\.py['\"]?\s+auto\s+(tick|notice)\b")
HOOKED, PRESENT, ABSENT = "hooked", "present", "absent"
# Harnesses whose hooks must print JSON on stdout (see docs/HOOKS.md); `auto tick` and `auto notice`
# print `{}` for these when they have nothing to say.
JSON_STDOUT = ("gemini", "qwen", "antigravity", "cursor", "copilot")
# Harnesses with no documented way for a hook to show the person a line. A session-start hook
# there could tell nobody anything, so `auto enable --notices-only` installs none.
CANNOT_SHOW = ("cursor", "antigravity")
NOTICE, TICK = "notice", "tick"
# Which of a harness's events are installed and expected: None for all of them (automatic mode),
# or a tuple of verbs. `--notices-only` sets it to ("notice",) through `only()`.
VERBS = None


class only(object):
    """`with only(("notice",)):` limits every harness to the events with these verbs."""

    def __init__(self, verbs):
        self.verbs = tuple(verbs) if verbs else None

    def __enter__(self):
        global VERBS  # noqa: PLW0603
        self.before, VERBS = VERBS, self.verbs

    def __exit__(self, *_exc):
        global VERBS  # noqa: PLW0603
        VERBS = self.before


def home():
    return os.path.expanduser("~")


def interpreter():
    """Absolute path of the Python running now; hooks use the same one."""
    return os.path.abspath(sys.executable)


def cli_path():
    return os.path.join(paths.REPO, "scripts", "agentscan.py")


def require_stable():
    """Hooks record the absolute path of the script. Refuse one that will not be there after an update."""
    import apppaths  # noqa: PLC0415
    from errors import UserError  # noqa: PLC0415
    reason = apppaths.unstable_reason(cli_path())
    if reason:
        raise UserError("%s, so a hook or scheduled job that recorded it would break. Install agentscan at a "
                        "fixed place first (%s), then run this from there: agentscan auto enable"
                        % (reason, apppaths.INSTALL_ONE_LINER))


def data_root_for_entries():
    """The data root to write into hook entries: only one the person chose with AGENTSCAN_HOME."""
    return paths.home() if os.environ.get("AGENTSCAN_HOME") else None


def command_line(verb, trigger):
    """The shell command a hook runs: `auto tick --detach --trigger NAME` or `auto notice --trigger NAME`."""
    parts = []
    root = data_root_for_entries()
    if root:
        parts.append("AGENTSCAN_HOME=" + shlex.quote(root))
    parts += [shlex.quote(interpreter()), shlex.quote(cli_path()), "auto", verb]
    if verb == "tick":
        parts.append("--detach")
    parts += ["--trigger", trigger]
    return " ".join(parts)


def is_ours(command):
    return isinstance(command, str) and bool(OURS.search(command))


def our_commands(text):
    """Every command line of ours inside a config file's text, as argument lists. The file may be
    JSON (any shape) or not (TOML, a crontab): then each line is looked at."""
    lines = []
    try:
        stack = [json.loads(text)] if (text or "").strip() else []
    except ValueError:
        stack, lines = [], (text or "").splitlines()
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, str):
            lines.append(node)
    found = []
    for line in lines:
        if not is_ours(line):
            continue
        try:
            found.append([word.strip("'\",") for word in shlex.split(line)])
        except ValueError:
            found.append([word.strip("'\",") for word in line.split()])
    return found


# ---------------------------------------------------------------- files

def read_text(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


def backups(path):
    return sorted(glob.glob(glob.escape(path) + BACKUP_TAG + "*"))


def backup_once(path, text):
    """Copy the file as it was before our first change. One copy only, however often we install."""
    existing = backups(path)
    if existing:
        return existing[0]
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = path + BACKUP_TAG + stamp
    with open(target, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return target


class NotPlainJson(ValueError):
    pass


def load_json(text):
    """Parse a config file. Raises NotPlainJson for anything a strict parser refuses, and for a
    document that is not an object."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise NotPlainJson(str(exc))
    if not isinstance(doc, dict):
        raise NotPlainJson("the file does not hold a JSON object")
    return doc


def _indent_of(text):
    match = re.search(r"\n([ \t]+)\"", text or "")
    if not match:
        return 2
    return "\t" if match.group(1).startswith("\t") else len(match.group(1))


def dump_json(doc, like=None):
    """JSON text in the style of the file it replaces: same indent, same trailing newline, key order kept."""
    text = json.dumps(doc, indent=_indent_of(like), ensure_ascii=False)
    return text + ("\n" if like is None or like.endswith("\n") else "")


def remove_file(path, folders=()):
    """Delete a file we created, and each of `folders` (ours to make, so ours to remove) left empty by it."""
    os.remove(path)
    for folder in folders:
        try:
            os.rmdir(folder)
        except OSError:
            pass          # not empty, or not there: somebody else's files stay where they are


def change(harness, path, action, entries=(), backup=None, note=""):
    """One file a hook install or removal touches (or would touch)."""
    return {"harness": harness, "path": path, "action": action, "entries": list(entries), "backup": backup,
            "note": note}


class Harness(object):
    """Base for a harness whose user-level hooks live in one JSON file."""

    name = ""            # the id used in `--trigger` and in status
    label = ""
    source_id = ""       # the collector source id this harness corresponds to
    events = ()          # ((event name, verb), ...): verb is "notice" or "tick"
    doc_url = ""
    verified = ""        # how the mechanism was checked (docs/HOOKS.md has the detail)
    note = ""            # something the person has to know or do after install

    def config_dir(self):
        raise NotImplementedError

    def path(self):
        raise NotImplementedError

    def present(self):
        return os.path.isdir(self.config_dir())

    # --- the three editing primitives a subclass provides ---

    def add(self, doc):
        """Put our entries into the parsed document. Returns the entries as [{event, command}]."""
        raise NotImplementedError

    def strip(self, doc):
        """Take our entries out of the parsed document. Returns how many were removed."""
        raise NotImplementedError

    def ours(self, doc):
        """[(event, command)] of our entries currently in the document."""
        raise NotImplementedError

    def empty(self, doc):
        """True when the document holds nothing but what an empty file of this kind holds."""
        return doc == {}

    def own_folders(self):
        """Folders only our file needs. They are removed with it when nothing else is in them."""
        return ()

    # --- the interface ---

    def active_events(self):
        """The (event, verb) pairs to install: all of them, or those `only()` allows."""
        return tuple((event, verb) for event, verb in self.events if VERBS is None or verb in VERBS)

    def entries(self):
        return [{"event": event, "command": command_line(verb, self.name)} for event, verb in self.active_events()]

    def by_hand(self):
        doc = {}
        self.add(doc)
        return "add this to %s by hand:\n%s" % (self.path(), dump_json(doc))

    def install(self, dry_run=False):
        path, text = self.path(), read_text(self.path())
        try:
            doc = load_json(text) if text is not None and text.strip() else {}
        except NotPlainJson as exc:
            return change(self.name, path, "refused", self.entries(),
                          note="%s is not plain JSON (%s), so it was left alone; %s" % (path, exc, self.by_hand()))
        try:
            entries = self.add(doc)
        except Conflict as exc:
            return change(self.name, path, "refused", self.entries(), note="%s; %s" % (exc, self.by_hand()))
        updated = dump_json(doc, text)
        if text is not None and load_json(updated) == (load_json(text) if text.strip() else {}):
            return change(self.name, path, "unchanged", entries, note=self.note)
        action = "create" if text is None else "update"
        backup = None
        if not dry_run:
            if text is not None:
                backup = backup_once(path, text)
            write_text(path, updated)
        return change(self.name, path, action, entries, backup=backup, note=self.note)

    def remove(self, created=False):
        """Remove our entries. `created` says this install made the file, so a file left empty goes too."""
        path, text = self.path(), read_text(self.path())
        if text is None:
            return change(self.name, path, "unchanged")
        try:
            doc = load_json(text) if text.strip() else {}
        except NotPlainJson:
            return change(self.name, path, "refused",
                          note="%s is not plain JSON; remove the agentscan entries by hand" % path)
        if not self.strip(doc):
            return change(self.name, path, "unchanged")
        if created and self.empty(doc):
            remove_file(path, self.own_folders())
            return change(self.name, path, "delete")
        write_text(path, dump_json(doc, text))
        return change(self.name, path, "update")

    def status(self):
        path = self.path()
        found = {"harness": self.name, "label": self.label, "source": self.source_id, "path": path,
                 "events": [], "state": ABSENT, "note": ""}
        if not self.present():
            return found
        found["state"] = PRESENT
        text = read_text(path)
        if text is None or not text.strip():
            return found
        try:
            ours = self.ours(load_json(text))
        except NotPlainJson:
            found["note"] = "%s is not plain JSON; it cannot be checked or edited" % path
            return found
        if ours:
            found.update(state=HOOKED, events=sorted(set(event for event, _command in ours)), note=self.note)
            wanted = set((e["event"], e["command"]) for e in self.entries())
            if set(ours) != wanted:
                found["note"] = ("the entries point at another checkout, interpreter or data root; "
                                 "run: agentscan.py auto enable")
        return found


class Conflict(ValueError):
    """The file holds something in the place our entries go that is not a shape we can add to."""


def expect(value, kind, what):
    if not isinstance(value, kind):
        raise Conflict("%s is not the shape this tool's hooks use" % what)
    return value


class MatcherGroups(Harness):
    """The shape Claude Code introduced and several tools copied:
    {"hooks": {"Event": [{"matcher": "...", "hooks": [{"type": "command", "command": "...", "timeout": N}]}]}}"""

    timeout = 10                 # in the unit the tool uses
    matchers = {}                # event -> matcher string, for events that take one
    extra = {}                   # extra keys on each handler (a `name`, say)

    def handler(self, event, command):
        doc = {"type": "command", "command": command, "timeout": self.timeout}
        if self.extra.get("name"):
            doc["name"] = "agentscan-auto-" + dict(self.events)[event]
        return doc

    def add(self, doc):
        hooks = expect(doc.setdefault("hooks", {}), dict, "`hooks`")
        entries = self.entries()
        self.strip(doc, prune=False)
        for entry in entries:
            groups = expect(hooks.setdefault(entry["event"], []), list, "`hooks.%s`" % entry["event"])
            group = {}
            if entry["event"] in self.matchers:
                group["matcher"] = self.matchers[entry["event"]]
            group["hooks"] = [self.handler(entry["event"], entry["command"])]
            groups.append(group)
        return entries

    def strip(self, doc, prune=True):
        hooks = doc.get("hooks")
        if not isinstance(hooks, dict):
            return 0
        removed = 0
        for event in list(hooks):
            groups = hooks[event]
            if not isinstance(groups, list):
                continue
            touched = False
            for group in list(groups):
                handlers = group.get("hooks") if isinstance(group, dict) else None
                if not isinstance(handlers, list):
                    continue
                kept = [h for h in handlers if not (isinstance(h, dict) and is_ours(h.get("command")))]
                if len(kept) != len(handlers):
                    removed += len(handlers) - len(kept)
                    touched = True
                    if kept:
                        group["hooks"] = kept
                    else:
                        groups.remove(group)
            if touched and not groups and prune:
                del hooks[event]
        if removed and not hooks and prune:
            del doc["hooks"]
        return removed

    def ours(self, doc):
        found = []
        hooks = doc.get("hooks")
        for event, groups in (hooks.items() if isinstance(hooks, dict) else []):
            for group in groups if isinstance(groups, list) else []:
                for handler in (group.get("hooks") or []) if isinstance(group, dict) else []:
                    if isinstance(handler, dict) and is_ours(handler.get("command")):
                        found.append((event, handler["command"]))
        return found


class OwnFile(Harness):
    """A tool that reads every JSON file in a hooks directory: we keep one file of our own there."""

    def document(self):
        raise NotImplementedError

    def path(self):
        return os.path.join(self.config_dir(), "hooks", "agentscan.json")

    def own_folders(self):
        return (os.path.dirname(self.path()),)

    def install(self, dry_run=False):
        path, text = self.path(), read_text(self.path())
        updated = dump_json(self.document())
        if text == updated:
            return change(self.name, path, "unchanged", self.entries(), note=self.note)
        if text is not None and not self._is_our_file(text):
            return change(self.name, path, "refused", self.entries(),
                          note="%s exists and was not written by agentscan; it was left alone" % path)
        if not dry_run:
            write_text(path, updated)
        return change(self.name, path, "create" if text is None else "update", self.entries(), note=self.note)

    def _is_our_file(self, text):
        return bool(OURS.search(text))

    def remove(self, created=False):
        path, text = self.path(), read_text(self.path())
        if text is None or not self._is_our_file(text):
            return change(self.name, path, "unchanged")
        remove_file(path, self.own_folders())
        return change(self.name, path, "delete")

    def status(self):
        found = {"harness": self.name, "label": self.label, "source": self.source_id, "path": self.path(),
                 "events": [], "state": ABSENT, "note": ""}
        if not self.present():
            return found
        found["state"] = PRESENT
        text = read_text(self.path())
        if text is not None and self._is_our_file(text):
            found.update(state=HOOKED, events=sorted(event for event, _verb in self.active_events()),
                         note=self.note)
            if text != dump_json(self.document()):
                found["note"] = ("the entries point at another checkout, interpreter or data root; "
                                 "run: agentscan.py auto enable")
        return found
