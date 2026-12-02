"""JSON and JSONL reading and writing in the one format the spec allows."""

import datetime
import json
import os


def now_iso():
    """Current time as an ISO 8601 UTC string ending in Z, to the second."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_json(obj):
    """Compact, key-sorted JSON text. Equal objects always give equal text (used for fingerprints)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def dumps_json(obj):
    """The text write_json writes: indent 1, sorted keys, trailing newline."""
    return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def dumps_jsonl(rows):
    """The text write_jsonl writes: one compact, key-sorted object per line."""
    return "".join(canonical_json(row) + "\n" for row in rows)


def loads_jsonl(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _ensure_parent(path):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _write_text(path, text):
    _ensure_parent(path)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(tmp, path)


def read_json(path, default=None):
    """Parse a JSON file. Returns `default` when the file is absent and a default was given."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def write_json(path, obj):
    _write_text(path, dumps_json(obj))


def read_jsonl(path):
    """Parse a JSONL file into a list. An absent file is an empty list."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return loads_jsonl(handle.read())
    except FileNotFoundError:
        return []


def write_jsonl(path, rows):
    _write_text(path, dumps_jsonl(rows))


def append_jsonl(path, row):
    _ensure_parent(path)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(canonical_json(row) + "\n")
