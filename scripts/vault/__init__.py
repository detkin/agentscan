"""Vault backends behind one interface. Modes and commands get a vault from open_vault()."""

import os

import paths
from errors import UserError

TYPES = ("path", "git")


def open_vault(config, settings=None):
    """Return the Vault for config["vault"] (or for `settings`, a {"type", "url"} dict, when given).

    Does not touch the network or the disk; call sync() before reading.
    """
    settings = settings if settings is not None else (config.get("vault") or {})
    kind, url = settings.get("type"), settings.get("url")
    if not kind or not url:
        raise UserError("no vault is configured; run: agentscan.py vault init (or vault join)")
    if kind == "path":
        from vault.path import PathVault  # noqa: PLC0415
        if not os.path.isabs(os.path.expanduser(url)):
            raise UserError("a path vault needs an absolute path, got: %s" % url)
        if paths.inside(os.path.expanduser(url), paths.REPO):
            raise UserError("a vault cannot live inside the agentscan repository (%s); choose a folder "
                            "outside it" % url)
        return PathVault(url, config)
    if kind == "git":
        from vault.git import GitVault  # noqa: PLC0415
        return GitVault(url, config)
    if kind == "hosted":
        raise NotImplementedError("the hosted vault backend is not built yet")
    raise UserError("unknown vault type: %s (use path or git)" % kind)
