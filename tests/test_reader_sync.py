import os
import unittest

from tests import reader_support as rs
from tests.vault_support import as_home, make_identity, needs_age, needs_git

import config
import jsonio
import paths
import store
from vault import layout, open_vault


def cache_files(home):
    root = os.path.join(home, "cache", "reader")
    found = []
    for folder, _, names in os.walk(root):
        found += [os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/") for name in names]
    return sorted(found)


@needs_age
class SyncPathVaultTest(rs.ReaderCase):
    def test_all_scope_reader_decrypts_everything(self):
        rs.build_team_vault(self)
        doc = self.run_json("sync")
        self.assertEqual(doc["counts"], {"published": 3, "unreadable": 0, "missing": 1, "readers": 0})
        self.assertTrue(doc["reader_key"])
        self.assertNotIn("note", doc)
        self.assertEqual([p["person"] for p in doc["people"]], [rs.ANN, rs.BO, rs.CY, rs.DEE])
        ann = doc["people"][0]
        self.assertEqual(ann, {"person": rs.ANN, "name": "Ann Lee", "email": "ann.lee@example.com",
                               "role": "engineer", "teams": ["platform"], "state": "published",
                               "periods": rs.PERIODS, "last_published": rs.LAST_PUBLISHED[rs.ANN]})
        dee = doc["people"][3]
        self.assertEqual((dee["state"], dee["periods"], dee["last_published"], dee["teams"]),
                         ("missing", [], None, ["web"]))

        files = cache_files(self.data)
        self.assertFalse([f for f in files if f.endswith(".age")])
        expected = ["index.json", "opened.json"]
        for person in rs.PEOPLE:
            expected += ["people/%s/%s" % (person, rel) for rel in
                         ["status.json", "inventory.json"]
                         + ["%s/%s.%s" % (sub, period, ext) for period in rs.PERIODS
                            for sub, ext in (("coverage", "jsonl"), ("episodes", "jsonl"), ("summaries", "json"))]]
        self.assertEqual(files, sorted(expected))
        self.assertFalse(os.path.exists(paths.reader_cache("people", rs.DEE)))
        cached = jsonio.read_jsonl(paths.reader_cache("people", rs.BO, "episodes", "2026-11.jsonl"))
        self.assertEqual(cached, rs.episodes_for(rs.BO, "2026-11"))
        self.assertEqual(jsonio.read_json(paths.reader_cache("people", rs.CY, "summaries", "2026-10.json")),
                         rs.summary_for(rs.CY, "2026-10"))
        index = jsonio.read_json(paths.reader_cache("index.json"))
        self.assertEqual(index["counts"], doc["counts"])
        self.assertEqual([p["state"] for p in index["people"]], ["published"] * 3 + ["missing"])
        # The vault itself still holds only ciphertext for people's records.
        with as_home(self.data):
            vault = open_vault(config.load())
            self.assertEqual(vault.list(layout.person_dir(rs.ANN) + "/episodes"),
                             ["2026-10.jsonl.age", "2026-11.jsonl.age"])

        code, out, _ = self.cli("sync")
        self.assertEqual(code, 0)
        self.assertIn("3 published, 0 unreadable, 1 missing", out)

    def test_team_scoped_reader_gets_the_other_team_as_unreadable(self):
        made = rs.build_team_vault(self, team_reader=True)
        tom = made["team_reader_home"]
        doc = self.run_json("sync", home=tom)
        self.assertEqual(doc["counts"], {"published": 2, "unreadable": 1, "missing": 1, "readers": 0})
        states = dict((p["person"], p["state"]) for p in doc["people"])
        self.assertEqual(states, {rs.ANN: "published", rs.BO: "published", rs.CY: "unreadable", rs.DEE: "missing"})
        cy = [p for p in doc["people"] if p["person"] == rs.CY][0]
        self.assertEqual(cy["periods"], rs.PERIODS)
        self.assertEqual(cy["last_published"], rs.LAST_PUBLISHED[rs.CY])
        self.assertEqual([f for f in cache_files(tom) if f.startswith("people/" + rs.CY)],
                         ["people/%s/status.json" % rs.CY])
        usage = self.run_json("query", "usage", "--by", "person", home=tom)
        self.assertEqual(usage["totals"], rs.EXPECTED["team"]["platform"])
        self.assertEqual([g["key"] for g in usage["groups"]], [rs.ANN, rs.BO])
        self.assertEqual(usage["scope"]["unreadable"], [rs.CY])
        # The all-scope reader still opens everyone.
        self.assertEqual(self.run_json("sync")["counts"]["published"], 3)

    def test_a_reader_who_publishes_nothing_is_a_reader_not_missing(self):
        made = rs.build_team_vault(self, team_reader=True)
        self.assertEqual(rs.readers_join_roster(made), [rs.RAE, rs.TOM])
        doc = self.run_json("sync")
        self.assertEqual(doc["counts"], {"published": 3, "unreadable": 0, "missing": 1, "readers": 2})
        states = dict((p["person"], p["state"]) for p in doc["people"])
        self.assertEqual(states, {rs.ANN: "published", rs.BO: "published", rs.CY: "published",
                                  rs.DEE: "missing", rs.RAE: "reader", rs.TOM: "reader"})
        rae = [p for p in doc["people"] if p["person"] == rs.RAE][0]
        self.assertEqual((rae["periods"], rae["last_published"], rae["role"]), ([], None, "manager"))
        self.assertEqual(jsonio.read_json(paths.reader_cache("index.json"))["counts"], doc["counts"])
        self.assertFalse(os.path.exists(paths.reader_cache("people", rs.RAE)))
        code, out, _ = self.cli("sync")
        self.assertEqual(code, 0)
        self.assertIn("3 published, 0 unreadable, 1 missing, 2 readers who do not publish", out)
        # The team-scoped reader sees the same two readers; the other team is still unreadable to him.
        tom = self.run_json("sync", home=made["team_reader_home"])
        self.assertEqual(tom["counts"], {"published": 2, "unreadable": 1, "missing": 1, "readers": 2})
        self.assertEqual(dict((p["person"], p["state"]) for p in tom["people"])[rs.RAE], "reader")

        # A reader who also publishes is a published person like any other.
        with as_home(made["reader_home"]):
            cfg = config.load()
            vault = open_vault(cfg)
            vault.sync()
            vault.commit("feat: publish", [store.write_status(vault, cfg, ["2026-11"], "2026-12-01T10:00:00Z")])
        again = self.run_json("sync")
        self.assertEqual(again["counts"], {"published": 4, "unreadable": 0, "missing": 1, "readers": 1})
        states = dict((p["person"], p["state"]) for p in again["people"])
        self.assertEqual((states[rs.RAE], states[rs.TOM], states[rs.DEE]), ("published", "reader", "missing"))

    def test_someone_removed_from_the_readers_list_is_missing_again(self):
        made = rs.build_team_vault(self, team_reader=True)
        rs.readers_join_roster(made)
        self.assertEqual(self.run_json("sync")["counts"]["readers"], 2)
        self.run_json("readers", "remove", "--email", "TOM@example.com")
        doc = self.run_json("sync")
        states = dict((p["person"], p["state"]) for p in doc["people"])
        self.assertEqual((states[rs.TOM], states[rs.RAE]), ("missing", "reader"))
        self.assertEqual(doc["counts"], {"published": 3, "unreadable": 0, "missing": 2, "readers": 1})

    def test_removed_files_and_people_leave_the_cache_on_the_next_sync(self):
        made = rs.build_team_vault(self)
        self.run_json("sync")
        gone = paths.reader_cache("people", rs.BO, "episodes", "2026-11.jsonl")
        self.assertTrue(os.path.isfile(gone))
        with as_home(made["homes"][rs.BO]):
            cfg = config.load()
            store.remove_person_file(open_vault(cfg), cfg, layout.rel_episodes("2026-11"))
        self.run_json("sync")
        self.assertFalse(os.path.exists(gone))
        self.assertTrue(os.path.isfile(paths.reader_cache("people", rs.BO, "episodes", "2026-10.jsonl")))
        self.assertEqual(self.run_json("query", "usage")["totals"]["episodes"], 10)

        with as_home(self.data):
            open_vault(config.load()).remove(layout.person_dir(rs.CY))
        doc = self.run_json("sync")
        self.assertEqual(doc["counts"], {"published": 2, "unreadable": 0, "missing": 2, "readers": 0})
        self.assertFalse(os.path.exists(paths.reader_cache("people", rs.CY)))

    def test_a_second_sync_decrypts_only_what_changed(self):
        made = rs.build_team_vault(self)
        first = self.run_json("sync")
        total = first["files"]["decrypted"]
        self.assertGreater(total, 0)
        self.assertEqual(first["files"]["reused"], 0)
        again = self.run_json("sync")
        self.assertEqual(again["files"], {"decrypted": 0, "reused": total})
        self.assertEqual(jsonio.read_jsonl(paths.reader_cache("people", rs.BO, "episodes", "2026-11.jsonl")),
                         rs.episodes_for(rs.BO, "2026-11"))

        row = dict(rs.episode((rs.BO, "b9", 1, "cursor", "2026-11-20T09:00:00Z", "Docs", "writing", 7, 9, 0)))
        with as_home(made["homes"][rs.BO]):
            cfg = config.load()
            store.write_person_file(open_vault(cfg), cfg, layout.rel_episodes("2026-11"),
                                    jsonio.dumps_jsonl([row]).encode("utf-8"))
        changed = self.run_json("sync")
        self.assertEqual(changed["files"], {"decrypted": 1, "reused": total - 1})
        self.assertEqual(jsonio.read_jsonl(paths.reader_cache("people", rs.BO, "episodes", "2026-11.jsonl")), [row])

    def test_the_record_of_opened_files_is_not_trusted_after_a_key_is_lost(self):
        rs.build_team_vault(self)
        total = self.run_json("sync")["files"]["decrypted"]
        record = jsonio.read_json(paths.reader_cache("opened.json"))
        record["held"].append({"scope": "all", "generation": 99})     # a key this reader no longer holds
        jsonio.write_json(paths.reader_cache("opened.json"), record)
        self.assertEqual(self.run_json("sync")["files"], {"decrypted": total, "reused": 0})

    def test_without_a_reader_key_only_clear_files_are_read(self):
        made = rs.build_team_vault(self)
        nokey = os.path.join(self.tmp, "home-nokey")
        rs.join_home(nokey, "pat@example.com", "Pat Roe", [], made["settings"])
        doc = self.run_json("sync", home=nokey)
        self.assertFalse(doc["reader_key"])
        self.assertIn("reader key is required", doc["note"])
        self.assertEqual(doc["counts"], {"published": 0, "unreadable": 3, "missing": 1, "readers": 0})
        self.assertEqual(cache_files(nokey),
                         sorted(["index.json"] + ["people/%s/status.json" % p for p in rs.PEOPLE]))
        # Ann's own local data root is not consulted: as herself, without a key, she is unreadable too.
        self.assertEqual(self.run_json("sync", home=made["homes"][rs.ANN])["counts"]["published"], 0)

    def test_a_path_vault_with_no_readers_is_read_in_clear(self):
        home = os.path.join(self.tmp, "home-solo")
        url = os.path.join(self.tmp, "solo-vault")
        with as_home(home):
            make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        code, _, err = self.cli("vault", "init", "--type", "path", "--url", url, "--org", "Solo", home=home)
        self.assertEqual(code, 0, err)
        rs.publish(home)
        self.assertTrue(os.path.isfile(os.path.join(url, "people", rs.ANN, "episodes", "2026-11.jsonl")))
        doc = self.run_json("sync", home=home)
        self.assertEqual(doc["counts"], {"published": 1, "unreadable": 0, "missing": 0, "readers": 0})
        self.assertEqual(self.run_json("query", "usage", home=home)["totals"],
                         dict(rs.EXPECTED["person"][rs.ANN]))

    def test_query_before_sync_is_a_handled_failure(self):
        rs.build_team_vault(self)
        code, out, err = self.cli("query", "people", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("sync", err)


@needs_git
@needs_age
class SyncGitVaultTest(rs.ReaderCase):
    def test_a_later_publish_shows_up_after_a_second_sync(self):
        made = rs.build_team_vault(self, vault_type="git")
        first = self.run_json("sync")
        self.assertEqual(first["counts"], {"published": 3, "unreadable": 0, "missing": 1, "readers": 0})
        self.assertEqual(first["vault"]["type"], "git")
        self.assertEqual(self.run_json("query", "usage")["totals"], rs.EXPECTED["totals"])

        # Dee joins and publishes one month; Bo publishes again later.
        dee = rs.join_home(os.path.join(self.tmp, "home-dee"), "dee.ortiz@example.com", "Dee Ortiz", ["web"],
                           made["settings"])
        with as_home(dee):
            cfg = config.load()
            vault = open_vault(cfg)
            vault.sync()
            row = dict(rs.episode((rs.DEE, "d1", 1, "cursor", "2026-11-10T09:00:00Z", "Docs", "writing", 7, 9, 0)))
            changed = [store.write_person_file(vault, cfg, layout.rel_episodes("2026-11"),
                                               jsonio.dumps_jsonl([row]).encode("utf-8")),
                       store.write_status(vault, cfg, ["2026-11"], "2026-12-02T10:00:00Z")]
            vault.commit("feat: publish dee", changed)
        rs.publish(made["homes"][rs.BO], last_published="2026-12-02T11:00:00Z")

        stale = self.run_json("query", "people")
        self.assertEqual(stale["counts"]["missing"], 1)
        second = self.run_json("sync")
        self.assertEqual(second["counts"], {"published": 4, "unreadable": 0, "missing": 0, "readers": 0})
        by_person = dict((p["person"], p) for p in second["people"])
        self.assertEqual(by_person[rs.DEE]["periods"], ["2026-11"])
        self.assertEqual(by_person[rs.BO]["last_published"], "2026-12-02T11:00:00Z")
        totals = self.run_json("query", "usage")["totals"]
        self.assertEqual((totals["episodes"], totals["tool_calls"], totals["people"]), (13, 309, 4))


if __name__ == "__main__":
    unittest.main()
