"""Claude Code: user-level hooks in ~/.claude/settings.json (SessionStart, SessionEnd)."""

import os

from hooks import base


class Claude(base.MatcherGroups):
    name = "claude"
    label = "Claude Code"
    source_id = "claude-code"
    events = (("SessionStart", "notice"), ("SessionEnd", "tick"))
    matchers = {"SessionStart": "startup|resume"}
    timeout = 10                                   # seconds
    doc_url = "https://code.claude.com/docs/en/hooks"
    verified = "vendor docs"

    def config_dir(self):
        return os.path.join(base.home(), ".claude")

    def path(self):
        return os.path.join(self.config_dir(), "settings.json")


HARNESS = Claude()
