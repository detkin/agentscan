"""Publish local/shared/ to the vault: the one code path, whoever gave the consent.

`publish(consent)` takes the kind of consent explicitly:

- `interactive`: the person read `share show` and said yes to this publish (`share publish --yes`).
- `standing`: the person turned automatic sharing on (`auto enable --share on`) and has not turned it
  off. Accepted only while config `auto.enabled` and `auto.share` are both true.

Either way the same checks run, in the same order, and none can be skipped: the scope keys the
files are encrypted to must be ones the person's tool accepts (see access.py: a rotation is accepted
with a notice or waits for a confirmation, as the vault's policy says), the privacy gate must find
nothing, and somebody must be able to decrypt. A reader being added changes no key, so it never
stops a publish; the result names them in `reader_changes`.
"""

import os
import shutil

import access
import audit
import config
import jsonio
import paths
import scopekeys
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
    """The keys the person's files would be encrypted to are not ones their tool accepts without them."""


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


def check_consent(cfg, consent):
    if consent not in CONSENTS:
        raise UserError("consent must be one of: %s" % ", ".join(CONSENTS))
    if consent == STANDING:
        auto = config.auto(cfg)
        if not (auto.get("enabled") is True and auto.get("share") is True):
            raise ConsentRefused("automatic sharing is not turned on, so nothing is published without your yes. "
                                 "Publish by hand (agentscan.py share show, then share publish --yes) or turn "
                                 "it on with: agentscan.py auto enable --share on")


def _needs_reencrypting(doc, encrypt_set, published):
    """The keys that earlier files must be encrypted to again, so that whoever reads them can open history.

    A routine rotation needs nothing: the readers who stay hold the old generation too, and a reader added
    later is given every generation, so files already published stay as they are and only new or changed
    ones go to the new key. Everything is encrypted again when, for a key in this person's set:
    - its scope is new to them: a team's first key, or a team they joined. Their earlier files were never
      encrypted to it, so its readers could not open them;
    - the chain from the generation they last published to, to the current one, is broken: a generation
      on the way was replaced with `readers recover` or made after the scope was retired, so nobody holds
      a key that opens the old files; or the key they published to was replaced without a new generation.
    `published` is [{scope, generation, public_key}] of the last publish; None when that publish predates
    the list, and then every key counts once."""
    if published is None:
        return list(encrypt_set)
    last = dict((e["scope"], e) for e in published)
    out = []
    for entry in encrypt_set:
        before = last.get(entry["scope"])
        if before is None:
            out.append(entry)
            continue
        if entry["generation"] == before["generation"]:
            if entry.get("public_key") != before.get("public_key"):
                out.append(entry)
            continue
        chain = [g for g in scopekeys.generations(doc, entry["scope"])
                 if before["generation"] < g["generation"] <= entry["generation"]]
        if entry["generation"] < before["generation"] or any(g.get("recovered") or g.get("follows_retired")
                                                             for g in chain):
            out.append(entry)
    return out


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
    try:
        found = access.check(vault, cfg)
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
    nobody = access.no_recipient_error(found, vault)
    if nobody:
        raise UserError(nobody)
    covering = found["readers"] if found["encrypt_set"] else []

    state = share.read_state()
    if state["vault"] != vault.url or state["person"] != person:
        state = dict(state, files={}, scopes_fingerprint="", last_published="")
    fingerprint = scopekeys.fingerprint(found["encrypt_set"])
    first = not state["files"]
    full = not first and state["scopes_fingerprint"] != fingerprint and bool(
        _needs_reencrypting(scopekeys.load(vault), found["encrypt_set"], state.get("scopes")))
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
              "readers": covering, "scopes": found["encrypt_set"], "reader_changes": found["events"]}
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
                                           "scopes_fingerprint": fingerprint, "last_published": now,
                                           "scopes": [dict((k, e[k]) for k in ("scope", "generation", "public_key"))
                                                      for e in found["encrypt_set"]],
                                           "files": hashes})
    _snapshot(plain)
    result.update(files_written=len(to_write), files_removed=len(to_remove), committed=True, last_published=now)
    return result


def publish(consent):
    """Check the scope keys, run the gate, encrypt, write, commit, audit. Returns the result document.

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
