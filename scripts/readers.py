"""readers.json: who can decrypt what. Load, edit, fingerprint, pick recipients, check the pin."""

import hashlib
import json

import crypt
import jsonio
import paths
import schema
from errors import Blocked, UserError
from vault import layout

ALL = "all"


def empty():
    return {"schema_version": 1, "readers": []}


def load(vault):
    """The readers document from the vault; an empty list when the file is absent."""
    try:
        raw = vault.read(layout.READERS)
    except FileNotFoundError:
        return empty()
    try:
        doc = json.loads(raw.decode("utf-8"))
        schema.check(doc, "readers")
    except ValueError as exc:
        raise UserError("the vault's readers.json is not valid: %s" % exc)
    return doc


def save(vault, doc):
    """Validate and write readers.json. Returns the vault path to pass to vault.commit()."""
    schema.check(doc, "readers")
    vault.write(layout.READERS, jsonio.dumps_json(doc).encode("utf-8"))
    return layout.READERS


def parse_scope(text):
    """`all` -> "all"; `platform,web` -> ["platform", "web"] (sorted, unique)."""
    if isinstance(text, list):
        teams = [t.strip() for t in text if t and t.strip()]
    else:
        text = (text or "").strip()
        if text.lower() == ALL:
            return ALL
        teams = [t.strip() for t in text.split(",") if t.strip()]
    if not teams:
        raise UserError("scope must be `all` or a comma-separated list of teams")
    if ALL in [t.lower() for t in teams]:
        return ALL
    return sorted(set(teams))


def add(doc, name, email, key, scope):
    """Return a new document with this reader added (replacing any reader with the same email)."""
    email = (email or "").strip().lower()
    key = (key or "").strip()
    if not email:
        raise UserError("a reader needs an email")
    if not crypt.is_public_key(key):
        raise UserError("not an age public key (expected age1...): %s" % key)
    entry = {"name": (name or "").strip(), "email": email, "key": key, "scope": parse_scope(scope)}
    kept = [r for r in doc.get("readers", []) if r.get("email", "").lower() != email]
    return {"schema_version": 1, "readers": sorted(kept + [entry], key=lambda r: r["email"])}


def remove(doc, email):
    """Return a new document without this reader. Raises UserError when there is no such reader."""
    email = (email or "").strip().lower()
    kept = [r for r in doc.get("readers", []) if r.get("email", "").lower() != email]
    if len(kept) == len(doc.get("readers", [])):
        raise UserError("no reader with email %s" % email)
    return {"schema_version": 1, "readers": kept}


def fingerprint(doc):
    """sha256 of the canonical JSON of the readers document."""
    return hashlib.sha256(jsonio.canonical_json(doc).encode("utf-8")).hexdigest()


def covers(reader, teams):
    """True when this reader's scope is `all` or names one of the teams."""
    scope = reader.get("scope")
    return scope == ALL or (isinstance(scope, list) and bool(set(scope) & set(teams or [])))


def readers_for(doc, teams):
    """The reader entries who can open the files of a person on these teams."""
    return [r for r in doc.get("readers", []) if covers(r, teams)]


def recipients_for(doc, teams):
    """The age public keys for a person's files: scope `all` or a scope that includes one of their teams."""
    return sorted(set(r["key"] for r in readers_for(doc, teams)))


def recipients_all(doc):
    """The age public keys of every reader with scope `all` (used for reports, facts and trends)."""
    return sorted(set(r["key"] for r in doc.get("readers", []) if r.get("scope") == ALL))


def describe(reader):
    scope = reader.get("scope")
    return "%s <%s> scope=%s key=%s" % (reader.get("name") or "?", reader.get("email"),
                                         scope if scope == ALL else ",".join(scope), reader.get("key"))


def _snapshot_file():
    return paths.cache("pinned-readers.json")


def pinned_snapshot(config):
    """The readers document the user last confirmed, or None when it is not known."""
    try:
        snap = jsonio.read_json(_snapshot_file())
    except (FileNotFoundError, ValueError):
        return None
    if isinstance(snap, dict) and fingerprint(snap) == config.get("pinned_readers"):
        return snap
    return None


def pin_matches(doc, config):
    """True when the user has confirmed exactly this readers list. Nothing pinned and no readers is fine."""
    pinned = config.get("pinned_readers") or ""
    if not pinned and not doc.get("readers"):
        return True
    return pinned == fingerprint(doc)


def check_pin(doc, config):
    """Raise Blocked, listing the confirmed and the current readers, when the list is not the pinned one."""
    if pin_matches(doc, config):
        return
    old = pinned_snapshot(config)
    lines = ["the vault's readers list is not the one you confirmed."]
    lines.append("Confirmed readers (pin %s):" % ((config.get("pinned_readers") or "none")[:12]))
    if old is None:
        lines.append("  (none confirmed)" if not config.get("pinned_readers") else "  (list not recorded on this machine)")
    else:
        lines += ["  " + describe(r) for r in old.get("readers", [])] or ["  (no readers)"]
    lines.append("Current readers (fingerprint %s):" % fingerprint(doc)[:12])
    lines += ["  " + describe(r) for r in doc.get("readers", [])] or ["  (no readers)"]
    lines.append("Review the change, then run: agentscan.py readers confirm")
    raise Blocked("\n".join(lines))


def pin(doc, config):
    """Record this readers list as confirmed. Changes `config` in place; the caller saves it."""
    config["pinned_readers"] = fingerprint(doc)
    jsonio.write_json(_snapshot_file(), doc)
    return config["pinned_readers"]
