"""Signed key changes: a new scope key is taken only when the key before it signed it.

The gap this closes: under the `notify` policy a person's tool used to accept any new generation of a
scope key, so push access to the vault was enough to make people encrypt their next publish to a key
of one's own. Now every generation carries a signature made with the generation before it, and a
person's tool checks it against the key it has pinned.

Rae owns the vault and reads `all`. Bo (team platform) and Cy (team web) publish. Mal can push to the
vault and holds no key. The vault is a local bare repository; each person has a data root of their own.
"""

import json
import os
import shutil
import subprocess
import unittest

from tests import helpers
from tests import test_scope_keys as base
from tests import test_share as support
from tests.vault_support import HAVE_AGE_ONLY, HAVE_SSH_KEYGEN, as_home, needs_ssh_keygen

import agecrypt
import config
import jsonio
import paths
import rotations
import scopekeys
import sigs

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T0 = "2026-12-01T00:00:00Z"
VERIFIED = "verified: signed by the previous key"
NOT_SIGNED = "NOT SIGNED BY THE PREVIOUS KEY"


class CiTest(unittest.TestCase):
    """Runs everywhere, with or without the binaries: the signature tests below must not be skipped in CI."""

    def test_the_ci_workflow_installs_ssh_keygen_and_refuses_to_skip(self):
        with open(os.path.join(REPO, ".github", "workflows", "test.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("openssh-client", workflow)
        self.assertIn("ssh-keygen -Y", workflow)                # the job checks the binary really signs
        self.assertIn('AGENTSCAN_REQUIRE_BINARIES: "1"', workflow)
        if os.environ.get("AGENTSCAN_REQUIRE_BINARIES") == "1":
            self.assertTrue(HAVE_AGE_ONLY, "age and age-keygen must be installed where tests may not skip")
            self.assertTrue(HAVE_SSH_KEYGEN, "an ssh-keygen with -Y sign/verify must be installed where tests "
                                             "may not skip")


@needs_ssh_keygen
class SigsTest(helpers.TempHomeCase):
    def test_a_signature_verifies_only_for_its_key_message_and_namespace(self):
        public, private = sigs.generate()
        other_public, _other = sigs.generate()
        self.assertTrue(sigs.is_public_key(public))
        self.assertEqual(sigs.public_of(private), public)        # read from the key text, no binary
        self.assertEqual(sigs.public_of("not a key"), "")
        signature = sigs.sign(private, b"one message")
        self.assertTrue(signature.startswith(sigs.SIGNATURE_BEGIN))
        self.assertTrue(sigs.verify(public, b"one message", signature))
        self.assertFalse(sigs.verify(public, b"another message", signature))
        self.assertFalse(sigs.verify(other_public, b"one message", signature))
        self.assertFalse(sigs.verify(public, b"one message", signature, namespace="another-namespace"))
        self.assertFalse(sigs.verify(public, b"one message", "not a signature"))
        self.assertFalse(sigs.verify("ssh-ed25519 AAAA", b"one message", signature))
        self.assertEqual(sigs.NAMESPACE, "agentscan-scope-rotation")

    def test_no_key_file_is_left_behind_and_the_scratch_folder_is_private(self):
        seen = []
        real = sigs._run

        def spy(argv, data=None):
            folder = os.path.dirname(argv[argv.index("-f") + 1])
            seen.append((os.stat(folder).st_mode & 0o777, os.path.dirname(folder)))
            return real(argv, data)
        sigs._run = spy
        try:
            public, private = sigs.generate()
            sigs.verify(public, b"m", sigs.sign(private, b"m"))
        finally:
            sigs._run = real
        self.assertEqual(seen, [(0o700, paths.keys_dir())] * 3)
        self.assertEqual(os.listdir(paths.keys_dir()), [])
        self.assertEqual(os.stat(paths.keys_dir()).st_mode & 0o777, 0o700)

    def test_a_missing_binary_is_a_clear_error_and_never_a_yes(self):
        public, private = sigs.generate()
        signature = sigs.sign(private, b"m")
        with missing_ssh_keygen():
            for call in (sigs.generate, lambda: sigs.sign(private, b"m"),
                         lambda: sigs.verify(public, b"m", signature)):
                with self.assertRaises(sigs.Unavailable) as caught:
                    call()
                self.assertIn("ssh-keygen", str(caught.exception))
                self.assertIn("OpenSSH 8.1 or newer", str(caught.exception))
            self.assertEqual(sigs.check()[0], False)
        self.assertEqual(sigs.check()[0], True)


class missing_ssh_keygen(object):
    """A machine without OpenSSH: point the one module that runs ssh-keygen at a name that is not there."""

    def __enter__(self):
        self.real, sigs.BINARY = sigs.BINARY, "ssh-keygen-is-not-installed-here"

    def __exit__(self, *_exc):
        sigs.BINARY = self.real
        return False


def entry(scope, generation, **more):
    """A generation with fresh keys: (entry for keys/scopes.json, private signing key)."""
    public, _secret = agecrypt.generate()
    signing_public, signing = sigs.generate()
    made = {"scope": scope, "generation": generation, "public_key": public, "signing_key": signing_public,
            "endorsement": None, "created": T0, "created_by": "rae@example.com"}
    made.update(more)
    return made, signing


def chain(scope, length, signer=None):
    """Generations 1..length of a scope, each signed by the one before; the first by `signer`
    (an (entry, private key) pair of another scope) when given. Returns ([entries], [private keys])."""
    entries, keys = [], []
    for generation in range(1, length + 1):
        made, key = entry(scope, generation)
        if entries:
            rotations.endorse(made, scope, generation - 1, entries[-1]["signing_key"], keys[-1])
            entries[-1]["retired"] = T0
        elif signer:
            rotations.endorse(made, signer[0]["scope"], signer[0]["generation"], signer[0]["signing_key"], signer[1])
        entries.append(made)
        keys.append(key)
    return entries, keys


@needs_ssh_keygen
@unittest.skipUnless(HAVE_AGE_ONLY, "the age and age-keygen binaries are not installed")
class ChainTest(helpers.TempHomeCase):
    """rotations.Checker on documents built by hand: what verifies, and what one wrong link does."""

    def check(self, entries, anchors, scope, generation):
        return rotations.Checker({"schema_version": 1, "scopes": entries}, anchors).check(scope, generation)

    def test_the_canonical_message_is_deterministic_and_binds_scope_and_generations(self):
        body = rotations.message("all", 2, "age1x", "ssh-ed25519 y", 1, "all", 1)
        self.assertEqual(body, b'{"agentscan":"scope-rotation","generation":2,"previous_generation":1,'
                               b'"public_key":"age1x","scope":"all","signed_by":{"generation":1,"scope":"all"},'
                               b'"signing_key":"ssh-ed25519 y","v":1}')
        others = [rotations.message("web", 2, "age1x", "ssh-ed25519 y", 1, "all", 1),
                  rotations.message("all", 3, "age1x", "ssh-ed25519 y", 2, "all", 1),
                  rotations.message("all", 2, "age1z", "ssh-ed25519 y", 1, "all", 1),
                  rotations.message("all", 2, "age1x", "ssh-ed25519 z", 1, "all", 1),
                  rotations.message("all", 2, "age1x", "ssh-ed25519 y", 1, "all", 2),
                  rotations.message("all", 2, "age1x", "ssh-ed25519 y", 1, "web", 1)]
        self.assertEqual(len(set(others + [body])), 7)

    def test_a_chain_of_several_rotations_verifies_link_by_link(self):
        entries, _keys = chain("all", 4)
        pinned = [rotations.anchor_of(entries[0])]
        found = self.check(entries, pinned, "all", 4)
        self.assertEqual((found["signature"], found["links"], found["signed_by"]), ("verified", 3, "all"))
        self.assertEqual(self.check(entries, pinned, "all", 2)["links"], 1)
        # The same chain from a newer pin needs fewer links, and from the newest none.
        self.assertEqual(self.check(entries, [rotations.anchor_of(entries[2])], "all", 4)["links"], 1)
        self.assertEqual(self.check(entries, [rotations.anchor_of(entries[3])], "all", 4)["signature"], "verified")

    def test_one_broken_link_anywhere_blocks_the_whole_chain(self):
        for broken in (1, 2, 3):                                  # index of the generation whose signature is bad
            entries, _keys = chain("all", 4)
            stranger, stranger_key = entry("all", broken)         # signed by a key nobody accepted
            rotations.endorse(entries[broken], "all", broken, stranger["signing_key"], stranger_key)
            found = self.check(entries, [rotations.anchor_of(entries[0])], "all", 4)
            self.assertEqual(found["signature"], "not-signed", broken)
            self.assertIn("does not verify against the key of generation %d" % broken, found["reason"])
        entries, _keys = chain("all", 4)
        entries[2]["endorsement"] = None                          # a link with no signature at all
        self.assertEqual(self.check(entries, [rotations.anchor_of(entries[0])], "all", 4)["signature"], "not-signed")
        entries, _keys = chain("all", 4)
        del entries[1]                                            # a generation missing from the middle
        self.assertEqual(self.check(entries, [rotations.anchor_of(entries[0])], "all", 4)["signature"], "not-signed")

    def test_the_first_link_is_checked_against_the_pin_and_not_against_what_the_vault_says(self):
        # Someone rewrites history: generation 1 gets their signing key, and their generation 2 is
        # properly signed with it. The document is consistent; the pin is not fooled.
        entries, _keys = chain("all", 1)
        pinned = [rotations.anchor_of(entries[0])]
        forged, _forged_keys = chain("all", 2)
        forged[0]["public_key"] = entries[0]["public_key"]
        found = self.check(forged, pinned, "all", 2)
        self.assertEqual(found["signature"], "fork")
        self.assertIn("different key than the one your tool accepted", found["reason"])

    def test_a_signature_cannot_be_replayed_for_another_scope_or_another_generation(self):
        top, top_keys = chain("all", 3)
        team, _team_keys = chain("platform", 1, signer=(top[0], top_keys[0]))
        pinned = [rotations.anchor_of(top[0])]
        # From another generation: generation 2's signature (made by generation 1) on a forged generation 2.
        forged, _key = entry("all", 2, endorsement=dict(top[1]["endorsement"]))
        self.assertEqual(self.check([top[0], forged], pinned, "all", 2)["signature"], "not-signed")
        # The real generation 2's keys under a higher number: the signature is over generation 2.
        moved = dict(top[1], generation=3)
        self.assertEqual(self.check([top[0], top[1], moved], [rotations.anchor_of(top[1])], "all", 3)["signature"],
                         "not-signed")
        # From another scope: `all` generation 1 really signed the first platform key. On a forged
        # `all` generation 2 the same signature names the right signer and the wrong message.
        forged, _key = entry("all", 2, endorsement=dict(team[0]["endorsement"]))
        found = self.check([top[0], forged], pinned, "all", 2)
        self.assertEqual(found["signature"], "not-signed")
        self.assertIn("does not verify", found["reason"])
        # And a team key cannot vouch for `all`, nor one team for another.
        forged, _key = entry("all", 2, endorsement={"scope": "platform", "generation": 1,
                                                    "signature": team[0]["endorsement"]["signature"]})
        self.assertEqual(self.check([top[0], team[0], forged], pinned + [rotations.anchor_of(team[0])], "all", 2)
                         ["signature"], "not-signed")

    def test_a_teams_first_key_is_vouched_for_by_the_all_key_the_tool_accepted(self):
        top, top_keys = chain("all", 2)
        team, _keys = chain("platform", 2, signer=(top[1], top_keys[1]))
        pinned = [rotations.anchor_of(top[0])]                   # the tool has not seen `all` rotate yet
        found = self.check(top + team, pinned, "platform", 1)
        self.assertEqual((found["signature"], found["signed_by"], found["links"]), ("verified", "all", 2))
        self.assertEqual(self.check(top + team, pinned, "platform", 2)["links"], 3)
        # A first team key that `all` did not sign, or that an `all` key the tool cannot trace signed.
        lone, _key = entry("web", 1)
        self.assertEqual(self.check(top + [lone], pinned, "web", 1)["signature"], "not-signed")
        stranger, stranger_key = entry("all", 3)
        signed, _keys = chain("web", 1, signer=(stranger, stranger_key))
        found = self.check(top + [stranger] + signed, pinned, "web", 1)
        self.assertEqual(found["signature"], "not-signed")
        self.assertIn("cannot be traced to a key your tool accepted", found["reason"])

    def test_two_keys_for_one_generation_is_a_fork(self):
        entries, keys = chain("all", 2)
        rival, _key = entry("all", 2)
        rotations.endorse(rival, "all", 1, entries[0]["signing_key"], keys[0])     # a holder of generation 1 signed both
        pinned_old = [rotations.anchor_of(entries[0])]
        self.assertEqual(self.check([entries[0], rival], pinned_old, "all", 2)["signature"], "verified")
        # A tool that accepted the first one and now sees the other, or both.
        accepted = [rotations.anchor_of(entries[1])]
        self.assertEqual(self.check(entries + [rival], pinned_old, "all", 2)["signature"], "fork")
        later, _later_keys = chain("all", 3)
        later[0], later[1] = entries[0], rival                    # a history that runs through the rival key
        found = self.check(later, accepted, "all", 3)
        self.assertEqual(found["signature"], "fork")
        self.assertIn("generation 2 of scope `all` is listed with a different key", found["reason"])

    def test_signatures_start_once_and_are_required_from_then_on(self):
        old, _key = entry("all", 1)
        del old["signing_key"], old["endorsement"]                # made before key changes were signed
        unsigned_pin = [rotations.anchor_of(old)]
        first, first_key = entry("all", 2, unsigned_predecessor=True)
        self.assertEqual(self.check([old, first], unsigned_pin, "all", 2)["signature"], "starts")
        second, _key = entry("all", 3)
        rotations.endorse(second, "all", 2, first["signing_key"], first_key)
        self.assertEqual(self.check([old, first, second], unsigned_pin, "all", 3)["signature"], "starts")
        # Once the pin has a signing key, "the key before could not sign" is not believed any more.
        signed_pin = [rotations.anchor_of(first)]
        claim, _key = entry("all", 3, unsigned_predecessor=True)
        found = self.check([old, first, claim], signed_pin, "all", 3)
        self.assertEqual(found["signature"], "not-signed")
        self.assertIn("the key your tool accepted could", found["reason"])
        # A new generation without a signing key is never taken, and neither is a skipped generation.
        bare, _key = entry("all", 2)
        del bare["signing_key"], bare["endorsement"]
        self.assertEqual(self.check([old, bare], unsigned_pin, "all", 2)["signature"], "not-signed")
        skipped, _key = entry("all", 3, unsigned_predecessor=True)
        self.assertEqual(self.check([old, skipped], unsigned_pin, "all", 3)["signature"], "not-signed")
        # A signing key added to the old generation after the fact does not match the pin.
        claimed = dict(old, signing_key=first["signing_key"])
        forged, _key = entry("all", 2)
        rotations.endorse(forged, "all", 1, first["signing_key"], first_key)
        self.assertEqual(self.check([claimed, forged], unsigned_pin, "all", 2)["signature"], "fork")

    def test_first_use_is_only_for_a_tool_that_has_accepted_nothing(self):
        top, _keys = chain("all", 1)
        self.assertEqual(self.check(top, [], "all", 1)["signature"], "first")
        # With any key of the vault accepted, a first `all` key nothing vouches for is not taken.
        team, _team_keys = chain("platform", 1)
        self.assertEqual(self.check(top + team, [rotations.anchor_of(team[0])], "all", 1)["signature"], "not-signed")

    def test_without_ssh_keygen_nothing_verifies_and_nothing_is_called_good(self):
        entries, _keys = chain("all", 2)
        with missing_ssh_keygen():
            found = self.check(entries, [rotations.anchor_of(entries[0])], "all", 2)
        self.assertEqual(found["signature"], "unverifiable")
        self.assertIn("ssh-keygen", found["reason"])


class Case(base.AdminCase):
    """The people of tests/test_scope_keys.py, plus Mal, who can push and holds no key."""

    def scopes(self, commit="main"):
        return json.loads(self.blob("keys/scopes.json", commit).decode("utf-8"))["scopes"]

    def current(self, scope):
        return [e for e in self.scopes() if e["scope"] == scope][-1]

    def blocked_publish(self, who):
        """`who` tries to publish and is stopped: the message. Nothing reaches the vault."""
        head = self.head()
        self.rebuild(who, episodes=support.DEFAULT_EPISODES[:2])
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home(who))
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(self.head(), head)
        return err

    def pin_of(self, who):
        with as_home(self.home(who)):
            return dict((e["scope"], e) for e in config.load()["pinned_scopes"])

    def forge(self, scope="all", endorsement=None, edit_entry=None, replace=False):
        """Mal adds the next generation of a scope with a key pair of his own, and a wrapped copy of
        it for Rae, a real reader, so that the new key looks held. Returns {"entry", "secret", "signing"}.
        With `replace`, he overwrites the current generation instead of adding one."""
        public, secret = agecrypt.generate()
        signing_public, signing = sigs.generate(self.tmp)
        made = {}

        def edit(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            past = [e for e in doc["scopes"] if e["scope"] == scope]
            if replace:
                doc["scopes"].remove(past.pop())
            generation = past[-1]["generation"] + 1 if past else 1
            if past:
                past[-1]["retired"] = T0
            new = {"scope": scope, "generation": generation, "public_key": public, "signing_key": signing_public,
                   "endorsement": None, "created": T0, "created_by": "rae@example.com"}
            new["endorsement"] = endorsement(new) if callable(endorsement) else endorsement
            if edit_entry:
                edit_entry(new)
            doc["scopes"].append(new)
            jsonio.write_json(path, doc)
            folder = os.path.join(work, "keys", scopekeys.slug(scope), str(generation))
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder)
            with open(os.path.join(folder, "rae-example-com.age"), "wb") as handle:
                handle.write(agecrypt.encrypt(scopekeys.Secret(secret, signing).text().encode("ascii"),
                                              [self.keys["rae"]]))
            made.update(entry=new)
        self.push_by_hand("Mal Lory", "mal@example.com", edit)
        made.update(secret=secret, signing=signing)
        return made

    def assert_opens_nothing(self, secret):
        """No file in the vault, now or in any commit, decrypts with this age key."""
        fresh = os.path.join(self.tmp, "fresh-%d" % self.commits())
        subprocess.run(["git", "clone", "-q", "-b", "main", self.remote, fresh], check=True)
        tried = 0
        every = subprocess.run(["git", "rev-list", "--all"], cwd=fresh, stdout=subprocess.PIPE, check=True)
        blobs = set()
        for commit in every.stdout.decode("ascii").split():
            listing = subprocess.run(["git", "ls-tree", "-r", commit], cwd=fresh, stdout=subprocess.PIPE, check=True)
            for line in listing.stdout.decode("utf-8").splitlines():
                meta, name = line.split("\t", 1)
                if name.endswith(".age"):
                    blobs.add((meta.split()[2], name))
        for blob, name in sorted(blobs):
            data = subprocess.run(["git", "cat-file", "blob", blob], cwd=fresh, stdout=subprocess.PIPE,
                                  check=True).stdout
            tried += 1
            with self.assertRaises(agecrypt.CryptError, msg=name):
                agecrypt.decrypt_with(data, [secret], self.tmp)
        self.assertGreater(tried, 10)


@needs_ssh_keygen
class LegitimateRotationTest(Case):
    def test_under_notify_a_rotation_by_a_holder_is_verified_and_accepted(self):
        code, out, _ = self.cli("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.assertEqual(code, 0)
        self.assertIn("Rotated `all`: generation 1 -> 2, signed with the key of generation 1", out)
        new = self.current("all")
        self.assertEqual((new["generation"], new["endorsement"]["scope"], new["endorsement"]["generation"]),
                         (2, "all", 1))
        self.assertTrue(sigs.is_public_key(new["signing_key"]))
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        result = self.publish("bo")
        self.assertTrue(result["committed"] and result["reencrypted_all"])
        rotation = result["reader_changes"][0]
        self.assertEqual((rotation["kind"], rotation["signature"], rotation["signed_by"], rotation["signed_links"]),
                         ("rotated", "verified", "all", 1))
        line = self.notice("bo")
        self.assertIn("the key of scope `all` was rotated from generation 1 to 2 by Rae Diaz <rae@example.com>", line)
        self.assertIn(VERIFIED, line)
        self.assertNotIn(VERIFIED, self.notice("bo"))            # told once
        self.assertEqual(self.pin_of("bo")["all"], {"scope": "all", "generation": 2, "public_key": new["public_key"],
                                                    "signing_key": new["signing_key"]})
        self.assertEqual(self.states("rae")[base.BO], "published")
        # Cy hears of it at his next session start, before he publishes anything.
        self.assertIn(VERIFIED, self.told("cy"))
        code, out, _ = self.cli("readers", "list", home=self.home("cy"))
        self.assertIn("all generation 2: created", out)
        self.assertIn(", signed by generation 1", out)

    def test_under_confirm_a_verified_rotation_still_waits_for_the_person(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.publish("bo")
        self.run_json("readers", "rotate", "--scope", "all", "--yes", home=self.home("rae"))
        err = self.blocked_publish("bo")
        self.assertIn("rotated from generation 1 to 2 by Rae Diaz <rae@example.com>", err)
        self.assertIn(VERIFIED, err)
        self.assertNotIn(NOT_SIGNED, err)
        mine = self.run_json("readers", "list", home=self.home("bo"))
        self.assertEqual((mine["pin"], mine["pin_changes"][0]["signature"]), ("blocked", "verified"))
        self.run_json("readers", "confirm", home=self.home("bo"))
        self.assertTrue(self.publish("bo")["committed"])

    def test_several_rotations_nobody_looked_at_verify_link_by_link(self):
        for _ in range(3):
            self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        rotation = self.publish("bo")["reader_changes"][0]
        self.assertEqual((rotation["from_generation"], rotation["generation"], rotation["signature"],
                          rotation["signed_links"]), (1, 4, "verified", 3))
        self.assertIn(VERIFIED + " (3 key changes, each signed by the key before it)", self.notice("bo"))

        # One link taken out of the chain, by hand: Cy, still at generation 1, takes none of it.
        def cut(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            [e for e in doc["scopes"] if e["scope"] == "all" and e["generation"] == 3][0]["endorsement"] = None
            jsonio.write_json(path, doc)
        self.push_by_hand("Mal Lory", "mal@example.com", cut)
        err = self.blocked_publish("cy")
        self.assertIn(NOT_SIGNED, err)
        self.assertEqual(self.pin_of("cy")["all"]["generation"], 1)

    def test_a_team_key_is_signed_by_all_and_rotating_all_signs_the_team_keys_again(self):
        self.run_json("readers", "add-scope", "--scope", "platform", home=self.home("rae"))
        made = self.current("platform")
        self.assertEqual((made["generation"], made["endorsement"]["scope"], made["endorsement"]["generation"]),
                         (1, "all", 1))
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        created = self.publish("bo")["reader_changes"][0]
        self.assertEqual((created["kind"], created["scope"], created["signature"], created["signed_by"]),
                         ("created", "platform", "verified", "all"))
        self.assertIn("verified: signed by the `all` key", self.notice("bo"))

        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        team, top = self.current("platform"), self.current("all")
        self.assertEqual((team["generation"], team["endorsement"]["scope"], team["endorsement"]["generation"]),
                         (2, "platform", 1))                     # by its own previous key, held through `all`
        self.assertEqual((top["generation"], top["endorsement"]["generation"]), (2, 1))
        self.rebuild("bo")
        changes = self.publish("bo")["reader_changes"]
        self.assertEqual([(c["scope"], c["kind"], c["signature"]) for c in changes],
                         [("all", "rotated", "verified"), ("platform", "rotated", "verified")])
        # A team reader added later holds the signing key too, and can rotate the team key himself.
        self.person("tom", "Tom Ito")
        self.add_reader("tom", "Tom Ito", "platform")
        self.run_json("readers", "rotate", "--scope", "platform", home=self.home("tom"))
        self.assertEqual(self.current("platform")["endorsement"]["generation"], 2)
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:1])
        self.assertEqual([c["signature"] for c in self.publish("bo")["reader_changes"] if c["kind"] == "rotated"],
                         ["verified"])
        self.assertTrue(self.run_json("doctor", home=self.home("tom"))["ok"])


@needs_ssh_keygen
class JoiningATeamTest(Case):
    def test_a_team_key_older_than_the_pin_cannot_be_traced_and_vault_join_takes_it(self):
        # The platform key was first signed by `all` generation 1. `all` has rotated since, and Cy's
        # tool holds generation 2: signatures run forward, so it cannot check what generation 1 signed.
        self.run_json("readers", "add-scope", "--scope", "platform", home=self.home("rae"))
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.publish("cy")
        self.assertEqual(sorted(self.pin_of("cy")), ["all"])
        self.set_identity(self.home("cy"), "cy.ng@example.com", "Cy Ng", "platform")
        err = self.blocked_publish("cy")
        self.assertIn("NOT SIGNED BY A KEY YOUR TOOL ACCEPTED: your files are now also encrypted to scope "
                      "`platform` (generation 2", err)
        self.assertIn("is older than generation 2, the one your tool accepted", err)
        self.assertIn("If you have just joined this team yourself, run `agentscan.py vault join`", err)
        self.run_json("vault", "join", *self.git_args, home=self.home("cy"))
        self.assertEqual(sorted(self.pin_of("cy")), ["all", "platform"])
        self.assertTrue(self.publish("cy")["committed"])
        # A team key made under the `all` key he holds needs no such step.
        self.run_json("readers", "add-scope", "--scope", "data", home=self.home("rae"))
        self.set_identity(self.home("cy"), "cy.ng@example.com", "Cy Ng", "platform", "data")
        created = [c for c in self.publish("cy")["reader_changes"] if c["kind"] == "created"]
        self.assertEqual([(c["scope"], c["signature"], c["signed_by"]) for c in created],
                         [("data", "verified", "all")])


@needs_ssh_keygen
class ForgedGenerationTest(Case):
    """Mal can push. He adds a generation with keys of his own and a wrapped copy for a real reader."""

    def test_under_notify_a_forged_generation_is_blocked_and_nothing_reaches_its_key(self):
        self.assertEqual(self.run_json("vault", "policy", home=self.home("bo"))["readers_changes"], "notify")
        mal = self.forge()
        err = self.blocked_publish("bo")
        self.assertIn(NOT_SIGNED + ": the key of scope `all` was rotated from generation 1 to 2 by Mal Lory "
                      "<mal@example.com> on ", err)
        self.assertIn("(git author)", err)
        self.assertIn("it carries no signature", err)
        self.assertIn("Do not confirm it until the vault's owner has told you", err)
        mine = self.run_json("readers", "list", home=self.home("bo"))
        change = mine["pin_changes"][0]
        self.assertEqual((mine["pin"], change["signature"], change["by"], change["by_source"]),
                         ("blocked", "not-signed", "Mal Lory <mal@example.com>", "git author"))
        self.assertRegex(change["at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(self.pin_of("bo")["all"]["generation"], 1)
        # The same at session start, for someone who has not tried to publish; and it stays.
        for _ in range(2):
            said = self.told("cy")
            self.assertIn("need your confirmation", said)
            self.assertIn(NOT_SIGNED, said)
            self.assertIn("Mal Lory <mal@example.com>", said)
        # Automatic sharing stops the same way: standing consent does not cover a key nobody signed.
        code, out, _ = self.cli("share", "show", home=self.home("bo"))
        self.assertIn(NOT_SIGNED, out)
        self.assert_opens_nothing(mal["secret"])
        # Rae's tool sees it too: she did not make that key. So does anyone who looks at the vault.
        checks, code = self.checks("rae")
        self.assertEqual((code, checks["readers-pin"]["status"]), (1, "fail"))
        for who in ("rae", "cy"):
            check = self.checks(who)[0]["scope-keys"]
            self.assertEqual(check["status"], "fail", who)
            self.assertIn("scope `all` generation 2 NOT SIGNED by generation 1, which was there to sign it", check["detail"])
            code, out, _ = self.cli("vault", "status", home=self.home(who))
            self.assertIn("all generation 2: created %s by rae@example.com (commit by Mal Lory <mal@example.com>), "
                          "NOT SIGNED by generation 1" % T0, out)

    def test_a_bogus_a_self_made_and_a_copied_signature_are_all_blocked(self):
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))      # generation 2, real
        self.publish("bo")
        self.notice("bo")
        real = self.current("all")["endorsement"]
        _own_public, own_private = sigs.generate(self.tmp)

        def self_signed(new):
            # A real signature over exactly the right message, made with a key that is not generation 2's.
            body = rotations.entry_message(new, "all", new["generation"] - 1)
            return {"scope": "all", "generation": new["generation"] - 1,
                    "signature": sigs.sign(own_private, body, folder=self.tmp)}

        garbage = "%s\n%s\n%s\n" % (sigs.SIGNATURE_BEGIN, "QUJD" * 20, sigs.SIGNATURE_END)
        for name, endorsement, expect in (
                ("bogus", {"scope": "all", "generation": 2, "signature": garbage}, "does not verify"),
                ("self-made", self_signed, "does not verify"),
                ("copied", dict(real, generation=2), "does not verify"),
                ("copied as it was", dict(real), "which is not the one before it")):
            mal = self.forge(endorsement=endorsement, replace=name != "bogus")
            self.assertEqual(self.current("all")["generation"], 3, name)
            err = self.blocked_publish("bo")
            self.assertIn(NOT_SIGNED, err, name)
            self.assertIn(expect, err, name)
            self.assertEqual(self.pin_of("bo")["all"]["generation"], 2, name)
            self.assert_opens_nothing(mal["secret"])
            listed = self.run_json("readers", "list", home=self.home("bo"))["history"][-1]
            self.assertEqual((listed["generation"], listed["signature_state"]), (3, "bad"), name)
            self.assertIn("CLAIMS a signature by generation", listed["signed"], name)

    def test_a_signature_from_another_scope_is_rejected(self):
        self.run_json("readers", "add-scope", "--scope", "platform", home=self.home("rae"))
        self.publish("bo")
        by_all = self.current("platform")["endorsement"]         # made with the real `all` generation 1 key
        self.assertEqual((by_all["scope"], by_all["generation"]), ("all", 1))
        mal = self.forge(endorsement=dict(by_all))
        err = self.blocked_publish("bo")
        self.assertIn(NOT_SIGNED, err)
        self.assertIn("its signature does not verify against the key of generation 1 of scope `all`", err)
        self.assert_opens_nothing(mal["secret"])

    def test_a_forged_first_key_for_a_team_is_blocked_too(self):
        # Cy is on team web, which has no key. Mal gives it one of his own.
        mal = self.forge(scope="web")
        err = self.blocked_publish("cy")
        self.assertIn("NOT SIGNED BY A KEY YOUR TOOL ACCEPTED: your files are now also encrypted to scope `web` "
                      "(generation 1, key added by Mal Lory <mal@example.com>", err)
        self.assertIn("it is not signed by the `all` key your tool accepted", err)
        self.assertIn("someone gave your team a key that the `all` key did not sign", err)
        self.assertEqual(self.run_json("readers", "list", home=self.home("cy"))["pin_changes"][0]["signature"],
                         "not-signed")
        self.assert_opens_nothing(mal["secret"])
        self.assertTrue(self.publish("bo")["person"])            # Bo is not on that team: nothing changed for him

    def test_under_confirm_it_is_blocked_and_says_it_is_not_signed(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.publish("bo")
        self.forge()
        self.assertIn(NOT_SIGNED, self.blocked_publish("bo"))


@needs_ssh_keygen
class RecoveryAndForkTest(Case):
    def test_a_recovered_key_is_blocked_and_says_why_it_has_no_signature(self):
        os.rename(self.key_path("rae"), self.key_path("rae") + ".lost")
        self.person("mia", "Mia Wu")
        self.run_json("readers", "recover", "--scope", "all", "--accept-lost-history", home=self.home("mia"))
        new = self.current("all")
        self.assertEqual((new["recovered"], new["endorsement"]), (True, None))
        self.assertTrue(sigs.is_public_key(new["signing_key"]))
        err = self.blocked_publish("bo")
        self.assertIn("THE KEY OF SCOPE `all` WAS REPLACED WITHOUT THE OLD KEY", err)
        self.assertIn("It carries no signature of the previous key, because the previous key is the one that was "
                      "lost", err)
        code, out, _ = self.cli("readers", "list", home=self.home("bo"))
        self.assertIn("not signed (recovered)", out)
        self.assertEqual(self.checks("mia")[0]["scope-keys"]["status"], "ok")
        self.run_json("readers", "confirm", home=self.home("bo"))
        self.assertTrue(self.publish("bo")["committed"])
        # Signatures carry on from the recovered key: its next rotation verifies for Bo.
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("mia"))
        self.rebuild("bo")
        self.assertEqual(self.publish("bo")["reader_changes"][0]["signature"], "verified")

    def test_a_removed_reader_signs_a_competing_generation_and_whoever_saw_the_real_one_is_stopped(self):
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        for who in ("bo", "cy"):
            self.publish(who)
            self.notice(who)
        kept = self.ring("sam")                                   # Sam's copy of generation 1, signing key included
        self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        real = self.current("all")
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        self.assertEqual(self.publish("bo")["reader_changes"][0]["signature"], "verified")
        self.assertEqual(self.pin_of("bo")["all"]["public_key"], real["public_key"])

        # Sam still has push access. He replaces generation 2 with one of his own, signed with the
        # generation 1 key he kept. The signature is real.
        sam = self.forge(replace=True)

        def sign(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            new = [e for e in doc["scopes"] if e["scope"] == "all"][-1]
            old = [e for e in doc["scopes"] if e["scope"] == "all"][0]
            with as_home(self.home("sam")):
                rotations.endorse(new, "all", 1, old["signing_key"], kept.signer("all", 1))
            jsonio.write_json(path, doc)
        self.push_by_hand("Sam Roe", "sam@example.com", sign)
        self.assertEqual(self.current("all")["generation"], 2)
        self.assertNotEqual(self.current("all")["public_key"], real["public_key"])

        # Bo accepted the real generation 2: his tool sees two keys for one generation and stops.
        err = self.blocked_publish("bo")
        self.assertIn("changed without a new generation", err)
        self.assertIn("a fork in the key's history", err)
        self.assert_opens_nothing(sam["secret"])
        # The limit, stated in the docs: Cy never saw the real generation 2. For him the signature of
        # generation 1 is all there is to go on, and Sam held generation 1. His tool takes Sam's key.
        mine = self.run_json("readers", "list", home=self.home("cy"))
        self.assertEqual((mine["pin"], mine["pin_changes"][0]["signature"]), ("accepted", "verified"))

    def test_two_entries_for_one_generation_block_everyone_who_encrypts_to_the_scope(self):
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.publish("bo")

        def duplicate(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            public, _secret = agecrypt.generate()
            doc["scopes"].insert(1, dict(doc["scopes"][1], public_key=public))
            jsonio.write_json(path, doc)
        self.push_by_hand("Mal Lory", "mal@example.com", duplicate)
        self.assertEqual([e["generation"] for e in self.scopes()], [1, 2, 2])
        for who in ("bo", "cy"):
            err = self.blocked_publish(who)
            self.assertIn("A FORK IN THE KEY HISTORY", err)
            self.assertIn("lists generation 2 of scope `all` more than once", err)
        self.run_json("readers", "confirm", home=self.home("bo"))            # confirming does not clear a fork
        self.assertIn("A FORK IN THE KEY HISTORY", self.blocked_publish("bo"))


@needs_ssh_keygen
class UnsignedVaultTest(Case):
    """A vault made before key changes were signed: its generations have no signing key."""

    def setUp(self):
        Case.setUp(self)

        def strip(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            for made in doc["scopes"]:
                made.pop("signing_key", None)
                made.pop("endorsement", None)
            jsonio.write_json(path, doc)
        self.push_by_hand("Rae Diaz", "rae@example.com", strip)
        for who in ("rae", "bo", "cy"):                          # what an earlier version would have pinned
            path = os.path.join(self.home(who), "config.json")
            cfg = jsonio.read_json(path)
            del cfg["seen_scopes"]
            for pinned in cfg["pinned_scopes"]:
                pinned.pop("signing_key", None)
            jsonio.write_json(path, cfg)

    def test_the_pin_of_an_earlier_version_is_carried_over_on_load(self):
        with as_home(self.home("bo")):
            cfg = config.load()
        self.assertEqual(cfg["seen_scopes"], cfg["pinned_scopes"])
        self.assertEqual([sorted(e) for e in cfg["pinned_scopes"]], [["generation", "public_key", "scope"]])
        self.assertIn("seen_scopes", jsonio.read_json(os.path.join(self.home("bo"), "config.json")))
        mine = self.run_json("readers", "list", home=self.home("bo"))
        self.assertEqual(mine["pin"], "match")
        self.assertTrue(self.publish("bo")["person"])            # nothing changed: publishing goes on
        check = self.checks("bo")[0]["readers-pin"]
        self.assertEqual(check["status"], "warn")
        self.assertIn("made before key changes were signed", check["detail"])
        self.assertIn("readers rotate --scope all", check["detail"])

    def test_the_first_rotation_starts_signatures_and_the_next_one_needs_them(self):
        code, out, _ = self.cli("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.assertEqual(code, 0)
        self.assertIn("Generation 1 was made before key changes were signed and could not sign this one", out)
        self.assertIn("Signatures start now", out)
        new = self.current("all")
        self.assertEqual((new["generation"], new["endorsement"], new["unsigned_predecessor"]), (2, None, True))
        self.assertTrue(sigs.is_public_key(new["signing_key"]))
        # Accepted under the policy, this once, and said.
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        rotation = self.publish("bo")["reader_changes"][0]
        self.assertEqual((rotation["kind"], rotation["signature"]), ("rotated", "starts"))
        line = self.notice("bo")
        self.assertIn("rotated from generation 1 to 2 by Rae Diaz <rae@example.com>", line)
        self.assertIn("Signatures start now", line)
        self.assertEqual(self.pin_of("bo")["all"]["signing_key"], new["signing_key"])
        self.assertEqual(self.checks("bo")[0]["readers-pin"]["status"], "ok")
        # From here a generation that claims its predecessor could not sign is refused...
        self.forge(edit_entry=lambda made: made.update(unsigned_predecessor=True))
        err = self.blocked_publish("bo")
        self.assertIn(NOT_SIGNED, err)
        self.assertIn("the key your tool accepted could", err)

    def test_after_the_first_signed_generation_a_real_rotation_verifies(self):
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.publish("bo")
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.assertEqual(self.current("all")["endorsement"]["generation"], 2)
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        self.assertEqual(self.publish("bo")["reader_changes"][0]["signature"], "verified")
        # Cy slept through both: the first step starts signatures, the second is signed.
        self.rebuild("cy", episodes=support.DEFAULT_EPISODES[:2])
        rotation = self.publish("cy")["reader_changes"][0]
        self.assertEqual((rotation["from_generation"], rotation["generation"], rotation["signature"]),
                         (1, 3, "starts"))

    def test_under_confirm_the_first_signed_generation_waits_like_any_rotation(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.publish("bo")
        self.run_json("readers", "rotate", "--scope", "all", "--yes", home=self.home("rae"))
        err = self.blocked_publish("bo")
        self.assertIn("Signatures start now", err)
        self.assertNotIn(NOT_SIGNED, err)


@needs_ssh_keygen
class NoSshKeygenTest(Case):
    def test_everyday_publishing_needs_no_ssh_keygen_and_a_key_change_stops_until_it_is_there(self):
        with missing_ssh_keygen():
            self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
            self.assertTrue(self.publish("bo")["committed"])     # nothing changed: nothing to verify
            self.assertEqual(self.notice("bo"), "")
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        with missing_ssh_keygen():
            err = self.blocked_publish("bo")
            self.assertIn("NOT CHECKED: the key of scope `all` was rotated from generation 1 to 2 by Rae Diaz", err)
            self.assertIn("the `ssh-keygen` binary is not installed", err)
            self.assertIn("install OpenSSH 8.1 or newer", err)
            self.assertIn("agentscan.py readers confirm", err)
            mine = self.run_json("readers", "list", home=self.home("bo"))
            self.assertEqual((mine["pin"], mine["pin_changes"][0]["signature"]), ("blocked", "unverifiable"))
            said = self.told("bo")
            self.assertIn("NOT CHECKED", said)
            self.assertEqual(self.pin_of("bo")["all"]["generation"], 1)
            # A reader cannot make a key without it either, and is told what to install.
            code, _out, err = self.cli("readers", "rotate", "--scope", "all", home=self.home("rae"))
            self.assertEqual(code, 1)
            self.assertIn("the `ssh-keygen` binary is not installed", err)
        # With OpenSSH installed the same publish goes through, verified.
        result = self.publish("bo")
        self.assertEqual(result["reader_changes"][0]["signature"], "verified")
        self.assertNotIn("need your confirmation", self.notice("bo"))

    def test_someone_who_cannot_install_it_can_confirm_after_checking(self):
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        with missing_ssh_keygen():
            self.blocked_publish("bo")
            self.run_json("readers", "confirm", home=self.home("bo"))
            self.assertTrue(self.publish("bo")["committed"])

    def test_doctor_reports_a_missing_ssh_keygen(self):
        checks, code = self.checks("bo")
        self.assertEqual((code, checks["binary:ssh-keygen"]["status"]), (0, "ok"))
        self.assertIn("signs and verifies", checks["binary:ssh-keygen"]["detail"])
        with missing_ssh_keygen():
            checks, code = self.checks("bo")
        self.assertEqual((code, checks["binary:ssh-keygen"]["status"]), (1, "fail"))
        self.assertIn("not found on PATH", checks["binary:ssh-keygen"]["detail"])
        self.assertIn("OpenSSH 8.1 or newer", checks["binary:ssh-keygen"]["detail"])


@needs_ssh_keygen
class SigningKeysStayWrappedTest(Case):
    def test_no_private_signing_key_is_in_the_vault_tree_its_history_or_left_on_a_machine(self):
        self.person("sam", "Sam Roe")
        self.person("tom", "Tom Ito")
        self.add_reader("sam", "Sam Roe", "all")
        self.add_reader("tom", "Tom Ito", "platform", by="sam")
        self.run_json("readers", "add-scope", "--scope", "web", home=self.home("rae"))
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        self.run_json("readers", "rotate", "--scope", "platform", home=self.home("tom"))
        self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        for who in ("bo", "cy"):
            self.publish(who)
        marker = b"OPENSSH PRIVATE KEY"
        fresh = os.path.join(self.tmp, "fresh-clone")
        subprocess.run(["git", "clone", "-q", "-b", "main", self.remote, fresh], check=True)
        for folder, dirs, names in os.walk(fresh):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                with open(os.path.join(folder, name), "rb") as handle:
                    self.assertNotIn(marker, handle.read(), os.path.join(folder, name))
        log = subprocess.run(["git", "log", "-p", "--all", "--binary"], cwd=fresh, stdout=subprocess.PIPE,
                             check=True).stdout
        self.assertGreater(len(log), 5000)
        self.assertNotIn(b"BEGIN OPENSSH PRIVATE KEY", log)
        self.assertNotIn(marker, log)
        self.assertGreater(log.count(b"BEGIN SSH SIGNATURE"), 3)  # signatures are public and in clear
        self.assertGreater(log.count(b"ssh-ed25519 AAAA"), 5)     # and so are the public signing keys
        every = subprocess.run(["git", "rev-list", "--all"], cwd=fresh, stdout=subprocess.PIPE, check=True)
        for commit in every.stdout.decode("ascii").split():
            found = subprocess.run(["git", "grep", "-l", "OPENSSH PRIVATE KEY", commit], cwd=fresh,
                                   stdout=subprocess.PIPE)
            self.assertEqual((found.returncode, found.stdout), (1, b""), commit)
        # Every generation has a signing key, and its private half is inside the wrapped copies:
        # whoever unwraps a generation can sign for it.
        for made in self.scopes():
            self.assertTrue(sigs.is_public_key(made["signing_key"]), made)
        for who in ("rae", "tom"):
            ring = self.ring(who)
            self.assertGreater(len(ring.held()), 2, who)
            for row in ring.held():
                listed = [e for e in self.scopes() if (e["scope"], e["generation"]) == (row["scope"],
                                                                                         row["generation"])][0]
                self.assertEqual(sigs.public_of(ring.signer(row["scope"], row["generation"])),
                                 listed["signing_key"], (who, row))
        self.assertEqual(self.ring("bo").held(), [])              # a person who is not a reader signs nothing
        # Nothing is left on any machine: no key file, no scratch folder.
        for who in ("rae", "sam", "tom", "bo", "cy"):
            keys = os.path.join(self.home(who), "keys")
            self.assertEqual(sorted(os.listdir(keys)) if os.path.isdir(keys) else [],
                             ["reader.key"] if who in ("rae", "sam", "tom") else [], who)
            for folder, _dirs, names in os.walk(self.home(who)):
                for name in names:
                    if ".git" in folder.split(os.sep):
                        continue
                    with open(os.path.join(folder, name), "rb") as handle:
                        self.assertNotIn(marker, handle.read(), os.path.join(folder, name))


if __name__ == "__main__":
    unittest.main()
