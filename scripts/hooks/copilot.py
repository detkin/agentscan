"""GitHub Copilot CLI: every *.json file in ~/.copilot/hooks/ (or $COPILOT_HOME/hooks/) is loaded.
We keep one file of our own there: sessionStart and sessionEnd. Timeouts are in seconds."""

import os

from hooks import base


class Copilot(base.OwnFile):
    name = "copilot"
    label = "GitHub Copilot CLI"
    source_id = "copilot"
    events = (("sessionStart", "notice"), ("sessionEnd", "tick"))
    doc_url = "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference"
    verified = "vendor docs"

    def config_dir(self):
        return os.environ.get("COPILOT_HOME") or os.path.join(base.home(), ".copilot")

    def document(self):
        return {"version": 1,
                "hooks": dict((entry["event"], [{"type": "command", "bash": entry["command"], "timeoutSec": 10}])
                              for entry in self.entries())}


HARNESS = Copilot()
