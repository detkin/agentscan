"""doctor: check binaries, config, vault reachability, the readers pin and the layer boundaries."""

import os
import shutil
import stat
import sys

import config
import output
import paths
import readers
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
            doc = readers.load(vault)
            if readers.pin_matches(doc, cfg):
                add("readers-pin", OK, "%d readers, fingerprint %s" % (len(doc["readers"]),
                                                                        readers.fingerprint(doc)[:12]))
            else:
                add("readers-pin", FAIL, "the readers list changed since you confirmed it; "
                                         "run the readers mode to review it")
        except UserError as exc:
            add("readers-pin", FAIL, str(exc))
        if vault.kind == "path":
            if _inside(vault.root, REPO):
                problems.append("the vault %s is inside the agentscan repository" % vault.root)
            if _inside(vault.root, data_root) or _inside(data_root, vault.root):
                problems.append("the vault %s overlaps the data root %s" % (vault.root, data_root))
        elif not _inside(vault.root, paths.cache()):
            problems.append("the vault clone %s is outside the cache directory" % vault.root)
        for name in ("local", "keys", "config.json"):
            if vault.exists(name):
                problems.append("the vault holds `%s`, which belongs to the local layer" % name)
    add("layers", FAIL if problems else OK, "; ".join(problems) or "system, local and vault layers are separate")
    return checks


def doctor(args):
    checks = run_checks()
    failed = [c for c in checks if c["status"] == FAIL]
    result = {"ok": not failed, "checks": checks}
    lines = ["[%-4s] %-18s %s" % (c["status"], c["check"], c["detail"]) for c in checks]
    lines.append("All checks passed." if not failed else "%d check(s) failed." % len(failed))
    output.emit(args, result, lines)
    return 1 if failed else 0


def register(sub):
    parser = sub.add_parser("doctor", help="check binaries, config, vault, readers pin and layer boundaries")
    output.add_json_flag(parser)
    parser.set_defaults(func=doctor)
