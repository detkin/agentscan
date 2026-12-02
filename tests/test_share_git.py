"""share publish against a git vault: a local bare repository, a vault owner who is a reader, and
one or two people who publish."""

import json
import os
import subprocess
import unittest

from tests import test_share as support
from tests.vault_support import as_home, bare_repo, needs_age, needs_git, remote_files, remote_git

import agecrypt
import jsonio
import share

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

    def assert_opens(self, key_path, person, home, rels=SHARED):
        for rel in rels:
            self.assertEqual(agecrypt.decrypt(self.blob("people/%s/%s.age" % (person, rel)), key_path),
                             self.plain(home, rel), rel)

    def assert_cannot_open(self, key_path, person, rels=SHARED):
        for rel in rels:
            with self.assertRaises(agecrypt.CryptError):
                agecrypt.decrypt(self.blob("people/%s/%s.age" % (person, rel)), key_path)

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
        self.assertEqual(result["readers"], [{"name": "Rae Diaz", "email": "rae@example.com", "scope": "all"}])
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
        self.assertIn(b"Reworded after review.", agecrypt.decrypt(self.blob(month[0]), self.rae_key))

    def test_a_month_removed_locally_is_removed_from_the_vault(self):
        self.publish(self.home_b)
        self.build(self.home_b, episodes=support.DEFAULT_EPISODES[1:])
        result = self.publish(self.home_b)
        gone = encrypted(BO, ["episodes/2026-10.jsonl"])
        self.assertEqual((result["written"], result["removed"]), ([], gone))
        self.assertNotIn(gone[0], remote_files(self.remote))
        self.assertEqual(self.head_files_besides_status(), sorted(gone + [self.audit_file()]))

    def test_adding_then_removing_a_reader_blocks_until_confirmed_and_reencrypts_everything(self):
        self.publish(self.home_b)
        sam_key, sam_public = self.new_key("sam")
        self.assert_cannot_open(sam_key, BO)
        self.add_reader("Sam Roe", "sam@example.com", sam_public, "all")

        head = self.head()
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home_b)
        self.assertEqual((code, out), (2, ""))
        old, new = err.split("Current readers")
        self.assertIn("rae@example.com", old)
        self.assertNotIn("sam@example.com", old)
        self.assertIn("sam@example.com", new)
        self.assertEqual(self.head(), head)
        self.assert_cannot_open(sam_key, BO)

        self.run_json("readers", "confirm", home=self.home_b)
        result = self.publish(self.home_b)                       # nothing changed locally
        self.assertTrue(result["reencrypted_all"])
        self.assertEqual(result["written"], encrypted(BO))
        self.assertEqual([r["email"] for r in result["readers"]], ["rae@example.com", "sam@example.com"])
        self.assert_opens(sam_key, BO, self.home_b)              # including the old month
        self.assert_opens(self.rae_key, BO, self.home_b)
        self.assertFalse(self.publish(self.home_b)["committed"])

        self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home_r)
        head = self.head()
        code, _, err = self.cli("share", "publish", "--yes", home=self.home_b)
        self.assertEqual(code, 2)
        self.assertIn("sam@example.com", err.split("Current readers")[0])
        self.assertNotIn("sam@example.com", err.split("Current readers")[1])
        self.assertEqual(self.head(), head)
        self.run_json("readers", "confirm", home=self.home_b)
        result = self.publish(self.home_b)
        self.assertTrue(result["reencrypted_all"])
        self.assertEqual(result["written"], encrypted(BO))
        self.assert_cannot_open(sam_key, BO)
        self.assert_opens(self.rae_key, BO, self.home_b)

    def test_team_scope_decides_who_can_decrypt(self):
        data_key, data_public = self.new_key("data-reader")
        platform_key, platform_public = self.new_key("platform-reader")
        self.add_reader("Uma Roy", "uma@example.com", data_public, "data,web")
        self.add_reader("Tom Ito", "tom@example.com", platform_public, "platform")
        self.run_json("readers", "confirm", home=self.home_b)
        result = self.publish(self.home_b)
        self.assertEqual([r["email"] for r in result["readers"]], ["rae@example.com", "tom@example.com"])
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
        self.assertIn(('"person":"%s"' % CY).encode(), agecrypt.decrypt(self.blob(encrypted(CY)[3]), self.rae_key))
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
        self.run_json("readers", "remove", "--email", "rae@example.com", home=self.home_r)
        self.run_json("readers", "confirm", home=self.home_b)
        head = self.head()
        code, _, err = self.cli("share", "publish", "--yes", home=self.home_b)
        self.assertEqual(code, 1)
        self.assertIn("no reader", err)
        self.assertEqual(self.head(), head)


if __name__ == "__main__":
    unittest.main()
