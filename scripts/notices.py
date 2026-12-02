"""Things the person has to be told at their next session start: local/auto-notice.json.

Automatic mode writes here when a publish stops (auto.py). So does every check of who can read a
person's files (access.py), whether or not automatic mode is on: a reader was added or removed, a
scope key was rotated. Nothing here holds prompt text or a key.
"""

import os

import jsonio
import paths

# The order `auto notice` picks from. A change of who can read comes straight after a publish that
# waits for a confirmation: it is shown once and must not sit behind a notice that stays.
ORDER = ("readers", "readers-changed", "gate", "conflict", "publish", "analysis", "enabled")
READERS_BLOCKED = "readers"
READERS_CHANGED = "readers-changed"


def read():
    try:
        doc = jsonio.read_json(paths.auto_notice_file())
    except (FileNotFoundError, ValueError):
        return []
    rows = doc.get("notices") if isinstance(doc, dict) else None
    rows = [row for row in rows or [] if isinstance(row, dict) and row.get("kind")]
    rank = dict((kind, index) for index, kind in enumerate(ORDER))
    return sorted(rows, key=lambda row: rank.get(row["kind"], len(rank)))


def write(rows):
    path = paths.auto_notice_file()
    if rows:
        jsonio.write_json(path, {"schema_version": 1, "notices": rows})
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def put(kind, message, detail=None, once=False, since=None):
    """Record something the person has to see. Keeps the time it first appeared."""
    rows = read()
    since = next((row.get("since") for row in rows if row["kind"] == kind), None) or since or jsonio.now_iso()
    rows = [row for row in rows if row["kind"] != kind]
    rows.append({"kind": kind, "since": since, "message": message, "detail": detail or {}, "once": bool(once)})
    write(rows)


def clear(*kinds):
    rows = read()
    kept = [row for row in rows if row["kind"] not in kinds]
    if len(kept) != len(rows):
        write(kept)
        return True
    return False


def get(kind):
    return next((row for row in read() if row["kind"] == kind), None)


def line(consume=True):
    """At most one short line for the person, "" when there is nothing. A one-time note is dropped
    once it has been given."""
    rows = read()
    if not rows:
        return ""
    first = rows[0]
    text = "agentscan: %s" % first["message"]
    if len(rows) > 1:
        text += " (and %d more: agentscan.py auto status)" % (len(rows) - 1)
    if consume and first.get("once"):
        write([row for row in rows if row is not first])
    return text
