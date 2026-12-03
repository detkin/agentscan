"""Codex CLI: user-level hooks in ~/.codex/hooks.json, or inline `[hooks]` tables in ~/.codex/config.toml.

Codex reads both and warns when one layer uses both, so we write where the person already keeps their
hooks: hooks.json unless config.toml already has `[[hooks.…]]` tables and there is no hooks.json.

config.toml is TOML. Python 3.9 cannot parse it and no version of the standard library can write
it, so it is edited as text, and only by adding or removing one block between two marker comments
at the end of the file. Anything that could make that block wrong is a refusal that prints what to
add by hand: hooks switched off, `hooks` written as a key or as a plain `[hooks]` table, or a marker
without its pair.

Codex runs a hook only after the person has reviewed and trusted it (`/hooks` in Codex).
"""

import json
import os
import re

from hooks import base

BEGIN = "# >>> agentscan auto (managed by `agentscan.py auto`; remove it with `agentscan.py auto disable`) >>>"
END = "# <<< agentscan auto <<<"
_ARRAY_TABLE = re.compile(r"^\s*\[\[\s*hooks\.[A-Za-z]+(\.hooks)?\s*\]\]\s*(#.*)?$")
_HOOKS_HEADER = re.compile(r"^\s*\[\s*hooks(\.[^\]]*)?\s*\]\s*(#.*)?$")
_HOOKS_KEY = re.compile(r"^\s*hooks(\.[A-Za-z_]+)*\s*=")
_SECTION = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")
_OFF = re.compile(r"^\s*(hooks|codex_hooks)\s*=\s*false\b")
TRUST_FIRST = "Codex skips a new hook until you have reviewed and trusted it: open Codex and run /hooks once."
TRUST_NOTE = TRUST_FIRST + " Until then the hourly schedule still covers Codex sessions."


class TomlConflict(ValueError):
    pass


def toml_string(text):
    """A TOML basic string. JSON's escapes are a subset of TOML's."""
    return json.dumps(text, ensure_ascii=True)


def toml_block(entries, matchers):
    lines = [BEGIN]
    for entry in entries:
        lines.append("[[hooks.%s]]" % entry["event"])
        if entry["event"] in matchers:
            lines.append("matcher = %s" % toml_string(matchers[entry["event"]]))
        lines += ["", "[[hooks.%s.hooks]]" % entry["event"], 'type = "command"',
                  "command = %s" % toml_string(entry["command"]),
                  "timeout = %d" % (3 if entry["event"] == "SessionEnd" else 10), ""]
    if lines[-1] == "":
        lines.pop()
    lines.append(END)
    return "\n".join(lines) + "\n"


def toml_scan(text):
    """What a textual look at config.toml finds: {"inline": bool, "block": (start, end) or None}.
    Raises TomlConflict for anything the marked block must not be added next to."""
    lines = text.split("\n")
    begins = [i for i, line in enumerate(lines) if line.strip() == BEGIN]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(begins) != len(ends) or len(begins) > 1 or (begins and begins[0] > ends[0]):
        raise TomlConflict("the agentscan marker lines in config.toml are not one matching pair")
    block = (begins[0], ends[0]) if begins else None
    inline, section = False, ""
    for index, line in enumerate(lines):
        if block and block[0] <= index <= block[1]:
            continue
        head = _SECTION.match(line)
        if head and not line.lstrip().startswith("#"):
            section = head.group(1).strip()
        if _ARRAY_TABLE.match(line):
            inline = True
        elif _HOOKS_HEADER.match(line):
            raise TomlConflict("config.toml defines hooks under a plain `[hooks]` table (line %d)" % (index + 1))
        elif section == "" and _HOOKS_KEY.match(line):
            raise TomlConflict("config.toml sets `hooks` as a key (line %d)" % (index + 1))
        elif section == "features" and _OFF.match(line):
            raise TomlConflict("hooks are switched off in config.toml (`[features]`, line %d)" % (index + 1))
    return {"inline": inline, "block": block}


def toml_without_block(text, block):
    lines = text.split("\n")
    kept = lines[:block[0]] + lines[block[1] + 1:]
    while block[0] > 0 and len(kept) >= block[0] and kept[block[0] - 1] == "" and (
            block[0] == len(kept) or kept[block[0]] == ""):
        del kept[block[0] - 1]      # the blank line we put in front of the block
        break
    return "\n".join(kept)


def _parses(text):
    """True, False, or None when this Python has no TOML parser (3.9, 3.10)."""
    try:
        import tomllib  # noqa: PLC0415
    except ImportError:
        return None
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return True


class Codex(base.MatcherGroups):
    name = "codex"
    label = "Codex CLI"
    source_id = "codex"
    events = (("SessionStart", "notice"), ("SessionEnd", "tick"))
    matchers = {"SessionStart": "startup|resume"}
    timeout = 10                                   # seconds; Codex caps SessionEnd at 3
    doc_url = "https://developers.openai.com/codex/hooks"
    verified = "vendor docs"

    @property
    def note(self):
        # With only the session-start entry installed there is no hourly schedule to fall back on.
        return TRUST_NOTE if base.VERBS is None else TRUST_FIRST

    def handler(self, event, command):
        doc = base.MatcherGroups.handler(self, event, command)
        if event == "SessionEnd":
            doc["timeout"] = 3
        return doc

    def config_dir(self):
        return os.environ.get("CODEX_HOME") or os.path.join(base.home(), ".codex")

    def path(self):
        return os.path.join(self.config_dir(), "hooks.json")

    def toml_path(self):
        return os.path.join(self.config_dir(), "config.toml")

    def by_hand_toml(self):
        return "add this at the end of %s by hand:\n%s" % (self.toml_path(), toml_block(self.entries(),
                                                                                        self.matchers))

    def _toml(self):
        """(text, scan) of config.toml; scan is None when the file is absent."""
        text = base.read_text(self.toml_path())
        return text, (toml_scan(text) if text is not None else None)

    def install(self, dry_run=False):
        try:
            text, scan = self._toml()
        except TomlConflict as exc:
            return base.change(self.name, self.toml_path(), "refused", self.entries(),
                               note="%s, so nothing was changed. If you want the hooks, %s"
                                    % (exc, self.by_hand_toml()))
        use_toml = scan is not None and (scan["block"] is not None or
                                         (scan["inline"] and not os.path.exists(self.path())))
        if not use_toml:
            return base.MatcherGroups.install(self, dry_run)
        body = toml_without_block(text, scan["block"]) if scan["block"] else text
        block = toml_block(self.entries(), self.matchers)
        updated = body.rstrip("\n") + ("\n\n" if body.strip() else "") + block
        if updated == text:
            return base.change(self.name, self.toml_path(), "unchanged", self.entries(), note=self.note)
        if _parses(text) is False or _parses(updated) is False:
            return base.change(self.name, self.toml_path(), "refused", self.entries(),
                               note="config.toml does not parse as TOML %s the block, so nothing was changed. %s"
                                    % ("before adding" if _parses(text) is False else "after adding",
                                       self.by_hand_toml()))
        backup = None
        if not dry_run:
            backup = base.backup_once(self.toml_path(), text)
            base.write_text(self.toml_path(), updated)
        return base.change(self.name, self.toml_path(), "update", self.entries(), backup=backup, note=self.note)

    def remove(self, created=False):
        changes = [base.MatcherGroups.remove(self, created)]
        text = base.read_text(self.toml_path())
        if text is not None and BEGIN in text:
            try:
                scan = toml_scan(text)
            except TomlConflict as exc:
                changes.append(base.change(self.name, self.toml_path(), "refused",
                                           note="%s; remove the agentscan block by hand" % exc))
            else:
                if scan["block"]:
                    base.write_text(self.toml_path(), toml_without_block(text, scan["block"]))
                    changes.append(base.change(self.name, self.toml_path(), "update"))
        done = [c for c in changes if c["action"] != "unchanged"]
        return done[-1] if done else changes[0]

    def status(self):
        found = base.MatcherGroups.status(self)
        if found["state"] != base.PRESENT:
            return found
        text = base.read_text(self.toml_path())
        if text is not None and BEGIN in text and END in text:
            wanted = toml_block(self.entries(), self.matchers)
            found.update(state=base.HOOKED, path=self.toml_path(),
                         events=sorted(event for event, _verb in self.active_events()), note=self.note)
            if wanted not in text:
                found["note"] = ("the entries point at another checkout, interpreter or data root; "
                                 "run: agentscan.py auto enable")
        return found


HARNESS = Codex()
