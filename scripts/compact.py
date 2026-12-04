"""`vault compact`: replace a git vault's history with one commit holding what is there now.

Every republished month is a new encrypted copy that git cannot delta against the last, so a busy
vault's history grows far faster than what it holds. Compacting keeps every current file (roster,
readers, keys, audit log, everyone's latest records, reports) and drops every earlier version.

Only someone who holds the vault's current `all` key may do it: replacing history is the vault
owner's decision, and the audit line it leaves says who did it and how many commits went. Every
other clone notices at its next sync that the history was replaced and clones again (vault/git.py);
nothing in a clone is unpublished, so nothing is lost. What an earlier version held is gone from the
new history, but anyone who cloned before still has it, so compacting is housekeeping, not deletion.
"""

import audit
import config as config_mod
import scopekeys
from errors import UserError
from vault import open_vault

MESSAGE = ("chore: compact vault history\n\n"
           "The history is replaced by this one commit holding every current file. Earlier versions of "
           "republished records are dropped; clones made before keep them.")


def compact(cfg=None):
    """Compact the configured vault. Returns {commits_before, commits_after}: `commits_before` is the
    history's length before this command, the number its audit line records."""
    cfg = cfg if cfg is not None else config_mod.load()
    config_mod.identity(cfg)
    vault = open_vault(cfg)
    if vault.kind != "git":
        raise UserError("only a git vault keeps a history; a %s vault has nothing to compact" % vault.kind)
    vault.sync()
    doc = scopekeys.load(vault)
    top = scopekeys.current(doc, scopekeys.ALL)
    ring = scopekeys.Keyring(vault, scopes_doc=doc)
    if top is None or not ring.holds(scopekeys.ALL, top["generation"]):
        raise UserError("only someone who holds the vault's current `all` key can compact its history "
                        "(see: agentscan.py readers list)")
    before = vault.history_length()
    rel = audit.append(vault, "vault.compact", "", {"commits_before": before})
    vault.commit("chore: record a compaction of the vault history", [rel])
    vault.compact(MESSAGE)
    return {"commits_before": before, "commits_after": 1}
