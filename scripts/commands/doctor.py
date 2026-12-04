"""doctor: check binaries, config, vault reachability, the scope keys and their pin, and the layer boundaries."""

import os
import shutil
import stat
import sys

import config
import output
import paths
import access
import agecrypt
import readers
import rosterteams
import rotations
import scopekeys
import sigs
from errors import UserError
from vault import layout, open_vault

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OK, WARN, FAIL = "ok", "warn", "fail"


def _inside(child, parent):
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def run_checks():
    """Return a list of {check, status, detail}. Reads only; the one write is the first-run salt."""
    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    version = "%d.%d.%d" % sys.version_info[:3]
    add("python", OK if sys.version_info >= (3, 9) else FAIL, version + (" (3.9 or newer needed)"
                                                                         if sys.version_info < (3, 9) else ""))
    cfg, vault_kind = None, None
    try:
        cfg = config.load()
        vault_kind = (cfg.get("vault") or {}).get("type")
        add("config", OK, paths.config_file())
    except UserError as exc:
        add("config", FAIL, str(exc))

    for binary in ("age", "age-keygen", "git"):
        found = shutil.which(binary)
        needed = binary != "git" or vault_kind == "git"
        add("binary:" + binary, OK if found else (FAIL if needed else WARN),
            found or ("not found on PATH" + ("" if needed else " (only needed for git vaults)")))
    if shutil.which("age"):
        problem = agecrypt.version_problem()
        found = agecrypt.version()
        add("age-version", FAIL if problem else OK,
            problem or ("age %s" % ".".join(str(p) for p in found) if found else "age (a build that gives no version)"))

    # Signing and checking key changes. A person needs it the moment a key of their vault changes
    # (without it their tool stops and asks), a reader for every key they make.
    signs, detail = sigs.check() if shutil.which(sigs.BINARY) else (False, "")
    add("binary:ssh-keygen", OK if signs else FAIL,
        detail or "not found on PATH; needed to sign and to check changes of the vault's keys: " + sigs.INSTALL)

    if cfg is None:
        return checks

    email = (cfg.get("identity") or {}).get("email")
    add("identity", OK if email else WARN,
        "%s (%s)" % (email, paths.person_slug(email)) if email else "not set; run the setup mode")

    key = paths.reader_key()
    if os.path.isfile(key):
        mode = stat.S_IMODE(os.stat(key).st_mode)
        add("reader-key", OK if mode & 0o077 == 0 else FAIL,
            "%s mode %s%s" % (key, oct(mode), "" if mode & 0o077 == 0 else "; run: chmod 600 on it"))
    else:
        add("reader-key", OK, "none (only readers need one)")

    data_root = paths.home()
    problems = []
    if _inside(data_root, REPO):
        problems.append("the data root %s is inside the agentscan repository" % data_root)
    if _inside(REPO, data_root):
        problems.append("the agentscan repository is inside the data root %s" % data_root)

    vault = None
    if not vault_kind:
        add("vault", WARN, "none configured; run the setup mode")
    else:
        try:
            vault = open_vault(cfg)
            vault.sync()
            if vault.exists(layout.MANIFEST):
                add("vault", OK, "%s %s" % (vault.kind, cfg["vault"]["url"]))
            else:
                add("vault", FAIL, "reachable but not initialized (no %s)" % layout.MANIFEST)
        except (UserError, OSError, NotImplementedError) as exc:
            add("vault", FAIL, str(exc))
            vault = None

    if vault is not None:
        try:
            found = access.review(vault, cfg)
            said = "%d scope key(s) pinned" % len(found["encrypt_set"])
            unsigned = [e["scope"] for e in found["encrypt_set"] if not e.get("signing_key")]
            if found["state"] == access.MATCH and unsigned:
                add("readers-pin", WARN, "%s; the key of %s was made before key changes were signed, so its next "
                                         "rotation cannot be checked against it. A reader closes that with: "
                                         "agentscan.py readers rotate --scope %s"
                    % (said, ", ".join("`%s`" % s for s in unsigned), unsigned[0]))
            elif found["state"] == access.MATCH:
                add("readers-pin", OK, said)
            elif found["state"] == access.ACCEPTED:
                add("readers-pin", WARN, "the keys your files are encrypted to changed; the new keys are signed "
                                         "and are taken at your next publish, and you are told then: "
                                         + "; ".join(access.event_text(c) for c in found["changes"]))
            else:
                add("readers-pin", FAIL, "the keys your files are encrypted to are not the ones you confirmed; "
                                         "run the readers mode to review them")
        except UserError as exc:
            add("readers-pin", FAIL, str(exc))
        try:
            status, detail, view = scope_key_check(vault)
            add("scope-keys", status, detail)
            checks[-1]["history"] = view["history"]
            single = [access.single_holder_text(row) for row in view["scopes"] if row.get("single_holder")]
            add("scope-holders", WARN if single else OK,
                "; ".join(single) or "every scope has a second holder, or is held through `all`")
            notes = rosterteams.team_notes(vault, config.teams(cfg))
            near = rosterteams.roster_team_notes(vault)
            notes += ["roster team `%s` (%s) is spelled almost like scope `%s`: if they are one team, the people "
                      "on it are not covered by that key until they set the same name (agentscan.py config set "
                      "--team %s, then vault join)" % (row["team"], ", ".join(row["people"]), row["scope"],
                                                       row["scope"]) for row in near]
            add("team-names", WARN if notes else OK, "; ".join(notes) or "team names and scope names agree")
            checks[-1]["near_misses"] = near
        except UserError as exc:
            add("scope-keys", FAIL, str(exc))
        if vault.kind == "path":
            if _inside(vault.root, REPO):
                problems.append("the vault %s is inside the agentscan repository" % vault.root)
            if _inside(vault.root, data_root) or _inside(data_root, vault.root):
                problems.append("the vault %s overlaps the data root %s" % (vault.root, data_root))
        elif not _inside(vault.root, paths.cache()):
            problems.append("the vault clone %s is outside the cache directory" % vault.root)
        # A vault has its own keys/ folder (scope keys, wrapped); a reader's personal key never goes there.
        for name in ("local", "config.json", layout.join(layout.KEYS_DIR, "reader.key")):
            if vault.exists(name):
                problems.append("the vault holds `%s`, which belongs to the local layer" % name)
    add("layers", FAIL if problems else OK, "; ".join(problems) or "system, local and vault layers are separate")
    return checks


def scope_key_check(vault):
    """(status, detail, overview) for the vault's scope keys: every current generation needs a holder,
    and the wrapped copies and holder lists this machine's reader key can check must check out."""
    rdoc, legacy = readers.load_with_format(vault)
    sdoc = scopekeys.load(vault)
    view = access.overview(vault, rdoc, sdoc)
    if legacy or (rdoc["readers"] and not sdoc["scopes"]):
        return FAIL, ("the vault lists readers in the earlier format and has no scope keys; a reader runs: "
                      "agentscan.py readers migrate"), view
    problems, notes = [], []
    top = next((row for row in view["scopes"] if row["scope"] == scopekeys.ALL), None)
    for row in view["scopes"]:
        through_all = row["held_through_all"] and top and (top["holders"] or top["unlisted_holders"])
        if not row["holders"] and not through_all:
            problems.append("scope `%s` generation %d has no holder in readers.json: nobody can open what is "
                            "encrypted to it" % (row["scope"], row["generation"]))
        notes += ["a key file for `%s` exists in scope `%s` and they are not in readers.json" % (s, row["scope"])
                  for s in row["unlisted_holders"]]
    notes += ["%s is listed for `%s` and holds no key for it" % (w["email"], w["scope"])
              for w in view["listed_without_key"]]
    ring = scopekeys.Keyring(vault, scopes_doc=sdoc, readers_doc=rdoc)
    problems += ["your wrapped key does not open: %s" % text for text in ring.problems]
    problems += ["scope `%s` generation %d %s: it was not made by someone who held the key before it. Nobody "
                 "should confirm it" % (row["scope"], row["generation"], row["signed"])
                 for row in view["history"] if row.get("signature_state") in (rotations.BAD, rotations.MISSING)]
    problems += ["%s lists generation %d of scope `%s` more than once: two keys claim one generation, which "
                 "agentscan never writes" % (layout.SCOPES, generation, scope)
                 for scope, generation in scopekeys.duplicates(sdoc)]
    notes += ["your copy %s" % text for text in ring.cannot_sign]
    for (scope, generation), secret in sorted(ring.secrets.items()):
        try:
            scopekeys.verified_holders(vault, scope, generation, secret)
        except UserError as exc:
            problems.append(str(exc))
    rotated = len([row for row in view["history"] if row["generation"] > 1])
    said = "%d scope(s), %d rotation(s) so far; this machine's reader key opens %d key generation(s)" % (
        len(view["scopes"]), rotated, len(ring.secrets))
    if problems:
        return FAIL, "; ".join(problems + notes), view
    if notes:
        return WARN, "%s; %s" % (said, "; ".join(notes)), view
    return OK, said, view


def doctor(args):
    checks = run_checks()
    failed = [c for c in checks if c["status"] == FAIL]
    result = {"ok": not failed, "checks": checks}
    lines = ["[%-4s] %-18s %s" % (c["status"], c["check"], c["detail"]) for c in checks]
    history = next((c.get("history") for c in checks if c["check"] == "scope-keys"), None) or []
    if any(row["generation"] > 1 or row["retired"] for row in history):
        lines += access.overview_lines({"scopes": [], "history": history, "listed_without_key": []})[2:]
    lines.append("All checks passed." if not failed else "%d check(s) failed." % len(failed))
    output.emit(args, result, lines)
    return 1 if failed else 0


def register(sub):
    parser = sub.add_parser("doctor", help="check binaries, config, vault, scope keys and layer boundaries")
    output.add_json_flag(parser)
    parser.set_defaults(func=doctor)
