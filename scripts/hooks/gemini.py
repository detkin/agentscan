"""Gemini CLI: user-level hooks in ~/.gemini/settings.json (SessionStart, SessionEnd).
Timeouts are in milliseconds and a hook may print nothing but JSON on stdout."""

import os

from hooks import base


class Gemini(base.MatcherGroups):
    name = "gemini"
    label = "Gemini CLI"
    source_id = "gemini"
    events = (("SessionStart", "notice"), ("SessionEnd", "tick"))
    timeout = 10000                                # milliseconds
    extra = {"name": True}
    doc_url = "https://geminicli.com/docs/hooks/reference/"
    verified = "vendor docs"

    def config_dir(self):
        return os.path.join(base.home(), ".gemini")

    def path(self):
        return os.path.join(self.config_dir(), "settings.json")


HARNESS = Gemini()
