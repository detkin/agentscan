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

VERSION = "0.1.0"


class UserError(Exception):
    """A handled failure: message to stderr, exit code 1."""


class Blocked(Exception):
    """A privacy or validation block: message to stderr, exit code 2."""


def build_parser():
    parser = argparse.ArgumentParser(prog="agentscan", description=__doc__)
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
