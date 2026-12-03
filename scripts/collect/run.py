"""Run the collector and write the local layer: one Thread per session, Coverage lines and the
Inventory. Also the read side later phases use: iter_threads / load_threads.

Nothing here prints. `collect()` returns a summary without prompt text; the command prints it."""

import hashlib
import json
import os
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone

import paths
from collect import connectors, core
from collect.core import AUTO_MARKER, active_minutes, app_data_dirs, home, iso_z, parse_ts, read_json, redact
from collect.sources import SOURCE_IDS, SOURCES, present_stores

SCHEMA_VERSION = 1
AUTOMATION_MIN = 5  # the same first prompt this many times = scripted, not a person typing
TOKEN_KEYS = ("input", "output", "cache_read", "cache_create")


class UnknownSource(ValueError):
    pass


# ---------------------------------------------------------------- small file helpers

def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _write_json(path, obj):
    _write_text(path, json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def _append_jsonl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n")


# ---------------------------------------------------------------- config (salt and identity)

def _read_config():
    cfg = read_json(paths.config_file())
    return cfg if isinstance(cfg, dict) else {}


def ensure_salt():
    """The salt from config.json, generated and saved once if absent. Other keys are kept."""
    path = paths.config_file()
    cfg = _read_config()
    salt = cfg.get("salt")
    if isinstance(salt, str) and salt:
        return salt
    if os.path.exists(path) and read_json(path) is None:
        raise ValueError("config.json is not valid JSON; fix or remove %s" % path)
    cfg["salt"] = secrets.token_hex(16)
    cfg.setdefault("version", 1)
    _write_json(path, cfg)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return cfg["salt"]


def person():
    """Slug of the identity email in config.json, or "" when no identity is set."""
    identity = _read_config().get("identity")
    email = identity.get("email") if isinstance(identity, dict) else ""
    return paths.person_slug(email if isinstance(email, str) else "")


# ---------------------------------------------------------------- threads

def thread_id(salt, source, native_id):
    return hashlib.sha256((salt + source + str(native_id)).encode("utf-8")).hexdigest()[:16]


def thread_path(source, thread):
    return paths.thread_file(source, thread)


def fingerprint(first_prompt_text):
    """sha256 of the first prompt, lowercased with whitespace collapsed and cut at 400 characters.
    "" for a session without prompts. Two sessions opened by the same script share it."""
    if not first_prompt_text:
        return ""
    return hashlib.sha256(" ".join(first_prompt_text.lower().split())[:400].encode("utf-8")).hexdigest()


def _project_name(project):
    return redact(os.path.basename(str(project).rstrip("/\\"))) if project else ""


def _counts(counter):
    return {k: v for k, v in sorted(counter.items()) if v}


def _relabel(uses, names):
    """`uses` with each mcp:<server> key under its readable name."""
    out = Counter()
    for key, n in (uses or {}).items():
        kind, _, name = key.partition(":")
        out[kind + ":" + names.get(name, name) if kind == "mcp" else key] += n
    return out


def session_to_thread(s, salt, automated=False):
    """A core.Session as the spec's Thread record. MCP servers named only by an id get a readable
    label (collect/connectors.py), the same in the session's counts and in each prompt's uses."""
    names = {server: connectors.label(server, s.mcp_tools.get(server)) for server in s.mcp}
    mcp = Counter()
    for server, n in s.mcp.items():
        mcp[names[server]] += n
    prompts = [{"n": i, "ts": iso_z(p["ts"]), "text": p["text"], "work": _counts(p["work"]),
                "uses": _counts(_relabel(p.get("uses"), names))}
               for i, p in enumerate(s.prompts, 1)]
    return {
        "schema_version": SCHEMA_VERSION,
        "id": str(s.id),
        "thread": thread_id(salt, s.source, s.id),
        "source": s.source,
        "project": _project_name(s.project),
        "started": iso_z(s.start),
        "ended": iso_z(s.end),
        "active_minutes": int(round(active_minutes(s.timestamps))),
        "models": sorted(m for m in s.models if isinstance(m, str) and m and not m.startswith("<")),
        "tokens": {k: int(s.tokens.get(k, 0)) for k in TOKEN_KEYS},
        "prompts": prompts,
        "subagents": [dict(a) for a in s.subagents],
        "tools": _counts(s.tools),
        "skills": _counts(s.skills),
        "mcp_servers": _counts(mcp),
        "slash": _counts(s.slash),
        "signals": _counts(s.signals),
        "automated": bool(automated),
        "first_prompt_fingerprint": fingerprint(prompts[0]["text"] if prompts else ""),
    }


def iter_thread_paths(sources=None):
    root = paths.threads_dir()
    if not os.path.isdir(root):
        return
    for source in sorted(os.listdir(root)):
        sdir = os.path.join(root, source)
        if not os.path.isdir(sdir) or (sources is not None and source not in sources):
            continue
        for name in sorted(os.listdir(sdir)):
            if name.endswith(".json"):
                yield os.path.join(sdir, name)


def iter_threads(since=None, sources=None, include_automated=True):
    """Yield Thread dicts from local/threads. `since` (an aware datetime) keeps threads whose
    last activity is at or after it; `sources` is a collection of thread source names."""
    for path in iter_thread_paths(sources):
        t = read_json(path)
        if not isinstance(t, dict) or not t.get("thread"):
            continue
        if not include_automated and t.get("automated"):
            continue
        if since is not None:
            last = parse_ts(t.get("ended") or t.get("started"))
            if last is not None and last < since:
                continue
        yield t


def load_threads(since=None, sources=None, include_automated=True):
    """All matching threads, oldest first (by `started`, then `thread`)."""
    out = list(iter_threads(since=since, sources=sources, include_automated=include_automated))
    out.sort(key=lambda t: (t.get("started") or "", t.get("thread") or ""))
    return out


def load_thread(thread):
    """One thread by its hash, or None."""
    for path in iter_thread_paths():
        if os.path.basename(path) == thread + ".json":
            t = read_json(path)
            return t if isinstance(t, dict) else None
    return None


def is_own_run(thread):
    """True for the session agentscan's own unattended analysis left behind: its first prompt starts
    with the marker line of modes/auto-analyze.md."""
    prompts = thread.get("prompts") or []
    return bool(prompts) and str(prompts[0].get("text") or "").lstrip().startswith(AUTO_MARKER)


def _flag_automation(records):
    """Set `automated` on this run's records, counting first prompts over them and over the
    threads already on disk, and flag older threads on disk that now cross the threshold.
    Returns how many older thread files were updated."""
    fps = {(r["source"], r["thread"]): r["first_prompt_fingerprint"] for r in records}
    on_disk = {}
    for path in iter_thread_paths():
        t = read_json(path)
        if not isinstance(t, dict) or not t.get("thread"):
            continue
        key = (t.get("source"), t["thread"])
        if key not in fps:
            fps[key] = t.get("first_prompt_fingerprint") or ""
            on_disk[key] = (path, t)
    counts = Counter(fp for fp in fps.values() if fp)
    for r in records:
        fp = r["first_prompt_fingerprint"]
        r["automated"] = bool(fp and counts[fp] >= AUTOMATION_MIN) or is_own_run(r)
    updated = 0
    for key, (path, t) in sorted(on_disk.items()):
        fp = fps[key]
        if ((fp and counts[fp] >= AUTOMATION_MIN) or is_own_run(t)) and not t.get("automated"):
            t["automated"] = True
            _write_json(path, t)
            updated += 1
    return updated


# ---------------------------------------------------------------- inventory (names only)

def _list_names(d, suffix=None, dirs=False):
    if not os.path.isdir(d):
        return []
    out = []
    for n in sorted(os.listdir(d)):
        p = os.path.join(d, n)
        if dirs and os.path.isdir(p) and not n.startswith("."):
            out.append(n)
        elif suffix and n.endswith(suffix):
            out.append(n[: -len(suffix)])
    return out


def _mcp_keys(path, *keys):
    data = read_json(path)
    names = set()
    if not isinstance(data, dict):
        return names
    for k in keys:
        if isinstance(data.get(k), dict):
            names.update(data[k].keys())
    for proj in (data.get("projects") or {}).values() if isinstance(data.get("projects"), dict) else []:
        if isinstance(proj, dict) and isinstance(proj.get("mcpServers"), dict):
            names.update(proj["mcpServers"].keys())
    return names


def inventory():
    """Names of the skills, commands, agents and MCP servers this person has installed.
    No file contents, no config values."""
    h = home()
    claude = os.path.join(h, ".claude")
    codex = os.environ.get("CODEX_HOME") or os.path.join(h, ".codex")
    inv = {"schema_version": SCHEMA_VERSION, "person": person(), "skills": {}, "commands": {},
           "agents": _list_names(os.path.join(claude, "agents"), suffix=".md"), "mcp_servers": {}}
    for label, d in (("claude", os.path.join(claude, "skills")), ("codex", os.path.join(codex, "skills")),
                     ("shared", os.path.join(h, ".agents", "skills")), ("gemini", os.path.join(h, ".gemini", "skills")),
                     ("cursor", os.path.join(h, ".cursor", "skills")), ("kiro", os.path.join(h, ".kiro", "skills")),
                     ("opencode", os.path.join(h, ".config", "opencode", "skills"))):
        names = _list_names(d, dirs=True)
        if names:
            inv["skills"][label] = names
    for label, d, suf in (("claude", os.path.join(claude, "commands"), ".md"),
                          ("codex", os.path.join(codex, "prompts"), ".md"),
                          ("gemini", os.path.join(h, ".gemini", "commands"), ".toml"),
                          ("cursor", os.path.join(h, ".cursor", "commands"), ".md"),
                          ("opencode", os.path.join(h, ".config", "opencode", "command"), ".md")):
        names = _list_names(d, suffix=suf)
        if names:
            inv["commands"][label] = names
    mcp = {
        "claude": _mcp_keys(os.path.join(h, ".claude.json"), "mcpServers")
        | _mcp_keys(os.path.join(claude, "settings.json"), "mcpServers"),
        "gemini": _mcp_keys(os.path.join(h, ".gemini", "settings.json"), "mcpServers"),
        "cursor": _mcp_keys(os.path.join(h, ".cursor", "mcp.json"), "mcpServers"),
        "kiro": _mcp_keys(os.path.join(h, ".kiro", "settings", "mcp.json"), "mcpServers"),
        "copilot": _mcp_keys(os.path.join(h, ".copilot", "mcp-config.json"), "mcpServers"),
        "opencode": _mcp_keys(os.path.join(h, ".config", "opencode", "opencode.json"), "mcp"),
        "amp": _mcp_keys(os.path.join(h, ".config", "amp", "settings.json"), "amp.mcpServers"),
        "vscode": set(),
        "codex": set(),
    }
    for base in app_data_dirs("Code"):
        mcp["vscode"] |= _mcp_keys(os.path.join(base, "User", "mcp.json"), "servers")
    try:
        with open(os.path.join(codex, "config.toml"), encoding="utf-8", errors="replace") as f:
            mcp["codex"] = set(re.findall(r"^\[mcp_servers\.([^\].]+)\]", f.read(), re.M))
    except OSError:
        pass
    inv["mcp_servers"] = {k: sorted(v) for k, v in sorted(mcp.items()) if v}
    return inv


# ---------------------------------------------------------------- the run

def resolve_sources(sources):
    """None, "all", a comma string or a list of source ids -> a list of ids in registry order."""
    if sources is None:
        return list(SOURCE_IDS)
    if isinstance(sources, str):
        sources = [s.strip() for s in sources.split(",")]
    wanted = [s for s in sources if s]
    if not wanted or wanted == ["all"]:
        return list(SOURCE_IDS)
    unknown = sorted(set(wanted) - set(SOURCE_IDS))
    if unknown:
        raise UnknownSource("unknown source(s): %s. Known: %s" % (", ".join(unknown), ", ".join(SOURCE_IDS)))
    return [s for s in SOURCE_IDS if s in wanted]


def _scan(wanted, since):
    """Run each wanted source. Returns (sessions, per-id status) where status is
    {"present": [thread source names], "error": bool, "partial": bool}. `error` means the source
    raised and gave nothing; `partial` means it noted a store it could not read."""
    sessions, status, seen = [], {}, set()
    for sid, label, fn in SOURCES:
        if sid not in wanted:
            continue
        st = {"present": present_stores(sid), "error": False, "partial": False}
        status[sid] = st
        notes_before = len(core.NOTES)
        try:
            got = fn(since)
            st["partial"] = len(core.NOTES) > notes_before
        except Exception as exc:  # noqa: BLE001  one broken store must not stop the others
            core.warn("%s: skipped (%s)" % (label, type(exc).__name__))
            st["error"] = True
            continue
        for s in got:
            key = (s.source, str(s.id))
            if key in seen or not s.prompts:
                continue
            last = s.end or s.start
            if last is not None and last < since:
                continue
            seen.add(key)
            sessions.append((sid, s))
    return sessions, status


def collect(days=30, sources=None, record_coverage=True):
    """Collect the last `days` days from the given source ids (default: all) into the local layer.

    Writes local/threads/{source}/{thread}.json for every human and automated session found
    (overwriting the file of a session seen before, never deleting others), appends one line per
    present store to local/coverage.jsonl and rewrites local/inventory.json.
    `record_coverage=False` leaves coverage.jsonl alone: the automatic tick collects every hour and
    records a scan window once a day, so the file (and what is shared from it) does not grow by a
    line per tool per hour.
    Returns a summary dict that holds counts and names only, never prompt text."""
    wanted = resolve_sources(sources)
    core.reset_run_state()
    salt = ensure_salt()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    since = now - timedelta(days=days)

    found, status = _scan(wanted, since)
    records = [(sid, session_to_thread(s, salt)) for sid, s in found]
    reflagged = _flag_automation([r for _sid, r in records])
    for _sid, r in records:
        _write_json(thread_path(r["source"], r["thread"]), r)

    per_source = {}
    for sid, r in records:
        row = per_source.setdefault(r["source"], {"source_id": sid, "sessions": 0, "human": 0,
                                                  "automated": 0, "prompts": 0})
        row["sessions"] += 1
        row["automated" if r["automated"] else "human"] += 1
        row["prompts"] += len(r["prompts"])
    # A store that is on this machine but had nothing in the window still counts as covered,
    # unless part of it could not be read: then only what was actually collected is claimed.
    for sid in wanted:
        if status[sid]["error"] or status[sid]["partial"]:
            continue
        for name in status[sid]["present"]:
            per_source.setdefault(name, {"source_id": sid, "sessions": 0, "human": 0, "automated": 0,
                                         "prompts": 0})

    who = person()
    _append_jsonl(paths.coverage_file(), [] if not record_coverage else [
        {"schema_version": SCHEMA_VERSION, "person": who, "source": name,
         "captured_start": iso_z(since), "captured_end": iso_z(now),
         "sessions": row["sessions"], "automated_sessions": row["automated"], "scanned_at": iso_z(now)}
        for name, row in sorted(per_source.items())])
    _write_json(paths.inventory_file(), inventory())

    return {
        "days": days,
        "captured_start": iso_z(since),
        "captured_end": iso_z(now),
        "person": who,
        "sources_scanned": wanted,
        "sources_present": [sid for sid in wanted if status[sid]["present"]],
        "sources_failed": [sid for sid in wanted if status[sid]["error"]],
        "sources_unreadable_in_part": [sid for sid in wanted if status[sid]["partial"]],
        "sources": dict(sorted(per_source.items())),
        "sessions": len(records),
        "human_sessions": sum(1 for _s, r in records if not r["automated"]),
        "automated_sessions": sum(1 for _s, r in records if r["automated"]),
        "prompts": sum(len(r["prompts"]) for _s, r in records),
        "threads_written": len(records),
        "older_threads_marked_automated": reflagged,
        "secrets_redacted": sum(core.REDACTION_COUNTS.values()),
        "redactions": dict(sorted(core.REDACTION_COUNTS.items())),
        "coverage_lines": len(per_source) if record_coverage else 0,
        "threads_dir": paths.threads_dir(),
        "notes": list(core.NOTES),
    }
