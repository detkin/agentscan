"""Kiro (CLI V3, IDE): every JSON file in ~/.kiro/hooks/ runs in every workspace. We keep one file of
our own there. `SessionEnd` exists in the CLI only. The file schema is from the vendor's hooks page;
the two trigger names are the event names its hook-types page gives (docs/HOOKS.md)."""

import os

from hooks import base


class Kiro(base.OwnFile):
    name = "kiro"
    label = "Kiro"
    source_id = "kiro"
    events = (("SessionStart", "notice"), ("SessionEnd", "tick"))
    doc_url = "https://kiro.dev/docs/hooks/"
    verified = "vendor docs for the file and its location; trigger names taken from the hook-types page"

    def config_dir(self):
        return os.environ.get("KIRO_HOME") or os.path.join(base.home(), ".kiro")

    def document(self):
        return {"version": "v1",
                "hooks": [{"name": "agentscan-auto-" + verb, "trigger": event,
                           "action": {"type": "command", "command": base.command_line(verb, self.name)},
                           "timeout": 10} for event, verb in self.active_events()]}


HARNESS = Kiro()
