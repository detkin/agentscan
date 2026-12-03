"""Scope keys: one age key pair per scope, and the wrapped copies that let readers use it.

A scope is `all` or a team name. People encrypt what they publish to scope public keys, which are
listed in clear in `keys/scopes.json`. A scope's private key is never stored in clear: the vault
holds one copy per reader who holds the scope, encrypted ("wrapped") to that reader's personal
public key, and for a team scope one more copy wrapped to the `all` scope key, so whoever holds
`all` can open every team scope too. A reader unwraps with `keys/reader.key` and decrypts data with
the result.

Beside the wrapped copies of each generation sits `holders.json`: the list of readers the key was
wrapped to, sealed with an HMAC keyed from the scope's private key. Only someone who holds the key
can write a list that verifies, so a rotation hands the next generation to that list and never to
a readers.json entry somebody typed in.

Each generation also has an ed25519 signing key pair. Its public half is listed beside the age
public key (`signing_key`); its private half is wrapped in the same files as the age private key,
on the lines after it, so exactly the people who can decrypt for a generation can sign for it. The
next generation is signed with it (scripts/rotations.py), which is how a person's tool tells a
rotation made by a holder from a key someone with push access put in.

Unwrapped keys live in memory for the length of one command. `age` only reads identities from a
file, so for each decryption they are written to a 0600 file under the data root's keys folder and
deleted straight after (agecrypt.decrypt). They are never written to a vault.
"""

import hashlib
import hmac
import json
import os
import re

import agecrypt
import config as config_mod
import jsonio
import paths
import readers
import rotations
import schema
import sigs
import teams as team_names
from errors import UserError
from vault import layout

ALL = readers.ALL
MAC_CONTEXT = b"agentscan holders v1\n"
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


# ---------------------------------------------------------------- keys/scopes.json

def empty():
    return {"schema_version": 1, "scopes": []}


def load(vault):
    """The scope-key document; no scopes when the file is absent."""
    try:
        raw = vault.read(layout.SCOPES)
    except FileNotFoundError:
        return empty()
    try:
        doc = schema.check(json.loads(raw.decode("utf-8")), "scopes")
    except ValueError as exc:
        raise UserError("the vault's %s is not valid: %s" % (layout.SCOPES, exc))
    for entry in doc["scopes"]:
        # One spelling for scope names (teams.py). A key made as `Platform` before that rule is the
        # key of `platform`; its folder is the same and its holder list still verifies (verified_holders).
        entry["scope"] = team_names.stored(entry["scope"])
    return doc


def save(vault, doc):
    doc["scopes"].sort(key=lambda e: (e["scope"] != ALL, e["scope"], e["generation"]))
    schema.check(doc, "scopes")
    vault.write(layout.SCOPES, jsonio.dumps_json(doc).encode("utf-8"))
    return layout.SCOPES


def slug(scope):
    """The folder name of a scope under keys/: lowercase letters, digits and dashes."""
    found = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]", "-", (scope or "").strip().lower())).strip("-")
    return found or "scope-" + hashlib.sha256((scope or "").encode("utf-8")).hexdigest()[:12]


def names(doc):
    """Every scope that has ever had a key, `all` first."""
    return sorted(set(e["scope"] for e in doc["scopes"]), key=lambda s: (s != ALL, s))


def generations(doc, scope):
    """Every generation of a scope, oldest first."""
    return sorted((e for e in doc["scopes"] if e["scope"] == scope), key=lambda e: e["generation"])


def duplicates(doc):
    """[(scope, generation)] listed more than once. agentscan never writes that: two keys claiming
    one generation is a fork in the scope's history."""
    seen, found = set(), set()
    for entry in doc["scopes"]:
        key = (entry["scope"], entry["generation"])
        (found if key in seen else seen).add(key)
    return sorted(found, key=lambda k: (k[0] != ALL, k[0], k[1]))


def current(doc, scope):
    """The generation people encrypt to now: the newest one, unless the scope was retired."""
    found = generations(doc, scope)
    return found[-1] if found and not found[-1].get("retired") else None


def encrypt_set(doc, teams):
    """What a person on these teams encrypts to: the current key of `all` and of each team that has one."""
    wanted = [ALL] + [t for t in team_names.stored_list(teams) if t != ALL]
    found = []
    for scope in wanted:
        entry = current(doc, scope)
        if entry:
            found.append({"scope": scope, "generation": entry["generation"], "public_key": entry["public_key"]})
            if entry.get("signing_key"):
                found[-1]["signing_key"] = entry["signing_key"]
    return found


def fingerprint(entries):
    """sha256 over a set of scope keys (scope, generation, public key, signing key). Changes when any
    of them does."""
    return hashlib.sha256(jsonio.canonical_json(sorted(entries, key=lambda e: e["scope"])).encode("utf-8")).hexdigest()


class Secret(object):
    """The private half of one scope generation: the age secret key and, for a generation that has
    one, the private signing key. Held in memory only; `text()` is what gets wrapped."""

    def __init__(self, key, signing=""):
        self.key, self.signing = (key or "").strip(), (signing or "").strip()

    def text(self):
        return self.key + "\n" + (self.signing + "\n" if self.signing else "")

    @classmethod
    def parse(cls, text):
        """From the plaintext of a wrapped copy: the first line is the age key, an OpenSSH private
        key block after it is the signing key (absent for a generation made before signing)."""
        lines = (text or "").strip().splitlines()
        key = lines[0].strip() if lines else ""
        rest = "\n".join(lines[1:])
        signing = ""
        if sigs.PRIVATE_BEGIN in rest and sigs.PRIVATE_END in rest:
            signing = sigs.PRIVATE_BEGIN + rest.split(sigs.PRIVATE_BEGIN, 1)[1].split(sigs.PRIVATE_END, 1)[0] \
                + sigs.PRIVATE_END
        return cls(key, signing)


def endorse(doc, entry, ring):
    """Sign a generation just added to `doc` with the key that vouches for it, when there is one.

    A rotation is signed by the generation before it. A team scope with no generation before it that
    can sign (its first key, or a key made after the scope was retired) is signed by the current
    `all` key. In both cases `ring` must hold the signer, which the callers have already required.
    When the signer was made before key changes were signed and has no signing key, the entry gets
    `unsigned_predecessor` instead: signatures start with this generation. A scope's first key in a
    vault with no `all` key, and a recovered key, are signed by nothing."""
    entry["endorsement"] = None
    if entry.get("recovered"):
        return entry
    scope, generation = entry["scope"], entry["generation"]
    before = next((e for e in doc["scopes"] if e["scope"] == scope and e["generation"] == generation - 1), None)
    if before is not None and not entry.get("follows_retired"):
        signer = before
    else:
        signer = current(doc, ALL) if scope != ALL else None
        if signer is None:
            return entry
    if not signer.get("signing_key"):
        entry["unsigned_predecessor"] = True
        return entry
    private = ring.signer(signer["scope"], signer["generation"])
    if not private:
        raise UserError("your copy of the key of scope `%s` generation %d holds no signing key, so you cannot "
                        "sign the next key with it. Ask another reader of that scope to run this command."
                        % (signer["scope"], signer["generation"]))
    return rotations.endorse(entry, signer["scope"], signer["generation"], signer["signing_key"], private)


def create(doc, scope, actor, now, successor=False):
    """Add the next generation of a scope to `doc`. Returns (entry, Secret). The caller wraps the
    secret and calls `endorse()` once the entry is complete.

    `successor` says the new generation replaces the one before it in the same step (a rotation, a
    recovery). Without it, a generation made for a scope whose last one was retired is marked
    `follows_retired`: the scope had no key for a while, and whoever holds the new key was not
    handed the old one, so what was published before does not open with it."""
    for other in names(doc):
        if other != scope and slug(other) == slug(scope):
            raise UserError("scope `%s` is too close to the existing scope `%s` (same folder name); "
                            "use the existing name" % (scope, other))
    past = generations(doc, scope)
    public, key = agecrypt.generate()
    signing_public, signing = sigs.generate()
    secret = Secret(key, signing)
    entry = {"scope": scope, "generation": (past[-1]["generation"] + 1) if past else 1, "public_key": public,
             "signing_key": signing_public, "created": now, "created_by": actor}
    if past and past[-1].get("retired") and not successor:
        entry["follows_retired"] = True
    doc["scopes"].append(entry)
    return entry, secret


# ---------------------------------------------------------------- wrapped copies

def holder_slugs(vault, scope, generation):
    """Reader slugs that have a wrapped copy of this generation, sorted. A file being there does not
    prove it opens: only its owner can tell (doctor checks the caller's own)."""
    found = []
    for name in vault.list(layout.scope_generation_dir(slug(scope), generation)):
        stem = layout.clear(name)
        if name.endswith(layout.AGE) and _SLUG.match(stem):
            found.append(stem)
    return sorted(found)


def wrapped_to_all(vault, scope, generation):
    return scope != ALL and vault.exists(layout.scope_all_key(slug(scope), generation))


def wrap(vault, scope, generation, secret, reader_slug, reader_key):
    """Write the scope's private keys (a `Secret`: the age key and the signing key) encrypted to one
    reader's personal key. Returns the vault path."""
    rel = layout.scope_key(slug(scope), generation, reader_slug)
    vault.write(rel, agecrypt.encrypt(secret.text().encode("ascii"), [reader_key]))
    return rel


def wrap_to_all(vault, scope, generation, secret, all_public_key):
    """Write a team scope's private keys (a `Secret`) encrypted to the `all` scope key. Returns the
    vault path."""
    rel = layout.scope_all_key(slug(scope), generation)
    vault.write(rel, agecrypt.encrypt(secret.text().encode("ascii"), [all_public_key]))
    return rel


# ---------------------------------------------------------------- the sealed holder list

def _mac(secret, scope, generation, holders):
    secret = secret.key if isinstance(secret, Secret) else secret
    key = hashlib.sha256(MAC_CONTEXT + secret.encode("ascii")).digest()
    body = jsonio.canonical_json({"scope": scope, "generation": generation, "holders": holders})
    return hmac.new(key, body.encode("utf-8"), hashlib.sha256).hexdigest()


def _sorted_holders(holders):
    return sorted(({"reader": h["reader"], "key": h["key"]} for h in holders), key=lambda h: h["reader"])


def write_holders(vault, scope, generation, secret, holders):
    """Write the holder list of one generation, sealed with the scope key. Returns the vault path."""
    holders = _sorted_holders(holders)
    doc = {"schema_version": 1, "scope": scope, "generation": generation, "holders": holders,
           "mac": _mac(secret, scope, generation, holders)}
    schema.check(doc, "holders")
    rel = layout.scope_holders(slug(scope), generation)
    vault.write(rel, jsonio.dumps_json(doc).encode("utf-8"))
    return rel


def verified_holders(vault, scope, generation, secret):
    """The holder list of one generation, after checking its seal with the scope key. Raises UserError
    when the list is absent, malformed or was not sealed by someone holding the key."""
    rel = layout.scope_holders(slug(scope), generation)
    what = "the holder list of scope `%s` generation %d" % (scope, generation)
    try:
        doc = schema.check(json.loads(vault.read(rel).decode("utf-8")), "holders")
    except FileNotFoundError:
        raise UserError("%s is missing (%s); it cannot be trusted, so nothing was changed" % (what, rel))
    except ValueError as exc:
        raise UserError("%s is not valid (%s); nothing was changed" % (what, exc))
    holders = _sorted_holders(doc["holders"])
    # The seal covers the scope's name as it was spelled when the list was written. A list sealed
    # before names were normalized (`Platform`) is the list of `platform` and verifies under its own
    # spelling; the next write seals it under the normalized one.
    good = (team_names.stored(doc["scope"]) == scope and doc["generation"] == generation
            and doc["holders"] == holders
            and hmac.compare_digest(doc["mac"], _mac(secret, doc["scope"], generation, holders)))
    if not good:
        raise UserError("%s does not verify: it was not written by someone who holds the scope key. Nothing "
                        "was changed. Look at who edited %s in the vault's history before going on." % (what, rel))
    return holders


# ---------------------------------------------------------------- what this machine's reader key opens

class Keyring(object):
    """The scope keys the reader key on this machine unwraps, held in memory.

    `cannot_sign` lists copies that open and hold no signing key matching the listed one.
    `secrets` maps (scope, generation) to the age private key, for every wrapped copy that opened and
    matched the public key in keys/scopes.json; `signing` maps the same to the private signing key,
    for the copies that hold one matching the listed `signing_key`. `problems` lists copies that did not. The copies
    tried are those filed under the readers.json entries with this key, under this machine's own
    identity, and under any extra reader `slugs` given."""

    def __init__(self, vault, identity_path=None, scopes_doc=None, readers_doc=None, slugs=()):
        self.vault = vault
        self.doc = scopes_doc if scopes_doc is not None else load(vault)
        path = identity_path or paths.reader_key()
        self.identity = path if os.path.isfile(path) else None
        self.folder = paths.keys_dir()        # of the data root this keyring was made in
        self.secrets, self.signing, self.problems, self.via_all, self.slugs = {}, {}, [], set(), []
        self.cannot_sign = []                 # copies that decrypt and hold no usable signing key
        self.public_key = ""
        if self.identity is None or not self.doc["scopes"]:
            return
        self.public_key = agecrypt.public_key(self.identity)
        rdoc = readers_doc if readers_doc is not None else readers.load(vault)
        mine = set(paths.person_slug(r["email"]) for r in rdoc["readers"] if r["key"] == self.public_key)
        if identity_path is None:
            mine.add(paths.person_slug((config_mod.load().get("identity") or {}).get("email")))
        mine.update(slugs)
        mine.discard("")
        self.slugs = sorted(mine)
        for entry in self.doc["scopes"]:
            for reader_slug in self.slugs:
                rel = layout.scope_key(slug(entry["scope"]), entry["generation"], reader_slug)
                if vault.exists(rel):
                    self._take(entry, rel, lambda data: agecrypt.decrypt(data, self.identity))
        all_secrets = [secret for (scope, _), secret in sorted(self.secrets.items()) if scope == ALL]
        if all_secrets:
            # A team key is wrapped to the `all` key that was current when it was made. A reader who
            # does not hold every generation of `all` (they came in after a recovery, or after `all`
            # was retired and made again) cannot open the copies wrapped to the others, and that is
            # not a fault in the vault.
            every = len(all_secrets) == len(generations(self.doc, ALL))
            for entry in self.doc["scopes"]:
                key = (entry["scope"], entry["generation"])
                rel = layout.scope_all_key(slug(entry["scope"]), entry["generation"])
                if entry["scope"] != ALL and key not in self.secrets and vault.exists(rel):
                    if self._take(entry, rel, lambda data: agecrypt.decrypt_with(data, all_secrets, self.folder),
                                  report=every):
                        self.via_all.add(key)

    def _take(self, entry, rel, opener, report=True):
        try:
            found = Secret.parse(opener(self.vault.read(rel)).decode("ascii", "replace"))
            if agecrypt.public_of(found.key) != entry["public_key"]:
                raise agecrypt.CryptError("it holds a different key than %s lists" % layout.SCOPES)
        except agecrypt.CryptError as exc:
            if report:
                self.problems.append("%s: %s" % (rel, str(exc).splitlines()[0]))
            return False
        key = (entry["scope"], entry["generation"])
        self.secrets[key] = found.key
        if entry.get("signing_key"):
            if found.signing and sigs.public_of(found.signing) == entry["signing_key"]:
                self.signing[key] = found.signing
            elif report:
                self.cannot_sign.append("%s holds %s: it decrypts, and the next key of scope `%s` cannot be "
                                        "signed with it" % (rel, "a different signing key than %s lists"
                                                            % layout.SCOPES if found.signing
                                                            else "no signing key", entry["scope"]))
        return True

    def add(self, scope, generation, secret):
        """Take a generation made in this command (a `Secret`)."""
        self.secrets[(scope, generation)] = secret.key
        if secret.signing:
            self.signing[(scope, generation)] = secret.signing

    def holds(self, scope, generation):
        return (scope, generation) in self.secrets

    def secret(self, scope, generation):
        """The `Secret` of a generation this key opens: what a wrapped copy for someone else holds."""
        return Secret(self.secrets[(scope, generation)], self.signing.get((scope, generation), ""))

    def signer(self, scope, generation):
        """The private signing key of a generation, "" when this key does not hold one."""
        return self.signing.get((scope, generation), "")

    def held(self):
        """[{scope, generation}] this key opens, `all` first."""
        return [{"scope": scope, "generation": generation}
                for scope, generation in sorted(self.secrets, key=lambda k: (k[0] != ALL, k[0], k[1]))]

    def decrypt(self, data):
        """Plaintext of age ciphertext, trying the reader key and every scope key it unwraps."""
        if self.identity is None:
            raise agecrypt.CryptError("no reader key at %s; run: agentscan.py readers keygen" % paths.reader_key())
        return agecrypt.decrypt(data, self.identity, extra=[s for _, s in sorted(self.secrets.items())],
                                folder=self.folder)
