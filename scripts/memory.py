"""Durable facts about the org, a team or a person: one encrypted JSONL file in the vault.

Every change reads the whole file, appends a line, and rewrites and re-encrypts the whole file.
A fact is never edited in place: forgetting appends the same id with `deleted: true`, and the
last line for an id wins.
"""

import secrets

import audit
import config as config_mod
import agecrypt
import jsonio
import paths
import schema
import store
from errors import Blocked, UserError
from vault import layout, open_vault
from vault.base import Conflict

SUBJECT_TYPES = ("org", "team", "person")


def read_lines(vault, rel):
    """Rows of an encrypted (or, on a reader-less path vault, clear) JSONL record. Absent is []."""
    try:
        raw = store.read_decrypted(vault, layout.clear(rel))
    except FileNotFoundError:
        return []
    except agecrypt.CryptError as exc:
        raise UserError("your reader key cannot open %s (%s). It is encrypted to the `all` scope key, "
                        "and to the reader who wrote it when they do not hold `all`." % (rel, exc))
    try:
        return jsonio.loads_jsonl(raw.decode("utf-8"))
    except ValueError as exc:
        raise UserError("%s is not valid JSONL: %s" % (rel, exc))


def write_lines(vault, cfg, rel, rows):
    """Rewrite and re-encrypt the whole file. Returns both forms of the path for vault.commit()."""
    store.write_shared_record(vault, cfg, rel, jsonio.dumps_jsonl(rows).encode("utf-8"))
    return [layout.encrypted(rel), layout.clear(rel)]


def current(rows, include_deleted=False):
    """The last line per id, in the order the ids were first written. Forgotten facts are left out
    unless asked for."""
    last, order = {}, []
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            if row["id"] not in last:
                order.append(row["id"])
            last[row["id"]] = row
    return [last[i] for i in order if include_deleted or not last[i].get("deleted")]


def normalize_subject(subject_type, subject):
    subject = (subject or "").strip()
    if subject_type == "person":
        subject = paths.person_slug(subject)
    if subject_type != "org" and not subject:
        raise UserError("--subject is required for a %s fact" % subject_type)
    return subject


def _edit(event, change):
    """Sync, apply `change(rows, cfg) -> (rows, fact)`, rewrite, audit and commit; once more on a conflict."""
    cfg = config_mod.load()
    config_mod.identity(cfg)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        rows, fact = change(read_lines(vault, layout.facts()), cfg)
        changed = write_lines(vault, cfg, layout.facts(), rows)
        changed.append(audit.append(vault, event, fact["id"],
                                    {"subject_type": fact["subject_type"], "lines": len(rows)}))
        vault.commit("chore: %s %s" % (event, fact["id"]), changed)
        state.update(fact=fact, rows=rows)

    try:
        step()
    except Conflict:
        step()
    return {"event": event, "fact": state["fact"], "facts": len(current(state["rows"]))}


def add(subject_type, subject, text, source="chat"):
    if subject_type not in SUBJECT_TYPES:
        raise UserError("--subject-type must be one of: %s" % ", ".join(SUBJECT_TYPES))
    subject = normalize_subject(subject_type, subject)
    fact_id = "f-" + secrets.token_hex(4)
    created = jsonio.now_iso()

    def change(rows, cfg):
        fact = {"schema_version": 1, "id": fact_id, "subject_type": subject_type, "subject": subject,
                "fact": (text or "").strip(), "source": (source or "").strip(), "created": created,
                "created_by": config_mod.person(cfg), "deleted": False}
        try:
            schema.check(fact, "fact")
        except ValueError as exc:
            raise Blocked(str(exc))
        return rows + [fact], fact

    return _edit("memory.add", change)


def forget(fact_id):
    def change(rows, cfg):
        live = dict((f["id"], f) for f in current(rows))
        if fact_id not in live:
            raise UserError("no fact with id %s (see: agentscan.py memory list)" % fact_id)
        tombstone = dict(live[fact_id], deleted=True)
        return rows + [tombstone], tombstone

    return _edit("memory.forget", change)


def listing(subject_type=None, subject=None, include_deleted=False):
    cfg = config_mod.load()
    vault = open_vault(cfg)
    vault.sync()
    facts = current(read_lines(vault, layout.facts()), include_deleted)
    if subject_type:
        facts = [f for f in facts if f.get("subject_type") == subject_type]
    if subject:
        wanted = set([subject.strip(), paths.person_slug(subject)])
        facts = [f for f in facts if f.get("subject") in wanted]
    return facts
