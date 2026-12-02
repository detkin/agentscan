import unittest

from tests import reader_support as rs
from tests.vault_support import as_home, needs_age

import audit
import config
import agecrypt
import jsonio
import schema
import store
from vault import layout, open_vault


@needs_age
class TrendsTest(rs.ReaderCase):
    def setUp(self):
        rs.ReaderCase.setUp(self)
        self.made = rs.build_team_vault(self)

    def vault(self):
        with as_home(self.data):
            return open_vault(config.load())

    def lines(self, month):
        with as_home(self.data):
            return jsonio.loads_jsonl(store.read_decrypted(self.vault(), layout.trends(month)).decode("utf-8"))

    def add(self, title, confidence, *extra):
        return self.run_json("trends", "add", "--title", title, "--description", "Synthetic.", "--category",
                             "habits", "--confidence", str(confidence), "--period-start", "2026-10-01",
                             "--period-end", "2026-11-30", *extra)["trend"]

    def test_add_list_set_status_last_line_wins(self):
        self.assertEqual(self.run_json("trends", "list")["trends"], [])
        with rs.fixed_now("2026-11-30T10:00:00Z"):
            first = self.add("More test runs", 0.7, "--data", '{"test_runs": {"2026-10": 6, "2026-11": 8}}')
        with rs.fixed_now("2026-12-01T10:00:00Z"):
            second = self.add("Tool calls up", 0.4)
        schema.check(first, "trend")
        self.assertEqual((first["status"], first["confidence"], first["category"], first["period_end"]),
                         ("detected", 0.7, "habits", "2026-11-30"))
        self.assertEqual(first["supporting_data"], {"test_runs": {"2026-10": 6, "2026-11": 8}})
        self.assertEqual(second["supporting_data"], {})

        vault = self.vault()
        self.assertEqual(vault.list(layout.TRENDS_DIR), ["2026-11.jsonl.age", "2026-12.jsonl.age"])
        self.assertNotIn(b"test runs", vault.read(layout.trends("2026-11")))
        with self.assertRaises(agecrypt.CryptError):
            store.read_decrypted(vault, layout.trends("2026-11"), self.made["outsider_key"])

        self.assertEqual(self.run_json("trends", "list")["trends"], [first, second])
        self.assertEqual(self.run_json("trends", "list", "--min-confidence", "0.5")["trends"], [first])
        self.assertEqual(self.run_json("trends", "list", "--status", "dismissed")["trends"], [])

        changed = self.run_json("trends", "set-status", first["id"], "notified")["trend"]
        self.assertEqual(changed, dict(first, status="notified"))
        self.run_json("trends", "set-status", first["id"], "dismissed")
        # Each change is a new line in the trend's own month file; the last line wins.
        self.assertEqual([(t["id"], t["status"]) for t in self.lines("2026-11")],
                         [(first["id"], "detected"), (first["id"], "notified"), (first["id"], "dismissed")])
        self.assertEqual(len(self.lines("2026-12")), 1)
        listed = self.run_json("trends", "list")["trends"]
        self.assertEqual([(t["id"], t["status"]) for t in listed],
                         [(first["id"], "dismissed"), (second["id"], "detected")])
        self.assertEqual([t["id"] for t in self.run_json("trends", "list", "--status", "dismissed")["trends"]],
                         [first["id"]])
        self.assertEqual([t["id"] for t in self.run_json("trends", "list", "--status", "detected")["trends"]],
                         [second["id"]])

        events = audit.read(vault, "2026-11") + audit.read(vault, "2026-12")
        self.assertEqual([(e["event"], e["target"]) for e in events],
                         [("trend.add", first["id"]), ("trend.add", second["id"]),
                          ("trend.status", first["id"]), ("trend.status", first["id"])])
        self.assertEqual([e["data"] for e in events if e["event"] == "trend.status"],
                         [{"category": first["category"], "status": "notified"},
                          {"category": first["category"], "status": "dismissed"}])

        synced = self.run_json("sync")
        self.assertEqual(synced["shared"]["trends"], ["2026-11", "2026-12"])
        code, out, _ = self.cli("trends", "list")
        self.assertEqual(code, 0)
        self.assertIn("More test runs", out)

    def test_bad_input_changes_nothing(self):
        base = ["--title", "T", "--description", "D", "--category", "habits", "--period-start", "2026-10-01",
                "--period-end", "2026-11-30"]
        self.assertEqual(self.cli("trends", "add", "--confidence", "1.5", *base)[0], 2)
        self.assertEqual(self.cli("trends", "add", "--confidence", "0.5", "--data", "[1]", *base)[0], 1)
        self.assertEqual(self.cli("trends", "add", "--confidence", "0.5", "--data", "{oops", *base)[0], 1)
        bad_date = [a if a != "2026-10-01" else "October" for a in base]
        self.assertEqual(self.cli("trends", "add", "--confidence", "0.5", *bad_date)[0], 2)
        code, _, err = self.cli("trends", "set-status", "t-missing", "dismissed")
        self.assertEqual(code, 1)
        self.assertIn("no trend", err)
        self.assertEqual(self.vault().list(layout.TRENDS_DIR), [])
        self.assertEqual(self.run_json("trends", "list")["trends"], [])


if __name__ == "__main__":
    unittest.main()
