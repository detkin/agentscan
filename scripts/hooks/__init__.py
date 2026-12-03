"""Lifecycle hooks, one module per harness that has a documented user-level hook mechanism.

`HARNESSES` is every harness with a module here. `overview()` adds the tools the collector reads
that have no hook mechanism this project could verify: they are covered by the hourly schedule only.
docs/HOOKS.md records, per tool, what was checked, where, and when.
"""

from collect.sources import SOURCES, present_stores

from hooks import antigravity, base, claude, codex, copilot, cursor, gemini, kiro, qwen

HARNESSES = [m.HARNESS for m in (claude, codex, gemini, cursor, copilot, kiro, qwen, antigravity)]
BY_NAME = dict((h.name, h) for h in HARNESSES)
NO_MECHANISM = "present, no hook mechanism"

# Why a tool the collector reads has no module here. Shown in `auto status`.
WITHOUT_HOOKS = {
    "cowork": "the desktop agent has no user-level command hooks",
    "opencode": "plugins are JavaScript modules, not a config entry; not built (docs/HOOKS.md)",
    "cline": "no hook mechanism could be confirmed in the vendor docs",
    "kilo": "no hook mechanism could be confirmed in the vendor docs",
    "amp": "no hook mechanism found",
    "droid": "the vendor's hooks page could not be opened, so nothing was built",
    "goose": "no hook mechanism found",
}


def trigger_names():
    return sorted(BY_NAME) + ["schedule", "manual"]


def install_all(dry_run=False, verbs=None):
    """Install hooks for every harness present on this machine. Returns the change records.

    `verbs=("notice",)` installs the session-start entry only (`auto enable --notices-only`): entries
    for other events are taken out, and a harness that cannot show a hook's line gets none at all."""
    done = []
    with base.only(verbs):
        for h in HARNESSES:
            if not h.present():
                continue
            if verbs and base.TICK not in verbs and h.name in base.CANNOT_SHOW:
                record = h.remove() if not dry_run else base.change(h.name, h.path(), "unchanged")
                if record["action"] != "unchanged":
                    done.append(record)
                continue
            done.append(h.install(dry_run=dry_run))
    return done


def installed(changes):
    """The harness names a list of change records left hooked."""
    return sorted(set(c["harness"] for c in changes if c["action"] in ("create", "update", "unchanged")
                      and c["entries"]))


def remove_all(created=()):
    """Remove our entries from every harness, present or not. `created` names the files an install made."""
    done = []
    for h in HARNESSES:
        record = h.remove(created=h.path() in created)
        if record["action"] != "unchanged":
            done.append(record)
    return done


def notice_hooks():
    """Labels of the coding agents that have our session-start entry and can show its line to the
    person: where "you are told at your next session start" is true."""
    return [row["label"] for row in overview() if row["state"] == base.HOOKED and row["shows_notice"]
            and any("start" in event.lower() for event in row["events"])]


def overview(verbs=None):
    """One row per tool: hooked, present (hook possible, not installed), present with no hook mechanism,
    or absent. `verbs` says which entries are expected (see `install_all`). `shows_notice` is False
    for a tool whose hooks cannot show the person a line."""
    with base.only(verbs):
        rows = [dict(h.status(), shows_notice=h.name not in base.CANNOT_SHOW) for h in HARNESSES]
    covered = set(h.source_id for h in HARNESSES)
    for source_id, label, _fn in SOURCES:
        if source_id in covered:
            continue
        rows.append({"harness": source_id, "label": label, "source": source_id, "path": None, "events": [],
                     "state": NO_MECHANISM if present_stores(source_id) else base.ABSENT,
                     "note": WITHOUT_HOOKS.get(source_id, "")})
    return rows
