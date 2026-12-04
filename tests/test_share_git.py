"""share publish against a git vault: a local bare repository, a vault owner who is a reader, and
one or two people who publish."""

import json
import os
import subprocess
import unittest

from tests import test_share as support
from tests.vault_support import as_home, bare_repo, needs_age, needs_git, remote_files, remote_git

import agecrypt
import config
import jsonio
import scopekeys
import share
import store
from vault import open_vault

BO = "bo-kim-example-com"
CY = "cy-ng-example-com"
SHARED = ["coverage/2026-10.jsonl", "coverage/2026-11.jsonl", "episodes/2026-10.jsonl", "episodes/2026-11.jsonl",
          "inventory.json", "summaries/2026-10.json", "summaries/2026-11.json"]


def encrypted(person, rels=SHARED):
    return ["people/%s/%s.age" % (person, rel) for rel in rels]


@needs_git
@needs_age
class SharePublishGitTest(support.ShareCase):
    def setUp(self):
        support.ShareCase.setUp(self)
        self.remote = bare_repo(self.tmp)
        self.home_r = self.data
        self.home_b = os.path.join(self.tmp, "data-b")
        self.home_c = os.path.join(self.tmp, "data-c")
        self.git_args = ["--type", "git", "--url", self.remote]
        # Rae owns the vault and is its first reader.
        self.set_identity(self.home_r, "rae@example.com", "Rae Diaz")
        self.rae_key = os.path.join(self.home_r, "keys", "reader.key")
        public = self.run_json("readers", "keygen", home=self.home_r)["public_key"]
        self.run_json("vault", "init", "--org", "Example Org", *self.git_args, home=self.home_r)
        self.add_reader("Rae Diaz", "rae@example.com", public, "all")
        # Bo joins, which pins the readers list as it is now, and builds.
        self.join(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")

    def add_reader(self, name, email, key, scope):
        return self.run_json("readers", "add", "--name", name, "--email", email, "--key", key, "--scope", scope,
                             home=self.home_r)

    def new_key(self, name):
        path = os.path.join(self.tmp, name + ".key")
        return path, agecrypt.keygen(path)

    def join(self, home, email, name, team):
        self.set_identity(home, email, name, team)
        self.run_json("vault", "join", *self.git_args, home=home)
        self.build(home)

    def build(self, home, **inputs):
        with as_home(home):
            support.write_local(**inputs)
            return share.build()

    def publish(self, home):
        return self.run_json("share", "publish", "--yes", home=home)

    def head(self):
        return remote_git(self.remote, "rev-parse", "main").strip()

    def commits(self):
        return int(remote_git(self.remote, "rev-list", "--count", "main").strip())

    def head_files(self):
        return sorted(remote_git(self.remote, "show", "--name-only", "--format=", "main").split())

    def head_files_besides_status(self):
        """status.json is byte-identical, and so absent from the commit, when two publishes share a second."""
        return [f for f in self.head_files() if not f.endswith("/status.json")]

    def blob(self, rel):
        return subprocess.run(["git", "--git-dir", self.remote, "show", "main:" + rel], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=True).stdout

    def plain(self, home, rel):
        with as_home(home):
            return share.read_shared(rel)

    def audit_file(self):
        return ".agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7]

    def ring(self, key_path):
        """The scope keys a reader key unwraps from the vault as it is now."""
        with as_home(self.home_r):
            vault = open_vault(config.load())
            vault.sync()
            return scopekeys.Keyring(vault, key_path)

    def assert_opens(self, key_path, person, home, rels=SHARED):
        ring = self.ring(key_path)
        for rel in rels:
            blob = self.blob("people/%s/%s.age" % (person, rel))
            self.assertEqual(store.unpack(ring.decrypt(blob)), self.plain(home, rel), rel)
            # The file is encrypted to a scope key, never to the reader's own key.
            with self.assertRaises(agecrypt.CryptError):
                agecrypt.decrypt(blob, key_path)

    def assert_cannot_open(self, key_path, person, rels=SHARED, ring=None):
        ring = ring or self.ring(key_path)
        for rel in rels:
            with self.assertRaises(agecrypt.CryptError):
                ring.decrypt(self.blob("people/%s/%s.age" % (person, rel)))

    def test_one_commit_with_only_this_persons_files_and_the_audit_log(self):
        count = self.commits()
        result = self.publish(self.home_b)
        self.assertEqual(self.commits(), count + 1)
        self.assertEqual(result["written"], encrypted(BO))
        self.assertEqual(self.head_files(), sorted([self.audit_file(), "people/%s/status.json" % BO] + encrypted(BO)))
        self.assertEqual(remote_git(self.remote, "log", "-1", "--format=%s|%ae", "main").strip(),
                         "chore: share.publish %s|bo.kim@example.com" % BO)
        self.assertEqual([f for f in remote_files(self.remote) if f.startswith("people/")],
                         sorted(encrypted(BO) + ["people/%s/status.json" % BO]))
        self.assert_opens(self.rae_key, BO, self.home_b)
        self.assertEqual(result["readers"], [{"name": "Rae Diaz", "email": "rae@example.com", "scopes": ["all"]}])
        self.assertTrue(result["encrypted"])
        self.assertFalse(result["reencrypted_all"])
        status = json.loads(self.blob("people/%s/status.json" % BO).decode("utf-8"))
        self.assertEqual(status, {"schema_version": 1, "person": BO, "periods": ["2026-10", "2026-11"],
                                  "last_published": result["last_published"]})
        everything = b"".join(self.blob(rel) for rel in remote_files(self.remote))
        for needle in (b"CSV export", b"Private matter", b"billing-api", b"native-session"):
            self.assertNotIn(needle, everything)
        events = [json.loads(line) for line in self.blob(self.audit_file()).decode("utf-8").splitlines()]
        self.assertEqual(events[-1]["data"], {"files": 7, "periods": ["2026-10", "2026-11"],
                                              "consent": "interactive"})
        self.assertEqual((events[-1]["event"], events[-1]["actor"], events[-1]["target"]),
                         ("share.publish", "bo.kim@example.com", BO))
        published = self.run_json("vault", "status", home=self.home_r)["published"]
        self.assertEqual([p["person"] for p in published], [BO])

    def test_no_changes_no_commit_then_one_month_only(self):
        self.publish(self.home_b)
        head = self.head()
        again = self.publish(self.home_b)
        self.assertEqual((again["written"], again["removed"], again["committed"]), ([], [], False))
        self.assertEqual(self.head(), head)
        october = self.blob(encrypted(BO, ["episodes/2026-10.jsonl"])[0])

        rows = [dict(r, summary="Reworded after review.") if r["id"] == support.T3 + ":1" else r
                for r in support.DEFAULT_EPISODES]
        self.build(self.home_b, episodes=rows)
        result = self.publish(self.home_b)
        month = encrypted(BO, ["episodes/2026-11.jsonl"])
        self.assertEqual(result["written"], month)
        self.assertFalse(result["reencrypted_all"])
        self.assertEqual(self.head_files_besides_status(), sorted(month + [self.audit_file()]))
        self.assertEqual(self.blob(encrypted(BO, ["episodes/2026-10.jsonl"])[0]), october)
        self.assertIn(b"Reworded after review.", store.unpack(self.ring(self.rae_key).decrypt(self.blob(month[0]))))

    def test_a_month_removed_locally_is_removed_from_the_vault(self):
        self.publish(self.home_b)
        self.build(self.home_b, episodes=support.DEFAULT_EPISODES[1:])
        result = self.publish(self.home_b)
        gone = encrypted(BO, ["episodes/2026-10.jsonl"])
        self.assertEqual((result["written"], result["removed"]), ([], gone))
        self.assertNotIn(gone[0], remote_files(self.remote))
        self.assertEqual(self.head_files_besides_status(), sorted(gone + [self.audit_file()]))

    def test_adding_a_reader_blocks_nobody_and_removing_one_rotates_and_reencrypts(self):
        self.publish(self.home_b)
        sam_key, sam_public = self.new_key("sam")
        self.assert_cannot_open(sam_key, BO)
        people_before = [f for f in remote_files(self.remote) if f.startswith("people/")]
        blobs_before = dict((f, self.blob(f)) for f in people_before)
        self.add_reader("Sam Roe", "sam@example.com", sam_public, "all")

        # Sam opens what Bo published before he was added. Bo did nothing and no file of his changed.
        self.assert_opens(sam_key, BO, self.home_b)
        self.assertEqual(dict((f, self.blob(f)) for f in people_before), blobs_before)
        self.assertEqual(self.head_files(), sorted([self.audit_file(), "keys/all/1/holders.json",
                                                    "keys/all/1/sam-example-com.age", "readers.json"]))

        # Bo's next publish is not blocked, re-encrypts nothing, and names the new reader.
        head = self.head()
        result = self.publish(self.home_b)                       # nothing changed locally
        self.assertFalse(result["committed"])
        self.assertFalse(result["reencrypted_all"])
        self.assertEqual(self.head(), head)
        self.assertEqual([r["email"] for r in result["readers"]], ["rae@example.com", "sam@example.com"])
        self.assertEqual([(e["kind"], e["email"]) for e in result["reader_changes"]], [("added", "sam@example.com")])
        self.assertEqual(self.publish(self.home_b)["reader_changes"], [])    # told once

        # Removing Sam rotates `all`. Bo keeps publishing (policy notify) and every file moves to the new key.
        sam_ring = self.ring(sam_key)                            # what Sam could keep: generation 1
        self.assertEqual(sam_ring.held(), [{"scope": "all", "generation": 1}])
        removed = self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home_r)
        self.assertEqual([(r["scope"], r["from_generation"], r["generation"]) for r in removed["rotated"]],
                         [("all", 1, 2)])
        for rel in SHARED:                                       # what was published before still opens for Sam
            self.assertEqual(store.unpack(sam_ring.decrypt(self.blob("people/%s/%s.age" % (BO, rel)))),
                             self.plain(self.home_b, rel))
        result = self.publish(self.home_b)
        self.assertTrue(result["committed"])
        self.assertTrue(result["reencrypted_all"])
        self.assertEqual(result["written"], encrypted(BO))
        self.assertEqual([(s["scope"], s["generation"]) for s in result["scopes"]], [("all", 2)])
        self.assertEqual([e["kind"] for e in result["reader_changes"]], ["rotated", "removed"])
        self.assertIn("Rae Diaz <rae@example.com>", result["reader_changes"][0]["by"])
        self.assert_cannot_open(sam_key, BO, ring=sam_ring)      # the key Sam kept does not open the new files
        self.assert_cannot_open(sam_key, BO)
        self.assert_opens(self.rae_key, BO, self.home_b)
        self.assertFalse(self.publish(self.home_b)["committed"])

    def test_under_the_confirm_policy_a_rotation_waits_for_the_person(self):
        self.publish(self.home_b)
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home_r)
        sam_key, sam_public = self.new_key("sam")
        self.add_reader("Sam Roe", "sam@example.com", sam_public, "all")
        self.assertFalse(self.publish(self.home_b)["committed"])           # an addition never blocks
        self.run_json("readers", "remove", "--email", "sam@example.com", "--yes", home=self.home_r)
        head = self.head()
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home_b)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("rotated from generation 1 to 2 by Rae Diaz <rae@example.com>", err)
        self.assertIn("readers confirm", err)
        self.assertEqual(self.head(), head)
        confirmed = self.run_json("readers", "confirm", home=self.home_b)
        self.assertTrue(confirmed["changed"])
        result = self.publish(self.home_b)
        self.assertTrue(result["reencrypted_all"])
        self.assertEqual(result["written"], encrypted(BO))
        self.assert_opens(self.rae_key, BO, self.home_b)

    def test_team_scope_decides_who_can_decrypt(self):
        data_key, data_public = self.new_key("data-reader")
        platform_key, platform_public = self.new_key("platform-reader")
        self.add_reader("Uma Roy", "uma@example.com", data_public, "data,web")
        self.add_reader("Tom Ito", "tom@example.com", platform_public, "platform")
        result = self.publish(self.home_b)                       # no confirmation asked of Bo
        self.assertEqual([(r["email"], r["scopes"]) for r in result["readers"]],
                         [("rae@example.com", ["all"]), ("tom@example.com", ["platform"])])
        self.assertEqual([s["scope"] for s in result["scopes"]], ["all", "platform"])
        self.assert_opens(platform_key, BO, self.home_b)
        self.assert_cannot_open(data_key, BO)

    def test_refused_without_yes(self):
        head = self.head()
        code, out, err = self.cli("share", "publish", "--json", home=self.home_b)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("share show", err)
        self.assertEqual(self.head(), head)
        self.assertEqual(remote_files(self.remote).count("people/%s/status.json" % BO), 0)

    def test_a_validation_finding_writes_nothing(self):
        self.publish(self.home_b)
        rows = [dict(r, objective="Mail ann.lee@example.com the plan") if r["id"] == support.T1 + ":2" else r
                for r in support.DEFAULT_EPISODES]
        self.build(self.home_b, episodes=rows)
        clone = [p for p in os.listdir(os.path.join(self.home_b, "cache")) if p.startswith("vault-")
                 and not p.endswith(".lock")]
        clone = os.path.join(self.home_b, "cache", clone[0])
        head, before, listing = self.head(), support.tree(clone), remote_files(self.remote)
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home_b)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("email", err)
        self.assertNotIn("ann.lee@example.com", err)
        self.assertEqual(self.head(), head)
        self.assertEqual(remote_files(self.remote), listing)
        self.assertEqual(support.tree(clone), before)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=clone, stdout=subprocess.PIPE, check=True)
        self.assertEqual(status.stdout, b"")

    def test_two_people_publish_back_to_back(self):
        self.join(self.home_c, "cy.ng@example.com", "Cy Ng", "web")
        count = self.commits()
        first = self.publish(self.home_b)
        second = self.publish(self.home_c)
        self.assertEqual(self.commits(), count + 2)
        self.assertEqual((first["written"], second["written"]), (encrypted(BO), encrypted(CY)))
        self.assertEqual(self.head_files(), sorted([self.audit_file(), "people/%s/status.json" % CY] + encrypted(CY)))
        self.assert_opens(self.rae_key, BO, self.home_b)
        self.assert_opens(self.rae_key, CY, self.home_c)
        self.assertIn(('"person":"%s"' % CY).encode(),
                      store.unpack(self.ring(self.rae_key).decrypt(self.blob(encrypted(CY)[3]))))
        published = self.run_json("vault", "status", home=self.home_r)["published"]
        self.assertEqual([p["person"] for p in published], [BO, CY])
        events = [json.loads(line) for line in self.blob(self.audit_file()).decode("utf-8").splitlines()]
        self.assertEqual([e["target"] for e in events if e["event"] == "share.publish"], [BO, CY])
        # Each can publish again after the other without a conflict.
        self.build(self.home_b, episodes=support.DEFAULT_EPISODES[:2])
        self.assertTrue(self.publish(self.home_b)["committed"])
        self.assertFalse(self.publish(self.home_c)["committed"])

    def test_a_stale_clone_still_publishes(self):
        # Bo's clone has not seen Cy's publish; the push is rejected, rebased and pushed again.
        self.join(self.home_c, "cy.ng@example.com", "Cy Ng", "web")
        from vault.git import GitVault
        real_sync = GitVault.sync
        self.publish(self.home_c)
        GitVault.sync = lambda vault: None
        try:
            result = self.publish(self.home_b)
        finally:
            GitVault.sync = real_sync
        self.assertTrue(result["committed"])
        self.assert_opens(self.rae_key, BO, self.home_b)
        self.assert_opens(self.rae_key, CY, self.home_c)
        events = [json.loads(line) for line in self.blob(self.audit_file()).decode("utf-8").splitlines()]
        self.assertEqual(sorted(e["target"] for e in events if e["event"] == "share.publish"), [BO, CY])

    def test_a_git_vault_with_no_covering_reader_refuses(self):
        self.run_json("readers", "remove", "--email", "rae@example.com", "--retire-scope", home=self.home_r)
        self.run_json("readers", "confirm", home=self.home_b)
        head = self.head()
        code, _, err = self.cli("share", "publish", "--yes", home=self.home_b)
        self.assertEqual(code, 1)
        self.assertIn("no reader", err)
        self.assertEqual(self.head(), head)


if __name__ == "__main__":
    unittest.main()
