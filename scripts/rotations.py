"""Signed key changes: the endorsement a new scope generation carries, and how a person's tool checks it.

Every scope generation has an ed25519 signing key pair beside its age key pair. The public half is
in `keys/scopes.json`; the private half is wrapped with the scope's age private key, so whoever can
decrypt for a generation can sign for it and nobody else can (scripts/scopekeys.py).

A new generation carries an `endorsement`: a signature over `message()` made with

- the signing key of the generation before it (a rotation), or
- for a team scope with no generation before it that could sign (its first key, or a key made after
  the scope was retired), the signing key of an `all` generation.

A person's tool keeps, per scope, the newest generation it has accepted (scope, generation, age
public key, signing public key): its anchors. `Checker` walks the endorsements from the generation
in front of it back to an anchor and verifies every link with `ssh-keygen -Y verify`. The first
link is verified with the key in the anchor, never with what the vault says the old key was.

What a walk can find (`signature` in a change):

- `verified`: every link back to an anchor is signed by the generation before it (or by `all`).
- `starts`: the generation before was made before key changes were signed, has no signing key and
  so could sign nothing; the new one says so (`unsigned_predecessor`) and the tool's anchor agrees.
  Accepted once under the vault's policy; from then on the anchor has a signing key.
- `first`: this tool has never accepted a key of this vault, so there is nothing to check against
  (trust on first use, as at `vault join`).
- `not-signed`: a signature is missing or does not verify. Blocks under both policies.
- `fork`: a generation this tool accepted is listed with a different key, twice, or not at all.
  Blocks under both policies.
- `unverifiable`: ssh-keygen is missing or too old here. Blocks under both policies: a tool that
  cannot check does not accept.
"""

import jsonio
import readers
import sigs

ALL = readers.ALL
VERIFIED, STARTS, FIRST = "verified", "starts", "first"
NOT_SIGNED, FORK, UNVERIFIABLE = "not-signed", "fork", "unverifiable"
NONE = "none"                             # a recovered generation: there was no key to sign with
GOOD = (VERIFIED, STARTS, FIRST)
BLOCKING = (NOT_SIGNED, FORK, UNVERIFIABLE)


def message(scope, generation, public_key, signing_key, previous_generation, by_scope, by_generation):
    """The bytes an endorsement signs: canonical JSON (sorted keys, no spaces, UTF-8) of what the new
    generation is and which generation vouches for it. Binding the scope and both generation numbers
    means a signature cannot be reused for another scope or another step."""
    return jsonio.canonical_json({
        "agentscan": "scope-rotation", "v": 1,
        "scope": scope, "generation": generation, "public_key": public_key, "signing_key": signing_key,
        "previous_generation": previous_generation,
        "signed_by": {"scope": by_scope, "generation": by_generation},
    }).encode("utf-8")


def entry_message(entry, by_scope, by_generation):
    previous = entry["generation"] - 1 if entry["generation"] > 1 else None
    return message(entry["scope"], entry["generation"], entry["public_key"], entry.get("signing_key") or "",
                   previous, by_scope, by_generation)


def endorse(entry, by_scope, by_generation, by_public, by_private):
    """Sign `entry` (a new generation, already holding its keys) with the signing key of generation
    `by_generation` of `by_scope`, and store the result in the entry. The signature is verified
    against the signer's public key before it is kept, so a wrong key cannot produce a rotation
    that every person's tool would then refuse."""
    body = entry_message(entry, by_scope, by_generation)
    signature = sigs.sign(by_private, body)
    if not sigs.verify(by_public, body, signature):
        raise sigs.SigError("the signing key held for scope `%s` generation %d is not the one %s lists, so "
                            "it cannot sign the next generation. Nothing was changed."
                            % (by_scope, by_generation, "keys/scopes.json"))
    entry["endorsement"] = {"scope": by_scope, "generation": by_generation, "signature": signature}
    return entry


SIGNED, BAD, UNCHECKED, MISSING = "signed", "bad", "unchecked", "missing"


def claim(scopes_doc, entry):
    """What `keys/scopes.json` says signed one generation, checked against the keys the same file
    lists: (state, text). This is the vault's own consistency, for `readers list`, `vault status` and
    `doctor`; it says nothing about whether those keys are the ones a person accepted, which only
    `Checker` can. States: `signed` (the signature verifies against the listed signer), `bad` (it does
    not), `unchecked` (no ssh-keygen here), `missing` (a generation before it could have signed and
    did not), "" (nothing could sign it, or it was made before key changes were signed)."""
    scope, generation = entry["scope"], entry["generation"]
    endorsement = entry.get("endorsement")
    if endorsement:
        who = "generation %d" % endorsement["generation"] if endorsement["scope"] == scope else \
            "`%s` generation %d" % (endorsement["scope"], endorsement["generation"])
        signers = [e for e in scopes_doc["scopes"] if (e["scope"], e["generation"])
                   == (endorsement["scope"], endorsement["generation"])]
        fits = endorsement["scope"] in (scope, ALL) and (endorsement["scope"] != scope
                                                           or endorsement["generation"] == generation - 1)
        if len(signers) != 1 or not signers[0].get("signing_key") or not fits:
            return BAD, "CLAIMS a signature by %s, which cannot have signed it" % who
        try:
            good = sigs.verify(signers[0]["signing_key"],
                               entry_message(entry, endorsement["scope"], endorsement["generation"]),
                               endorsement["signature"])
        except sigs.Unavailable:
            return UNCHECKED, "says it is signed by %s (not checked: no ssh-keygen on this machine)" % who
        return (SIGNED, "signed by %s" % who) if good else \
            (BAD, "CLAIMS a signature by %s that DOES NOT VERIFY" % who)
    if not entry.get("signing_key"):
        return "", "made before key changes were signed"
    if entry.get("recovered"):
        return "", "not signed (recovered)"
    if entry.get("unsigned_predecessor"):
        return "", "not signed (the key before it could not sign)"
    before = [e for e in scopes_doc["scopes"] if (e["scope"], e["generation"]) == (scope, generation - 1)]
    if before and not entry.get("follows_retired"):
        return MISSING, "NOT SIGNED by generation %d, which was there to sign it" % (generation - 1)
    return "", "not signed (no key before it that could)"


def anchor_of(entry):
    """What a tool keeps of a generation it accepted."""
    return {"scope": entry["scope"], "generation": entry["generation"], "public_key": entry["public_key"],
            "signing_key": entry.get("signing_key") or ""}


class Checker(object):
    """Checks generations in `scopes_doc` against the keys a tool has accepted.

    `anchors` is [{scope, generation, public_key, signing_key}], at most one per scope."""

    def __init__(self, scopes_doc, anchors):
        self.doc = scopes_doc
        self.anchors = dict((a["scope"], anchor_of(a)) for a in anchors or [])
        self.memo = {}

    def _entries(self, scope, generation):
        return [e for e in self.doc["scopes"] if e["scope"] == scope and e["generation"] == generation]

    def _current_all(self):
        found = sorted((e for e in self.doc["scopes"] if e["scope"] == ALL), key=lambda e: e["generation"])
        return found[-1]["generation"] if found and not found[-1].get("retired") else None

    def check(self, scope, generation):
        """{"signature", "reason", "signed_by"} for one generation. `signed_by` is the scope whose key
        signed the newest link ("" when nothing did), `links` how many signatures were verified."""
        status, reason, signed_by, links = self._trust(scope, generation)
        return {"signature": status, "reason": reason, "signed_by": signed_by, "links": links}

    def _trust(self, scope, generation):
        key = (scope, generation)
        if key not in self.memo:
            self.memo[key] = (NOT_SIGNED, "its signatures refer to each other in a circle", "", 0)
            self.memo[key] = self._work(scope, generation)
        return self.memo[key]

    def _work(self, scope, generation):
        entries = self._entries(scope, generation)
        if len(entries) > 1:
            return (FORK, "%s lists generation %d of scope `%s` %d times, with %s"
                    % ("keys/scopes.json", generation, scope, len(entries),
                       "different keys" if len(set(e["public_key"] for e in entries)) > 1 else "the same key"),
                    "", 0)
        anchor = self.anchors.get(scope)
        if anchor and anchor["generation"] == generation:
            if not entries:
                return (FORK, "generation %d of scope `%s`, which your tool accepted, is no longer listed"
                        % (generation, scope), "", 0)
            if anchor_of(entries[0]) != anchor:
                return (FORK, "generation %d of scope `%s` is listed with a different key than the one your "
                              "tool accepted for that generation" % (generation, scope), "", 0)
            return VERIFIED, "", "", 0
        if not entries:
            return NOT_SIGNED, "generation %d of scope `%s` is not listed" % (generation, scope), "", 0
        entry = entries[0]
        if anchor and generation < anchor["generation"]:
            # Signatures run forward only: a generation older than the accepted one cannot be checked.
            return (NOT_SIGNED, "generation %d of scope `%s` is older than generation %d, the one your tool "
                                "accepted, so your tool has nothing to check it against"
                    % (generation, scope, anchor["generation"]), "", 0)
        if not self.anchors:
            # Nothing of this vault has been accepted yet: the first keys are taken on first use.
            return FIRST, "", "", 0
        if not entry.get("signing_key"):
            return (NOT_SIGNED, "generation %d has no signing key, and every generation made since key changes "
                                "are signed has one" % generation, "", 0)
        endorsement = entry.get("endorsement")
        if not endorsement:
            return self._unendorsed(scope, generation, entry, anchor)
        by_scope, by_generation = endorsement["scope"], endorsement["generation"]
        if by_scope == scope:
            if by_generation != generation - 1:
                return (NOT_SIGNED, "generation %d says it is signed by generation %d, which is not the one "
                                    "before it" % (generation, by_generation), "", 0)
        elif by_scope != ALL:
            return (NOT_SIGNED, "generation %d says it is signed by scope `%s`; only the scope's own previous "
                                "key or the `all` key can sign it" % (generation, by_scope), "", 0)
        before, reason, _by, links = self._trust(by_scope, by_generation)
        if before not in GOOD:
            if by_scope == scope or before != NOT_SIGNED:
                return before, reason, "", 0
            return (NOT_SIGNED, "it is signed by generation %d of `all`, which cannot be traced to a key your "
                                "tool accepted (%s)" % (by_generation, reason), "", 0)
        signer = self.anchors.get(by_scope)
        if not signer or signer["generation"] != by_generation:
            signer = self._entries(by_scope, by_generation)[0]
        if not signer.get("signing_key"):
            return (NOT_SIGNED, "it claims a signature by generation %d of scope `%s`, which has no signing key"
                    % (by_generation, by_scope), "", 0)
        try:
            good = sigs.verify(signer["signing_key"], entry_message(entry, by_scope, by_generation),
                               endorsement["signature"])
        except sigs.Unavailable as exc:
            return UNVERIFIABLE, str(exc), "", 0
        if not good:
            return (NOT_SIGNED, "its signature does not verify against the key of generation %d of scope `%s`"
                    % (by_generation, by_scope), "", 0)
        return before, "", by_scope, links + 1

    def _unendorsed(self, scope, generation, entry, anchor):
        if entry.get("unsigned_predecessor"):
            if anchor and anchor["generation"] == generation - 1 and not anchor["signing_key"]:
                before, reason, _by, _links = self._trust(scope, generation - 1)
                return (STARTS, "", "", 0) if before in GOOD else (before, reason, "", 0)
            top = self.anchors.get(ALL)
            if scope != ALL and not anchor and top and not top["signing_key"] \
                    and top["generation"] == self._current_all():
                before, reason, _by, _links = self._trust(ALL, top["generation"])
                return (STARTS, "", "", 0) if before in GOOD else (before, reason, "", 0)
            return (NOT_SIGNED, "it says the key before it could not sign, and the key your tool accepted "
                                "could", "", 0)
        if entry.get("recovered"):
            why = "it was started with `readers recover`, which has no key to sign with"
        elif entry.get("follows_retired") or generation == 1:
            why = ("no key signed it: the scope had no key that could, and it is not signed by the `all` key "
                   "your tool accepted")
        else:
            why = "it carries no signature"
        return NOT_SIGNED, why, "", 0
