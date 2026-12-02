"""Qwen Code: user-level hooks in ~/.qwen/settings.json (SessionStart, SessionEnd). Timeouts in seconds."""

import os

from hooks import base


class Qwen(base.MatcherGroups):
    name = "qwen"
    label = "Qwen Code"
    source_id = "qwen"
    events = (("SessionStart", "notice"), ("SessionEnd", "tick"))
    timeout = 10                                   # seconds
    extra = {"name": True}
    doc_url = "https://qwenlm.github.io/qwen-code-docs/en/users/features/hooks/"
    verified = "vendor docs"

    def config_dir(self):
        return os.path.join(base.home(), ".qwen")

    def path(self):
        return os.path.join(self.config_dir(), "settings.json")


HARNESS = Qwen()
