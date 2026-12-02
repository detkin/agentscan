"""The CLI's two handled exception types and its version. The canonical home of all three.

Raise these from any script: `from errors import UserError, Blocked`. `agentscan.py` imports and
re-exports them, and `main()` catches them there, so `errors.UserError is agentscan.UserError`
holds whether agentscan.py runs as a script (`__main__`) or is imported by a test.
"""

VERSION = "0.1.0"


class UserError(Exception):
    """A handled failure: message to stderr, exit code 1."""


class Blocked(Exception):
    """A privacy or validation block: message to stderr, exit code 2."""
