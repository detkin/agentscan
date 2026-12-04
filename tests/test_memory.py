import os
import unittest

from tests import reader_support as rs
from tests.vault_support import as_home, needs_age

import audit
import config
import agecrypt
import grants
import jsonio
import paths
import schema
import store
from vault import layout, open_vault


@needs_age
class MemoryTest(rs.ReaderCase):
    def setUp(self):
        rs.ReaderCase.setUp(self)
        self.made = rs.build_team_vault(self, team_reader=True)

    def vault(self):
        with as_home(self.data):
            return open_vault(config.load())

    def lines(self):
        with as_home(self.data):
            return jsonio.loads_jsonl(store.read_decrypted(self.vault(), layout.facts()).decode("utf-8"))

    def add(self, subject_type, subject, fact, *extra):
        return self.run_json("memory", "add", "--subject-type", subject_type, "--subject", subject, "--fact", fact,
                             *extra)["fact"]

    def test_add_list_forget_round_trip(self):
        self.assertEqual(self.run_json("memory", "list")["facts"], [])
        first = self.add("team", "platform", "Ships on Thursdays.")
        schema.check(first, "fact")
        self.assertEqual((first["subject_type"], first["subject"], first["fact"], first["source"],
                          first["created_by"], first["deleted"]),
                         ("team", "platform", "Ships on Thursdays.", "chat", "rae-example-com", False))
        second = self.add("person", "Ann.Lee@example.com", "Owns the export service.", "--source",
                          "report 2026-11-30-november")
        self.assertEqual((second["subject"], second["source"]), (rs.ANN, "report 2026-11-30-november"))
        org = self.run_json("memory", "add", "--subject-type", "org", "--fact", "Fiscal year starts in February.")
        self.assertEqual((org["fact"]["subject"], org["facts"]), ("", 3))
        self.assertNotEqual(first["id"], second["id"])

        vault = self.vault()
        self.assertEqual(vault.list("memory"), ["facts.jsonl.age"])
        raw = vault.read(layout.facts())
        self.assertNotIn(b"Thursdays", raw)
        with self.assertRaises(agecrypt.CryptError):
            store.read_decrypted(vault, layout.facts(), self.made["outsider_key"])
        self.assertEqual([f["id"] for f in self.lines()], [first["id"], second["id"], org["fact"]["id"]])

        listed = self.run_json("memory", "list")["facts"]
        self.assertEqual([f["id"] for f in listed], [first["id"], second["id"], org["fact"]["id"]])
        self.assertEqual(self.run_json("memory", "list", "--subject-type", "team")["facts"], [first])
        self.assertEqual(self.run_json("memory", "list", "--subject", "ann.lee@example.com")["facts"], [second])
        self.assertEqual(self.run_json("memory", "list", "--subject", "web")["facts"], [])

        forgotten = self.run_json("memory", "forget", first["id"])
        self.assertEqual(forgotten["fact"], dict(first, deleted=True))
        self.assertEqual(forgotten["facts"], 2)
        # A tombstone is appended; the file is rewritten whole and encrypted again.
        lines = self.lines()
        self.assertEqual([(f["id"], f["deleted"]) for f in lines],
                         [(first["id"], False), (second["id"], False), (org["fact"]["id"], False),
                          (first["id"], True)])
        for line in lines:
            schema.check(line, "fact")
        self.assertNotEqual(vault.read(layout.facts()), raw)
        self.assertEqual([f["id"] for f in self.run_json("memory", "list")["facts"]],
                         [second["id"], org["fact"]["id"]])
        everything = self.run_json("memory", "list", "--all")["facts"]
        self.assertEqual(sorted((f["id"], f["deleted"]) for f in everything),
                         sorted([(first["id"], True), (second["id"], False), (org["fact"]["id"], False)]))

        code, out, err = self.cli("memory", "forget", first["id"], "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no fact", err)
        self.assertEqual(len(self.lines()), 4)

        events = audit.read(vault, jsonio.now_iso()[:7])
        self.assertEqual([(e["event"], e["target"]) for e in events],
                         [("memory.add", first["id"]), ("memory.add", second["id"]),
                          ("memory.add", org["fact"]["id"]), ("memory.forget", first["id"])])
        self.assertNotIn("Thursdays", jsonio.canonical_json(events))

        self.run_json("sync")
        self.assertEqual(self.run_json("sync")["shared"]["facts"], "ok")
        code, out, _ = self.cli("memory", "list")
        self.assertEqual(code, 0)
        self.assertIn("Owns the export service.", out)

    def test_bad_input_changes_nothing(self):
        for argv, expected in ((["--subject-type", "team", "--fact", "No subject."], 1),
                               (["--subject-type", "org", "--fact", "   "], 2)):
            code, out, _ = self.cli("memory", "add", *(argv + ["--json"]))
            self.assertEqual((code, out), (expected, ""), argv)
        self.assertFalse(self.vault().exists(layout.facts()))
        self.assertEqual(audit.read(self.vault(), jsonio.now_iso()[:7]), [])

    def test_a_team_scoped_reader_cannot_read_or_overwrite_the_facts(self):
        fact = self.add("org", "", "Fiscal year starts in February.")
        tom = self.made["team_reader_home"]
        before = self.vault().read(layout.facts())
        for argv in (["memory", "list"], ["memory", "forget", fact["id"]],
                     ["memory", "add", "--subject-type", "org", "--fact", "Another."]):
            code, out, err = self.cli(*(argv + ["--json"]), home=tom)
            self.assertEqual((code, out), (1, ""), argv)
            self.assertIn("cannot open", err)
        self.assertEqual(self.vault().read(layout.facts()), before)
        self.assertEqual(self.run_json("sync", home=tom)["shared"]["facts"], "unreadable")

    def test_an_added_reader_opens_the_facts_already_there_and_blocks_no_write(self):
        self.run_json("memory", "add", "--subject-type", "org", "--fact", "Ships on Thursdays.")
        with as_home(self.data):
            other = agecrypt.keygen(self.tmp + "/other.key")
        before = self.vault().read(layout.facts())
        self.run_json("readers", "add", "--name", "Sam Roe", "--email", "sam@example.com", "--key", other,
                      "--scope", "all")
        self.assertEqual(self.vault().read(layout.facts()), before)          # nothing was re-encrypted
        with as_home(self.data):
            opened = store.read_decrypted(self.vault(), layout.facts(), self.tmp + "/other.key")
        self.assertIn(b"Ships on Thursdays.", opened)
        self.run_json("memory", "add", "--subject-type", "org", "--fact", "Something.")

    def test_a_key_recovered_without_the_old_one_blocks_a_write_until_confirmed(self):
        with as_home(self.data):
            os.rename(paths.reader_key(), paths.reader_key() + ".lost")
            grants.recover(self.vault(), "all", "Rae Diaz", "rae@example.com", agecrypt.keygen())
        code, _, err = self.cli("memory", "add", "--subject-type", "org", "--fact", "Something.")
        self.assertEqual(code, 2)
        self.assertIn("generation 2 was started with `readers recover`", err)
        self.assertFalse(self.vault().exists(layout.facts()))
        self.run_json("readers", "confirm")
        self.run_json("memory", "add", "--subject-type", "org", "--fact", "Something.")
        self.assertTrue(self.vault().exists(layout.facts()))

if __name__ == "__main__":
    unittest.main()
