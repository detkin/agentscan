"""Read and write config.json under the data root."""

import copy
import os
import secrets

import jsonio
import paths
import teams as team_names
from errors import UserError

DEFAULT = {
    "version": 1,
    "identity": {"email": "", "name": "", "role": "", "teams": []},
    "vault": {},
    # The scope keys this person agreed to encrypt to: [{scope, generation, public_key, signing_key}]
    # (`signing_key` is absent for a generation made before key changes were signed). None until they
    # join a vault or confirm; see scripts/access.py. `seen_scopes` is the newest key of every scope
    # this tool has accepted, in the same shape: the pin, plus scopes that have since been retired or
    # left, so a key that turns up for one of them later is checked and not taken on first use.
    "pinned_scopes": None,
    "seen_scopes": None,
    "share": {"projects": False},
    # Automatic mode (see scripts/auto.py). Off until the person turns it on with `auto enable`.
    # `share` is the standing consent to publish without a per-publish yes.
    "auto": {"enabled": False, "share": False, "analyze": False, "consented_at": "", "harness": "",
             "min_interval_minutes": 60, "publish_every_hours": 24, "analyze_min_new_sessions": 3,
             "analyze_max_age_hours": 24,
             "analyze_max_sessions": 25, "analyze_timeout_minutes": 20,
             # `auto enable --notices-only`: only the session-start hook is installed, so the person is
             # told when who can read their data changes. Nothing is collected, analyzed or published.
             "notices_only": False},
    "salt": "",
}


def _merged(raw):
    cfg = copy.deepcopy(DEFAULT)
    for key, value in (raw or {}).items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    return cfg


def load():
    """Return the config with defaults filled in. Generates and saves the salt the first time."""
    path = paths.config_file()
    try:
        raw = jsonio.read_json(path)
    except FileNotFoundError:
        raw = {}
    except ValueError as exc:
        raise UserError("config file %s is not valid JSON: %s" % (path, exc))
    if not isinstance(raw, dict):
        raise UserError("config file %s must hold a JSON object" % path)
    cfg = _merged(raw)
    changed, renamed = _one_spelling(cfg)
    if "readers_changes" in cfg:
        # The `confirm` policy for key changes is gone: a signed key is always accepted with a notice.
        cfg.pop("readers_changes")
        changed = True
    if cfg.get("seen_scopes") is None:
        # A config written before key changes were signed: what was pinned is what was accepted.
        cfg["seen_scopes"] = [dict(e) for e in cfg.get("pinned_scopes") or [] if isinstance(e, dict)]
        changed = changed or bool(raw)
    if not cfg.get("salt"):
        cfg["salt"] = secrets.token_hex(16)
        changed = True
    if changed:
        save(cfg)
    TEAM_RENAMES[:] = renamed
    return cfg


# Team names the last load found in an earlier spelling and rewrote: [(as stored, now)]. `vault join`
# and `config show` read it straight after their own load and say so once.
TEAM_RENAMES = []


def _one_spelling(cfg):
    """Bring team names written before they were normalized (teams.py) to the one spelling: the
    identity's teams and the scope names of the pin. Returns (True when anything changed, [(old, new)]
    for the identity teams that changed)."""
    ident = cfg.get("identity") if isinstance(cfg.get("identity"), dict) else {}
    had = [t for t in ident.get("teams") or [] if isinstance(t, str)]
    kept = team_names.stored_list(t for t in had if team_names.stored(t) != team_names.ALL)
    renamed = [(old, team_names.stored(old)) for old in had if old != team_names.stored(old)]
    changed = (ident.get("teams") or []) != kept
    if changed:
        ident["teams"] = kept
    for entry in list(cfg.get("pinned_scopes") or []) + list(cfg.get("seen_scopes") or []):
        if isinstance(entry, dict) and isinstance(entry.get("scope"), str) \
                and entry["scope"] != team_names.stored(entry["scope"]):
            entry["scope"] = team_names.stored(entry["scope"])
            changed = True
    return changed, renamed


def save(cfg):
    """Write the config. The file is private to the user (mode 0600)."""
    path = paths.config_file()
    jsonio.write_json(path, cfg)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def identity(cfg=None):
    """The identity block. Raises UserError when no email is set."""
    cfg = cfg if cfg is not None else load()
    ident = cfg.get("identity") or {}
    if not paths.person_slug(ident.get("email")):
        raise UserError("identity is not set; run: agentscan.py config set --email YOU@example.com --name NAME")
    return ident


def person(cfg=None):
    """The person slug of the identity email (`Ann.Lee@x.com` -> `ann-lee-x-com`). Raises UserError when unset."""
    return paths.person_slug(identity(cfg)["email"])


def teams(cfg=None):
    """The identity's teams, [] when none or when identity is unset."""
    cfg = cfg if cfg is not None else load()
    return list((cfg.get("identity") or {}).get("teams") or [])


def vault_settings(cfg=None):
    """The vault block ({"type", "url"}). Raises UserError when no vault is recorded."""
    cfg = cfg if cfg is not None else load()
    vault = cfg.get("vault") or {}
    if not vault.get("type") or not vault.get("url"):
        raise UserError("no vault is configured; run: agentscan.py vault init (or vault join)")
    return vault


def auto(cfg=None):
    """The automatic-mode block with defaults filled in."""
    cfg = cfg if cfg is not None else load()
    block = dict(DEFAULT["auto"])
    block.update(cfg.get("auto") or {})
    return block
