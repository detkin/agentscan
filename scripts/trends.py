"""Detected trends: one encrypted JSONL file per month in the vault.

A trend is written to the file for the month of its `created` timestamp. A status change appends a
new line with the same id to that same file; the last line for an id wins. Every change rewrites
and re-encrypts the whole month file.
"""

import json
import re
import secrets

import audit
import config as config_mod
import jsonio
import memory
import schema
from errors import Blocked, UserError
from vault import layout, open_vault
from vault.base import Conflict

STATUSES = ("detected", "notified", "dismissed")
_MONTH_FILE = re.compile(r"^(\d{4}-\d{2})\.jsonl(\.age)?$")


def months(vault):
    found = set()
    for name in vault.list(layout.TRENDS_DIR):
        match = _MONTH_FILE.match(name)
        if match:
            found.add(match.group(1))
    return sorted(found)


def read_all(vault):
    """[(month, rows)] for every month file, oldest month first."""
    return [(month, memory.read_lines(vault, layout.trends(month))) for month in months(vault)]


def current(by_month):
    """The last line per id across all month files, in the order the ids were first written."""
    last, order = {}, []
    for _, rows in by_month:
        for row in rows:
            if isinstance(row, dict) and row.get("id"):
                if row["id"] not in last:
                    order.append(row["id"])
                last[row["id"]] = row
    return [last[i] for i in order]


def _check(trend):
    try:
        schema.check(trend, "trend")
    except ValueError as exc:
        raise Blocked(str(exc))
    return trend


def _commit(event, build, audit_data):
    """Sync, let `build(vault) -> (month, rows, trend)` decide the new file content, write, audit
    (`audit_data(trend)` gives the event's data: names and numbers, never text) and commit."""
    cfg = config_mod.load()
    config_mod.identity(cfg)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        month, rows, trend = build(vault)
        changed = memory.write_lines(vault, cfg, layout.trends(month), rows)
        changed.append(audit.append(vault, event, trend["id"], audit_data(trend)))
        vault.commit("chore: %s %s" % (event, trend["id"]), changed)
        state["trend"] = trend

    try:
        step()
    except Conflict:
        step()
    return {"event": event, "trend": state["trend"]}


def parse_data(text):
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise UserError("--data is not valid JSON: %s" % exc)
    if not isinstance(data, dict):
        raise UserError("--data must be a JSON object")
    return data


def add(title, description, category, confidence, period_start, period_end, data=None):
    trend = _check({"schema_version": 1, "id": "t-" + secrets.token_hex(4), "title": (title or "").strip(),
                    "description": (description or "").strip(), "category": (category or "").strip(),
                    "confidence": confidence, "period_start": period_start, "period_end": period_end,
                    "supporting_data": data or {}, "status": "detected", "created": jsonio.now_iso()})
    month = layout.month_of(trend["created"])

    def build(vault):
        return month, memory.read_lines(vault, layout.trends(month)) + [trend], trend

    return _commit("trend.add", build,
                   lambda t: {"category": t["category"], "confidence": t["confidence"]})


def set_status(trend_id, status):
    if status not in STATUSES:
        raise UserError("status must be one of: %s" % ", ".join(STATUSES))

    def build(vault):
        by_month = read_all(vault)
        for month, rows in reversed(by_month):
            last = [row for row in rows if isinstance(row, dict) and row.get("id") == trend_id]
            if last:
                trend = _check(dict(last[-1], status=status))
                return month, rows + [trend], trend
        raise UserError("no trend with id %s (see: agentscan.py trends list)" % trend_id)

    return _commit("trend.status", build, lambda t: {"category": t["category"], "status": t["status"]})


def listing(status=None, min_confidence=None):
    cfg = config_mod.load()
    vault = open_vault(cfg)
    vault.sync()
    trends = current(read_all(vault))
    if status:
        trends = [t for t in trends if t.get("status") == status]
    if min_confidence is not None:
        trends = [t for t in trends if (t.get("confidence") or 0) >= min_confidence]
    return trends
