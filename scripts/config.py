"""Read and write config.json under the data root."""

import copy
import os
import secrets

import jsonio
import paths
from errors import UserError

DEFAULT = {
    "version": 1,
    "identity": {"email": "", "name": "", "role": "", "teams": []},
    "vault": {},
    "pinned_readers": "",
    "share": {"projects": False},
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
    if not cfg.get("salt"):
        cfg["salt"] = secrets.token_hex(16)
        save(cfg)
    return cfg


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
