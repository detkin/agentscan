"""The CLI's two handled exception types, importable from any script.

`UserError` and `Blocked` are defined in agentscan.py. When agentscan.py runs as a script it is the
module `__main__`, and a plain `import agentscan` would load a second copy whose exception classes
`main()` does not catch. This module returns the classes `main()` will catch in both cases, so
`errors.UserError is agentscan.UserError` holds in tests and under the real CLI.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _entry_module():
    main = sys.modules.get("__main__")
    main_file = getattr(main, "__file__", None)
    if (main_file and os.path.abspath(main_file) == os.path.join(_HERE, "agentscan.py")
            and hasattr(main, "UserError") and hasattr(main, "Blocked")):
        sys.modules.setdefault("agentscan", main)
        return main
    import agentscan  # noqa: PLC0415
    return agentscan


_entry = _entry_module()
UserError = _entry.UserError
Blocked = _entry.Blocked
VERSION = _entry.VERSION
