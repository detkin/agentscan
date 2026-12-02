"""Append audit events to the vault's clear-text audit log."""

import json

import jsonio
import schema
from vault import layout


def append(vault, event, target, data=None, actor=None, ts=None):
    """Append one event to this month's audit file. Returns the vault path to pass to vault.commit().

    `data` must hold counts and names only, never content.
    """
    ts = ts or jsonio.now_iso()
    record = {"ts": ts, "actor": actor or vault.actor(), "event": event, "target": target or "",
              "data": data or {}}
    schema.check(record, "audit")
    rel = layout.audit(layout.month_of(ts))
    try:
        existing = vault.read(rel)
    except FileNotFoundError:
        existing = b""
    if existing and not existing.endswith(b"\n"):
        existing += b"\n"
    vault.write(rel, existing + (jsonio.canonical_json(record) + "\n").encode("utf-8"))
    return rel


def read(vault, month):
    """Every event in one month's audit file, oldest first."""
    try:
        text = vault.read(layout.audit(month)).decode("utf-8")
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]
