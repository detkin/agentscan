"""The reader's side of a vault: decrypt what the reader key opens into cache/reader/, and read that cache.

`sync()` rebuilds the cache from scratch every time, so a file that was removed from the vault or
that the key can no longer open does not linger. It decrypts only what changed: the cache keeps the
sha256 of every ciphertext it opened (`opened.json`), and a file whose ciphertext is the same as at
the last sync is copied from the old cache instead of being decrypted again. With 100 people that
is the difference between a few files and a few thousand age runs. Everything else in this module
reads the cache only; `query.py` and `report.py` never touch the vault.
"""

import hashlib
import json
import os
import re
import shutil

import config as config_mod
import agecrypt
import jsonio
import paths
import readers
import schema
import teams as team_names
import scopekeys
import store
from errors import UserError
from vault import layout, open_vault

PUBLISHED = "published"
UNREADABLE = "unreadable"
MISSING = "missing"
READER = "reader"
STATES = (PUBLISHED, UNREADABLE, MISSING, READER)
# The key each state is listed and counted under in `counts`, `scope` and report coverage.
READERS = "readers"
LIST_KEYS = ((PUBLISHED, PUBLISHED), (UNREADABLE, UNREADABLE), (MISSING, MISSING), (READER, READERS))

INDEX = "index.json"
OPENED = "opened.json"
NEEDS_KEY = ("no reader key on this machine: only unencrypted files were read. "
             "A reader key is required to open what people publish (agentscan.py readers keygen).")

_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_MONTH_FILE = re.compile(r"^(\d{4}-\d{2})\.(jsonl|json)$")
_PERSON_DIRS = ((layout.REL_COVERAGE_DIR, "jsonl"), (layout.REL_EPISODES_DIR, "jsonl"),
                (layout.REL_SUMMARIES_DIR, "json"))


# --- sync: vault -> cache ---

def _pick(names):
    """Clear names to the vault name to read, preferring the encrypted form when both exist."""
    chosen = {}
    for name in names:
        plain = layout.clear(name)
        if plain not in chosen or name.endswith(layout.AGE):
            chosen[plain] = name
    return chosen


def _person_files(vault, person):
    """Vault paths of a person's data files (everything but status.json), sorted."""
    base = layout.person_dir(person)
    found = []
    top = _pick(vault.list(base))
    if layout.REL_INVENTORY in top:
        name = top[layout.REL_INVENTORY]
        found.append(layout.person_file(person, name, encrypt=name.endswith(layout.AGE)))
    for sub, ext in _PERSON_DIRS:
        for plain, name in sorted(_pick(vault.list(layout.join(base, sub))).items()):
            match = _MONTH_FILE.match(plain)
            if match and match.group(2) == ext:
                found.append(layout.person_file(person, layout.join(sub, name), encrypt=name.endswith(layout.AGE)))
    return found


class _Opener(object):
    """Opens vault files for one sync. `key` is the reader's scopekeys.Keyring, or None without a
    reader key. `previous` is the cache the last sync left: a file whose ciphertext hash is the one
    recorded there is read back from it instead of being decrypted. The record is trusted only when
    this reader holds every key it held then, so losing a key never leaves plaintext it could not open."""

    def __init__(self, key, previous):
        self.key, self.previous = key, previous
        self.known, self.seen = {}, {}
        self.decrypted = self.reused = 0
        if not key:
            return
        try:
            doc = jsonio.read_json(os.path.join(previous, OPENED))
            held_then = set((h["scope"], h["generation"]) for h in doc["held"])
            known = dict(doc["files"])
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
            return
        if held_then <= set((h["scope"], h["generation"]) for h in key.held()):
            self.known = known

    def open(self, vault, rel):
        """Plaintext of a vault file. Raises agecrypt.CryptError when it is encrypted and no key the
        reader holds opens it."""
        data = vault.read(rel)
        if not rel.endswith(layout.AGE):
            return data
        if not self.key:
            raise agecrypt.CryptError("no reader key")
        digest = hashlib.sha256(data).hexdigest()
        if self.known.get(rel) == digest:
            try:
                with open(os.path.join(self.previous, *layout.clear(rel).split("/")), "rb") as handle:
                    plain = handle.read()
                self.seen[rel] = digest
                self.reused += 1
                return plain
            except OSError:
                pass
        plain = store.unpack(self.key.decrypt(data))
        self.seen[rel] = digest
        self.decrypted += 1
        return plain

    def save(self, root):
        if self.key:
            jsonio.write_json(os.path.join(root, OPENED), {"held": self.key.held(), "files": self.seen})


def _put(root, rel, data):
    path = os.path.join(root, *layout.clear(rel).split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _months_of(rels):
    months = set()
    for rel in rels:
        match = _MONTH_FILE.match(layout.clear(rel).rsplit("/", 1)[-1])
        if match:
            months.add(match.group(1))
    return sorted(months)


def by_state(people):
    """{list key: [person]} for people records, one list per state, each in the order given.
    A state is listed under its own name, except `reader`, which is listed under `readers`."""
    return dict((key, [p["person"] for p in people if p.get("state") == state]) for state, key in LIST_KEYS)


def _sync_person(vault, person, entry, opener, root, reader_slugs=()):
    record = {"person": person, "name": entry.get("name") or "", "email": entry.get("email") or "",
              "role": entry.get("role") or "", "teams": team_names.stored_list(entry.get("teams")),
              "state": MISSING, "periods": [], "last_published": None, "files": 0}
    status_raw = None
    try:
        status_raw = vault.read(layout.status(person))
        status = json.loads(status_raw.decode("utf-8"))
        if not isinstance(status, dict):
            raise ValueError("not an object")
    except FileNotFoundError:
        status = None
    except ValueError:
        status, status_raw = None, None
    rels = _person_files(vault, person)
    if status is None and not rels:
        # Nothing in the vault. Someone listed in readers.json is here to read, not to publish:
        # they are a `reader`, not a publisher who is missing.
        if person in reader_slugs:
            record["state"] = READER
        return record
    if status is not None:
        record["last_published"] = status.get("last_published")
        record["periods"] = sorted(p for p in status.get("periods") or [] if isinstance(p, str))
        _put(root, layout.status(person), status_raw)
    else:
        record["periods"] = _months_of(r for r in rels if r.split("/")[-2:-1] != [layout.REL_COVERAGE_DIR])
    opened = []
    try:
        for rel in rels:
            opened.append((rel, opener.open(vault, rel)))
    except agecrypt.CryptError:
        record["state"] = UNREADABLE
        return record
    for rel, data in opened:
        _put(root, rel, data)
    record["state"] = PUBLISHED
    record["files"] = len(opened)
    return record


def _sync_shared(vault, opener, root):
    """Reports, facts and trends. Returns what was opened and what the key could not open."""
    result = {"reports": [], "reports_unreadable": [], "facts": "absent", "trends": [], "trends_unreadable": []}
    for report_id in vault.list(layout.REPORTS_DIR):
        try:
            base = layout.report_dir(report_id)
        except ValueError:
            continue
        names = _pick(vault.list(base))
        if "report.json" not in names:
            continue
        try:
            opened = [(layout.join(base, names[plain]), opener.open(vault, layout.join(base, names[plain])))
                      for plain in ("report.json", "report.md", "report.html") if plain in names]
        except agecrypt.CryptError:
            result["reports_unreadable"].append(report_id)
            if vault.exists(layout.report_team_md(report_id)):
                _put(root, layout.report_team_md(report_id), vault.read(layout.report_team_md(report_id)))
            continue
        for rel, data in opened:
            _put(root, rel, data)
        if vault.exists(layout.report_team_md(report_id)):
            _put(root, layout.report_team_md(report_id), vault.read(layout.report_team_md(report_id)))
        result["reports"].append(report_id)
    for rel in (layout.facts(), layout.clear(layout.facts())):
        if vault.exists(rel):
            try:
                _put(root, rel, opener.open(vault, rel))
                result["facts"] = "ok"
            except agecrypt.CryptError:
                result["facts"] = UNREADABLE
            break
    for plain, name in sorted(_pick(vault.list(layout.TRENDS_DIR)).items()):
        match = _MONTH_FILE.match(plain)
        if not match or match.group(2) != "jsonl":
            continue
        rel = layout.trends(match.group(1))
        rel = rel if name.endswith(layout.AGE) else layout.clear(rel)
        try:
            _put(root, rel, opener.open(vault, rel))
            result["trends"].append(match.group(1))
        except agecrypt.CryptError:
            result["trends_unreadable"].append(match.group(1))
    return result


def load_manifest(vault):
    try:
        raw = vault.read(layout.MANIFEST)
    except FileNotFoundError:
        raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    try:
        return schema.check(json.loads(raw.decode("utf-8")), "manifest")
    except ValueError as exc:
        raise UserError("the vault's agentscan.json is not valid: %s" % exc)


def roster_by_person(manifest):
    return dict((paths.person_slug(entry.get("email")), entry) for entry in manifest.get("roster") or []
                if paths.person_slug(entry.get("email")))


def sync():
    """Pull the vault and rebuild cache/reader/. Returns the index document that was written."""
    cfg = config_mod.load()
    vault = open_vault(cfg)
    vault.sync()
    manifest = load_manifest(vault)
    has_key = os.path.isfile(paths.reader_key())
    if has_key and not shutil.which("age"):
        raise UserError("the `age` binary is not installed; see https://github.com/FiloSottile/age")
    roster = roster_by_person(manifest)
    readers_doc = readers.load(vault)
    # Unwrap the scope keys this reader holds once; every file is then tried against all of them.
    key = scopekeys.Keyring(vault, readers_doc=readers_doc) if has_key else None
    reader_slugs = set(paths.person_slug(r.get("email")) for r in readers_doc.get("readers") or [])
    reader_slugs.discard("")
    persons = set(roster)
    persons.update(name for name in vault.list(layout.PEOPLE_DIR) if _SLUG.match(name))

    final = paths.reader_cache()
    building = paths.reader_cache_building()
    shutil.rmtree(building, ignore_errors=True)
    os.makedirs(building)
    try:
        os.chmod(building, 0o700)
    except OSError:
        pass
    opener = _Opener(key, final)
    try:
        people = [_sync_person(vault, person, roster.get(person) or {}, opener, building, reader_slugs)
                  for person in sorted(persons)]
        shared = _sync_shared(vault, opener, building)
        counts = dict((name, len(listed)) for name, listed in by_state(people).items())
        index = {"schema_version": 1, "synced_at": jsonio.now_iso(),
                 "vault": {"type": vault.kind, "url": (cfg.get("vault") or {}).get("url")},
                 "org": manifest.get("org"), "reader_key": bool(key),
                 "scope_keys": key.held() if key else [],
                 "counts": counts, "people": people, "shared": shared,
                 "files": {"decrypted": opener.decrypted, "reused": opener.reused}}
        if not key:
            index["note"] = NEEDS_KEY
        jsonio.write_json(os.path.join(building, INDEX), index)
        opener.save(building)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(building, final)
    finally:
        shutil.rmtree(building, ignore_errors=True)
    return index


# --- reading the cache ---

def cache_path(rel):
    """Local path of the decrypted copy of a vault path."""
    return paths.reader_cache(*layout.clear(rel).split("/"))


def load_index():
    try:
        index = jsonio.read_json(paths.reader_index_file())
    except FileNotFoundError:
        raise UserError("no reader cache yet; run: agentscan.py sync")
    except ValueError as exc:
        raise UserError("the reader cache index is not valid JSON (%s); run: agentscan.py sync" % exc)
    if not isinstance(index, dict) or not isinstance(index.get("people"), list):
        raise UserError("the reader cache index is not valid; run: agentscan.py sync")
    return index


def _read(path, lines):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        return jsonio.loads_jsonl(text) if lines else json.loads(text)
    except ValueError as exc:
        raise UserError("cached file %s is not valid JSON (%s); run: agentscan.py sync" % (path, exc))


def _month_files(person, sub):
    """(month, path) of a person's cached files in one folder, sorted by month."""
    folder = cache_path(layout.person_file(person, sub, encrypt=False))
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        match = _MONTH_FILE.match(name)
        if match:
            found.append((match.group(1), os.path.join(folder, name)))
    return found


def person_rows(person, sub):
    """Every JSONL row a person has under `coverage` or `episodes`, in month order."""
    rows = []
    for _, path in _month_files(person, sub):
        rows.extend(row for row in _read(path, True) if isinstance(row, dict))
    return rows


def person_summaries(person):
    """A person's cached summary documents, sorted by period."""
    docs = [_read(path, False) for _, path in _month_files(person, layout.REL_SUMMARIES_DIR)]
    return [doc for doc in docs if isinstance(doc, dict)]


def person_inventory(person):
    path = cache_path(layout.inventory(person, encrypt=False))
    return _read(path, False) if os.path.isfile(path) else None


def report_ids():
    folder = paths.reader_cache(layout.REPORTS_DIR)
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder)
                  if os.path.isfile(cache_path(layout.report_json(name))))


def team_only_report_ids():
    """Reports this key cannot open that still have an unencrypted team.md in the cache."""
    folder = paths.reader_cache(layout.REPORTS_DIR)
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder)
                  if not os.path.isfile(cache_path(layout.report_json(name)))
                  and os.path.isfile(cache_path(layout.report_team_md(name))))


def read_report(report_id):
    """{"report": dict, "markdown": str, "team_markdown": str or None}. UserError when not in the cache."""
    try:
        path = cache_path(layout.report_json(report_id))
    except ValueError:
        raise UserError("not a report id: %s" % report_id)
    def text(rel):
        target = cache_path(rel)
        if not os.path.isfile(target):
            return None
        with open(target, "r", encoding="utf-8") as handle:
            return handle.read()

    if not os.path.isfile(path):
        team_only = text(layout.report_team_md(report_id))
        if team_only is None:
            raise UserError("no report %s in the reader cache; run: agentscan.py sync, then: report list" % report_id)
        # Not a reader of this report: only the unencrypted team version is available.
        return {"report": None, "markdown": "", "team_markdown": team_only}

    return {"report": _read(path, False), "markdown": text(layout.report_md(report_id)) or "",
            "team_markdown": text(layout.report_team_md(report_id))}
