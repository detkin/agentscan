"""vault init | join | status | policy | work-types | remove-person."""

import json
import os

import access
import audit
import config
import grants
import jsonio
import output
import paths
import readers
import schema
import store
import teams as team_names
from errors import UserError
from vault import TYPES, layout, open_vault
from vault.base import Conflict

CODEOWNERS_TEXT = """\
# agentscan: readers.json lists the readers and keys/ holds the scope keys people encrypt to.
# Only readers ever write to those two places. Everyone else writes their own people/ folder
# and their roster entry in agentscan.json.
#
# Whoever can push a change to keys/scopes.json decides who can read what is published from
# then on (see DATA_CONTRACT.md, "Who can read"). Restrict those paths to the vault's owners.
#
# On GitHub, with a push ruleset (repository Settings, Rules, Rulesets, new push ruleset):
#   restrict file paths  readers.json  keys/**  .github/CODEOWNERS
#   and add the owners to the bypass list.
# Do not require pull requests for the whole branch: everyone pushes their own people/ folder.
#
# Where push rulesets are not available, CODEOWNERS with a branch rule that requires a
# code-owner review covers pull requests only. Replace the owner below with a GitHub username
# or team (an email address is not accepted here) and remove the leading "# ".
#
# /readers.json @your-org/agentscan-owners
# /keys/ @your-org/agentscan-owners
# /.github/CODEOWNERS @your-org/agentscan-owners
"""

PROTECT_LINES = [
    "Protect readers.json and keys/ in the vault repository: only readers write there, and whoever can push a "
    "change to keys/scopes.json decides who can read what is published from then on. On GitHub use a push "
    "ruleset that restricts those paths to the vault's owners; .github/CODEOWNERS in the vault has the steps.",
]


def _settings(args):
    url = (args.url or "").strip()
    if not url:
        raise UserError("--url is required (a folder for --type path, a repository URL for --type git)")
    if args.type == "path":
        url = os.path.abspath(os.path.expanduser(url))
    return {"type": args.type, "url": url}


def _roster_entry(cfg):
    ident = config.identity(cfg)
    return {"email": ident["email"], "name": ident.get("name") or "", "role": ident.get("role") or "",
            "teams": team_names.stored_list(ident.get("teams"))}


def load_manifest(vault):
    """The vault manifest, or None when the vault is not initialized."""
    try:
        raw = vault.read(layout.MANIFEST)
    except FileNotFoundError:
        return None
    try:
        manifest = schema.check(json.loads(raw.decode("utf-8")), "manifest")
    except ValueError as exc:
        raise UserError("the vault's agentscan.json is not valid: %s" % exc)
    for entry in manifest["roster"]:
        # One spelling for team names (teams.py); an entry written as `Platform` is on `platform`.
        entry["teams"] = team_names.stored_list(entry.get("teams"))
    return manifest


def _save_manifest(vault, manifest):
    schema.check(manifest, "manifest")
    vault.write(layout.MANIFEST, jsonio.dumps_json(manifest).encode("utf-8"))
    return layout.MANIFEST


def _upsert_roster(manifest, entry):
    """Put this person's entry in the roster. True when the manifest changed."""
    roster = manifest["roster"]
    for index, existing in enumerate(roster):
        if existing.get("email", "").lower() == entry["email"].lower():
            if existing == entry:
                return False
            roster[index] = entry
            return True
    roster.append(entry)
    roster.sort(key=lambda r: r["email"])
    return True


def _twice(vault, step):
    """Run a sync-edit-commit step; when another writer got in first, do it once more."""
    try:
        return step()
    except Conflict:
        return step()


def _readers_view(doc):
    return [dict(r) for r in doc.get("readers", [])]


def _reader_lines(doc):
    return ["  " + readers.describe(r) for r in doc.get("readers", [])] or ["  (no readers yet)"]


def _readers_changes(manifest):
    """The vault's policy for key changes; a manifest that does not say means notify."""
    return manifest["policy"].get("readers_changes") or access.NOTIFY


def init(args):
    cfg = config.load()
    entry = _roster_entry(cfg)
    settings = _settings(args)
    vault = open_vault(cfg, settings)
    state = {}

    def step():
        vault.sync()
        changed = []
        manifest = load_manifest(vault)
        created = manifest is None
        if created:
            if not (args.org or "").strip():
                raise UserError("--org NAME is required to create a new vault")
            manifest = {"schema_version": 1, "org": args.org.strip(), "created": jsonio.now_iso(),
                        "roster": [entry], "policy": {"share_projects": False}}
            changed.append(_save_manifest(vault, manifest))
        elif _upsert_roster(manifest, entry):
            changed.append(_save_manifest(vault, manifest))
        if not vault.exists(layout.READERS):
            changed.append(readers.save(vault, readers.empty()))
        if vault.kind == "git":
            if not vault.exists(layout.CODEOWNERS):
                vault.write(layout.CODEOWNERS, CODEOWNERS_TEXT.encode("utf-8"))
                changed.append(layout.CODEOWNERS)
            try:
                attrs = vault.read(layout.GITATTRIBUTES).decode("utf-8")
            except FileNotFoundError:
                attrs = ""
            if layout.GITATTRIBUTES_LINE not in attrs.splitlines():
                if attrs and not attrs.endswith("\n"):
                    attrs += "\n"
                vault.write(layout.GITATTRIBUTES, (attrs + layout.GITATTRIBUTES_LINE + "\n").encode("utf-8"))
                changed.append(layout.GITATTRIBUTES)
        if changed:
            event = "vault.init" if created else "vault.join"
            changed.append(audit.append(vault, event, manifest["org"], {"person": config.person(cfg)}))
            vault.commit("chore: %s vault for %s" % ("initialize" if created else "join", manifest["org"]), changed)
        state.update(created=created, manifest=manifest, changed=changed)

    _twice(vault, step)
    doc = readers.load(vault)
    access.entering(cfg, settings)
    cfg["vault"] = settings
    if doc.get("readers"):
        cfg["pinned_scopes"] = None
    else:
        access.pin(vault, cfg)
    config.save(cfg)
    view = access.overview(vault, doc)
    result = {"created": state["created"], "vault": dict(settings, root=vault.root), "org": state["manifest"]["org"],
              "written": state["changed"], "readers": _readers_view(doc), "scopes": view["scopes"],
              "readers_changes": _readers_changes(state["manifest"]), "legacy_readers": grants.is_legacy(vault),
              "pin_matches": access.pin_matches(vault, cfg)}
    lines = ["%s vault for %s at %s" % ("Created" if state["created"] else "Already initialized:",
                                         result["org"], settings["url"])]
    if result["legacy_readers"]:
        lines += ["This vault lists readers in the earlier format and has no scope keys. A reader runs: "
                  "agentscan.py readers migrate"]
        lines += _reader_lines(doc)
    elif doc.get("readers"):
        lines += ["This vault already has readers. Review them, then run: agentscan.py readers confirm"]
        lines += _reader_lines(doc)
    else:
        lines += ["No readers yet. The first one creates the vault's `all` key: agentscan.py readers add --name N "
                  "--email E --key age1... --scope all",
                  "If that first reader is not you, only they can add further readers: a key can only be passed "
                  "on by someone who holds it."]
    if vault.kind == "git":
        lines += PROTECT_LINES
        result["default_branch_problem"] = getattr(vault, "head_note", "") or ""
        if result["default_branch_problem"]:
            lines.append(result["default_branch_problem"])
    lines += _session_lines()
    output.emit(args, result, lines)
    return 0


def _session_lines():
    """How this person hears about a change of readers, said truthfully for what is installed."""
    import hooks  # noqa: PLC0415
    hooked = hooks.notice_hooks()
    if hooked:
        return ["You are told at the start of your next coding-agent session when who can read your data "
                "changes (session-start hook in: %s). The vault is looked at once an hour at most."
                % ", ".join(hooked)]
    return ["No session-start hook is installed, so you see a change of readers at your next `share show`, "
            "publish, or run of any agentscan mode. To be told at the start of every coding-agent session, "
            "with nothing collected or published: agentscan.py auto enable --notices-only"]


def _team_lines(cfg, vault, renamed):
    """The person's teams as stored, any spelling that was changed, and teams that have no key."""
    mine = config.teams(cfg)
    lines = team_names.rename_lines(renamed)
    lines.append("Your teams: %s" % (", ".join(mine) or "(none; set them with: agentscan.py config set --team T)"))
    lines += ["  " + text for text in access.team_notes(vault, mine)]
    return lines


def join(args):
    cfg = config.load()
    renamed = [pair for pair in config.TEAM_RENAMES if pair[0] != pair[1]]
    entry = _roster_entry(cfg)
    settings = _settings(args)
    vault = open_vault(cfg, settings)
    state = {}

    def step():
        vault.sync()
        manifest = load_manifest(vault)
        if manifest is None:
            raise UserError("no agentscan vault at %s; create one with: agentscan.py vault init" % settings["url"])
        changed = []
        if _upsert_roster(manifest, entry):
            changed.append(_save_manifest(vault, manifest))
            changed.append(audit.append(vault, "vault.join", manifest["org"], {"person": config.person(cfg)}))
            vault.commit("chore: %s joins the vault" % config.person(cfg), changed)
        state.update(manifest=manifest, changed=changed)

    _twice(vault, step)
    doc = readers.load(vault)
    access.entering(cfg, settings)
    cfg["vault"] = settings
    aud = access.pin(vault, cfg)
    config.save(cfg)
    result = {"vault": dict(settings, root=vault.root), "org": state["manifest"]["org"],
              "written": state["changed"], "readers": _readers_view(doc),
              "readers_who_can_read_you": [r["email"] for r in aud["readers"]],
              "pinned_scopes": cfg["pinned_scopes"], "readers_changes": _readers_changes(state["manifest"]),
              "pin_matches": True}
    lines = ["Joined the %s vault at %s" % (result["org"], settings["url"]),
             "Your files will be encrypted to: %s" % (", ".join(
                 "scope `%s` (generation %d)" % (e["scope"], e["generation"]) for e in aud["encrypt_set"])
                 or "(no key yet)"),
             "All readers:"]
    lines += _reader_lines(doc)
    lines.append("Readers who can open what you publish: %s"
                 % (", ".join(result["readers_who_can_read_you"]) or "(none)"))
    lines += _team_lines(cfg, vault, renamed)
    result["teams"] = config.teams(cfg)
    result["team_renames"] = [{"typed": a, "stored": b} for a, b in renamed]
    result["team_notes"] = access.team_notes(vault, result["teams"])
    lines.append("A reader added later can open what you publish without asking you; you are told. When a key "
                 "is rotated, your tool checks that the new key is signed by the one you see now, and you are %s "
                 "(vault policy readers_changes: %s). A new key that is not signed by the previous one, and a "
                 "key replaced with `readers recover`, always wait for your confirmation."
                 % ("asked to confirm before your next publish" if result["readers_changes"] == access.CONFIRM
                    else "told and your publishing carries on", result["readers_changes"]))
    lines += _session_lines()
    output.emit(args, result, lines)
    return 0


def remove_person(args):
    """Take someone off the roster and, with --delete-data, remove their folder from the vault tree."""
    cfg = config.load()
    config.identity(cfg)                 # the change is recorded against a person
    email = (args.email or "").strip().lower()
    person = paths.person_slug(email)
    if "@" not in email or not person:
        raise UserError("not an email address: %s" % args.email)
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        manifest = load_manifest(vault)
        if manifest is None:
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        if readers.find(readers.load(vault), email):
            raise UserError("%s is a current reader. Remove them as a reader first, which also rotates the keys "
                            "they held: agentscan.py readers remove --email %s" % (email, email))
        kept = [entry for entry in manifest["roster"] if entry.get("email", "").lower() != email]
        on_roster = len(kept) != len(manifest["roster"])
        folder = layout.person_dir(person)
        has_data = bool(vault.list(folder))
        if not on_roster and not (has_data and args.delete_data):
            raise UserError("%s is not on the roster%s" % (email, " (their folder %s is still in the vault; add "
                                                                  "--delete-data to remove it)" % folder
                                                           if has_data else ""))
        changed = []
        if on_roster:
            manifest["roster"] = kept
            changed.append(_save_manifest(vault, manifest))
        deleted = bool(args.delete_data and has_data)
        if deleted:
            vault.remove(folder)
            changed.append(folder)
        changed.append(audit.append(vault, "vault.remove_person", email,
                                    {"person": person, "roster_entry": on_roster, "deleted_data": deleted}))
        vault.commit("chore: remove %s from the vault%s" % (person, " and delete their folder" if deleted else ""),
                     changed)
        state.update(org=manifest["org"], changed=changed, on_roster=on_roster, deleted=deleted,
                     has_data=has_data, folder=folder)

    _twice(vault, step)
    result = {"org": state["org"], "email": email, "person": person, "removed_from_roster": state["on_roster"],
              "deleted_data": state["deleted"], "data_left": bool(state["has_data"] and not state["deleted"]),
              "folder": state["folder"], "written": state["changed"]}
    lines = ["%s was %s the roster of %s." % (email, "taken off" if state["on_roster"] else "not on", state["org"])]
    if state["deleted"]:
        lines.append("Their folder %s was removed from the vault's tree.%s" % (
            state["folder"], " The repository's git history still holds the encrypted files: anyone who has a "
                             "key that opened them and a clone, or access to the history, can still read them."
            if vault.kind == "git" else ""))
    elif state["has_data"]:
        lines.append("Their folder %s is still in the vault and readers still see what they published. To remove "
                     "it from the vault's tree, run this again with --delete-data." % state["folder"])
    else:
        lines.append("They had published nothing.")
    lines.append("This does not stop them from pushing: remove their access to the repository or folder too. If "
                 "they run `vault join` again they are back on the roster.")
    if email == config.identity(cfg)["email"]:
        lines.append("That was you: this machine still has the vault configured.")
    output.emit(args, result, lines)
    return 0


def status(args):
    cfg = config.load()
    vault = open_vault(cfg)
    vault.sync()
    manifest = load_manifest(vault)
    if manifest is None:
        raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    doc = readers.load(vault)
    published = []
    for person in vault.list(layout.PEOPLE_DIR):
        record = store.read_status(vault, person)
        if record:
            published.append({"person": person, "last_published": record.get("last_published"),
                              "periods": record.get("periods") or []})
    have = set(p["person"] for p in published)
    missing = sorted(paths.person_slug(r["email"]) for r in manifest["roster"]
                     if paths.person_slug(r["email"]) not in have)
    found = access.review(vault, cfg)
    view = access.overview(vault, doc)
    result = {"vault": {"type": vault.kind, "url": cfg["vault"]["url"], "root": vault.root},
              "org": manifest["org"], "policy": manifest["policy"], "readers_changes": _readers_changes(manifest),
              "roster": manifest["roster"],
              "work_types": list(manifest["policy"].get("work_types") or []),
              "readers": _readers_view(doc), "scopes": view["scopes"], "key_history": view["history"],
              "listed_without_key": view["listed_without_key"],
              "pinned_scopes": cfg.get("pinned_scopes"), "pin": found["state"],
              "pin_matches": found["state"] == access.MATCH, "pin_changes": found["changes"],
              "reader_changes": access.pending(),
              "published": published, "not_published": missing}
    lines = ["Vault: %s %s (%s)" % (vault.kind, cfg["vault"]["url"], manifest["org"]),
             "Roster (%d):" % len(manifest["roster"])]
    lines += ["  %s <%s> %s teams=%s" % (r["name"] or "?", r["email"], r["role"] or "-",
                                          ",".join(r["teams"]) or "-") for r in manifest["roster"]]
    lines.append("Readers (%d):" % len(doc["readers"]))
    lines += _reader_lines(doc)
    lines += access.overview_lines(view)
    lines.append("When a key changes and the new key is signed by the one before it, people are %s (policy "
                 "readers_changes: %s). A new key that is not signed always waits for each person's "
                 "confirmation." % (
                     "asked to confirm" if result["readers_changes"] == access.CONFIRM else "told and keep publishing",
                     result["readers_changes"]))
    lines.append("Your pinned keys: %s" % {
        access.MATCH: "match", access.ACCEPTED: "differ; the policy lets the new keys through at your next publish",
        access.BLOCKED: "DO NOT MATCH; review and run: agentscan.py readers confirm",
        access.UNCONFIRMED: "not confirmed; review and run: agentscan.py readers confirm"}[found["state"]])
    lines += ["  " + access.event_text(change) for change in found["changes"]]
    if result["reader_changes"]:
        lines.append("Reader changes you have not been shown yet:")
        lines += ["  " + access.event_text(event) for event in result["reader_changes"]]
    lines.append("Published (%d):" % len(published))
    lines += ["  %s last %s periods %s" % (p["person"], p["last_published"], ",".join(p["periods"]) or "-")
              for p in published] or ["  (nobody yet)"]
    if missing:
        lines.append("Not published yet: %s" % ", ".join(missing))
    lines.append("Shared work types: %s" % (", ".join(result["work_types"]) or "(none set; each analysis starts "
                                                                                "from the starter list)"))
    output.emit(args, result, lines)
    return 0


MAX_WORK_TYPES = 20
OTHER = "Other"


def parse_work_types(text):
    """`A, B,C` -> ["A", "B", "C"]. "Other" is always allowed beside the list and is not stored."""
    labels, seen = [], set()
    for part in (text or "").split(","):
        label = " ".join(part.split())
        if not label or label.lower() == OTHER.lower():
            continue
        if len(label) > 60:
            raise UserError("a work type is at most 60 characters: %s..." % label[:20])
        if label.lower() in seen:
            raise UserError("work type listed twice: %s" % label)
        seen.add(label.lower())
        labels.append(label)
    if len(labels) > MAX_WORK_TYPES:
        raise UserError("at most %d work types" % MAX_WORK_TYPES)
    return labels


def work_types(args):
    """Show the vault's shared work-type labels, or set them. Analysis uses exactly these plus "Other"
    when the list is set, so every person's episodes group under the same names for a reader."""
    cfg = config.load()
    wanted = parse_work_types(args.set) if args.set is not None else None
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        manifest = load_manifest(vault)
        if manifest is None:
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        changed = []
        current = list(manifest["policy"].get("work_types") or [])
        if wanted is not None and wanted != current:
            if wanted:
                manifest["policy"]["work_types"] = wanted
            else:
                manifest["policy"].pop("work_types", None)
            changed.append(_save_manifest(vault, manifest))
            changed.append(audit.append(vault, "vault.work_types", manifest["org"], {"work_types": len(wanted)}))
            vault.commit("chore: vault work types (%d)" % len(wanted), changed)
        state.update(manifest=manifest, changed=changed)

    if wanted is None:
        vault.sync()
        state.update(manifest=load_manifest(vault), changed=[])
        if state["manifest"] is None:
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    else:
        config.identity(cfg)      # a change is recorded against a person
        _twice(vault, step)
    manifest = state["manifest"]
    labels = list(manifest["policy"].get("work_types") or [])
    result = {"org": manifest["org"], "work_types": labels, "other": OTHER, "changed": bool(state["changed"]),
              "written": state["changed"]}
    if labels:
        lines = ["Shared work types for %s%s:" % (manifest["org"], " (changed)" if state["changed"] else "")]
        lines += ["  " + label for label in labels]
        lines.append('Analysis uses exactly these labels, plus "%s" for work that fits none.' % OTHER)
    else:
        lines = ["%s defines no shared work types%s. Each person's analysis starts from the starter list in "
                 "modes/analyze.md." % (manifest["org"], " (cleared)" if state["changed"] else "")]
    output.emit(args, result, lines)
    return 0


def _on_off(value):
    return "on" if value else "off"


def policy(args):
    """Show the vault's policy, or change `share_projects`. The policy is the vault owner's half of
    project sharing; each person's own `config set --share-projects` is the other half."""
    cfg = config.load()
    wanted = None
    if args.share_projects is not None:
        value = args.share_projects.strip().lower()
        if value not in ("on", "off"):
            raise UserError("--share-projects takes on or off")
        wanted = value == "on"
    changes = None
    if args.readers_changes is not None:
        changes = args.readers_changes.strip().lower()
        if changes not in access.POLICIES:
            raise UserError("--readers-changes takes notify or confirm")
    vault = open_vault(cfg)
    state = {}

    def step():
        vault.sync()
        manifest = load_manifest(vault)
        if manifest is None:
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
        changed = []
        detail = {}
        if wanted is not None and manifest["policy"].get("share_projects") is not wanted:
            manifest["policy"]["share_projects"] = detail["share_projects"] = wanted
        if changes is not None and (manifest["policy"].get("readers_changes") or access.NOTIFY) != changes:
            manifest["policy"]["readers_changes"] = detail["readers_changes"] = changes
        if detail:
            changed.append(_save_manifest(vault, manifest))
            changed.append(audit.append(vault, "vault.policy", manifest["org"], detail))
            vault.commit("chore: vault policy %s" % ", ".join(
                "%s %s" % (key, _on_off(value) if isinstance(value, bool) else value)
                for key, value in sorted(detail.items())), changed)
        state.update(manifest=manifest, changed=changed)

    if wanted is None and changes is None:
        vault.sync()
        state.update(manifest=load_manifest(vault), changed=[])
        if state["manifest"] is None:
            raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    else:
        config.identity(cfg)      # a change is recorded against a person
        _twice(vault, step)
    manifest = state["manifest"]
    mine = (cfg.get("share") or {}).get("projects") is True
    shared = manifest["policy"].get("share_projects") is True
    key_policy = _readers_changes(manifest)
    if changes is not None and state["changed"]:
        # The person who set the policy has agreed to it; everyone else agrees at their next confirm.
        cfg["readers_changes"] = key_policy
        config.save(cfg)
    result = {"org": manifest["org"], "policy": manifest["policy"], "readers_changes": key_policy,
              "changed": bool(state["changed"]),
              "written": state["changed"], "your_share_projects": mine, "projects_shared": bool(mine and shared)}
    lines = ["Vault policy for %s%s" % (manifest["org"], " (changed)" if state["changed"] else ""),
             "  share project and ticket names: %s" % _on_off(shared),
             "  when a scope key is rotated or a scope gets its first key (readers_changes): %s"
             % ("confirm: each person's next publish waits until they run `readers confirm`"
                if key_policy == access.CONFIRM else
                "notify: each person's tool checks that the new key is signed by the one before it, tells them "
                "who changed it, and they keep publishing"),
             "  a new key that is not signed by the previous one, or that was made with `readers recover`: each "
             "person's next publish waits until they run `readers confirm`, under both settings",
             "Your own setting (config set --share-projects): %s" % _on_off(mine),
             "Project and ticket names are in what you share: %s (both must be on)"
             % ("yes" if result["projects_shared"] else "no")]
    output.emit(args, result, lines)
    return 0


def register(sub):
    parser = sub.add_parser("vault", help="create, join or inspect a vault")
    inner = parser.add_subparsers(dest="vault_command")
    p_init = inner.add_parser("init", help="create the manifest and readers file if absent")
    p_init.add_argument("--type", choices=TYPES, required=True)
    p_init.add_argument("--url", required=True, help="folder (path) or repository URL (git)")
    p_init.add_argument("--org", help="organization name, required for a new vault")
    output.add_json_flag(p_init)
    p_init.set_defaults(func=init)
    p_join = inner.add_parser("join", help="record an existing vault, add yourself to the roster, pin readers")
    p_join.add_argument("--type", choices=TYPES, required=True)
    p_join.add_argument("--url", required=True)
    output.add_json_flag(p_join)
    p_join.set_defaults(func=join)
    p_status = inner.add_parser("status", help="roster, readers, who has published, whether the pin matches")
    output.add_json_flag(p_status)
    p_status.set_defaults(func=status)
    p_policy = inner.add_parser("policy", help="show the vault's policy, or change it (a decision for the "
                                               "vault's owner)")
    p_policy.add_argument("--share-projects", metavar="on|off",
                          help="allow project and ticket names in what people share; each person must also "
                               "turn on their own `config set --share-projects on`")
    p_policy.add_argument("--readers-changes", dest="readers_changes", metavar="notify|confirm",
                          help="what a person's tool does when a scope key is rotated or a scope gets its first "
                               "key, and the new key is signed by the one before it: tell them and carry on "
                               "(notify, the default), or stop their next publish until they run `readers "
                               "confirm` (confirm). A key that is not signed always stops. Adding a reader "
                               "never needs either")
    output.add_json_flag(p_policy)
    p_policy.set_defaults(func=policy)
    p_types = inner.add_parser("work-types", help="show or set the work-type labels everyone in the vault uses")
    p_types.add_argument("--set", metavar="A,B,C",
                         help='comma-separated labels; "" clears the list. "Other" is always allowed beside them')
    output.add_json_flag(p_types)
    p_types.set_defaults(func=work_types)
    p_gone = inner.add_parser("remove-person", help="take someone off the roster; with --delete-data also "
                                                    "remove their folder (git history keeps the ciphertext)")
    p_gone.add_argument("--email", required=True)
    p_gone.add_argument("--delete-data", dest="delete_data", action="store_true",
                        help="also remove the person's folder from the vault's tree")
    output.add_json_flag(p_gone)
    p_gone.set_defaults(func=remove_person)
    output.add_json_flag(parser)
    parser.set_defaults(func=status)
