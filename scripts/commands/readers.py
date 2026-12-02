"""readers keygen | add | remove | list | confirm."""

import os

import audit
import config
import agecrypt
import output
import paths
import readers
from errors import UserError
from vault import layout, open_vault
from vault.base import Conflict


def keygen(args):
    path = paths.reader_key()
    created = not os.path.isfile(path)
    public = agecrypt.keygen(path)
    output.emit(args, {"public_key": public, "path": path, "created": created}, public)
    return 0


def _result(vault, cfg, doc, extra=None):
    result = {"readers": [dict(r) for r in doc.get("readers", [])],
              "readers_fingerprint": readers.fingerprint(doc),
              "pinned_readers": cfg.get("pinned_readers") or "",
              "pin_matches": readers.pin_matches(doc, cfg)}
    snapshot = readers.pinned_snapshot(cfg)
    result["confirmed_readers"] = None if snapshot is None else [dict(r) for r in snapshot.get("readers", [])]
    result.update(extra or {})
    return result


def _lines(doc, result):
    lines = ["Readers (%d), fingerprint %s:" % (len(doc.get("readers", [])), result["readers_fingerprint"][:12])]
    lines += ["  " + readers.describe(r) for r in doc.get("readers", [])] or ["  (no readers)"]
    lines.append("Your pin: %s" % ("matches" if result["pin_matches"]
                                   else "does not match; review the list, then run: agentscan.py readers confirm"))
    return lines


def _edit(args, event, target, change):
    """Sync, apply `change(doc) -> doc`, save, audit and commit; once more if another writer got in first."""
    cfg = config.load()
    config.identity(cfg)
    vault = open_vault(cfg)
    def step():
        vault.sync()
        if not vault.exists(layout.MANIFEST):
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        doc = change(readers.load(vault))
        changed = [readers.save(vault, doc)]
        changed.append(audit.append(vault, event, target, {"readers": len(doc["readers"])}))
        vault.commit("chore: %s %s" % (event, target), changed)

    try:
        step()
    except Conflict:
        step()
    # Read it back: a push that needed a rebase may have merged in someone else's edit.
    doc = readers.load(vault)
    result = _result(vault, cfg, doc, {"event": event, "target": target})
    lines = ["%s: %s" % (event, target)] + _lines(doc, result)
    lines.append("People already in the vault will be asked to confirm this change before their next publish.")
    output.emit(args, result, lines)
    return 0


def add(args):
    email = (args.email or "").strip().lower()
    return _edit(args, "readers.add", email, lambda doc: readers.add(doc, args.name, email, args.key, args.scope))


def remove(args):
    email = (args.email or "").strip().lower()
    return _edit(args, "readers.remove", email, lambda doc: readers.remove(doc, email))


def list_(args):
    cfg = config.load()
    vault = open_vault(cfg)
    vault.sync()
    doc = readers.load(vault)
    result = _result(vault, cfg, doc)
    if config.teams(cfg) or (cfg.get("identity") or {}).get("email"):
        result["readers_who_can_read_you"] = [r["email"] for r in readers.readers_for(doc, config.teams(cfg))]
    output.emit(args, result, _lines(doc, result))
    return 0


def confirm(args):
    cfg = config.load()
    vault = open_vault(cfg)
    vault.sync()
    doc = readers.load(vault)
    before = cfg.get("pinned_readers") or ""
    readers.pin(doc, cfg)
    config.save(cfg)
    import auto  # noqa: PLC0415  (automatic mode's "readers changed" note is answered by this confirmation)
    auto.clear_notice("readers")
    result = _result(vault, cfg, doc, {"previous_pin": before, "changed": before != cfg["pinned_readers"]})
    output.emit(args, result, ["Pinned readers list %s:" % cfg["pinned_readers"][:12]]
                + ["  " + readers.describe(r) for r in doc.get("readers", [])])
    return 0


def register(sub):
    parser = sub.add_parser("readers", help="reader keys and the vault's readers list")
    inner = parser.add_subparsers(dest="readers_command")
    p_keygen = inner.add_parser("keygen", help="create keys/reader.key if absent, print the public key")
    output.add_json_flag(p_keygen)
    p_keygen.set_defaults(func=keygen)
    p_add = inner.add_parser("add", help="add or replace a reader in the vault")
    p_add.add_argument("--name", required=True)
    p_add.add_argument("--email", required=True)
    p_add.add_argument("--key", required=True, help="age public key (age1...)")
    p_add.add_argument("--scope", required=True, help="all, or team1,team2")
    output.add_json_flag(p_add)
    p_add.set_defaults(func=add)
    p_remove = inner.add_parser("remove", help="remove a reader from the vault")
    p_remove.add_argument("--email", required=True)
    output.add_json_flag(p_remove)
    p_remove.set_defaults(func=remove)
    p_list = inner.add_parser("list", help="who can read what")
    output.add_json_flag(p_list)
    p_list.set_defaults(func=list_)
    p_confirm = inner.add_parser("confirm", help="pin the current readers list after reviewing it")
    output.add_json_flag(p_confirm)
    p_confirm.set_defaults(func=confirm)
    output.add_json_flag(parser)
    parser.set_defaults(func=list_)
