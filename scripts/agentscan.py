#!/usr/bin/env python3
"""agentscan command line. Each file in scripts/commands/ adds its own commands."""

import argparse
import importlib
import os
import pkgutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# When this file runs as a script it is the module `__main__`. Registering it under its own name
# makes `import agentscan` from a command module return this running module, not a second copy.
sys.modules.setdefault("agentscan", sys.modules[__name__])

from errors import VERSION, Blocked, UserError  # noqa: E402,F401  (canonical home: scripts/errors.py; re-exported)


class Parser(argparse.ArgumentParser):
    """argparse exits with 2 on a usage error. Here 2 means a privacy or validation block, which a
    mode must never work around, so a mistyped command is reported as a handled failure (1) instead.
    Sub-parsers are created from this class too."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, "%s: error: %s\n" % (self.prog, message))


def build_parser():
    parser = Parser(prog="agentscan", description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command")
    import commands  # noqa: PLC0415
    for mod in sorted(m.name for m in pkgutil.iter_modules(commands.__path__)):
        module = importlib.import_module("commands." + mod)
        if hasattr(module, "register"):
            module.register(sub)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args) or 0
    except UserError as exc:
        print("agentscan: %s" % exc, file=sys.stderr)
        return 1
    except Blocked as exc:
        print("agentscan: blocked: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
