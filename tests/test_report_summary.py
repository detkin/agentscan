import json
import unittest

from tests import reader_support as rs
from tests.vault_support import needs_age

E = rs.EXPECTED


@needs_age
class ReportSummaryTest(rs.ReaderCase):
    """`report inputs --summary`: the org-wide view a report for 100 people starts from."""

    def setUp(self):
        rs.ReaderCase.setUp(self)
        self.made = rs.build_team_vault(self)
        self.run_json("sync")

    def test_the_summary_keeps_the_org_numbers_and_one_short_line_per_person(self):
        full = self.run_json("report", "inputs", "--period", "2026-11")
        brief = self.run_json("report", "inputs", "--period", "2026-11", "--summary")
        self.assertEqual(brief["view"], "summary")
        for key in ("totals", "usage", "habits", "token_data", "period"):
            self.assertEqual(brief[key], full[key], key)
        self.assertEqual([p["person"] for p in brief["people"]], [p["person"] for p in full["people"]])
        for short, whole in zip(brief["people"], full["people"]):
            self.assertEqual(short["totals"], whole["totals"])
            self.assertEqual(short["work_types"], dict((g["key"], g["episodes"]) for g in whole["work_types"]))
            self.assertLessEqual(len(short["top_augmentations"]), 3)
            for gone in ("narrative", "habits", "recent_episodes", "summary_totals", "activities"):
                self.assertNotIn(gone, short)
        self.assertEqual(sum(brief["coverage"]["gap_counts"].values()), len(full["coverage"]["gaps"]))
        self.assertNotIn("people_list", json.dumps(brief["augmentations"]))
        self.assertEqual(brief["augmentations"]["items_total"], len(full["augmentations"]["items"]))
        self.assertLess(len(json.dumps(brief["people"])), len(json.dumps(full["people"])))

    def test_the_summary_names_the_teams_to_write_per(self):
        brief = self.run_json("report", "inputs", "--period", "2026-11", "--summary")
        by_team = dict((t["team"], t) for t in brief["teams"])
        everyone = sorted(set(p for t in brief["teams"] for p in t["people"]))
        self.assertEqual(everyone, sorted(brief["coverage"]["published"] + brief["coverage"]["missing"]))
        for team in by_team.values():
            self.assertLessEqual(team["published"], len(team["people"]))
        team = brief["teams"][0]["team"]
        one = self.run_json("report", "inputs", "--period", "2026-11", "--team", team)
        self.assertEqual(sorted(p["person"] for p in one["people"]),
                         sorted(p for p in by_team[team]["people"] if p in brief["coverage"]["published"]))
        code, out, _ = self.cli("report", "inputs", "--period", "2026-11", "--summary")
        self.assertEqual(code, 0)
        self.assertIn("(summary)", out)
        self.assertIn("team %s" % team, out)


if __name__ == "__main__":
    unittest.main()
