"""Cursor: user-level hooks in ~/.cursor/hooks.json ({"version": 1, "hooks": {event: [{"command": ...}]}}).

`stop` (the end of an agent turn) triggers the tick: Cursor staff describe `sessionEnd` as tied to the
window closing and unreliable for running a command. The throttle makes a tick per turn cheap.
Checked against Cursor staff replies on the vendor forum, not the documentation page (docs/HOOKS.md)."""

import os

from hooks import base


class Cursor(base.Harness):
    name = "cursor"
    label = "Cursor"
    source_id = "cursor"
    events = (("sessionStart", "notice"), ("stop", "tick"))
    doc_url = "https://cursor.com/docs/hooks"
    verified = "vendor forum (staff replies); the docs page could not be opened"

    def config_dir(self):
        return os.path.join(base.home(), ".cursor")

    def path(self):
        return os.path.join(self.config_dir(), "hooks.json")

    def empty(self, doc):
        return doc == {} or doc == {"version": 1}

    def add(self, doc):
        doc.setdefault("version", 1)
        hooks = base.expect(doc.setdefault("hooks", {}), dict, "`hooks`")
        entries = self.entries()
        self.strip(doc, prune=False)
        for entry in entries:
            base.expect(hooks.setdefault(entry["event"], []), list,
                        "`hooks.%s`" % entry["event"]).append({"command": entry["command"]})
        return entries

    def strip(self, doc, prune=True):
        hooks = doc.get("hooks")
        if not isinstance(hooks, dict):
            return 0
        removed = 0
        for event in list(hooks):
            rows = hooks[event]
            if not isinstance(rows, list):
                continue
            kept = [row for row in rows if not (isinstance(row, dict) and base.is_ours(row.get("command")))]
            if len(kept) != len(rows):
                removed += len(rows) - len(kept)
                rows[:] = kept
                if not kept and prune:
                    del hooks[event]
        if removed and not hooks and prune:
            del doc["hooks"]
        return removed

    def ours(self, doc):
        hooks = doc.get("hooks")
        return [(event, row["command"]) for event, rows in (hooks.items() if isinstance(hooks, dict) else [])
                for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict) and base.is_ours(row.get("command"))]


HARNESS = Cursor()
