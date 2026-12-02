"""Scope keys end to end, through the CLI against a git vault: adding a reader works at once and asks
nothing of anyone, only a holder can grant, removal rotates, and what a person is told and when.

Rae owns the vault and reads `all`. Bo (team platform) and Cy (team web) publish. Everyone else in a
test is added on the way. Each person has a data root of their own; the vault is a local bare repository.
"""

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
from vault import layout, open_vault

BO = "bo-kim-example-com"
CY = "cy-ng-example-com"
SHARED = ["coverage/2026-10.jsonl", "coverage/2026-11.jsonl", "episodes/2026-10.jsonl", "episodes/2026-11.jsonl",
          "inventory.json", "summaries/2026-10.json", "summaries/2026-11.json"]
REPORT = {"schema_version": 1, "title": "November team report", "focus": "",
          "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-30T23:59:59Z", "people": [BO, CY],
          "coverage": {"published": [BO, CY], "missing": [], "unreadable": []},
          "totals": {"episodes": 6}, "sections": {"covered": "Two people published."}}


def encrypted(person, rels=SHARED):
    return ["people/%s/%s.age" % (person, rel) for rel in rels]


@needs_git
@needs_age
class ScopeKeyCase(support.ShareCase):
    def setUp(self):
        support.ShareCase.setUp(self)
        self.remote = bare_repo(self.tmp)
        self.git_args = ["--type", "git", "--url", self.remote]
        self.homes = {"rae": self.data}
        self.keys = {}
        self.set_identity(self.home("rae"), "rae@example.com", "Rae Diaz")
        self.keys["rae"] = self.run_json("readers", "keygen", home=self.home("rae"))["public_key"]
        self.run_json("vault", "init", "--org", "Example Org", *self.git_args, home=self.home("rae"))
        self.add_reader("rae", "Rae Diaz", "all", by="rae")
        self.join("bo", "bo.kim@example.com", "Bo Kim", "platform")
        self.join("cy", "cy.ng@example.com", "Cy Ng", "web")
        for who in ("bo", "cy"):
            self.publish(who)

    # --- people ---

    def home(self, who):
        return self.homes.setdefault(who, os.path.join(self.tmp, "data-" + who))

    def key_path(self, who):
        return os.path.join(self.home(who), "keys", "reader.key")

    def person(self, who, name, *teams):
        """Someone new: an identity, a reader key and a place on the roster."""
        self.set_identity(self.home(who), "%s@example.com" % who, name, *teams)
        self.keys[who] = self.run_json("readers", "keygen", home=self.home(who))["public_key"]
        self.run_json("vault", "join", *self.git_args, home=self.home(who))

    def join(self, who, email, name, team):
        self.set_identity(self.home(who), email, name, team)
        self.run_json("vault", "join", *self.git_args, home=self.home(who))
        with as_home(self.home(who)):
            support.write_local()
            share.build()

    def add_reader(self, who, name, scope, by="rae"):
        return self.run_json("readers", "add", "--name", name, "--email", "%s@example.com" % who, "--key",
                             self.keys[who], "--scope", scope, home=self.home(by))

    def publish(self, who):
        return self.run_json("share", "publish", "--yes", home=self.home(who))

    def rebuild(self, who, **inputs):
        with as_home(self.home(who)):
            support.write_local(**inputs)
            share.build()

    def notice(self, who):
        code, out, err = self.cli("auto", "notice", home=self.home(who))
        self.assertEqual((code, err), (0, ""))
        return out

    def states(self, who):
        return dict((p["person"], p["state"]) for p in self.run_json("sync", home=self.home(who))["people"])

    def ring(self, who, sync=True):
        """The scope keys `who` unwraps from their own copy of the vault. With sync=False the copy is
        left as it was: what a reader who was removed could have kept."""
        with as_home(self.home(who)):
            vault = open_vault(config.load())
            if sync:
                vault.sync()
            return scopekeys.Keyring(vault)

    # --- the remote ---

    def head(self):
        return remote_git(self.remote, "rev-parse", "main").strip()

    def commits(self):
        return int(remote_git(self.remote, "rev-list", "--count", "main").strip())

    def head_files(self):
        return sorted(remote_git(self.remote, "show", "--name-only", "--format=", "main").split())

    def blob(self, rel, commit="main"):
        return subprocess.run(["git", "--git-dir", self.remote, "show", "%s:%s" % (commit, rel)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout

    def people_blobs(self, commit="main"):
        names = remote_git(self.remote, "ls-tree", "-r", "--name-only", commit).split()
        return dict((name, self.blob(name, commit)) for name in names if name.startswith("people/"))

    def audit_file(self):
        return ".agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7]

    def push_by_hand(self, name, email, edit):
        """Someone with push access edits the vault without the tool: clone, `edit(folder)`, commit, push."""
        work = os.path.join(self.tmp, "hand-%d" % self.commits())
        subprocess.run(["git", "clone", "-q", "-b", "main", self.remote, work], check=True)
        edit(work)
        subprocess.run(["git", "add", "-A"], cwd=work, check=True)
        subprocess.run(["git", "-c", "user.name=" + name, "-c", "user.email=" + email, "commit", "-q", "-m",
                        "chore: tidy up"], cwd=work, check=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=work, check=True)

    def opens(self, ring, blobs):
        """{name: True when the ring decrypts it} for a dict of encrypted blobs."""
        found = {}
        for name, data in blobs.items():
            if name.endswith(".age"):
                try:
                    ring.decrypt(data)
                    found[name] = True
                except agecrypt.CryptError:
                    found[name] = False
        return found

    def shared_records(self):
        """Rae saves a report, a fact and a trend."""
        folder = os.path.join(self.tmp, "draft")
        os.makedirs(folder, exist_ok=True)
        jsonio.write_json(os.path.join(folder, "report.json"), REPORT)
        with open(os.path.join(folder, "report.md"), "w", encoding="utf-8") as handle:
            handle.write("# November team report\n\nBo ran tests in most sessions.\n")
        self.run_json("sync", home=self.home("rae"))
        saved = self.run_json("report", "save", "--dir", folder, home=self.home("rae"))
        self.run_json("memory", "add", "--subject-type", "org", "--fact", "Ships on Thursdays.",
                      home=self.home("rae"))
        self.run_json("trends", "add", "--title", "More test runs", "--description", "Up month over month.",
                      "--category", "habits", "--confidence", "0.6", "--period-start", "2026-10-01T00:00:00Z",
                      "--period-end", "2026-11-30T23:59:59Z", home=self.home("rae"))
        return saved["id"]


class AddingAReaderTest(ScopeKeyCase):
    def test_a_new_reader_opens_everything_at_once_and_nobody_does_anything(self):
        report_id = self.shared_records()
        self.person("sam", "Sam Roe")
        self.assertEqual([self.states("sam")[p] for p in (BO, CY)], ["unreadable", "unreadable"])
        before, count = self.people_blobs(), self.commits()

        added = self.add_reader("sam", "Sam Roe", "all")
        self.assertEqual((added["granted"], added["created"]), (["all"], []))
        # One commit: a wrapped key, the sealed holder list, the readers entry and the audit line.
        self.assertEqual(self.commits(), count + 1)
        self.assertEqual(self.head_files(), sorted([self.audit_file(), "keys/all/1/holders.json",
                                                    "keys/all/1/sam-example-com.age", "readers.json"]))
        self.assertEqual(self.people_blobs(), before)                    # nothing was re-encrypted

        # Sam reads every person, the old report, the facts and the trends. No person ran anything.
        synced = self.run_json("sync", home=self.home("sam"))
        self.assertEqual((synced["counts"]["published"], synced["counts"]["unreadable"]), (2, 0))
        self.assertEqual(synced["scope_keys"], [{"scope": "all", "generation": 1}])
        self.assertEqual(synced["shared"]["reports"], [report_id])
        self.assertEqual((synced["shared"]["facts"], len(synced["shared"]["trends"])), ("ok", 1))
        shown = self.run_json("report", "show", report_id, home=self.home("sam"))
        self.assertIn("Bo ran tests", shown["markdown"])
        self.assertEqual([f["fact"] for f in self.run_json("memory", "list", home=self.home("sam"))["facts"]],
                         ["Ships on Thursdays."])
        self.assertEqual([t["title"] for t in self.run_json("trends", "list", home=self.home("sam"))["trends"]],
                         ["More test runs"])
        usage = self.run_json("query", "usage", home=self.home("sam"))
        self.assertEqual(usage["scope"]["published"], [BO, CY])
        self.assertEqual(self.commits(), count + 1)

        # A reader Sam adds in turn works the same way: any holder can pass the key on.
        self.person("mia", "Mia Wu")
        self.add_reader("mia", "Mia Wu", "all", by="sam")
        self.assertEqual([self.states("mia")[p] for p in (BO, CY)], ["published", "published"])

    def test_no_publish_is_blocked_and_each_person_is_told_once(self):
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        head = self.head()
        # Bo publishes next: not blocked, nothing to send, and the result names the new reader.
        result = self.publish("bo")
        self.assertEqual((result["committed"], result["reencrypted_all"]), (False, False))
        self.assertEqual([(e["kind"], e["email"], e["scopes"]) for e in result["reader_changes"]],
                         [("added", "sam@example.com", ["all"])])
        self.assertEqual(self.head(), head)
        # The same news waits for his next session start, once.
        line = self.notice("bo")
        self.assertEqual(len(line.splitlines()), 1)
        self.assertIn("Sam Roe <sam@example.com> was added as a reader (all) and can open what you publish, "
                      "including what is already in the vault", line)
        self.assertEqual(self.notice("bo"), "")
        self.assertEqual(self.publish("bo")["reader_changes"], [])

        # Cy looks at `share show` first: it names the reader, once, and her publish goes through too.
        code, out, _ = self.cli("share", "show", home=self.home("cy"))
        self.assertEqual(code, 0)
        self.assertIn("Since you last looked:", out)
        self.assertIn("Sam Roe <sam@example.com> was added as a reader", out)
        self.assertIn("Sam Roe <sam@example.com>, who reads everyone in the vault", out)
        shown = self.run_json("share", "show", home=self.home("cy"))
        self.assertEqual((shown["reader_changes"], shown["pin"]), ([], "match"))
        self.assertEqual(self.notice("cy"), "")
        self.rebuild("cy", episodes=support.DEFAULT_EPISODES[:2])
        self.assertTrue(self.publish("cy")["committed"])
        self.assertTrue(all(self.opens(self.ring("sam"), self.people_blobs()).values()))

    def test_the_confirm_policy_does_not_block_an_addition_either(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        result = self.publish("bo")
        self.assertTrue(result["committed"])
        self.assertEqual([e["kind"] for e in result["reader_changes"]], ["added"])
        self.assertEqual([self.states("sam")[p] for p in (BO, CY)], ["published", "published"])


class OnlyAHolderCanGrantTest(ScopeKeyCase):
    def test_someone_without_the_key_cannot_grant_it_through_the_cli(self):
        self.person("mal", "Mal Lory")                                   # push access, a reader key, no scope key
        head = self.head()
        for target in ("mal", "friend"):
            code, out, err = self.cli("readers", "add", "--name", "X", "--email", "%s@example.com" % target,
                                      "--key", self.keys["mal"], "--scope", "all", home=self.home("mal"))
            self.assertEqual((code, out), (1, ""))
            self.assertIn("only a current reader of `all` can grant it", err)
        # Nor can he put his own key under a real reader's name.
        code, out, err = self.cli("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com",
                                  "--key", self.keys["mal"], "--scope", "all", home=self.home("mal"))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("already a reader with a different key", err)
        for argv in (["readers", "rotate", "--scope", "all"], ["readers", "remove", "--email", "rae@example.com"],
                     ["readers", "remove", "--email", "rae@example.com", "--no-rotate"]):
            code, _out, err = self.cli(*argv, home=self.home("mal"))
            self.assertEqual(code, 1, argv)
            self.assertIn("only a current reader of `all` can", err)
        self.assertEqual(self.head(), head)
        with as_home(self.home("mal")):
            clone = open_vault(config.load())
            status = subprocess.run(["git", "status", "--porcelain"], cwd=clone.root, stdout=subprocess.PIPE,
                                    check=True)
        self.assertEqual(status.stdout, b"")                             # the refused commands left no edits behind
        # A team reader holds one team and cannot reach `all` from it.
        self.person("tom", "Tom Ito")
        self.add_reader("tom", "Tom Ito", "platform")
        code, _out, err = self.cli("readers", "add", "--name", "Tom Ito", "--email", "tom@example.com", "--key",
                                   self.keys["tom"], "--scope", "all", home=self.home("tom"))
        self.assertEqual(code, 1)
        self.assertIn("only a current reader of `all` can grant it", err)
        # Nor can either of them make a key for a team that has none and take it: that would hand them
        # the team's future publishes.
        for who in ("mal", "tom"):
            for argv in (["readers", "add", "--name", "X", "--email", "%s@example.com" % who, "--key",
                          self.keys[who], "--scope", "web"], ["readers", "add-scope", "--scope", "web"]):
                code, _out, err = self.cli(*argv, home=self.home(who))
                self.assertEqual(code, 1, argv)
                self.assertIn("only a current reader of `all` can create one", err)
        self.assertNotIn("keys/web/1/holders.json", remote_files(self.remote))

    def forge(self, with_key_file):
        """Mal writes himself into readers.json by hand, with or without a made-up key file beside it."""
        def edit(work):
            path = os.path.join(work, "readers.json")
            doc = jsonio.read_json(path)
            doc["readers"].append({"name": "Mal Lory", "email": "mal@example.com", "key": self.keys["mal"],
                                   "scopes": ["all"]})
            doc["readers"].sort(key=lambda r: r["email"])
            jsonio.write_json(path, doc)
            if with_key_file:
                made_up, _secret = agecrypt.generate()
                with open(os.path.join(work, "keys", "all", "1", "mal-example-com.age"), "wb") as handle:
                    handle.write(agecrypt.encrypt(b"AGE-SECRET-KEY-1NOTTHEKEY\n", [self.keys["mal"]]))
                self.assertTrue(made_up)
        self.push_by_hand("Mal Lory", "mal@example.com", edit)

    def test_a_forged_readers_entry_opens_nothing_now_or_after_a_rotation(self):
        self.person("mal", "Mal Lory")
        self.forge(with_key_file=False)
        self.assertEqual([self.states("mal")[p] for p in (BO, CY)], ["unreadable", "unreadable"])
        self.assertEqual(self.ring("mal").held(), [])
        # The tool shows the entry for what it is.
        listed = self.run_json("readers", "list", home=self.home("rae"))
        self.assertEqual(listed["listed_without_key"], [{"email": "mal@example.com", "scope": "all"}])
        self.assertEqual(listed["scopes"][0]["holders"], ["rae@example.com"])
        self.assertEqual(self.run_json("share", "show", home=self.home("bo"))["reader_changes"], [])

        # With a made-up key file as well he looks like a holder from outside, and still opens nothing.
        self.forge(with_key_file=True)
        self.assertEqual(self.ring("mal").held(), [])
        self.assertEqual(len(self.ring("mal").problems), 1)
        self.assertEqual([self.states("mal")[p] for p in (BO, CY)], ["unreadable", "unreadable"])

        # A rotation wraps the new key to the sealed holder list, which he is not on: still nothing.
        rotated = self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))["rotated"]
        self.assertEqual([(r["generation"], r["holders"]) for r in rotated], [(2, ["rae-example-com"])])
        self.assertNotIn("keys/all/2/mal-example-com.age", remote_files(self.remote))
        self.publish("bo")
        self.publish("cy")
        self.assertEqual([self.states("mal")[p] for p in (BO, CY)], ["unreadable", "unreadable"])
        self.assertEqual([self.states("rae")[p] for p in (BO, CY)], ["published", "published"])

    def test_a_forged_holder_list_stops_the_rotation(self):
        self.person("mal", "Mal Lory")

        def edit(work):
            path = os.path.join(work, "keys", "all", "1", "holders.json")
            doc = jsonio.read_json(path)
            doc["holders"].append({"reader": "mal-example-com", "key": self.keys["mal"]})
            jsonio.write_json(path, doc)
        self.push_by_hand("Mal Lory", "mal@example.com", edit)
        head = self.head()
        for argv in (["readers", "rotate", "--scope", "all"],
                     ["readers", "add", "--name", "Sam Roe", "--email", "sam@example.com", "--key",
                      self.keys["mal"], "--scope", "all"]):
            code, _out, err = self.cli(*argv, home=self.home("rae"))
            self.assertEqual(code, 1, argv)
            self.assertIn("does not verify", err)
        self.assertEqual(self.head(), head)
        doctor = json.loads(self.cli("doctor", "--json", home=self.home("rae"))[1])
        check = dict((c["check"], c) for c in doctor["checks"])["scope-keys"]
        self.assertEqual(check["status"], "fail")
        self.assertIn("does not verify", check["detail"])


class TeamScopeTest(ScopeKeyCase):
    def test_a_team_reader_opens_their_team_with_history_and_nobody_else(self):
        # The owner gives the platform team a key before it has a reader of its own.
        made = self.run_json("readers", "add-scope", "--scope", "platform", home=self.home("rae"))
        self.assertEqual(made["created"], [{"scope": "platform", "generation": 1}])
        self.assertEqual(self.run_json("readers", "add-scope", "--scope", "platform", home=self.home("rae"))["existing"],
                         ["platform"])
        first = self.publish("bo")                                       # Bo's files move to `all` + `platform`
        self.assertTrue(first["reencrypted_all"])
        self.assertEqual([s["scope"] for s in first["scopes"]], ["all", "platform"])
        self.assertEqual([e["kind"] for e in first["reader_changes"]], ["created"])
        old = self.head()
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        self.assertTrue(self.publish("bo")["committed"])                 # a later publish: there is history now

        self.person("tom", "Tom Ito")
        before = self.people_blobs()
        self.add_reader("tom", "Tom Ito", "platform")                   # Rae holds platform through `all`
        self.assertEqual(self.people_blobs(), before)
        states = self.states("tom")
        self.assertEqual((states[BO], states[CY]), ("published", "unreadable"))
        ring = self.ring("tom")
        self.assertEqual(ring.held(), [{"scope": "platform", "generation": 1}])
        # History too: what Bo published before Tom was added opens, and nothing of Cy's does.
        opened = self.opens(ring, self.people_blobs(old))
        self.assertEqual(sorted(name for name, ok in opened.items() if ok), sorted(encrypted(BO)))
        self.assertEqual(sorted(name for name, ok in opened.items() if not ok), sorted(encrypted(CY)))
        self.assertEqual(self.publish("bo")["reader_changes"][0]["email"], "tom@example.com")
        self.assertEqual(self.publish("cy")["reader_changes"], [])       # not Cy's reader: nothing to tell her

        # Tom passes platform on himself. Uma reads the same, at once.
        self.person("uma", "Uma Roy")
        self.add_reader("uma", "Uma Roy", "platform", by="tom")
        self.assertEqual([self.states("uma")[p] for p in (BO, CY)], ["published", "unreadable"])

    def test_a_second_team_scope_added_later(self):
        self.person("tom", "Tom Ito")
        self.person("vic", "Vic Ode")
        self.add_reader("tom", "Tom Ito", "platform")
        added = self.add_reader("vic", "Vic Ode", "web")
        self.assertEqual(added["created"], [{"scope": "web", "generation": 1}])
        self.assertEqual([(s["scope"], s["holders"], s["held_through_all"]) for s in added["scopes"]],
                         [("all", ["rae@example.com"], False), ("platform", ["tom@example.com"], True),
                          ("web", ["vic@example.com"], True)])
        # A team's first reader reads a person from that person's next publish, which re-encrypts everything.
        self.assertEqual(self.states("vic")[CY], "unreadable")
        for who in ("bo", "cy"):
            self.assertTrue(self.publish(who)["reencrypted_all"])
        self.assertEqual([self.states("tom")[p] for p in (BO, CY)], ["published", "unreadable"])
        self.assertEqual([self.states("vic")[p] for p in (BO, CY)], ["unreadable", "published"])
        self.assertEqual([self.states("rae")[p] for p in (BO, CY)], ["published", "published"])
        # One reader can hold both teams.
        self.add_reader("tom", "Tom Ito", "web", by="vic")
        self.assertEqual([self.states("tom")[p] for p in (BO, CY)], ["published", "published"])
        listed = self.run_json("readers", "list", home=self.home("rae"))
        self.assertEqual(dict((r["email"], r["scopes"]) for r in listed["readers"])["tom@example.com"],
                         ["platform", "web"])


class RemovingAReaderTest(ScopeKeyCase):
    def test_removal_rotates_old_data_stays_open_and_new_data_is_closed(self):
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        self.assertEqual([self.states("sam")[p] for p in (BO, CY)], ["published", "published"])
        before_removal = self.head()

        removed = self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        self.assertEqual([(r["scope"], r["from_generation"], r["generation"], r["holders"]) for r in removed["rotated"]],
                         [("all", 1, 2, ["rae-example-com"])])
        files = remote_files(self.remote)
        self.assertNotIn("keys/all/1/sam-example-com.age", files)
        self.assertIn("keys/all/1/rae-example-com.age", files)           # Rae keeps the old generation for history
        self.assertIn("keys/all/2/rae-example-com.age", files)
        history = dict(((h["scope"], h["generation"]), h) for h in removed["history"])
        self.assertTrue(history[("all", 1)]["retired"])
        self.assertEqual(history[("all", 2)]["committed_by"], "Rae Diaz <rae@example.com>")

        # Each person's next publish re-encrypts all their files to the new generation.
        for who, person in (("bo", BO), ("cy", CY)):
            result = self.publish(who)
            self.assertTrue(result["committed"] and result["reencrypted_all"])
            self.assertEqual(result["written"], encrypted(person))
            self.assertEqual([(s["scope"], s["generation"]) for s in result["scopes"]], [("all", 2)])
            self.assertFalse(self.publish(who)["committed"])

        # Through the tool Sam opens nothing now.
        self.assertEqual([self.states("sam")[p] for p in (BO, CY)], ["unreadable", "unreadable"])
        # Sam kept his key and a copy of the vault from before he was removed. With them he still opens
        # what was published before the rotation, and nothing published after it.
        with as_home(self.home("sam")):
            kept = open_vault(config.load())
            subprocess.run(["git", "reset", "-q", "--hard", before_removal], cwd=kept.root, check=True)
        kept_ring = self.ring("sam", sync=False)
        self.assertEqual(kept_ring.held(), [{"scope": "all", "generation": 1}])
        old, new = self.opens(kept_ring, self.people_blobs(before_removal)), self.opens(kept_ring, self.people_blobs())
        self.assertEqual(sorted(old), sorted(encrypted(BO) + encrypted(CY)))
        self.assertTrue(all(old.values()))
        self.assertEqual(sorted(new), sorted(encrypted(BO) + encrypted(CY)))
        self.assertFalse(any(new.values()))
        # Rae reads both generations: what is there now, and what the history holds.
        rae_ring = self.ring("rae")
        self.assertEqual(rae_ring.held(), [{"scope": "all", "generation": 1}, {"scope": "all", "generation": 2}])
        self.assertTrue(all(self.opens(rae_ring, self.people_blobs(before_removal)).values()))
        self.assertTrue(all(self.opens(rae_ring, self.people_blobs()).values()))
        self.assertEqual([self.states("rae")[p] for p in (BO, CY)], ["published", "published"])

    def test_under_notify_people_keep_publishing_and_get_one_notice_naming_who_rotated(self):
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        self.publish("bo")
        self.notice("bo")                                                # Bo has heard about Sam
        self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        result = self.publish("bo")
        self.assertTrue(result["committed"] and result["reencrypted_all"])
        rotation = result["reader_changes"][0]
        self.assertEqual((rotation["kind"], rotation["scope"], rotation["from_generation"], rotation["generation"]),
                         ("rotated", "all", 1, 2))
        self.assertEqual((rotation["by"], rotation["by_source"]), ("Rae Diaz <rae@example.com>", "git author"))
        self.assertEqual(rotation["holders"], ["Rae Diaz <rae@example.com>"])
        self.assertRegex(rotation["at"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        line = self.notice("bo")
        self.assertEqual(len(line.splitlines()), 1)
        self.assertIn("the key of scope `all` was rotated from generation 1 to 2 by Rae Diaz <rae@example.com> on "
                      + rotation["at"], line)
        self.assertIn("the new key is held by Rae Diaz <rae@example.com>", line)
        self.assertIn("Sam Roe <sam@example.com> is no longer a reader of your files", line)
        self.assertEqual(self.notice("bo"), "")
        self.assertEqual(self.publish("bo")["reader_changes"], [])

    def test_under_confirm_people_are_blocked_until_they_confirm(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.publish("bo")                                               # Bo's tool learns the policy
        self.run_json("readers", "rotate", "--scope", "all", home=self.home("rae"))
        head = self.head()
        for _ in range(2):
            code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home("bo"))
            self.assertEqual((code, out), (2, ""))
            self.assertIn("rotated from generation 1 to 2 by Rae Diaz <rae@example.com>", err)
        self.assertEqual(self.head(), head)
        status = self.run_json("vault", "status", home=self.home("bo"))
        self.assertEqual((status["pin"], status["pin_matches"]), ("blocked", False))
        code, out, _ = self.cli("doctor", "--json", home=self.home("bo"))
        self.assertEqual(code, 1)
        self.assertEqual(dict((c["check"], c["status"]) for c in json.loads(out)["checks"])["readers-pin"], "fail")
        confirmed = self.run_json("readers", "confirm", home=self.home("bo"))
        self.assertEqual([c["kind"] for c in confirmed["confirmed_changes"]], ["rotated"])
        result = self.publish("bo")
        self.assertTrue(result["committed"] and result["reencrypted_all"])

    def test_no_rotate_keeps_the_generation(self):
        self.person("sam", "Sam Roe")
        self.add_reader("sam", "Sam Roe", "all")
        code, out, _ = self.cli("readers", "remove", "--email", "sam@example.com", "--no-rotate",
                                home=self.home("rae"))
        self.assertEqual(code, 0)
        self.assertIn("no key was rotated", out)
        self.assertIn("can read what is published from now on too", out)
        files = remote_files(self.remote)
        self.assertNotIn("keys/all/1/sam-example-com.age", files)
        self.assertNotIn("keys/all/2/rae-example-com.age", files)
        result = self.publish("bo")
        self.assertEqual((result["committed"], [s["generation"] for s in result["scopes"]]), (False, [1]))
        self.assertEqual([self.states("sam")[p] for p in (BO, CY)], ["unreadable", "unreadable"])

    def test_removing_a_reader_of_all_rotates_the_team_keys_they_could_open(self):
        self.person("sam", "Sam Roe")
        self.person("tom", "Tom Ito")
        self.add_reader("sam", "Sam Roe", "all")
        self.add_reader("tom", "Tom Ito", "platform", by="sam")
        removed = self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        self.assertEqual([(r["scope"], r["generation"], r["holders"]) for r in removed["rotated"]],
                         [("all", 2, ["rae-example-com"]), ("platform", 2, ["tom-example-com"])])
        self.assertTrue(self.publish("bo")["reencrypted_all"])
        self.assertEqual(self.states("tom")[BO], "published")
        self.assertEqual(self.ring("tom").held(), [{"scope": "platform", "generation": 1},
                                                   {"scope": "platform", "generation": 2}])
        # The last reader of everything leaves: `all` is retired, and the team key goes on.
        gone = self.run_json("readers", "remove", "--email", "rae@example.com", home=self.home("rae"))
        self.assertEqual([(r["scope"], r["retired"]) for r in gone["rotated"]], [("all", True), ("platform", False)])
        result = self.publish("bo")
        self.assertEqual([(s["scope"], s["generation"]) for s in result["scopes"]], [("platform", 3)])
        code, _out, err = self.cli("share", "publish", "--yes", home=self.home("cy"))
        self.assertEqual(code, 1)
        self.assertIn("no reader in the vault covers you", err)


class ReplacedKeyTest(ScopeKeyCase):
    """Someone who can push and is not a reader swaps the `all` public key for one of their own."""

    def replace_key(self, new_generation, fake_holder=True):
        public, _secret = agecrypt.generate()

        def edit(work):
            path = os.path.join(work, "keys", "scopes.json")
            doc = jsonio.read_json(path)
            entry = doc["scopes"][0]
            if new_generation:
                entry["retired"] = "2026-12-01T00:00:00Z"
                doc["scopes"].append({"scope": "all", "generation": 2, "public_key": public,
                                      "created": "2026-12-01T00:00:00Z", "created_by": "rae@example.com"})
                if fake_holder:                                          # anyone can encrypt to Rae's public key
                    folder = os.path.join(work, "keys", "all", "2")
                    os.makedirs(folder)
                    with open(os.path.join(folder, "rae-example-com.age"), "wb") as handle:
                        handle.write(agecrypt.encrypt(b"AGE-SECRET-KEY-1NOTTHEKEY\n", [self.keys["rae"]]))
            else:
                entry["public_key"] = public
            jsonio.write_json(path, doc)
        self.push_by_hand("Mal Lory", "mal@example.com", edit)
        return public

    def test_under_confirm_the_pin_catches_it(self):
        self.run_json("vault", "policy", "--readers-changes", "confirm", home=self.home("rae"))
        self.publish("bo")
        self.replace_key(new_generation=True)
        head = self.head()
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home("bo"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("rotated from generation 1 to 2 by Mal Lory <mal@example.com>", err)
        self.assertEqual(self.head(), head)

    def test_under_notify_it_goes_through_and_the_notice_says_who_and_when(self):
        # This is the documented limit of `notify`: push access to keys/ decides who reads future data.
        # What the tool guarantees is that it is loud, for the person and for the real readers.
        self.replace_key(new_generation=True)
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        result = self.publish("bo")
        self.assertTrue(result["committed"] and result["reencrypted_all"])
        rotation = result["reader_changes"][0]
        self.assertEqual((rotation["kind"], rotation["by"], rotation["by_source"]),
                         ("rotated", "Mal Lory <mal@example.com>", "git author"))
        line = self.notice("bo")
        self.assertIn("the readers of your data changed: the key of scope `all` was rotated from generation 1 to 2 "
                      "by Mal Lory <mal@example.com> on %s (git author)" % rotation["at"], line)
        code, out, _ = self.cli("vault", "status", home=self.home("bo"))
        self.assertIn("all generation 2: created 2026-12-01T00:00:00Z by rae@example.com (commit by Mal Lory "
                      "<mal@example.com>)", out)
        # The real reader finds out at once: her copy of the "new key" does not open, and Bo is unreadable.
        code, out, _ = self.cli("doctor", "--json", home=self.home("rae"))
        self.assertEqual(code, 1)
        check = dict((c["check"], c) for c in json.loads(out)["checks"])["scope-keys"]
        self.assertEqual(check["status"], "fail")
        self.assertIn("your wrapped key does not open: keys/all/2/rae-example-com.age", check["detail"])
        self.assertEqual(self.states("rae")[BO], "unreadable")
        self.assertEqual(self.ring("rae").held(), [{"scope": "all", "generation": 1}])

    def test_a_new_generation_nobody_holds_is_refused_and_doctor_flags_it(self):
        self.replace_key(new_generation=True, fake_holder=False)
        head = self.head()
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        code, _out, err = self.cli("share", "publish", "--yes", home=self.home("bo"))
        self.assertEqual(code, 1)
        self.assertIn("nobody in readers.json holds it", err)
        self.assertEqual(self.head(), head)
        for who in ("rae", "bo"):
            code, out, _ = self.cli("doctor", "--json", home=self.home(who))
            self.assertEqual(code, 1, who)
            check = dict((c["check"], c) for c in json.loads(out)["checks"])["scope-keys"]
            self.assertEqual(check["status"], "fail", who)
            self.assertIn("scope `all` generation 2 has no holder in readers.json", check["detail"])

    def test_a_key_swapped_in_place_is_refused_under_notify_too(self):
        self.replace_key(new_generation=False)
        head = self.head()
        self.rebuild("bo", episodes=support.DEFAULT_EPISODES[:2])
        code, out, err = self.cli("share", "publish", "--yes", "--json", home=self.home("bo"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("changed without a new generation", err)
        self.assertEqual(self.head(), head)


class SecretsStayWrappedTest(ScopeKeyCase):
    def test_no_private_key_is_in_the_vault_tree_or_its_history(self):
        self.shared_records()
        self.person("sam", "Sam Roe")
        self.person("tom", "Tom Ito")
        self.add_reader("sam", "Sam Roe", "all")
        self.add_reader("tom", "Tom Ito", "platform", by="sam")
        self.run_json("readers", "add-scope", "--scope", "web", home=self.home("rae"))
        self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home("rae"))
        self.run_json("readers", "rotate", "--scope", "platform", home=self.home("tom"))
        for who in ("bo", "cy"):
            self.publish(who)
        self.run_json("sync", home=self.home("rae"))

        fresh = os.path.join(self.tmp, "fresh-clone")
        subprocess.run(["git", "clone", "-q", "-b", "main", self.remote, fresh], check=True)
        for folder, dirs, names in os.walk(fresh):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                with open(os.path.join(folder, name), "rb") as handle:
                    self.assertNotIn(b"AGE-SECRET-KEY", handle.read(), os.path.join(folder, name))
        grep = subprocess.run(["git", "grep", "-l", "AGE-SECRET-KEY"], cwd=fresh, stdout=subprocess.PIPE)
        self.assertEqual((grep.returncode, grep.stdout), (1, b""))
        log = subprocess.run(["git", "log", "-p", "--all", "--binary"], cwd=fresh, stdout=subprocess.PIPE,
                             check=True).stdout
        self.assertGreater(len(log), 5000)
        self.assertNotIn(b"AGE-SECRET-KEY", log)
        every = subprocess.run(["git", "rev-list", "--all"], cwd=fresh, stdout=subprocess.PIPE, check=True)
        for commit in every.stdout.decode("ascii").split():
            found = subprocess.run(["git", "grep", "-l", "AGE-SECRET-KEY", commit], cwd=fresh,
                                   stdout=subprocess.PIPE)
            self.assertEqual((found.returncode, found.stdout), (1, b""), commit)
        # The public halves are there in clear, and every wrapped copy is age ciphertext.
        scopes = jsonio.read_json(os.path.join(fresh, "keys", "scopes.json"))
        self.assertEqual(sorted(set(e["scope"] for e in scopes["scopes"])), ["all", "platform", "web"])
        wrapped = [n for n in remote_files(self.remote) if n.startswith("keys/") and n.endswith(".age")]
        self.assertGreater(len(wrapped), 5)
        for name in wrapped:
            with open(os.path.join(fresh, name), "rb") as handle:
                self.assertTrue(handle.read().startswith(b"age-encryption.org/v1"), name)
        # Nor did unwrapping leave a key lying about on any reader's machine.
        for who in ("rae", "sam", "tom"):
            self.assertEqual(sorted(os.listdir(os.path.join(self.home(who), "keys"))), ["reader.key"], who)
            for folder, _dirs, names in os.walk(self.home(who)):
                if os.sep + "keys" in folder or ".git" in folder.split(os.sep):
                    continue
                for name in names:
                    with open(os.path.join(folder, name), "rb") as handle:
                        self.assertNotIn(b"AGE-SECRET-KEY", handle.read(), os.path.join(folder, name))


class LegacyVaultTest(ScopeKeyCase):
    def test_a_vault_from_before_scope_keys_is_converted(self):
        # Rewrite the vault the way the earlier format had it: readers with `scope`, files encrypted to them directly.
        def edit(work):
            jsonio.write_json(os.path.join(work, "readers.json"), {"schema_version": 1, "readers": [
                {"name": "Rae Diaz", "email": "rae@example.com", "key": self.keys["rae"], "scope": "all"}]})
            import shutil  # noqa: PLC0415
            shutil.rmtree(os.path.join(work, "keys"))
            for rel in encrypted(BO):
                with as_home(self.home("bo")):
                    plain = share.read_shared(layout.clear(rel.split("/", 2)[2]))
                with open(os.path.join(work, *rel.split("/")), "wb") as handle:
                    handle.write(agecrypt.encrypt(plain, [self.keys["rae"]]))
        self.push_by_hand("Rae Diaz", "rae@example.com", edit)

        self.assertEqual(self.states("rae")[BO], "published")            # her own key still opens the old files
        code, _out, err = self.cli("share", "publish", "--yes", home=self.home("bo"))
        self.assertEqual(code, 1)
        self.assertIn("readers migrate", err)
        code, out, _ = self.cli("doctor", "--json", home=self.home("rae"))
        self.assertEqual(dict((c["check"], c["status"]) for c in json.loads(out)["checks"])["scope-keys"], "fail")

        done = self.run_json("readers", "migrate", home=self.home("rae"))
        self.assertEqual((done["migrated"], done["created"]), (True, [{"scope": "all", "generation": 1}]))
        self.assertEqual(json.loads(remote_git(self.remote, "show", "main:readers.json"))["readers"][0]["scopes"],
                         ["all"])
        self.assertFalse(self.run_json("readers", "migrate", home=self.home("rae"))["migrated"])
        # In this test the vault had scope keys before it was rewritten, so everyone's pin is stale.
        for who in ("rae", "bo"):
            self.run_json("readers", "confirm", home=self.home(who))
        result = self.publish("bo")
        self.assertTrue(result["committed"] and result["reencrypted_all"])
        self.assertEqual(self.states("rae")[BO], "published")
        self.assertTrue(self.run_json("doctor", home=self.home("rae"))["ok"])


if __name__ == "__main__":
    unittest.main()
