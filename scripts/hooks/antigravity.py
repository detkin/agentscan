"""Google Antigravity (app, IDE and CLI): global hooks in ~/.gemini/config/hooks.json.

The file maps a hook name to its events. Ours is the one named `agentscan`. There is no session-end
event; `Stop` (the execution loop ends) triggers the tick. Timeouts are in seconds."""

import os

from hooks import base

KEY = "agentscan"


class Antigravity(base.Harness):
    name = "antigravity"
    label = "Google Antigravity"
    source_id = "antigravity"
    events = (("SessionStart", "notice"), ("Stop", "tick"))
    doc_url = "https://antigravity.google/docs/hooks"
    verified = "vendor docs"

    def config_dir(self):
        return os.path.join(base.home(), ".gemini", "config")

    def present(self):
        root = os.path.join(base.home(), ".gemini")
        return os.path.isdir(self.config_dir()) or any(
            os.path.isdir(os.path.join(root, name)) for name in ("antigravity", "antigravity-ide",
                                                                 "antigravity-cli"))

    def path(self):
        return os.path.join(self.config_dir(), "hooks.json")

    def own_folders(self):
        return (self.config_dir(),)

    def add(self, doc):
        entries = self.entries()
        if KEY in doc and not self.ours(doc):
            raise base.Conflict("a hook named `%s` that agentscan did not write is already in the file" % KEY)
        doc[KEY] = dict((entry["event"], [{"type": "command", "command": entry["command"], "timeout": 10}])
                        for entry in entries)
        return entries

    def strip(self, doc, prune=True):
        if not self.ours(doc):
            return 0
        removed = len(doc[KEY])
        del doc[KEY]
        return removed

    def ours(self, doc):
        mine = doc.get(KEY)
        found = []
        for event, handlers in (mine.items() if isinstance(mine, dict) else []):
            for handler in handlers if isinstance(handlers, list) else []:
                if isinstance(handler, dict) and base.is_ours(handler.get("command")):
                    found.append((event, handler["command"]))
        return found


HARNESS = Antigravity()
