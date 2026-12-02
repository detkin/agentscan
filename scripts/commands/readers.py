"""readers keygen | add | remove | rotate | add-scope | migrate | list | confirm."""

import os

import access
import agecrypt
import audit
import config
import grants
import notices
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


def _result(vault, cfg, extra=None):
    doc = readers.load(vault)
    found = access.review(vault, cfg)
    view = access.overview(vault, doc)
    result = {"readers": [dict(r) for r in doc["readers"]], "scopes": view["scopes"], "history": view["history"],
              "listed_without_key": view["listed_without_key"],
              "policy": found["vault_policy"], "your_policy": found["policy"],
              "policy_downgraded": found["policy_downgraded"],
              "pinned_scopes": cfg.get("pinned_scopes"), "encrypt_to": found["encrypt_set"],
              "pin": found["state"], "pin_matches": found["state"] == access.MATCH,
              "pin_changes": found["changes"],
              "readers_who_can_read_you": [r["email"] for r in found["readers"]],
              "pending_changes": access.pending()}
    result.update(extra or {})
    return result


def _lines(result):
    lines = ["Readers (%d):" % len(result["readers"])]
    lines += ["  " + readers.describe(r) for r in result["readers"]] or ["  (no readers)"]
    lines += access.overview_lines(result)
    lines.append("When a key is rotated or a scope gets its first key, people are %s (vault policy "
                 "readers_changes: %s)." % ("asked to confirm before their next publish"
                                            if result["policy"] == access.CONFIRM else
                                            "told and keep publishing", result["policy"]))
    if result["policy_downgraded"]:
        lines.append("That policy was `confirm` when you last agreed to it. Your tool keeps asking you until you "
                     "run: agentscan.py readers confirm")
    said = {access.MATCH: "match what your files are encrypted to",
            access.ACCEPTED: "differ, and the policy lets the new keys through at your next publish",
            access.BLOCKED: "DO NOT MATCH; review the change, then run: agentscan.py readers confirm",
            access.UNCONFIRMED: "are not confirmed yet; review the readers, then run: agentscan.py readers confirm"}
    lines.append("Your pinned keys %s." % said[result["pin"]])
    lines += ["  " + access.event_text(change) for change in result["pin_changes"]]
    if result["pending_changes"]:
        lines.append("Changes you have not been shown yet:")
        lines += ["  " + access.event_text(event) for event in result["pending_changes"]]
    return lines


def _edit(args, event, target, action, data, said):
    """Sync, run `action(vault)` (a grants function), audit and commit; once more if another writer
    got in first. `data(done)` is the audit detail and `said(done)` the lines for the person."""
    cfg = config.load()
    config.identity(cfg)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        if not vault.exists(layout.MANIFEST):
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        state["settled"] = access.review(vault, cfg)["state"] == access.MATCH
        done = action(vault)
        changed = list(done.pop("changed"))
        if changed:
            changed.append(audit.append(vault, event, target, data(done)))
            vault.commit("chore: %s %s" % (event, target), changed)
        state.update(done=done, written=changed)

    try:
        step()
    except Conflict:
        step()
    if state["settled"]:
        # The change is this person's own: it does not come back to them as a notice or a block.
        access.absorb_own_change(vault, cfg)
        config.save(cfg)
    result = _result(vault, cfg, dict(state["done"], event=event, target=target, written=state["written"]))
    output.emit(args, result, ["%s: %s" % (event, target)] + said(state["done"]) + _lines(result))
    return 0


def _rotation_lines(rotated):
    lines = []
    for row in rotated:
        if row["retired"]:
            lines.append("Scope `%s` was retired: nobody is left to hold it, so people stop encrypting to it."
                         % row["scope"])
        else:
            lines.append("Rotated `%s`: generation %d -> %d." % (row["scope"], row["from_generation"],
                                                               row["generation"]))
    if rotated:
        lines += ["Each person's next publish re-encrypts their files to the new keys. What was published before "
                  "stays encrypted to the old ones: remaining readers still open it, and so can a removed reader "
                  "who kept a copy of the vault and their key.",
                  "People are told who rotated and who holds the new keys; under the `confirm` policy their next "
                  "publish waits until they run `readers confirm`."]
    return lines


def add(args):
    email = (args.email or "").strip().lower()

    def said(done):
        lines = ["%s can open everything encrypted to %s now, including what is already in the vault. Nobody has "
                 "to confirm or publish again, and nothing was re-encrypted."
                 % (email, ", ".join("`%s`" % s for s in done["granted"]))]
        if done["migrated"]:
            lines.append("The vault was in the earlier format: scope keys were created for the readers it listed.")
        for made in done["created"]:
            lines.append("Scope `%s` did not have a key; one was created (generation %d). People it covers are "
                         "told, and their next publish also encrypts to it." % (made["scope"], made["generation"]))
        return lines + done["notes"]

    return _edit(args, "readers.add", email,
                 lambda vault: grants.add(vault, args.name, email, args.key, args.scope),
                 lambda done: {"scopes": done["granted"], "created": [m["scope"] for m in done["created"]]}, said)


def remove(args):
    email = (args.email or "").strip().lower()

    def said(done):
        if done["rotate"]:
            return ["%s was removed." % email] + _rotation_lines(done["rotated"])
        return ["%s was removed and no key was rotated (--no-rotate). Their copies of the keys are deleted from "
                "the vault, but if they kept their own key file and a copy of a wrapped key, and can still fetch "
                "the vault, they can read what is published from now on too." % email]

    return _edit(args, "readers.remove", email,
                 lambda vault: grants.remove(vault, email, rotate_keys=not args.no_rotate),
                 lambda done: {"scopes": done["held"], "rotate": done["rotate"],
                               "rotated": [r["scope"] for r in done["rotated"]]}, said)


def rotate(args):
    return _edit(args, "readers.rotate", (args.scope or "").strip(),
                 lambda vault: grants.rotate(vault, args.scope),
                 lambda done: {"rotated": [r["scope"] for r in done["rotated"]]},
                 lambda done: _rotation_lines(done["rotated"]))


def add_scope(args):
    def said(done):
        lines = ["Scope `%s` now has a key (generation %d), held by every reader of `all`. People on that team "
                 "are told, and encrypt to it from their next publish." % (made["scope"], made["generation"])
                 for made in done["created"]]
        lines += ["Scope `%s` already has a key." % name for name in done["existing"]]
        if done["created"]:
            lines.append("A team reader added later opens everything published to the scope since, at once.")
        return lines

    return _edit(args, "readers.add_scope", (args.scope or "").strip(),
                 lambda vault: grants.add_scope(vault, args.scope),
                 lambda done: {"created": [m["scope"] for m in done["created"]]}, said)


def migrate(args):
    def said(done):
        if not done["migrated"]:
            return ["Nothing to do: this vault already has scope keys, or no readers."]
        return ["Created scope keys for the readers this vault listed: %s." % ", ".join(
            "`%s`" % made["scope"] for made in done["created"]),
            "What is already published stays encrypted to the readers directly and still opens. Each person's "
            "next publish re-encrypts to the scope keys."]

    return _edit(args, "readers.migrate", "vault", grants.migrate,
                 lambda done: {"created": [m["scope"] for m in done["created"]]}, said)


def list_(args):
    cfg = config.load()
    vault = open_vault(cfg)
    vault.sync()
    result = _result(vault, cfg)
    output.emit(args, result, _lines(result))
    return 0


def confirm(args):
    cfg = config.load()
    vault = open_vault(cfg)
    vault.sync()
    before = access.review(vault, cfg)
    aud = access.pin(vault, cfg)
    config.save(cfg)
    shown = access.pending()
    notices.clear(notices.READERS_BLOCKED, notices.READERS_CHANGED)
    result = _result(vault, cfg, {"previous_pin": before["pinned"], "changed": before["state"] != access.MATCH,
                                  "confirmed_changes": before["changes"], "shown": shown})
    lines = ["Confirmed. Your files are encrypted to:"]
    lines += ["  scope `%s`, generation %d" % (e["scope"], e["generation"]) for e in aud["encrypt_set"]] \
        or ["  (no key: this vault has no readers)"]
    lines.append("Readers who hold those keys:")
    lines += ["  %s reads %s" % (readers.person(r), ", ".join(r["scopes"])) for r in aud["readers"]] or ["  (nobody)"]
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("readers", help="reader keys, the vault's readers and its scope keys")
    inner = parser.add_subparsers(dest="readers_command")
    p_keygen = inner.add_parser("keygen", help="create keys/reader.key if absent, print the public key")
    output.add_json_flag(p_keygen)
    p_keygen.set_defaults(func=keygen)
    p_add = inner.add_parser("add", help="add a reader, or give one more scopes; works at once, nobody has to "
                                         "approve")
    p_add.add_argument("--name", required=True)
    p_add.add_argument("--email", required=True)
    p_add.add_argument("--key", required=True, help="the reader's age public key (age1...)")
    p_add.add_argument("--scope", required=True, help="all, or team1,team2")
    output.add_json_flag(p_add)
    p_add.set_defaults(func=add)
    p_remove = inner.add_parser("remove", help="remove a reader and rotate the keys they held")
    p_remove.add_argument("--email", required=True)
    p_remove.add_argument("--no-rotate", dest="no_rotate", action="store_true",
                          help="do not rotate: accept that the reader could still read future data if they "
                               "kept their key and access to the vault")
    output.add_json_flag(p_remove)
    p_remove.set_defaults(func=remove)
    p_rotate = inner.add_parser("rotate", help="give a scope a new key")
    p_rotate.add_argument("--scope", required=True, help="all, or one team")
    output.add_json_flag(p_rotate)
    p_rotate.set_defaults(func=rotate)
    p_scope = inner.add_parser("add-scope", help="give teams a key before they have a reader of their own")
    p_scope.add_argument("--scope", required=True, help="team1,team2")
    output.add_json_flag(p_scope)
    p_scope.set_defaults(func=add_scope)
    p_migrate = inner.add_parser("migrate", help="give a vault from before scope keys its keys")
    output.add_json_flag(p_migrate)
    p_migrate.set_defaults(func=migrate)
    p_list = inner.add_parser("list", help="who can read what, and each scope's key and holders")
    output.add_json_flag(p_list)
    p_list.set_defaults(func=list_)
    p_confirm = inner.add_parser("confirm", help="accept the current keys and readers after reviewing them")
    output.add_json_flag(p_confirm)
    p_confirm.set_defaults(func=confirm)
    output.add_json_flag(parser)
    parser.set_defaults(func=list_)
