"""Write and read vault records with the right recipients. The share and reader phases call this.

Nothing here commits: every write returns the vault path it wrote, and the caller passes the
collected paths to `vault.commit(message, paths)` once.
"""

import gzip
import json
import os

import access
import agecrypt
import config as config_mod
import jsonio
import paths
import readers
import schema
import scopekeys
from errors import UserError
from vault import layout


def person_recipients(vault, cfg, scopes_doc=None):
    """The scope public keys a person's files are encrypted to: `all` and each of their teams that has a key."""
    doc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    return [entry["public_key"] for entry in scopekeys.encrypt_set(doc, config_mod.teams(cfg))]


def shared_recipients(vault, cfg, scopes_doc=None, readers_doc=None):
    """Recipients for reports, facts and trends: the `all` scope key. An author who is not listed as a
    reader of `all` (a team-scoped reader) is added with their own reader key, so they can open what
    they wrote."""
    doc = scopes_doc if scopes_doc is not None else scopekeys.load(vault)
    top = scopekeys.current(doc, scopekeys.ALL)
    keys = set([top["public_key"]] if top else [])
    if os.path.isfile(paths.reader_key()):
        mine = agecrypt.public_key()
        rdoc = readers_doc if readers_doc is not None else readers.load(vault)
        if not top or not any(r["key"] == mine and scopekeys.ALL in r["scopes"] for r in rdoc["readers"]):
            keys.add(mine)
    return sorted(keys)


GZIP_MAGIC = b"\x1f\x8b"


def pack(plaintext):
    """What goes inside an encrypted record: the plaintext, gzipped. Ciphertext does not compress and
    git cannot delta it, so this is the only place a record gets smaller. mtime is fixed so the same
    plaintext packs to the same bytes."""
    return gzip.compress(bytes(plaintext), compresslevel=9, mtime=0)


def unpack(data):
    """The plaintext of a decrypted record. Records written before packing are plain JSON or text, which
    never starts with the gzip magic bytes, so they come back as they are."""
    return gzip.decompress(data) if data[:2] == GZIP_MAGIC else data


def _write(vault, rel, plaintext, recipients):
    """Encrypt to `recipients` and write `rel`.age. With none: a path vault that has no readers at all
    gets the clear file; anything else is an error."""
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("plaintext must be bytes")
    clear_rel, age_rel = layout.clear(rel), layout.encrypted(rel)
    if recipients:
        vault.write(age_rel, agecrypt.encrypt(pack(plaintext), recipients))
        vault.remove(clear_rel)
        return age_rel
    if vault.kind != "path" or readers.load(vault)["readers"]:
        raise UserError("the vault has no reader who can open this file; add a reader first "
                        "(agentscan.py readers add) so it can be encrypted")
    vault.write(clear_rel, bytes(plaintext))
    vault.remove(age_rel)
    return clear_rel


def write_person_file(vault, cfg, rel_under_person, plaintext, check_pin=True):
    """Write one of the acting person's files, e.g. `episodes/2026-11.jsonl` (name as under local/shared/).

    It is encrypted to the scope keys that cover the person and lands at `people/{person}/{rel}.age`;
    a path vault with no readers at all gets it unencrypted without `.age`; no key in any other case
    is a UserError. Raises Blocked first when the keys are not the pinned ones and the change
    needs the person's confirmation (pass check_pin=False only after the caller has done that check itself).
    Returns the vault path written. `status.json` is always clear: use write_status().
    """
    person = config_mod.person(cfg)
    if layout.clear(rel_under_person).strip("/") == layout.REL_STATUS:
        raise UserError("status.json is written with store.write_status()")
    if check_pin:
        access.check(vault, cfg)
    rel = layout.person_file(person, rel_under_person, encrypt=False)
    return _write(vault, rel, plaintext, person_recipients(vault, cfg))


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

    Encrypted to the `all` scope key (see shared_recipients). Same zero-recipient rule and pin check
    as write_person_file. Returns the vault path written.
    """
    if check_pin:
        access.check(vault, cfg)
    return _write(vault, rel, plaintext, shared_recipients(vault, cfg))


def read_decrypted(vault, rel, identity_path=None, keyring=None):
    """Plaintext bytes of a vault file.

    A path ending `.age` is decrypted with the reader key (default keys/reader.key) and the scope keys
    it unwraps. A clear path is returned as is; when it is absent but `{rel}.age` exists, that one is
    decrypted. Raises FileNotFoundError when neither exists and agecrypt.CryptError when the key does
    not open the file.
    """
    if not rel.endswith(layout.AGE):
        if vault.exists(rel) or not vault.exists(layout.encrypted(rel)):
            return vault.read(rel)
        rel = layout.encrypted(rel)
    data = vault.read(rel)
    ring = keyring if keyring is not None else scopekeys.Keyring(vault, identity_path)
    if ring.identity is None:
        return unpack(agecrypt.decrypt(data, identity_path))      # raises the "no reader key" error
    return unpack(ring.decrypt(data))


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
