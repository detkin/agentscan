import json
import os
import subprocess
import unittest
from unittest import mock

from tests.helpers import TempHomeCase
from tests.vault_support import (EXAMPLES, as_home, bare_repo, grant, make_identity, needs_age, needs_git, remote_files,
                                 remote_git)

import access
import agentscan
import audit
import config
import agecrypt
import jsonio
import paths
import readers
import schema
import store
from vault import layout, open_vault
from vault.base import Conflict
from vault import git as git_mod
from vault.git import GitVault


def count_pushes(vault):
    """Record every git call the vault makes; returns the list of argument tuples."""
    calls = []
    original = vault._git

    def recording(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    vault._git = recording
    return calls


@needs_git
class GitVaultCase(TempHomeCase):
    def setUp(self):
        TempHomeCase.setUp(self)
        self.remote = bare_repo(self.tmp)
        self.home_a = self.data
        self.home_b = os.path.join(self.tmp, "data-b")

    def user(self, home, email, name, teams=("platform",)):
        """Create a user in their own data root and return (config, vault), synced."""
        with as_home(home):
            cfg = make_identity(email, name, teams)
            cfg["vault"] = {"type": "git", "url": self.remote}
            config.save(cfg)
            vault = open_vault(cfg)
            vault.sync()
            return cfg, vault

    def init_vault(self, vault):
        """What `vault init` writes, reduced to the files these tests need."""
        vault.write(layout.MANIFEST, jsonio.dumps_json(EXAMPLES["manifest"]).encode("utf-8"))
        readers.save(vault, readers.empty())
        vault.write(layout.GITATTRIBUTES, (layout.GITATTRIBUTES_LINE + "\n").encode("utf-8"))
        vault.commit("chore: initialize vault", [layout.MANIFEST, layout.READERS, layout.GITATTRIBUTES])


class GitVaultTest(GitVaultCase):
    def test_clone_lives_in_the_cache_and_is_locked(self):
        cfg, vault = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.assertIsInstance(vault, GitVault)
        with as_home(self.home_a):
            self.assertEqual(os.path.dirname(vault.root), paths.cache())
        self.assertRegex(os.path.basename(vault.root), "^vault-[0-9a-f]{12}$")
        self.assertTrue(os.path.isdir(os.path.join(vault.root, ".git")))
        self.assertTrue(os.path.isfile(vault.root + ".lock"))
        self.assertEqual(vault.actor(), "ann.lee@example.com")

    def test_first_commit_on_an_empty_remote_creates_main(self):
        cfg, vault = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.assertEqual(remote_git(self.remote, "for-each-ref").strip(), "")
        self.init_vault(vault)
        self.assertEqual(remote_git(self.remote, "for-each-ref", "--format=%(refname)").split(),
                         ["refs/heads/main"])
        self.assertEqual(remote_files(self.remote), [".gitattributes", "agentscan.json", "readers.json"])
        author = remote_git(self.remote, "log", "-1", "--format=%an <%ae>", "main").strip()
        self.assertEqual(author, "Ann Lee <ann.lee@example.com>")
        vault.sync()
        vault.commit("nothing to do", [layout.MANIFEST])
        self.assertEqual(remote_git(self.remote, "rev-list", "--count", "main").strip(), "1")

    def test_commit_adds_only_the_given_paths(self):
        cfg, vault = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault)
        vault.write("people/ann-lee-example-com/status.json", b"{}\n")
        vault.write("people/ann-lee-example-com/stray.txt", b"not committed\n")
        vault.commit("one file", ["people/ann-lee-example-com/status.json"])
        self.assertNotIn("people/ann-lee-example-com/stray.txt", remote_files(self.remote))
        self.assertIn("people/ann-lee-example-com/status.json", remote_files(self.remote))
        vault.remove("people/ann-lee-example-com/status.json")
        vault.commit("remove it", ["people/ann-lee-example-com/status.json"])
        self.assertNotIn("people/ann-lee-example-com/status.json", remote_files(self.remote))

    def test_second_user_joins_and_both_publish_without_conflict(self):
        cfg_a, vault_a = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault_a)
        cfg_b, vault_b = self.user(self.home_b, "bo.kim@example.com", "Bo Kim")
        self.assertTrue(vault_b.exists(layout.MANIFEST))
        self.assertNotEqual(vault_a.root, vault_b.root)

        with as_home(self.home_a):
            vault_a.sync()
            rel_a = store.write_status(vault_a, cfg_a, ["2026-11"])
            vault_a.commit("publish ann", [rel_a])
        with as_home(self.home_b):
            vault_b.sync()
            rel_b = store.write_status(vault_b, cfg_b, ["2026-11"])
            vault_b.commit("publish bo", [rel_b])
        self.assertEqual(rel_a, "people/ann-lee-example-com/status.json")
        self.assertEqual(rel_b, "people/bo-kim-example-com/status.json")
        files = remote_files(self.remote)
        self.assertIn(rel_a, files)
        self.assertIn(rel_b, files)
        vault_a.sync()
        self.assertEqual(vault_a.list(layout.PEOPLE_DIR), ["ann-lee-example-com", "bo-kim-example-com"])
        authors = remote_git(self.remote, "log", "--format=%ae", "main").split()
        self.assertEqual(authors[:2], ["bo.kim@example.com", "ann.lee@example.com"])

    def test_rejected_push_succeeds_after_a_rebase(self):
        cfg_a, vault_a = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault_a)
        cfg_b, vault_b = self.user(self.home_b, "bo.kim@example.com", "Bo Kim")

        # Both have the same starting point. Ann publishes first; Bo does not sync before publishing.
        with as_home(self.home_a):
            rel_a = store.write_status(vault_a, cfg_a, ["2026-11"])
            vault_a.commit("publish ann", [rel_a])
        with as_home(self.home_b):
            rel_b = store.write_status(vault_b, cfg_b, ["2026-10"])
            calls = count_pushes(vault_b)
            vault_b.commit("publish bo", [rel_b])
        self.assertEqual(len([c for c in calls if c[0] == "push"]), 2, "expected a rejected push and a retry")
        self.assertTrue(any("rebase" in c for c in calls))
        files = remote_files(self.remote)
        self.assertIn(rel_a, files)
        self.assertIn(rel_b, files)
        self.assertTrue(vault_b.exists(rel_a))
        subjects = remote_git(self.remote, "log", "--format=%s", "main").splitlines()
        self.assertEqual(subjects, ["publish bo", "publish ann", "chore: initialize vault"])

    def test_two_clones_appending_to_the_same_audit_month_merge(self):
        cfg_a, vault_a = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault_a)
        with as_home(self.home_a):
            first = audit.append(vault_a, "vault.init", "Example Org", ts="2026-11-01T09:00:00Z")
            vault_a.commit("audit", [first])
        cfg_b, vault_b = self.user(self.home_b, "bo.kim@example.com", "Bo Kim")

        with as_home(self.home_a):
            rel = audit.append(vault_a, "share.publish", "ann-lee-example-com", {"files": 1},
                               ts="2026-11-28T10:00:00Z")
            vault_a.commit("publish ann", [rel, store.write_status(vault_a, cfg_a, ["2026-11"])])
        with as_home(self.home_b):
            rel_b = audit.append(vault_b, "share.publish", "bo-kim-example-com", {"files": 2},
                                 ts="2026-11-28T10:00:05Z")
            self.assertEqual(rel, rel_b)
            calls = count_pushes(vault_b)
            vault_b.commit("publish bo", [rel_b, store.write_status(vault_b, cfg_b, ["2026-11"])])
        self.assertEqual(len([c for c in calls if c[0] == "push"]), 2)

        text = remote_git(self.remote, "show", "main:" + rel)
        self.assertNotIn("<<<<<<<", text)
        events = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(len(events), 3)
        self.assertEqual(sorted(e["target"] for e in events),
                         ["Example Org", "ann-lee-example-com", "bo-kim-example-com"])
        for event in events:
            self.assertEqual(schema.validate(event, schema.load("audit")), [])
        vault_a.sync()
        self.assertEqual(len(audit.read(vault_a, "2026-11")), 3)

    def test_same_file_changed_by_two_people_is_a_conflict_and_leaves_a_clean_clone(self):
        cfg_a, vault_a = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault_a)
        cfg_b, vault_b = self.user(self.home_b, "bo.kim@example.com", "Bo Kim")
        key = "age1" + "q" * 58
        readers.save(vault_a, readers.upsert(readers.empty(), "Rae", "rae@example.com", key, ["all"]))
        vault_a.commit("add rae", [layout.READERS])
        readers.save(vault_b, readers.upsert(readers.empty(), "Tom", "tom@example.com", key, ["all"]))
        with self.assertRaises(Conflict):
            vault_b.commit("add tom", [layout.READERS])
        self.assertTrue(issubclass(Conflict, agentscan.UserError))
        self.assertEqual([r["email"] for r in readers.load(vault_b)["readers"]], ["rae@example.com"])
        vault_b.sync()
        readers.save(vault_b, readers.upsert(readers.load(vault_b), "Tom", "tom@example.com", key, ["all"]))
        vault_b.commit("add tom", [layout.READERS])
        self.assertEqual(len(json.loads(remote_git(self.remote, "show", "main:readers.json"))["readers"]), 2)

    def test_unreachable_remote_is_a_user_error(self):
        with as_home(self.home_a):
            cfg = make_identity("ann.lee@example.com", "Ann Lee")
            vault = open_vault(cfg, {"type": "git", "url": os.path.join(self.tmp, "no-such-repo.git")})
            with self.assertRaises(agentscan.UserError):
                vault.sync()

    def test_zero_readers_is_an_error_for_a_git_vault(self):
        cfg, vault = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        self.init_vault(vault)
        with as_home(self.home_a):
            with self.assertRaises(agentscan.UserError):
                store.write_person_file(vault, cfg, layout.rel_episodes("2026-11"), b"{}\n")
        self.assertEqual(vault.list(layout.PEOPLE_DIR), [])


@needs_age
class GitVaultRecordsTest(GitVaultCase):
    def test_every_record_kind_round_trips_through_push_pull_and_decrypt(self):
        """Ann publishes one of everything; Rae (a reader) pulls and decrypts; an outsider cannot."""
        home_r = os.path.join(self.tmp, "data-r")
        with as_home(home_r):
            cfg_r, vault_r = self.user(home_r, "rae@example.com", "Rae Diaz", ())
            reader_key = agecrypt.keygen()
            self.init_vault(vault_r)
            vault_r.commit("add reader", grant(vault_r, "Rae Diaz", "rae@example.com", reader_key, "all"))
            access.pin(vault_r, cfg_r)
            config.save(cfg_r)

        def line(kind):
            return (jsonio.canonical_json(EXAMPLES[kind]) + "\n").encode("utf-8")

        def document(kind):
            return jsonio.dumps_json(EXAMPLES[kind]).encode("utf-8")

        person_files = {layout.rel_coverage("2026-11"): ("coverage", line("coverage")),
                        layout.rel_episodes("2026-11"): ("episode", line("episode")),
                        layout.rel_summary("2026-11"): ("summary", document("summary")),
                        layout.REL_INVENTORY: ("inventory", document("inventory"))}
        with as_home(self.home_a):
            cfg_a, vault_a = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
            access.pin(vault_a, cfg_a)
            config.save(cfg_a)
            written = [store.write_person_file(vault_a, cfg_a, rel, body)
                       for rel, (_, body) in sorted(person_files.items())]
            written.append(store.write_status(vault_a, cfg_a, ["2026-11"], EXAMPLES["status"]["last_published"]))
            written.append(audit.append(vault_a, "share.publish", config.person(cfg_a), {"files": 4}))
            vault_a.commit("feat: publish 2026-11", written)
        self.assertTrue(all(rel.startswith("people/ann-lee-example-com/") for rel in written[:-1]))

        shared = {layout.report_json("2026-11-monthly"): ("report", document("report")),
                  layout.facts(): ("fact", line("fact")),
                  layout.trends("2026-11"): ("trend", line("trend"))}
        with as_home(home_r):
            vault_r.sync()
            wrote = [store.write_shared_record(vault_r, cfg_r, rel, body) for rel, (_, body) in sorted(shared.items())]
            wrote.append(store.write_shared_record(vault_r, cfg_r, layout.report_md("2026-11-monthly"), b"# November\n"))
            vault_r.commit("feat: save report", wrote)

        # A fresh clone, as the reader: every file is there, encrypted at rest, and opens with the reader key.
        home_fresh = os.path.join(self.tmp, "data-fresh")
        with as_home(home_fresh):
            cfg_f, vault_f = self.user(home_fresh, "rae@example.com", "Rae Diaz", ())
            identity = os.path.join(home_r, "keys", "reader.key")
            outsider = os.path.join(self.tmp, "outsider.key")
            agecrypt.keygen(outsider)
            checked = set()
            for rel_under, (kind, body) in person_files.items():
                rel = layout.person_file("ann-lee-example-com", rel_under)
                self.assertTrue(rel.endswith(".age"))
                self.assertNotEqual(vault_f.read(rel), body)
                plain = store.read_decrypted(vault_f, rel, identity)
                self.assertEqual(plain, body)
                schema.check(json.loads(plain.decode("utf-8").splitlines()[0] if rel_under.endswith(".jsonl")
                                        else plain.decode("utf-8")), kind)
                with self.assertRaises(agecrypt.CryptError):
                    store.read_decrypted(vault_f, rel, outsider)
                checked.add(kind)
            for rel, (kind, body) in shared.items():
                plain = store.read_decrypted(vault_f, rel, identity)
                self.assertEqual(plain, body)
                schema.check(json.loads(plain.decode("utf-8").splitlines()[0] if ".jsonl" in rel
                                        else plain.decode("utf-8")), kind)
                with self.assertRaises(agecrypt.CryptError):
                    store.read_decrypted(vault_f, rel, outsider)
                checked.add(kind)
            self.assertEqual(store.read_decrypted(vault_f, layout.report_md("2026-11-monthly"), identity),
                             b"# November\n")
            for kind, rel in (("status", layout.status("ann-lee-example-com")), ("manifest", layout.MANIFEST),
                              ("readers", layout.READERS), ("scopes", layout.SCOPES),
                              ("holders", layout.scope_holders("all", 1))):
                schema.check(json.loads(vault_f.read(rel).decode("utf-8")), kind)
                checked.add(kind)
            for event in audit.read(vault_f, layout.month_of(jsonio.now_iso())):
                schema.check(event, "audit")
                checked.add("audit")
            self.assertEqual(sorted(checked), schema.names())


if __name__ == "__main__":
    unittest.main()


@needs_git
class DefaultBranchTest(GitVaultCase):
    """A remote created with another default branch (`master`): agentscan pushes `main`, so the remote's
    HEAD names a branch that does not exist and a plain clone checks out nothing."""

    def setUp(self):
        GitVaultCase.setUp(self)
        self.remote = os.path.join(self.tmp, "master.git")
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=master", self.remote], check=True)
        self.git = ("--type", "git", "--url", self.remote)

    def test_vault_init_says_what_to_do_and_vault_join_works_anyway(self):
        self.assertEqual(self.cli("config", "set", "--email", "ann.lee@example.com", "--name", "Ann Lee")[0], 0)
        code, out, err = self.cli("vault", "init", "--org", "Example Org", "--json", *self.git)
        self.assertEqual(code, 0, err)
        problem = json.loads(out)["default_branch_problem"]
        self.assertIn("default branch (its HEAD)", problem)
        self.assertIn("git --git-dir %s symbolic-ref HEAD refs/heads/main" % self.remote, problem)
        self.assertIn("set the repository's default branch to `main`", problem)
        self.assertIn("agentscan does not change it for you", problem)
        code, out, _ = self.cli("vault", "init", "--org", "Example Org", *self.git)
        self.assertNotIn("default branch", out)                  # said once, after the first push
        # agentscan left the remote's HEAD alone.
        self.assertEqual(remote_git(self.remote, "symbolic-ref", "HEAD").strip(), "refs/heads/master")
        self.assertEqual(remote_git(self.remote, "for-each-ref", "--format=%(refname)").split(), ["refs/heads/main"])
        # A second person's first clone lands on `main` and sees the vault.
        self.assertEqual(self.cli("config", "set", "--email", "bo.kim@example.com", "--name", "Bo Kim",
                                  home=self.home_b)[0], 0)
        code, out, err = self.cli("vault", "join", "--json", *self.git, home=self.home_b)
        self.assertEqual(code, 0, err)
        joined = json.loads(out)
        self.assertEqual(joined["org"], "Example Org")
        self.assertTrue(os.path.isfile(os.path.join(joined["vault"]["root"], "agentscan.json")))
        roster = json.loads(remote_git(self.remote, "show", "main:agentscan.json"))["roster"]
        self.assertEqual([r["email"] for r in roster], ["ann.lee@example.com", "bo.kim@example.com"])

    def test_a_remote_whose_head_resolves_gets_no_note(self):
        plain = bare_repo(self.tmp, "plain.git")
        subprocess.run(["git", "--git-dir", plain, "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        self.assertEqual(self.cli("config", "set", "--email", "ann.lee@example.com", "--name", "Ann Lee")[0], 0)
        code, out, err = self.cli("vault", "init", "--org", "Example Org", "--json", "--type", "git", "--url", plain)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["default_branch_problem"], "")


@needs_git
class TimeoutTest(GitVaultCase):
    """A caller that must not hang (the session-start hook) gives each git call a few seconds."""

    def test_a_vault_with_a_timeout_does_not_queue_behind_another_command(self):
        import fcntl  # noqa: PLC0415
        _cfg, vault = self.user(self.home_a, "ann.lee@example.com", "Ann Lee")
        with as_home(self.home_a):
            with open(vault.lock_path, "w") as other:
                fcntl.flock(other, fcntl.LOCK_EX)
                vault.timeout = 0.3
                with self.assertRaises(agentscan.UserError) as caught:
                    vault.sync()
                self.assertIn("in use by another agentscan command", str(caught.exception))
                fcntl.flock(other, fcntl.LOCK_UN)
            vault.sync()                                         # and works once the other command is done

    def test_a_clone_that_fails_leaves_no_half_made_working_copy(self):
        with as_home(self.home_a):
            cfg = make_identity("ann.lee@example.com", "Ann Lee")
            vault = open_vault(cfg, {"type": "git", "url": os.path.join(self.tmp, "nowhere.git")})
            with self.assertRaises(agentscan.UserError):
                vault.sync()
            self.assertFalse(os.path.exists(vault.root))
            self.assertEqual([n for n in os.listdir(os.path.dirname(vault.root)) if "cloning" in n], [])


# A machine with no git identity of its own (a CI runner) still commits: the vault's identity comes
# from agentscan's config, as it does for every real caller.
IDENTITY = {"identity": {"email": "ann@example.com", "name": "Ann"}}


@needs_git
class PartialCloneTest(TempHomeCase):

    def test_a_clone_fetches_only_the_files_it_checks_out(self):
        remote = bare_repo(self.tmp)
        # GitHub and GitLab serve partial clones; a bare repository needs it switched on.
        subprocess.run(["git", "-C", remote, "config", "uploadpack.allowFilter", "true"], check=True)
        writer = GitVault("file://" + remote, IDENTITY)
        writer.sync()
        for n in range(3):
            writer.write("people/x/episodes/2026-11.jsonl.age", os.urandom(4096) + bytes([n]))
            writer.commit("v%d" % n, ["people/x/episodes/2026-11.jsonl.age"])
        reader = GitVault("file://" + remote + "/")
        reader.sync()
        filtered = subprocess.run(["git", "-C", reader.root, "config", "remote.origin.partialclonefilter"],
                                  capture_output=True, text=True).stdout.strip()
        self.assertEqual(filtered, "blob:none")
        missing = subprocess.run(["git", "-C", reader.root, "rev-list", "--objects", "--all", "--missing=print"],
                                 capture_output=True, text=True).stdout
        self.assertEqual(len([line for line in missing.splitlines() if line.startswith("?")]), 2)
        self.assertEqual(len(reader.read("people/x/episodes/2026-11.jsonl.age")), 4097)


@needs_git
class PushRaceTest(TempHomeCase):
    """Many people publish to one branch: a push that loses the race rebases and tries again."""

    def test_a_push_that_keeps_losing_the_race_still_lands(self):
        remote = bare_repo(self.tmp)
        mine, theirs = GitVault("file://" + remote, IDENTITY), GitVault("file://" + remote + "/", IDENTITY)
        mine.sync()
        theirs.sync()
        theirs.write("people/b/status.json", b"{}")
        theirs.commit("b", ["people/b/status.json"])
        mine.sync()
        races = {"left": 3}
        real = mine._git

        def racing(*args, **kwargs):
            if args[:1] == ("push",) and races["left"]:
                races["left"] -= 1
                theirs.write("people/b/n.json", str(races["left"]).encode())
                theirs.commit("b again", ["people/b/n.json"])
            return real(*args, **kwargs)

        mine._git = racing
        with mock.patch.object(git_mod, "_backoff", return_value=0):
            mine.write("people/a/status.json", b"{}")
            mine.commit("a", ["people/a/status.json"])
        self.assertEqual(races["left"], 0)
        log = subprocess.run(["git", "--git-dir", remote, "log", "main", "--format=%s"], capture_output=True, text=True).stdout
        self.assertEqual(log.splitlines()[0], "a")

    def test_an_unreachable_remote_is_not_retried_forever(self):
        self.assertTrue(git_mod._rejected(" ! [rejected]        HEAD -> main (fetch first)"))
        self.assertFalse(git_mod._rejected("fatal: Could not read from remote repository."))
        for attempt in range(1, git_mod.PUSH_ATTEMPTS):
            self.assertLessEqual(git_mod._backoff(attempt), git_mod.BACKOFF_CAP)


@needs_age
@needs_git
class CompactTest(GitVaultCase):
    """The owner replaces the history with one commit; other clones notice and clone again."""

    def run_ok(self, home, *argv):
        code, out, err = self.cli(*(argv + ("--json",)), home=home)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def owner(self):
        ann = self.home_a
        self.run_ok(ann, "config", "set", "--email", "ann@example.com", "--name", "Ann")
        self.run_ok(ann, "vault", "init", "--type", "git", "--url", self.remote, "--org", "acme")
        key = self.run_ok(ann, "readers", "keygen")["public_key"]
        self.run_ok(ann, "readers", "add", "--name", "Ann", "--email", "ann@example.com", "--key", key,
                    "--scope", "all")
        return ann

    def test_compact_keeps_every_current_file_and_other_clones_recover(self):
        ann = self.owner()
        with as_home(ann):
            vault = open_vault(config.load())
            for n in range(3):
                vault.write("people/ann/episodes/2026-11.jsonl.age", os.urandom(512) + bytes([n]))
                vault.commit("v%d" % n, ["people/ann/episodes/2026-11.jsonl.age"])
        bo = self.home_b
        self.run_ok(bo, "config", "set", "--email", "bo@example.com", "--name", "Bo")
        self.run_ok(bo, "vault", "join", "--type", "git", "--url", self.remote)
        before = sorted(remote_files(self.remote))
        result = self.run_ok(ann, "vault", "compact")
        self.assertGreater(result["commits_before"], 3)
        self.assertEqual(result["commits_after"], 1)
        self.assertEqual(sorted(remote_files(self.remote)), before)
        log = subprocess.run(["git", "--git-dir", self.remote, "log", "main", "--format=%s"],
                             capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(log, ["chore: compact vault history"])
        with as_home(bo):
            other = open_vault(config.load())
            other.sync()          # unrelated history now: Bo's clone replaces itself
            other.write("people/bo/status.json", b"{}")
            other.commit("bo", ["people/bo/status.json"])
        self.assertIn("people/bo/status.json", remote_files(self.remote))

    def test_only_the_holder_of_the_all_key_can_compact(self):
        self.owner()
        bo = self.home_b
        self.run_ok(bo, "config", "set", "--email", "bo@example.com", "--name", "Bo")
        self.run_ok(bo, "vault", "join", "--type", "git", "--url", self.remote)
        code, _out, err = self.cli("vault", "compact", "--json", home=bo)
        self.assertEqual(code, 1)
        self.assertIn("current `all` key", err)
