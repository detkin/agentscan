"""vault init | join | status."""

import json
import os

import audit
import config
import jsonio
import output
import paths
import readers
import schema
import store
from errors import UserError
from vault import TYPES, layout, open_vault
from vault.base import Conflict

CODEOWNERS_TEXT = """\
# agentscan: readers.json lists who can decrypt what people publish here.
# A change to it should be reviewed by the vault's owners before it lands.
#
# To enforce that on GitHub:
#   1. Replace the owner on the template line below with a GitHub username or team
#      (an email address is not accepted here) and remove the leading "# ".
#   2. Add a rule for the default branch that restricts changes to /readers.json and
#      /.github/CODEOWNERS to those owners. Everyone else still needs to push their own
#      people/ folder directly, so do not require pull requests for the whole branch.
#
# /readers.json @your-org/agentscan-owners
# /.github/CODEOWNERS @your-org/agentscan-owners
"""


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
            "teams": sorted(ident.get("teams") or [])}


def load_manifest(vault):
    """The vault manifest, or None when the vault is not initialized."""
    try:
        raw = vault.read(layout.MANIFEST)
    except FileNotFoundError:
        return None
    try:
        return schema.check(json.loads(raw.decode("utf-8")), "manifest")
    except ValueError as exc:
        raise UserError("the vault's agentscan.json is not valid: %s" % exc)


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
    cfg["vault"] = settings
    if doc.get("readers"):
        cfg["pinned_readers"] = ""
    else:
        readers.pin(doc, cfg)
    config.save(cfg)
    result = {"created": state["created"], "vault": dict(settings, root=vault.root), "org": state["manifest"]["org"],
              "written": state["changed"], "readers": _readers_view(doc),
              "readers_fingerprint": readers.fingerprint(doc), "pin_matches": readers.pin_matches(doc, cfg)}
    lines = ["%s vault for %s at %s" % ("Created" if state["created"] else "Already initialized:",
                                         result["org"], settings["url"])]
    if doc.get("readers"):
        lines += ["This vault already has readers. Review them, then run: agentscan.py readers confirm"]
        lines += _reader_lines(doc)
    else:
        lines.append("No readers yet. Add one with: agentscan.py readers add --name N --email E --key age1... --scope all")
    output.emit(args, result, lines)
    return 0


def join(args):
    cfg = config.load()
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
    cfg["vault"] = settings
    readers.pin(doc, cfg)
    config.save(cfg)
    covering = readers.readers_for(doc, config.teams(cfg))
    result = {"vault": dict(settings, root=vault.root), "org": state["manifest"]["org"],
              "written": state["changed"], "readers": _readers_view(doc),
              "readers_who_can_read_you": [r["email"] for r in covering],
              "readers_fingerprint": readers.fingerprint(doc), "pinned_readers": cfg["pinned_readers"],
              "pin_matches": True}
    lines = ["Joined the %s vault at %s" % (result["org"], settings["url"]),
             "Pinned the current readers list (%s). All readers:" % cfg["pinned_readers"][:12]]
    lines += _reader_lines(doc)
    lines.append("Readers who can open what you publish: %s"
                 % (", ".join(result["readers_who_can_read_you"]) or "(none)"))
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
    result = {"vault": {"type": vault.kind, "url": cfg["vault"]["url"], "root": vault.root},
              "org": manifest["org"], "policy": manifest["policy"], "roster": manifest["roster"],
              "readers": _readers_view(doc), "readers_fingerprint": readers.fingerprint(doc),
              "pinned_readers": cfg.get("pinned_readers") or "", "pin_matches": readers.pin_matches(doc, cfg),
              "published": published, "not_published": missing}
    lines = ["Vault: %s %s (%s)" % (vault.kind, cfg["vault"]["url"], manifest["org"]),
             "Roster (%d):" % len(manifest["roster"])]
    lines += ["  %s <%s> %s teams=%s" % (r["name"] or "?", r["email"], r["role"] or "-",
                                          ",".join(r["teams"]) or "-") for r in manifest["roster"]]
    lines.append("Readers (%d):" % len(doc["readers"]))
    lines += _reader_lines(doc)
    lines.append("Readers pin: %s" % ("matches" if result["pin_matches"]
                                      else "DOES NOT MATCH; review and run: agentscan.py readers confirm"))
    lines.append("Published (%d):" % len(published))
    lines += ["  %s last %s periods %s" % (p["person"], p["last_published"], ",".join(p["periods"]) or "-")
              for p in published] or ["  (nobody yet)"]
    if missing:
        lines.append("Not published yet: %s" % ", ".join(missing))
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
    output.add_json_flag(parser)
    parser.set_defaults(func=status)
