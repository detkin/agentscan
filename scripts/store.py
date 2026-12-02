"""Write and read vault records with the right recipients. The share and reader phases call this.

Nothing here commits: every write returns the vault path it wrote, and the caller passes the
collected paths to `vault.commit(message, paths)` once.
"""

import json
import os

import config as config_mod
import agecrypt
import jsonio
import paths
import readers
import schema
from errors import UserError
from vault import layout


def person_recipients(vault, cfg, readers_doc=None):
    """The age public keys that may open this person's files (scope `all` or one of the person's teams)."""
    doc = readers_doc if readers_doc is not None else readers.load(vault)
    return readers.recipients_for(doc, config_mod.teams(cfg))


def shared_recipients(vault, cfg, readers_doc=None):
    """Recipients for reports, facts and trends: every `all` reader plus the author's own reader key."""
    doc = readers_doc if readers_doc is not None else readers.load(vault)
    keys = set(readers.recipients_all(doc))
    if os.path.isfile(paths.reader_key()):
        keys.add(agecrypt.public_key())
    return sorted(keys)


def _write(vault, rel, plaintext, recipients, readers_doc):
    """Encrypt to `recipients` and write `rel`.age. With none: a path vault that has no readers at all
    gets the clear file; anything else is an error."""
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("plaintext must be bytes")
    clear_rel, age_rel = layout.clear(rel), layout.encrypted(rel)
    if recipients:
        vault.write(age_rel, agecrypt.encrypt(bytes(plaintext), recipients))
        vault.remove(clear_rel)
        return age_rel
    if vault.kind != "path" or readers_doc.get("readers"):
        raise UserError("the vault has no reader who can open this file; add a reader first "
                        "(agentscan.py readers add) so it can be encrypted")
    vault.write(clear_rel, bytes(plaintext))
    vault.remove(age_rel)
    return clear_rel


def write_person_file(vault, cfg, rel_under_person, plaintext, check_pin=True):
    """Write one of the acting person's files, e.g. `episodes/2026-11.jsonl` (name as under local/shared/).

    Recipients are the readers whose scope covers the person. The file lands at
    `people/{person}/{rel}.age`; a path vault with no readers at all gets it unencrypted
    without `.age`; no covering reader in any other case is a UserError. Raises Blocked first when the readers list
    is not the pinned one (pass check_pin=False only after the caller has done that check itself).
    Returns the vault path written. `status.json` is always clear: use write_status().
    """
    person = config_mod.person(cfg)
    if layout.clear(rel_under_person).strip("/") == layout.REL_STATUS:
        raise UserError("status.json is written with store.write_status()")
    doc = readers.load(vault)
    if check_pin:
        readers.check_pin(doc, cfg)
    rel = layout.person_file(person, rel_under_person, encrypt=False)
    return _write(vault, rel, plaintext, person_recipients(vault, cfg, doc), doc)


def remove_person_file(vault, cfg, rel_under_person):
    """Delete both the encrypted and the clear form of one of the acting person's files.

    Returns both vault paths so the caller can pass them to vault.commit().
    """
    person = config_mod.person(cfg)
    rels = [layout.person_file(person, rel_under_person, encrypt=True),
            layout.person_file(person, rel_under_person, encrypt=False)]
    for rel in rels:
        vault.remove(rel)
    return sorted(set(rels))


def write_shared_record(vault, cfg, rel, plaintext, check_pin=True):
    """Write a report, facts or trends file. `rel` is the full vault path from layout (ending `.age`).

    Recipients are every reader with scope `all` plus the author's own reader key. Same zero-recipient
    rule and pin check as write_person_file. Returns the vault path written.
    """
    doc = readers.load(vault)
    if check_pin:
        readers.check_pin(doc, cfg)
    return _write(vault, rel, plaintext, shared_recipients(vault, cfg, doc), doc)


def read_decrypted(vault, rel, identity_path=None):
    """Plaintext bytes of a vault file.

    A path ending `.age` is decrypted with the identity file (default keys/reader.key). A clear path
    is returned as is; when it is absent but `{rel}.age` exists, that one is decrypted. Raises
    FileNotFoundError when neither exists and agecrypt.CryptError when the key does not open the file.
    """
    if rel.endswith(layout.AGE):
        return agecrypt.decrypt(vault.read(rel), identity_path)
    if vault.exists(rel) or not vault.exists(layout.encrypted(rel)):
        return vault.read(rel)
    return agecrypt.decrypt(vault.read(layout.encrypted(rel)), identity_path)


def write_status(vault, cfg, periods, last_published=None):
    """Write the acting person's clear `status.json` with exactly these periods. Returns the vault path."""
    person = config_mod.person(cfg)
    record = {"schema_version": 1, "person": person, "last_published": last_published or jsonio.now_iso(),
              "periods": sorted(set(periods))}
    schema.check(record, "status")
    rel = layout.status(person)
    vault.write(rel, jsonio.dumps_json(record).encode("utf-8"))
    return rel


def read_status(vault, person):
    """A person's status record, or None when they have not published."""
    try:
        return json.loads(vault.read(layout.status(person)).decode("utf-8"))
    except (FileNotFoundError, ValueError):
        return None
