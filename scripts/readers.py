"""readers.json: the directory of readers. Who they are, their personal public key, the scopes they are meant to hold.

The file names people; it does not grant anything. What lets a reader decrypt is a wrapped copy of a
scope's private key under `keys/` (see scopekeys.py), and only someone who already holds that key can
make one. An entry written here by hand, without such a copy, opens nothing.
"""

import json

import agecrypt
import jsonio
import schema
import teams as team_names
from errors import UserError
from vault import layout

ALL = "all"


def empty():
    return {"schema_version": 1, "readers": []}


def _from_legacy(doc):
    """The earlier format had `scope`: "all" or a list of teams. Returns (document, was_legacy)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("readers"), list):
        return doc, False
    legacy, entries = False, []
    for entry in doc["readers"]:
        if isinstance(entry, dict) and "scope" in entry and "scopes" not in entry:
            legacy = True
            entry = dict(entry)
            scope = entry.pop("scope")
            entry["scopes"] = [ALL] if scope == ALL else sorted(scope) if isinstance(scope, list) else []
        if isinstance(entry, dict) and isinstance(entry.get("scopes"), list):
            # Scope names in one spelling (teams.py), so a file from before that rule keeps working.
            if all(isinstance(s, str) for s in entry["scopes"]):
                entry = dict(entry, scopes=team_names.stored_list(entry["scopes"]))
        entries.append(entry)
    return dict(doc, readers=entries), legacy


def load_with_format(vault):
    """(readers document, True when the file in the vault is in the earlier `scope` format)."""
    try:
        raw = vault.read(layout.READERS)
    except FileNotFoundError:
        return empty(), False
    try:
        doc, legacy = _from_legacy(json.loads(raw.decode("utf-8")))
        schema.check(doc, "readers")
    except ValueError as exc:
        raise UserError("the vault's readers.json is not valid: %s" % exc)
    return doc, legacy


def load(vault):
    """The readers document from the vault; an empty list when the file is absent."""
    return load_with_format(vault)[0]


def save(vault, doc):
    """Validate and write readers.json. Returns the vault path to pass to vault.commit()."""
    schema.check(doc, "readers")
    vault.write(layout.READERS, jsonio.dumps_json(doc).encode("utf-8"))
    return layout.READERS


def typed_scopes(text):
    """The scope names as typed, in order: `Platform, web` -> ["Platform", "web"]."""
    if isinstance(text, list):
        return [t.strip() for t in text if t and t.strip()]
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def parse_scopes(text):
    """`all` -> ["all"]; `Platform, web` -> ["platform", "web"] (normalized as teams.py says, sorted,
    unique). `all` beside teams is `all`. A name that cannot be a team is a UserError."""
    names = typed_scopes(text)
    if not names:
        raise UserError("scope must be `all` or a comma-separated list of teams")
    if ALL in [team_names.fold(n) for n in names]:
        return [ALL]
    return sorted(set(team_names.normalize(n) for n in names))


def scope_renames(text):
    """[(typed, stored)] for the scope names in `text` that are stored in another spelling."""
    names = typed_scopes(text)
    if ALL in [team_names.fold(n) for n in names]:
        return [(n, ALL) for n in names if n != ALL and team_names.fold(n) == ALL]
    return sorted(set((n, team_names.fold(n)) for n in names if n != team_names.fold(n)))


def find(doc, email):
    email = (email or "").strip().lower()
    for reader in doc.get("readers", []):
        if reader.get("email", "").lower() == email:
            return reader
    return None


def upsert(doc, name, email, key, scopes):
    """Return a new document with this reader's entry set (replacing the entry with the same email)."""
    email = (email or "").strip().lower()
    key = (key or "").strip()
    if not email:
        raise UserError("a reader needs an email")
    if not agecrypt.is_public_key(key):
        raise UserError("not an age public key (expected age1...): %s" % key)
    scopes = team_names.stored_list(scopes)
    if not scopes:
        raise UserError("scope must be `all` or a comma-separated list of teams")
    entry = {"name": (name or "").strip(), "email": email, "key": key, "scopes": scopes}
    kept = [r for r in doc.get("readers", []) if r.get("email", "").lower() != email]
    return {"schema_version": 1, "readers": sorted(kept + [entry], key=lambda r: r["email"])}


def remove(doc, email):
    """Return a new document without this reader. Raises UserError when there is no such reader."""
    email = (email or "").strip().lower()
    kept = [r for r in doc.get("readers", []) if r.get("email", "").lower() != email]
    if len(kept) == len(doc.get("readers", [])):
        raise UserError("no reader with email %s" % email)
    return {"schema_version": 1, "readers": kept}


def person(reader):
    """`Name <email>` for a reader entry or view."""
    return "%s <%s>" % (reader.get("name") or "?", reader.get("email") or "?")


def describe(reader):
    return "%s scopes=%s key=%s" % (person(reader), ",".join(reader.get("scopes") or []), reader.get("key"))
