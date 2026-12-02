"""How every command prints its result: one JSON document with --json, plain lines without."""

import sys

import jsonio


def add_json_flag(parser):
    parser.add_argument("--json", action="store_true", help="print exactly one JSON document to stdout")


def emit(args, doc, lines=None):
    """Print `doc` as JSON when --json was given, else the human lines (a string or a list of strings)."""
    if getattr(args, "json", False):
        sys.stdout.write(jsonio.dumps_json(doc))
        return
    if lines is None:
        sys.stdout.write(jsonio.dumps_json(doc))
        return
    if isinstance(lines, str):
        lines = [lines]
    for line in lines:
        print(line)
