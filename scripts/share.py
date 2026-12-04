"""Build the shareable plaintext under local/shared/ and work out what a publish has to write.

`local/shared/` mirrors `people/{person}/` in the vault, without the `.age` suffix. A build rewrites
whole files from the local analysis output; nothing here encrypts or touches the vault's person files.
"""

import hashlib
import json
import os

import config as config_mod
import jsonio
import paths
import schema
from errors import UserError
from vault import layout, open_vault

LOCAL_ONLY_KEYS = ("session_id", "first_prompt", "last_prompt", "text")
OK = "ok"
# status.json needs a timestamp before the first publish; this one means "never published".
NEVER_PUBLISHED = "1970-01-01T00:00:00Z"
STATE_VERSION = 1

KINDS = ((layout.REL_EPISODES_DIR, ".jsonl", "episode"), (layout.REL_COVERAGE_DIR, ".jsonl", "coverage"),
         (layout.REL_SUMMARIES_DIR, ".json", "summary"))


# ---------------------------------------------------------------- local/shared/ as a tree

def kind_of(rel):
    """The schema name for a path under local/shared/ (`episodes/2026-11.jsonl` -> `episode`), or None."""
    if rel == layout.REL_INVENTORY:
        return "inventory"
    if rel == layout.REL_STATUS:
        return "status"
    parts = rel.split("/")
    if len(parts) == 2:
        for folder, suffix, kind in KINDS:
            if parts[0] == folder and parts[1].endswith(suffix):
                try:
                    layout.month_of(parts[1][:-len(suffix)])
                except ValueError:
                    return None
                if len(parts[1]) == 7 + len(suffix):
                    return kind
    return None


def shared_files():
    """Every file under local/shared/, as sorted forward-slash relative paths."""
    root = paths.shared_dir()
    found = []
    for folder, _, names in os.walk(root):
        for name in names:
            found.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
    return sorted(found)


def shared_path(rel):
    return paths.shared_dir(*rel.split("/"))


def read_shared(rel):
    with open(shared_path(rel), "rb") as handle:
        return handle.read()


def months_in(folder, suffix):
    """The YYYY-MM names present in one folder of local/shared/."""
    return sorted(rel.split("/")[1][:-len(suffix)] for rel in shared_files()
                  if rel.split("/")[0] == folder and kind_of(rel))


def shared_periods():
    """Every period that has a shared summary."""
    return months_in(layout.REL_SUMMARIES_DIR, ".json")


def status_periods():
    """The periods status.json lists: every month that has shared episodes or a shared summary.

    A month with episodes and no summary yet is still published, so it is listed; the reader works
    out the same list from the file names when a status file is absent. Coverage months are not
    counted: a scan window says what was looked at, not that anything was shared for the month."""
    return sorted(set(shared_periods()) | set(months_in(layout.REL_EPISODES_DIR, ".jsonl")))


# ---------------------------------------------------------------- project sharing

def manifest_policy(cfg, sync=False):
    """The vault manifest's policy block, {} when there is no vault, no manifest or it cannot be read."""
    try:
        vault = open_vault(cfg)
        if sync:
            try:
                vault.sync()
            except UserError:
                pass   # offline: fall back to the copy on disk
        doc = json.loads(vault.read(layout.MANIFEST).decode("utf-8"))
    except (UserError, NotImplementedError, OSError, ValueError):
        return {}
    policy = doc.get("policy") if isinstance(doc, dict) else None
    return policy if isinstance(policy, dict) else {}


def manifest_work_types(cfg, sync=False):
    """The work-type labels the vault asks everyone to use, [] when it defines none (or there is no vault)."""
    labels = manifest_policy(cfg, sync).get("work_types")
    return [str(label) for label in labels] if isinstance(labels, list) else []


def projects_shared(cfg, sync=False):
    """True only when the person turned project sharing on AND the vault's policy allows it."""
    if (cfg.get("share") or {}).get("projects") is not True:
        return False
    return manifest_policy(cfg, sync).get("share_projects") is True


# ---------------------------------------------------------------- build

def _month(record, key, what, line):
    try:
        return layout.month_of(record.get(key) if isinstance(record, dict) else None)
    except ValueError:
        raise UserError("%s line %d has no usable `%s` timestamp; rebuild the local analysis first"
                        % (what, line, key))


def _shareable_episode(episode, person, keep_projects):
    out = dict((k, v) for k, v in episode.items() if k not in LOCAL_ONLY_KEYS)
    out["person"] = person
    if not keep_projects:
        out["project"] = ""
        out["ticket"] = ""
    return out


def _episodes_by_month(person, keep_projects):
    """({month: [shareable episodes]}, {month: held-back count}) from local/episodes.jsonl."""
    by_month, held = {}, {}
    for number, episode in enumerate(jsonio.read_jsonl(paths.episodes_file()), 1):
        month = _month(episode, "started", "local/episodes.jsonl", number)
        if episode.get("sensitivity") != OK:
            held[month] = held.get(month, 0) + 1
            continue
        by_month.setdefault(month, []).append(_shareable_episode(episode, person, keep_projects))
    for rows in by_month.values():
        rows.sort(key=lambda e: (str(e.get("started")), str(e.get("id"))))
    return by_month, held


def _hidden_sessions():
    """[(source, started, ended)] of every session whose episodes are all sensitive.

    Such a session must not show up anywhere in what is shared, the scan windows included: a
    per-tool session count that is one higher than the sessions a reader can see would say which
    tool the held-back session was in."""
    threads = {}
    for episode in jsonio.read_jsonl(paths.episodes_file()):
        if not isinstance(episode, dict):
            continue
        row = threads.setdefault(str(episode.get("thread")), {"source": str(episode.get("source")), "ok": False,
                                                              "started": "", "ended": ""})
        if episode.get("sensitivity") == OK:
            row["ok"] = True
        started, ended = str(episode.get("started") or ""), str(episode.get("ended") or "")
        row["started"] = min(row["started"] or started, started)
        row["ended"] = max(row["ended"], ended)
    return [(row["source"], row["started"], row["ended"]) for row in threads.values() if not row["ok"]]


def _visible_sessions(row, hidden):
    """A scan window's session count without the sessions that are sensitive throughout.

    A hidden session is taken out of every window of its tool that its own time span touches. That can
    take it out of a window it was not counted in (the count then understates), never the reverse."""
    total, automated = row.get("sessions"), row.get("automated_sessions")
    if not isinstance(total, int) or isinstance(total, bool):
        return total
    start, end = str(row.get("captured_start")), str(row.get("captured_end"))
    gone = sum(1 for source, started, ended in hidden
               if source == str(row.get("source")) and started <= end and ended >= start)
    floor = automated if isinstance(automated, int) and not isinstance(automated, bool) else 0
    return max(total - gone, floor, 0) if gone else total


def _wider(row, kept):
    start, kept_start = str(row.get("captured_start")), str(kept.get("captured_start"))
    if start != kept_start:
        return start < kept_start
    return str(row.get("scanned_at")) >= str(kept.get("scanned_at"))


def _coverage_by_month(person, hidden=()):
    """{month: [coverage lines]}. The same window scanned again keeps its latest scan. Every
    collect records a window ending when it ran, so several runs on one day are several windows:
    of those, one line per source and UTC day of scanning, the widest (the latest on a tie), whose
    session count is that window's."""
    windows = {}
    for number, line in enumerate(jsonio.read_jsonl(paths.coverage_file()), 1):
        month = _month(line, "captured_end", "local/coverage.jsonl", number)
        row = dict(line)
        row["person"] = person
        row["sessions"] = _visible_sessions(row, hidden)
        key = (month, str(row.get("source")), str(row.get("captured_start")), str(row.get("captured_end")))
        if key not in windows or str(row.get("scanned_at")) >= str(windows[key].get("scanned_at")):
            windows[key] = row
    latest = {}
    for (month, source, _start, _end), row in windows.items():
        key = (month, source, str(row.get("scanned_at"))[:10])
        if key not in latest or _wider(row, latest[key]):
            latest[key] = row
    by_month = {}
    for key in sorted(latest):
        by_month.setdefault(key[0], []).append(latest[key])
    return by_month


def _local_summary_periods():
    folder = paths.summaries_dir()
    if not os.path.isdir(folder):
        return []
    return sorted(name[:-5] for name in os.listdir(folder)
                  if name.endswith(".json") and _is_month(name[:-5]))


def _is_month(text):
    try:
        return len(text) == 7 and bool(layout.rel_summary(text))
    except ValueError:
        return False


def _summary(period, person):
    try:
        doc = jsonio.read_json(paths.summary_file(period))
    except FileNotFoundError:
        return None
    except ValueError as exc:
        raise UserError("local summary %s is not valid JSON: %s" % (period, exc))
    if not isinstance(doc, dict):
        raise UserError("local summary %s must hold a JSON object" % period)
    doc = dict(doc)
    doc["person"] = person
    # The summary schema is strict and has no field that can name a project (only the totals.projects
    # count), so a summary that passes it carries nothing project-specific.
    errors = schema.validate(doc, schema.load("summary"))
    if errors:
        raise UserError("local summary %s does not match the summary schema (%d problems, first: %s); "
                        "run: agentscan.py summary build --period %s" % (period, len(errors), errors[0], period))
    if doc.get("period") != period:
        raise UserError("local summary %s says it is for period %r; rebuild it" % (period, doc.get("period")))
    return doc


def _inventory(person):
    try:
        doc = jsonio.read_json(paths.inventory_file())
    except FileNotFoundError:
        doc = {}
    except ValueError as exc:
        raise UserError("local/inventory.json is not valid JSON: %s" % exc)
    doc = dict(doc) if isinstance(doc, dict) else {}
    out = {"schema_version": 1, "skills": {}, "commands": {}, "agents": [], "mcp_servers": {}}
    out.update(doc)
    out["person"] = person
    return out


def _remove(rel):
    try:
        os.remove(shared_path(rel))
    except FileNotFoundError:
        return False
    return True


def read_state():
    """What the last publish from this data root wrote: per-file plaintext hashes and the fingerprint of the scope keys."""
    try:
        state = jsonio.read_json(state_file())
    except (FileNotFoundError, ValueError):
        state = None
    if not isinstance(state, dict) or not isinstance(state.get("files"), dict):
        state = {}
    return {"version": STATE_VERSION, "vault": state.get("vault") or "", "person": state.get("person") or "",
            "scopes_fingerprint": state.get("scopes_fingerprint") or "",
            "last_published": state.get("last_published") or "", "files": dict(state.get("files") or {}),
            "scopes": state.get("scopes") if isinstance(state.get("scopes"), list) else None}


def state_file():
    return paths.publish_state_file()


def write_status(person, last_published=None):
    """(Re)write local/shared/status.json from the shared episodes and summaries. Returns the record."""
    record = {"schema_version": 1, "person": person, "periods": status_periods(),
              "last_published": last_published or read_state()["last_published"] or NEVER_PUBLISHED}
    jsonio.write_json(shared_path(layout.REL_STATUS), record)
    return record


def build(period=None):
    """Write the shareable plaintext into local/shared/. Returns counts, never content.

    With `period` only that month's episodes, coverage and summary are rewritten; without it every
    month that has data is. Either way inventory.json and status.json are rewritten and shared month
    files whose month no longer has local data are removed.
    """
    cfg = config_mod.load()
    person = config_mod.person(cfg)
    if period is not None:
        try:
            layout.month_of(period)
            if len(period) != 7:
                raise ValueError(period)
        except ValueError:
            raise UserError("--period takes a month as YYYY-MM, got: %s" % period)
    keep_projects = projects_shared(cfg, sync=True)
    episodes, held = _episodes_by_month(person, keep_projects)
    coverage = _coverage_by_month(person, _hidden_sessions())
    summary_periods = _local_summary_periods()
    files, removed = {}, []

    def wanted(month):
        return period is None or month == period

    for folder, source, rel_of in ((layout.REL_EPISODES_DIR, episodes, layout.rel_episodes),
                                   (layout.REL_COVERAGE_DIR, coverage, layout.rel_coverage)):
        for month in sorted(source):
            if wanted(month):
                jsonio.write_jsonl(shared_path(rel_of(month)), source[month])
        for month in months_in(folder, ".jsonl"):
            if month not in source and _remove(rel_of(month)):
                removed.append(rel_of(month))
    for month in summary_periods:
        if wanted(month):
            jsonio.write_json(shared_path(layout.rel_summary(month)), _summary(month, person))
    for month in shared_periods():
        if month not in summary_periods and _remove(layout.rel_summary(month)):
            removed.append(layout.rel_summary(month))
    jsonio.write_json(shared_path(layout.REL_INVENTORY), _inventory(person))
    write_status(person)

    for rel in shared_files():
        kind = kind_of(rel)
        if kind in ("episode", "coverage"):
            files[rel] = len(jsonio.read_jsonl(shared_path(rel)))
        elif kind:
            files[rel] = 1
    return {"person": person, "shared_dir": paths.shared_dir(), "period": period or "",
            "projects_shared": keep_projects, "files": files,
            "removed": sorted(removed),
            "episode_months": months_in(layout.REL_EPISODES_DIR, ".jsonl"),
            "periods": status_periods(),
            "summary_periods": shared_periods(),
            "episodes": sum(n for rel, n in files.items() if kind_of(rel) == "episode"),
            "sensitive_held_back": sum(n for m, n in held.items() if period is None or m == period)}


# ---------------------------------------------------------------- what a publish has to write

def sha256(data):
    return hashlib.sha256(data).hexdigest()


def publishable_files():
    """{rel: plaintext bytes} for everything under local/shared/ that goes through encryption
    (everything except status.json, which the vault holds in the clear)."""
    return dict((rel, read_shared(rel)) for rel in shared_files() if rel != layout.REL_STATUS)


def held_back(period=None):
    """How many local episodes are not `ok` and so stay out of everything shared."""
    count = 0
    for episode in jsonio.read_jsonl(paths.episodes_file()):
        if isinstance(episode, dict) and episode.get("sensitivity") == OK:
            continue
        started = episode.get("started") if isinstance(episode, dict) else ""
        if period is None or str(started or "")[:7] == period:
            count += 1
    return count
