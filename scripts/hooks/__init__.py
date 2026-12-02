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


def install_all(dry_run=False):
    """Install hooks for every harness present on this machine. Returns the change records."""
    return [h.install(dry_run=dry_run) for h in HARNESSES if h.present()]


def remove_all(created=()):
    """Remove our entries from every harness, present or not. `created` names the files an install made."""
    done = []
    for h in HARNESSES:
        record = h.remove(created=h.path() in created)
        if record["action"] != "unchanged":
            done.append(record)
    return done


def overview():
    """One row per tool: hooked, present (hook possible, not installed), present with no hook mechanism,
    or absent."""
    rows = [h.status() for h in HARNESSES]
    covered = set(h.source_id for h in HARNESSES)
    for source_id, label, _fn in SOURCES:
        if source_id in covered:
            continue
        rows.append({"harness": source_id, "label": label, "source": source_id, "path": None, "events": [],
                     "state": NO_MECHANISM if present_stores(source_id) else base.ABSENT,
                     "note": WITHOUT_HOOKS.get(source_id, "")})
    return rows
