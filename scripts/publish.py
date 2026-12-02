"""Publish local/shared/ to the vault: the one code path, whoever gave the consent.

`publish(consent)` takes the kind of consent explicitly:

- `interactive`: the person read `share show` and said yes to this publish (`share publish --yes`).
- `standing`: the person turned automatic sharing on (`auto enable --share on`) and has not turned it
  off. Accepted only while config `auto.enabled` and `auto.share` are both true.

Either way the same checks run, in the same order, and none can be skipped: the readers list must
be the pinned one, the privacy gate must find nothing, and somebody must be able to decrypt.
"""

import os
import shutil

import audit
import config
import jsonio
import paths
import readers
import share
import store
import validate as gate
from errors import Blocked, UserError
from vault import layout, open_vault
from vault.base import Conflict

INTERACTIVE = "interactive"
STANDING = "standing"
CONSENTS = (INTERACTIVE, STANDING)


class ReadersChanged(Blocked):
    """The vault's readers list is not the one the person confirmed."""


class GateFindings(Blocked):
    """The privacy gate found something. `findings` holds the gate's own records."""

    def __init__(self, message, findings):
        Blocked.__init__(self, message)
        self.findings = findings


class ConsentRefused(Blocked):
    """Standing consent was claimed and config does not hold it."""


def rule_counts(findings):
    """{rule: count}: what a notice or a log line may say about gate findings. No file, no excerpt."""
    counts = {}
    for finding in findings:
        counts[finding["rule"]] = counts.get(finding["rule"], 0) + 1
    return dict(sorted(counts.items()))


def reader_view(reader):
    return {"name": reader.get("name") or "", "email": reader.get("email") or "", "scope": reader.get("scope")}


def check_consent(cfg, consent):
    if consent not in CONSENTS:
        raise UserError("consent must be one of: %s" % ", ".join(CONSENTS))
    if consent == STANDING:
        auto = config.auto(cfg)
        if not (auto.get("enabled") is True and auto.get("share") is True):
            raise ConsentRefused("automatic sharing is not turned on, so nothing is published without your yes. "
                                 "Publish by hand (agentscan.py share show, then share publish --yes) or turn "
                                 "it on with: agentscan.py auto enable --share on")


def _snapshot(plain):
    """Keep a plaintext copy of what was just published, so the next `share show --since-last-publish`
    can say what changed. Local only, like local/shared/ itself."""
    root = paths.published_dir()
    shutil.rmtree(root, ignore_errors=True)
    for rel, data in plain.items():
        path = paths.published_dir(*rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)


def _once(cfg, person, consent):
    vault = open_vault(cfg)
    vault.sync()
    if not vault.exists(layout.MANIFEST):
        raise UserError("the configured vault is not initialized; run: agentscan.py vault init")
    doc = readers.load(vault)
    try:
        readers.check_pin(doc, cfg)
    except Blocked as exc:
        raise ReadersChanged(str(exc))

    findings, _ = gate.check()
    if findings:
        shown = ["  " + gate.describe(f) for f in findings[:20]]
        if len(findings) > 20:
            shown.append("  ... and %d more" % (len(findings) - 20))
        raise GateFindings("the privacy gate found %d problem(s); nothing was written.\n%s\n"
                           "Run: agentscan.py validate" % (len(findings), "\n".join(shown)), findings)

    plain = share.publishable_files()
    if not plain:
        raise UserError("nothing has been built under local/shared/; run: agentscan.py share build")
    covering = readers.readers_for(doc, config.teams(cfg))
    if not covering and (vault.kind != "path" or doc.get("readers")):
        raise UserError("no reader in the vault covers you, so there is nobody to encrypt to; a vault owner "
                        "has to add a reader first (agentscan.py readers add)")

    state = share.read_state()
    if state["vault"] != vault.url or state["person"] != person:
        state = dict(state, files={}, readers_fingerprint="", last_published="")
    fingerprint = readers.fingerprint(doc)
    first = not state["files"]
    full = not first and state["readers_fingerprint"] != fingerprint
    hashes = dict((rel, share.sha256(data)) for rel, data in plain.items())

    def in_vault(rel):
        return (vault.exists(layout.person_file(person, rel, encrypt=True))
                or vault.exists(layout.person_file(person, rel, encrypt=False)))

    to_write = sorted(rel for rel in plain if full or state["files"].get(rel) != hashes[rel] or not in_vault(rel))
    to_remove = sorted(rel for rel in state["files"] if rel not in plain)
    periods = share.status_periods()
    result = {"person": person, "written": [], "removed": [], "files_written": 0, "files_removed": 0,
              "reencrypted_all": bool(full and to_write), "encrypted": bool(covering), "committed": False,
              "periods": periods, "last_published": state["last_published"], "consent": consent,
              "readers": [reader_view(r) for r in covering]}
    if not to_write and not to_remove:
        return result

    changed = set()
    for rel in to_write:
        written = store.write_person_file(vault, cfg, rel, plain[rel], check_pin=False)
        result["written"].append(written)
        changed.update((layout.encrypted(written), layout.clear(written)))
    for rel in to_remove:
        gone = store.remove_person_file(vault, cfg, rel)
        result["removed"].append(layout.person_file(person, rel, encrypt=bool(covering)))
        changed.update(gone)
    now = jsonio.now_iso()
    changed.add(store.write_status(vault, cfg, periods, now))
    changed.add(audit.append(vault, "share.publish", person,
                             {"files": len(to_write), "periods": periods, "consent": consent}, ts=now))
    vault.commit("chore: share.publish %s" % person, sorted(changed))

    share.write_status(person, now)
    jsonio.write_json(share.state_file(), {"version": share.STATE_VERSION, "vault": vault.url, "person": person,
                                           "readers_fingerprint": fingerprint, "last_published": now,
                                           "files": hashes})
    _snapshot(plain)
    result.update(files_written=len(to_write), files_removed=len(to_remove), committed=True, last_published=now)
    return result


def publish(consent):
    """Check the pin, run the gate, encrypt, write, commit, audit. Returns the result document.

    Raises ReadersChanged or GateFindings (both `Blocked`: nothing was written), ConsentRefused when
    standing consent is claimed without config holding it, UserError for a handled failure and
    vault.base.Conflict when another writer got in first twice in a row."""
    cfg = config.load()
    check_consent(cfg, consent)
    person = config.person(cfg)
    config.vault_settings(cfg)
    try:
        return _once(cfg, person, consent)
    except Conflict:
        return _once(cfg, person, consent)
