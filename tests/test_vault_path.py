import json
import os
import shutil
import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import EXAMPLES, grant, make_identity, needs_age

import access
import agentscan
import audit
import config
import agecrypt
import grants
import jsonio
import paths
import readers
import schema
import scopekeys
import store
from vault import layout, open_vault
from vault.path import PathVault

EPISODES = (jsonio.canonical_json(EXAMPLES["episode"]) + "\n").encode("utf-8")


class LayoutTest(unittest.TestCase):
    def test_paths_match_the_spec(self):
        p = "ann-lee-example-com"
        self.assertEqual(layout.MANIFEST, "agentscan.json")
        self.assertEqual(layout.READERS, "readers.json")
        self.assertEqual(layout.SCOPES, "keys/scopes.json")
        self.assertEqual(layout.scope_key("all", 2, "rae-example-com"), "keys/all/2/rae-example-com.age")
        self.assertEqual(layout.scope_all_key("platform", 1), "keys/platform/1/_all.age")
        self.assertEqual(layout.scope_holders("platform", 1), "keys/platform/1/holders.json")
        self.assertEqual(layout.child_of("keys/all", "keys/all/2/x.age"), "2")
        self.assertEqual(layout.child_of("keys/all", "keys/alloy/2/x.age"), "")
        with self.assertRaises(ValueError):
            layout.scope_key("../all", 1, "rae")
        self.assertEqual(layout.status(p), "people/ann-lee-example-com/status.json")
        self.assertEqual(layout.coverage(p, "2026-11"), "people/ann-lee-example-com/coverage/2026-11.jsonl.age")
        self.assertEqual(layout.episodes(p, "2026-11"), "people/ann-lee-example-com/episodes/2026-11.jsonl.age")
        self.assertEqual(layout.summary(p, "2026-11"), "people/ann-lee-example-com/summaries/2026-11.json.age")
        self.assertEqual(layout.inventory(p), "people/ann-lee-example-com/inventory.json.age")
        self.assertEqual(layout.episodes(p, "2026-11", encrypt=False),
                         "people/ann-lee-example-com/episodes/2026-11.jsonl")
        self.assertEqual(layout.report_json("2026-11-monthly"), "reports/2026-11-monthly/report.json.age")
        self.assertEqual(layout.report_md("2026-11-monthly"), "reports/2026-11-monthly/report.md.age")
        self.assertEqual(layout.report_team_md("2026-11-monthly"), "reports/2026-11-monthly/team.md")
        self.assertEqual(layout.facts(), "memory/facts.jsonl.age")
        self.assertEqual(layout.trends("2026-11"), "trends/2026-11.jsonl.age")
        self.assertEqual(layout.audit("2026-11"), ".agentscan/audit/2026-11.jsonl")
        self.assertEqual(layout.CODEOWNERS, ".github/CODEOWNERS")
        self.assertEqual(layout.GITATTRIBUTES_LINE, ".agentscan/audit/*.jsonl merge=union")
        self.assertEqual(layout.rel_episodes("2026-11"), "episodes/2026-11.jsonl")
        self.assertEqual(layout.month_of("2026-11-28T10:00:00Z"), "2026-11")
        self.assertEqual(layout.person_file(p, "status.json"), layout.status(p))

    def test_bad_names_are_rejected(self):
        for call in (lambda: layout.person_dir("../ann"), lambda: layout.person_dir(""),
                     lambda: layout.episodes("ann", "2026-1"), lambda: layout.report_dir("a/b"),
                     lambda: layout.person_file("ann", "../bob/status.json"), lambda: layout.month_of("")):
            with self.assertRaises(ValueError):
                call()


class PathVaultCase(TempHomeCase):
    def setUp(self):
        TempHomeCase.setUp(self)
        self.cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        self.cfg["vault"] = {"type": "path", "url": os.path.join(self.tmp, "vault")}
        config.save(self.cfg)
        self.vault = open_vault(self.cfg)
        self.vault.sync()
        self.person = config.person(self.cfg)

    def add_reader(self, email, key, scope):
        """Add a reader as `readers add` does, then confirm as this person."""
        grant(self.vault, email.split("@")[0], email, key, scope)
        access.pin(self.vault, self.cfg)
        config.save(self.cfg)
        return readers.load(self.vault)

    def set_policy(self, value):
        manifest = dict(EXAMPLES["manifest"], policy={"share_projects": False, "readers_changes": value})
        self.vault.write(layout.MANIFEST, jsonio.dumps_json(manifest).encode("utf-8"))


class PathVaultTest(PathVaultCase):
    def test_file_interface(self):
        v = self.vault
        self.assertIsInstance(v, PathVault)
        self.assertEqual(v.root, os.path.join(self.tmp, "vault"))
        self.assertFalse(v.exists("a/b.json"))
        self.assertEqual(v.list("a"), [])
        with self.assertRaises(FileNotFoundError):
            v.read("a/b.json")
        v.write("a/b.json", b"{}")
        v.write("a/a.json", b"[]")
        self.assertEqual(v.read("a/b.json"), b"{}")
        self.assertEqual(v.list("a"), ["a.json", "b.json"])
        v.remove("a/b.json")
        v.remove("a/b.json")
        self.assertEqual(v.list("a"), ["a.json"])
        self.assertIsNone(v.commit("message", ["a/a.json"]))
        self.assertEqual(v.actor(), "ann.lee@example.com")

    def test_paths_cannot_leave_the_vault(self):
        for rel in ("../outside.json", "/etc/passwd", "people/../../x", ".git/config"):
            with self.assertRaises(agentscan.UserError):
                self.vault.write(rel, b"x")

    def test_open_vault_errors(self):
        with self.assertRaises(agentscan.UserError):
            open_vault({"vault": {}})
        with self.assertRaises(agentscan.UserError):
            open_vault({"vault": {"type": "path", "url": "relative/dir"}})
        with self.assertRaises(agentscan.UserError):
            open_vault({"vault": {"type": "ftp", "url": "x"}})
        with self.assertRaises(NotImplementedError):
            open_vault({"vault": {"type": "hosted", "url": "https://vault.example.com"}})

    def test_zero_readers_writes_clear_files_without_the_age_suffix(self):
        rel = store.write_person_file(self.vault, self.cfg, layout.rel_episodes("2026-11"), EPISODES)
        self.assertEqual(rel, "people/%s/episodes/2026-11.jsonl" % self.person)
        self.assertEqual(self.vault.read(rel), EPISODES)
        self.assertFalse(self.vault.exists(rel + ".age"))
        self.assertEqual(store.read_decrypted(self.vault, rel), EPISODES)
        self.assertEqual(store.read_decrypted(self.vault, layout.clear(layout.episodes(self.person, "2026-11"))),
                         EPISODES)

    def test_status_and_audit_are_clear(self):
        rel = store.write_status(self.vault, self.cfg, ["2026-11", "2026-10", "2026-11"], "2026-11-28T10:00:00Z")
        self.assertEqual(rel, layout.status(self.person))
        record = json.loads(self.vault.read(rel).decode("utf-8"))
        self.assertEqual(record["periods"], ["2026-10", "2026-11"])
        self.assertEqual(schema.validate(record, schema.load("status")), [])
        self.assertEqual(store.read_status(self.vault, self.person), record)
        self.assertIsNone(store.read_status(self.vault, "nobody-example-com"))
        with self.assertRaises(agentscan.UserError):
            store.write_person_file(self.vault, self.cfg, "status.json", b"{}")

        first = audit.append(self.vault, "share.publish", self.person, {"files": 2}, ts="2026-11-28T10:00:00Z")
        audit.append(self.vault, "share.publish", self.person, {"files": 3}, ts="2026-11-29T10:00:00Z")
        self.assertEqual(first, ".agentscan/audit/2026-11.jsonl")
        events = audit.read(self.vault, "2026-11")
        self.assertEqual([e["data"]["files"] for e in events], [2, 3])
        self.assertEqual(events[0]["actor"], "ann.lee@example.com")
        with self.assertRaises(ValueError):
            audit.append(self.vault, "not.an.event", self.person)


@needs_age
class PathVaultEncryptedTest(PathVaultCase):
    def test_round_trip_through_the_store(self):
        public = agecrypt.keygen()
        self.add_reader("rae@example.com", public, "all")
        rel = store.write_person_file(self.vault, self.cfg, layout.rel_episodes("2026-11"), EPISODES)
        self.assertEqual(rel, layout.episodes(self.person, "2026-11"))
        self.assertTrue(rel.endswith(".jsonl.age"))
        self.assertNotIn(b"CSV export", self.vault.read(rel))
        self.assertEqual(store.read_decrypted(self.vault, rel), EPISODES)
        self.assertEqual(store.read_decrypted(self.vault, layout.clear(rel)), EPISODES)

        outsider = os.path.join(self.tmp, "outsider.key")
        agecrypt.keygen(outsider)
        with self.assertRaises(agecrypt.CryptError):
            store.read_decrypted(self.vault, rel, outsider)
        with self.assertRaises(FileNotFoundError):
            store.read_decrypted(self.vault, layout.episodes(self.person, "2026-10"))

    def test_adding_a_reader_replaces_the_clear_file(self):
        rel_name = layout.rel_summary("2026-11")
        body = jsonio.dumps_json(EXAMPLES["summary"]).encode("utf-8")
        clear = store.write_person_file(self.vault, self.cfg, rel_name, body)
        self.add_reader("rae@example.com", agecrypt.keygen(), "all")
        sealed = store.write_person_file(self.vault, self.cfg, rel_name, body)
        self.assertEqual(sealed, clear + ".age")
        self.assertFalse(self.vault.exists(clear))
        self.assertEqual(store.read_decrypted(self.vault, sealed), body)
        self.assertEqual(store.remove_person_file(self.vault, self.cfg, rel_name), sorted([clear, sealed]))
        self.assertFalse(self.vault.exists(sealed))

    def test_an_added_reader_never_blocks_a_write(self):
        self.add_reader("rae@example.com", agecrypt.keygen(), "all")
        other = agecrypt.keygen(os.path.join(self.tmp, "other.key"))
        for policy in ("notify", "confirm"):
            self.set_policy(policy)
            grant(self.vault, "Sam %s" % policy, "sam-%s@example.com" % policy, other, "all")
            rel = store.write_person_file(self.vault, config.load(), layout.rel_episodes("2026-11"), EPISODES)
            self.assertEqual(store.read_decrypted(self.vault, rel, os.path.join(self.tmp, "other.key")), EPISODES)
        # The person is told about both, once.
        events = access.pending()
        self.assertEqual([(e["kind"], e["email"]) for e in events],
                         [("added", "sam-notify@example.com"), ("added", "sam-confirm@example.com")])
        self.assertEqual(access.review(self.vault, config.load(), record=True)["events"], [])

    def test_a_rotated_key_follows_the_vaults_policy(self):
        self.add_reader("rae@example.com", agecrypt.keygen(), "all")
        self.set_policy("confirm")
        grants.rotate(self.vault, "all")
        with self.assertRaises(agentscan.Blocked) as caught:
            store.write_person_file(self.vault, config.load(), layout.rel_episodes("2026-11"), EPISODES)
        self.assertIn("rotated from generation 1 to 2", str(caught.exception))
        self.assertIn("readers confirm", str(caught.exception))
        self.assertFalse(self.vault.exists(layout.episodes(self.person, "2026-11")))
        with self.assertRaises(agentscan.Blocked):
            store.write_shared_record(self.vault, config.load(), layout.facts(), b"{}\n")
        # A tool that has seen `confirm` keeps asking when the manifest is switched back by someone else.
        self.set_policy("notify")
        self.assertEqual(config.load()["readers_changes"], "confirm")
        with self.assertRaises(agentscan.Blocked) as caught:
            store.write_person_file(self.vault, config.load(), layout.rel_episodes("2026-11"), EPISODES)
        self.assertIn("went from confirm to notify", str(caught.exception))
        cfg = config.load()
        access.pin(self.vault, cfg)
        config.save(cfg)
        # Under notify the next rotation goes through and leaves a notice.
        grants.rotate(self.vault, "all")
        rel = store.write_person_file(self.vault, config.load(), layout.rel_episodes("2026-11"), EPISODES)
        self.assertEqual(store.read_decrypted(self.vault, rel), EPISODES)
        self.assertEqual([(e["kind"], e["scope"], e["generation"]) for e in access.pending()], [("rotated", "all", 3)])
        self.assertEqual(config.load()["pinned_scopes"][0]["generation"], 3)

    def test_a_key_replaced_without_a_new_generation_always_blocks(self):
        self.add_reader("rae@example.com", agecrypt.keygen(), "all")
        self.set_policy("notify")
        mallory, _secret = agecrypt.generate()
        doc = scopekeys.load(self.vault)
        doc["scopes"][0]["public_key"] = mallory
        scopekeys.save(self.vault, doc)
        with self.assertRaises(agentscan.Blocked) as caught:
            store.write_person_file(self.vault, config.load(), layout.rel_episodes("2026-11"), EPISODES)
        self.assertIn("changed without a new generation", str(caught.exception))
        self.assertFalse(self.vault.exists(layout.episodes(self.person, "2026-11")))

    def test_team_scope_picks_recipients(self):
        platform_key = os.path.join(self.tmp, "platform.key")
        data_key = os.path.join(self.tmp, "data.key")
        self.add_reader("tom@example.com", agecrypt.keygen(platform_key), "platform")
        self.add_reader("uma@example.com", agecrypt.keygen(data_key), "data")
        keys = dict((e["scope"], e["public_key"]) for e in scopekeys.load(self.vault)["scopes"])
        self.assertEqual(store.person_recipients(self.vault, self.cfg), [keys["platform"]])
        self.assertNotIn(agecrypt.public_key(platform_key), keys.values())      # a scope key, not Tom's own
        rel = store.write_person_file(self.vault, self.cfg, layout.REL_INVENTORY,
                                      jsonio.dumps_json(EXAMPLES["inventory"]).encode("utf-8"))
        self.assertEqual(json.loads(store.read_decrypted(self.vault, rel, platform_key).decode("utf-8")),
                         EXAMPLES["inventory"])
        with self.assertRaises(agecrypt.CryptError):
            store.read_decrypted(self.vault, rel, data_key)

    def test_once_all_has_a_key_only_its_holders_create_further_scopes(self):
        self.add_reader("rae@example.com", agecrypt.keygen(os.path.join(self.tmp, "all.key")), "all")
        tom = agecrypt.keygen(os.path.join(self.tmp, "tom.key"))
        before = sorted(self.vault.list(layout.KEYS_DIR))
        for attempt in (lambda: grant(self.vault, "Tom", "tom@example.com", tom, "platform"),
                        lambda: grants.add_scope(self.vault, "platform")):
            with self.assertRaises(agentscan.UserError) as caught:
                attempt()
            self.assertIn("only a current reader of `all` can create one", str(caught.exception))
        self.assertEqual(sorted(self.vault.list(layout.KEYS_DIR)), before)
        os.makedirs(paths.keys_dir(), exist_ok=True)
        shutil.copy(os.path.join(self.tmp, "all.key"), paths.reader_key())     # now this machine reads `all`
        self.assertEqual(grants.add_scope(self.vault, "platform")["created"],
                         [{"scope": "platform", "generation": 1}])
        grant(self.vault, "Tom", "tom@example.com", tom, "platform,web")
        self.assertEqual(scopekeys.names(scopekeys.load(self.vault)), ["all", "platform", "web"])

    def test_readers_exist_but_none_covers_the_person_is_an_error_not_a_clear_file(self):
        self.add_reader("uma@example.com", agecrypt.keygen(os.path.join(self.tmp, "data.key")), "data")
        with self.assertRaises(agentscan.UserError):
            store.write_person_file(self.vault, self.cfg, layout.rel_episodes("2026-11"), EPISODES)
        self.assertEqual(self.vault.list(layout.person_dir(self.person)), [])

    def test_shared_records_go_to_the_all_key_and_an_author_who_does_not_hold_it(self):
        all_key = os.path.join(self.tmp, "all.key")
        team_key = os.path.join(self.tmp, "team.key")
        self.add_reader("tom@example.com", agecrypt.keygen(team_key), "platform")
        self.add_reader("rae@example.com", agecrypt.keygen(all_key), "all")
        author = agecrypt.keygen()
        top = scopekeys.current(scopekeys.load(self.vault), "all")["public_key"]
        self.assertEqual(store.shared_recipients(self.vault, self.cfg), sorted([top, author]))
        body = (jsonio.canonical_json(EXAMPLES["fact"]) + "\n").encode("utf-8")
        rel = store.write_shared_record(self.vault, self.cfg, layout.facts(), body)
        self.assertEqual(rel, "memory/facts.jsonl.age")
        self.assertEqual(store.read_decrypted(self.vault, rel, all_key), body)
        self.assertEqual(store.read_decrypted(self.vault, rel), body)
        with self.assertRaises(agecrypt.CryptError):
            store.read_decrypted(self.vault, rel, team_key)
        # An author who is listed as a reader of `all` needs no extra recipient.
        os.remove(paths.reader_key())
        shutil.copy(all_key, paths.reader_key())
        self.assertEqual(store.shared_recipients(self.vault, self.cfg), [top])


if __name__ == "__main__":
    unittest.main()
