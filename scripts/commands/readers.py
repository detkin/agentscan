"""readers keygen | add | remove | rotate | add-scope | recover | migrate | list | confirm."""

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
import teams as team_names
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
              "listed_without_key": view["listed_without_key"], "single_holder": view["single_holder"],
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
    lines.append("When a key is rotated or a scope gets its first key, each person's tool checks that the new "
                 "key is signed by the one before it (or, for a team's first key, by `all`). When it is, people "
                 "are %s (vault policy readers_changes: %s). A new key that is not signed, one a person's "
                 "machine cannot check (no ssh-keygen), and a key replaced with `readers recover` always wait "
                 "for each person's confirmation." % ("asked to confirm before their next publish"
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


def _impact_lines(impact):
    """What a key change does to other people, under the vault's policy."""
    count = len(impact["people"])
    if not count:
        return ["Nobody else on the roster encrypts to %s, so nobody is told or blocked."
                % ", ".join("`%s`" % s for s in impact["scopes"])] if impact["scopes"] else []
    who = "%d %s" % (count, "person" if count == 1 else "people")
    if impact["always"]:
        return ["%s on the roster will be blocked, under both policies: the next publish of each waits until "
                "they have read the change and run `readers confirm`." % who]
    if impact["policy"] == access.CONFIRM:
        return ["%s on the roster will be blocked: under this vault's `confirm` policy the next publish of each "
                "waits until they have read the change and run `readers confirm`." % who]
    return ["%s on the roster will be told and keep publishing (policy `notify`); nobody is blocked." % who]


def _edit(args, event, target, action, data, said, changes=None, gate=True, always=False, skip=()):
    """Sync, run `action(vault)` (a grants function), audit and commit; once more if another writer
    got in first. `data(done)` is the audit detail and `said(done)` the lines for the person.

    `changes(planned)` names the scopes whose key the action changes, from a dry run made before
    anything is written. The people on the roster who encrypt to those scopes are counted; when the
    policy is `confirm` they would all be blocked, and with `gate` the command then needs `--yes`."""
    cfg = config.load()
    config.identity(cfg)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        if not vault.exists(layout.MANIFEST):
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        state["settled"] = access.review(vault, cfg)["state"] == access.MATCH
        impact = None
        if changes is not None:
            scopes = changes(action(vault, dry_run=True))
            policy = access.vault_policy(vault)
            people = [who for who in access.affected_people(vault, scopes, vault.actor())
                      if who not in skip] if scopes else []
            blocked = len(people) if (always or policy == access.CONFIRM) else 0
            impact = {"policy": policy, "scopes": scopes, "people": people, "blocked": blocked, "always": always}
            if gate and blocked and not always and not getattr(args, "yes", False):
                raise UserError("%s Nothing was changed. Tell them first, then run this again with --yes.\n"
                                "They are: %s" % (_impact_lines(impact)[0], ", ".join(people)))
        done = action(vault)
        changed = list(done.pop("changed"))
        if changed:
            changed.append(audit.append(vault, event, target, data(done)))
            vault.commit("chore: %s %s" % (event, target), changed)
        state.update(done=done, written=changed, impact=impact)

    try:
        step()
    except Conflict:
        step()
    if state["settled"]:
        # The change is this person's own: it does not come back to them as a notice or a block.
        access.absorb_own_change(vault, cfg)
        config.save(cfg)
    extra = dict(state["done"], event=event, target=target, written=state["written"])
    if state["impact"] is not None:
        extra["impact"] = state["impact"]
    result = _result(vault, cfg, extra)
    impact_lines = _impact_lines(state["impact"]) if state["impact"] and state["written"] else []
    output.emit(args, result, ["%s: %s" % (event, target)] + said(state["done"]) + impact_lines + _lines(result))
    return 0


def _rename_lines(text):
    return team_names.rename_lines(readers.scope_renames(text))


def _rotation_lines(rotated):
    lines = []
    for row in rotated:
        if row["retired"]:
            lines.append("Scope `%s` was RETIRED: nobody is left to hold it, so people stop encrypting to it. "
                         "What was published to it cannot be opened by a reader added later. Once a new key "
                         "exists (agentscan.py readers add --scope %s), each person's next publish re-encrypts "
                         "their files to it, and only then are they readable again."
                         % (row["scope"], row["scope"]))
        else:
            lines.append("Rotated `%s`: generation %d -> %d%s" % (
                row["scope"], row["from_generation"], row["generation"],
                ", signed with the key of generation %d: people's tools check that signature before they "
                "encrypt to the new key." % row["from_generation"] if row.get("signed") else
                ". Generation %d was made before key changes were signed and could not sign this one, so "
                "people's tools take it under the vault's policy this once. Signatures start now: the next "
                "change of this key is signed, and refused by everyone's tool when it is not."
                % row["from_generation"] if row.get("signatures_start") else "."))
    if [row for row in rotated if not row["retired"]]:
        lines += ["Each person's next publish re-encrypts their files to the new keys. What was published before "
                  "stays encrypted to the old ones: remaining readers still open it, and so can a removed reader "
                  "who kept a copy of the vault and their key."]
    return lines


def _created_lines(created, email=""):
    lines = []
    who = email or "a reader added later"
    for made in created:
        scope, generation = made["scope"], made["generation"]
        if made.get("previous_generation"):
            lines.append("Scope `%s` had no current key (generation %d was retired), so a new one was created "
                         "(generation %d). What people published before is NOT readable with the new key. "
                         "People's tools treat this as a rotation: each person's next publish re-encrypts all "
                         "of their files to the new key, and only from then on can %s open them."
                         % (scope, made["previous_generation"], generation, who))
            if made.get("unsigned"):
                lines.append("Nothing could sign the new key of `%s`: nobody held the retired one, and there is "
                             "no `all` key to vouch for it. Everyone whose tool had accepted the old key is "
                             "stopped, under both policies, until they run `readers confirm`. Tell them it was "
                             "you, so they know to confirm." % scope)
        elif scope == access.ALL:
            lines.append("Scope `all` did not have a key; one was created (generation 1). People are told, and "
                         "encrypt to it from their next publish.")
        else:
            lines.append("Scope `%s` did not have a key; one was created (generation 1). What people on that "
                         "team published before was not encrypted to it: %s sees each of them from that "
                         "person's next publish, which re-encrypts their files." % (scope, who))
    return lines


def _created_scopes(planned):
    return [made["scope"] for made in planned.get("created") or []]


def _rotated_scopes(planned):
    return [row["scope"] for row in planned.get("rotated") or []]


def add(args):
    email = (args.email or "").strip().lower()

    def said(done):
        made = set(_created_scopes(done))
        had = [s for s in done["granted"] if s not in made]
        lines = _rename_lines(args.scope)
        if had:
            lines.append("%s can open everything encrypted to %s now, including what is already in the vault. "
                         "Nobody has to confirm or publish again, and nothing was re-encrypted."
                         % (email, ", ".join("`%s`" % s for s in had)))
        if done["migrated"]:
            lines.append("The vault was in the earlier format: scope keys were created for the readers it listed.")
        return lines + _created_lines(done["created"], email) + done["notes"]

    return _edit(args, "readers.add", email,
                 lambda vault, **kw: grants.add(vault, args.name, email, args.key, args.scope, **kw),
                 lambda done: {"scopes": done["granted"], "created": [m["scope"] for m in done["created"]]}, said,
                 changes=_created_scopes, gate=False)


def remove(args):
    email = (args.email or "").strip().lower()

    def said(done):
        if done["rotate"]:
            return ["%s was removed." % email] + _rotation_lines(done["rotated"])
        return ["%s was removed and no key was rotated (--no-rotate). Their copies of the keys are deleted from "
                "the vault, but if they kept their own key file and a copy of a wrapped key, and can still fetch "
                "the vault, they can read what is published from now on too." % email]

    return _edit(args, "readers.remove", email,
                 lambda vault, **kw: grants.remove(vault, email, rotate_keys=not args.no_rotate,
                                                   retire_scope=args.retire_scope, **kw),
                 lambda done: {"scopes": done["held"], "rotate": done["rotate"],
                               "rotated": [r["scope"] for r in done["rotated"]], "retired": done["retired"]}, said,
                 changes=_rotated_scopes, skip=(email,))      # the reader who goes is not somebody to warn


def rotate(args):
    return _edit(args, "readers.rotate", (args.scope or "").strip(),
                 lambda vault, **kw: grants.rotate(vault, args.scope, **kw),
                 lambda done: {"rotated": [r["scope"] for r in done["rotated"]]},
                 lambda done: _rotation_lines(done["rotated"]), changes=_rotated_scopes)


def add_scope(args):
    def said(done):
        lines = _rename_lines(args.scope)
        for made in done["created"]:
            if made.get("previous_generation"):
                lines += _created_lines([made])
            else:
                lines.append("Scope `%s` now has a key (generation %d), held by every reader of `all`. People on "
                             "that team encrypt to it from their next publish." % (made["scope"], made["generation"]))
        lines += ["Scope `%s` already has a key." % name for name in done["existing"]]
        if done["created"]:
            lines.append("A team reader added later opens everything published to the scope since, at once.")
        return lines

    return _edit(args, "readers.add_scope", (args.scope or "").strip(),
                 lambda vault, **kw: grants.add_scope(vault, args.scope, **kw),
                 lambda done: {"created": [m["scope"] for m in done["created"]]}, said, changes=_created_scopes)


RECOVER_FLAG = "--accept-lost-history"


def recover(args):
    cfg = config.load()
    ident = config.identity(cfg)
    given = [bool((value or "").strip()) for value in (args.email, args.key)]
    if any(given) and not all(given):
        raise UserError("name the new holder with both --email and --key (and --name), or leave both out to "
                        "hold the new key yourself")
    if all(given):
        name, email, key = args.name or "", args.email.strip().lower(), args.key.strip()
    else:
        if not os.path.isfile(paths.reader_key()):
            raise UserError("there is no reader key on this machine to hold the new key; run `agentscan.py "
                            "readers keygen` first, or name another holder with --name, --email and --key")
        name, email, key = args.name or ident.get("name") or "", ident["email"], \
            agecrypt.public_key(paths.reader_key())
    scope = (args.scope or "").strip()
    if not args.accept_lost_history:
        raise UserError(
            "`readers recover` starts a new key for `%s` WITHOUT the old one. Use it only when nobody can open "
            "the current key any more (every holder lost their key file).\n"
            "  - Everything encrypted to the lost key stays unreadable to every reader, the new one included. "
            "A person's files become readable again only after that person publishes again from their own "
            "machine. Reports, facts and trends encrypted to the lost key do not come back.\n"
            "  - Every person is stopped until they confirm the new key, under both policies, because this "
            "command needs no key: anyone with push access can run it.\n"
            "  - If any holder still has their key file, stop: they can add a reader or rotate instead.\n"
            "To go ahead, run it again with %s." % (scope, RECOVER_FLAG))

    def said(done):
        first = done["recovered"][0]
        lines = ["RECOVERED `%s`: generation %d was declared lost. Generation %d was started without it and is "
                 "held by %s." % (first["scope"], first["from_generation"], first["generation"], done["holder"])]
        if len(done["recovered"]) > 1:
            lines.append("Team scopes that were held through the lost key got a new generation too, held by "
                         "readers of `all`: %s." % ", ".join(
                             "`%s` (%d -> %d)" % (r["scope"], r["from_generation"], r["generation"])
                             for r in done["recovered"][1:]))
        before = sorted(set(who for held in done["holders_before"].values() for who in held))
        lines.append("The lost generation was listed as held by: %s." % (", ".join(before) or "nobody"))
        for row in done["dropped"]:
            if row.get("key_replaced"):
                if row["scopes"]:
                    lines.append("%s is listed with the new key now and no longer for %s: add those again."
                                 % (row["email"], ", ".join("`%s`" % s for s in row["scopes"])))
                continue
            lines.append("%s is no longer listed for %s (they hold no copy of the new key)%s. Add them again "
                         "with `agentscan.py readers add` once they have a reader key."
                         % (row["email"], ", ".join("`%s`" % s for s in row["scopes"]),
                            " and was taken off the readers list" if row["removed_entry"] else ""))
        lines += done["notes"]
        lines += ["What is NOT recovered: everything encrypted to the lost generation is unreadable to every "
                  "reader, %s included. A person's files become readable again after that person's next "
                  "publish, which re-encrypts them from the plaintext on their own machine. Reports, facts and "
                  "trends that were encrypted to the lost key are not republished by anyone." % done["holder"],
                  "Every person is stopped until they run `readers confirm`, under both policies, and sees who "
                  "ran this and when. Tell the team it was you, so they know to confirm.",
                  "Add a second reader now, so a lost key does not lock the vault again: agentscan.py readers "
                  "add --scope %s" % first["scope"]]
        return lines

    return _edit(args, "readers.recover", scope,
                 lambda vault, **kw: grants.recover(vault, scope, name, email, key, **kw),
                 lambda done: {"recovered": [r["scope"] for r in done["recovered"]], "holder": done["holder"],
                               "from_generations": dict((r["scope"], r["from_generation"])
                                                        for r in done["recovered"]),
                               "dropped": [r["email"] for r in done["dropped"]]}, said,
                 changes=lambda planned: [r["scope"] for r in planned["recovered"]], always=True)


def migrate(args):
    def said(done):
        if not done["migrated"]:
            return ["Nothing to do: this vault already has scope keys, or no readers."]
        return ["Created scope keys for the readers this vault listed: %s." % ", ".join(
            "`%s`" % made["scope"] for made in done["created"]),
            "What is already published stays encrypted to the readers directly and still opens. Each person's "
            "next publish re-encrypts to the scope keys."]

    return _edit(args, "readers.migrate", "vault", lambda vault, **kw: grants.migrate(vault, **kw),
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


YES_HELP = ("go ahead although the vault's `confirm` policy means this blocks people until each of them runs "
            "`readers confirm`")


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
    p_remove.add_argument("--retire-scope", dest="retire_scope", action="store_true",
                          help="remove the last holder of a scope anyway: the scope is retired, and what was "
                               "published to it cannot be opened by any reader added later")
    p_remove.add_argument("--yes", action="store_true", help=YES_HELP)
    output.add_json_flag(p_remove)
    p_remove.set_defaults(func=remove)
    p_rotate = inner.add_parser("rotate", help="give a scope a new key")
    p_rotate.add_argument("--scope", required=True, help="all, or one team")
    p_rotate.add_argument("--yes", action="store_true", help=YES_HELP)
    output.add_json_flag(p_rotate)
    p_rotate.set_defaults(func=rotate)
    p_scope = inner.add_parser("add-scope", help="give teams a key before they have a reader of their own")
    p_scope.add_argument("--scope", required=True, help="team1,team2")
    p_scope.add_argument("--yes", action="store_true", help=YES_HELP)
    output.add_json_flag(p_scope)
    p_scope.set_defaults(func=add_scope)
    p_recover = inner.add_parser("recover", help="start a new key for a scope whose key is lost for good; "
                                                 "history stays unreadable until people publish again")
    p_recover.add_argument("--scope", required=True, help="all, or one team that is not held through `all`")
    p_recover.add_argument("--accept-lost-history", dest="accept_lost_history", action="store_true",
                           help="confirm that what is encrypted to the lost key stays unreadable until each "
                                "person publishes again, and that every person has to confirm the new key")
    p_recover.add_argument("--name", help="the new holder's name (default: you)")
    p_recover.add_argument("--email", help="the new holder's email (default: you)")
    p_recover.add_argument("--key", help="the new holder's age public key (default: this machine's reader key)")
    output.add_json_flag(p_recover)
    p_recover.set_defaults(func=recover)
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
