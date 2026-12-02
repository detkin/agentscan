import unittest

from tests import reader_support as rs
from tests.vault_support import needs_age

E = rs.EXPECTED


@needs_age
class QueryTest(rs.ReaderCase):
    def setUp(self):
        rs.ReaderCase.setUp(self)
        self.made = rs.build_team_vault(self)
        self.run_json("sync")

    def usage(self, *argv):
        return self.run_json("query", "usage", *argv)

    def assert_people_sorted(self, doc):
        lists = rs.people_lists(doc)
        for path, keys in lists:
            self.assertEqual(keys, sorted(keys), "people out of slug order at %s" % path)
        return lists

    def test_usage_totals_for_every_grouping(self):
        for by in ("week", "month", "person", "source", "work_type", "activity", "team"):
            doc = self.usage("--by", by)
            self.assertEqual(doc["by"], by)
            self.assertEqual(doc["totals"], E["totals"], by)
            keys = [g["key"] for g in doc["groups"]]
            self.assertEqual(keys, sorted(E[by]), by)
            for group in doc["groups"]:
                key = group.pop("key")
                self.assertEqual(group, E[by][key], "%s %s" % (by, key))
            self.assert_people_sorted(doc)
        plain = self.usage()
        self.assertEqual((plain["by"], plain["groups"], plain["totals"]), (None, [], E["totals"]))
        self.assertEqual(plain["scope"], {"published": rs.PEOPLE, "unreadable": [], "missing": [rs.DEE],
                                          "readers": []})

    def test_each_filter(self):
        self.assertEqual(self.usage("--period", "2026-10")["totals"], E["month"]["2026-10"])
        self.assertEqual(self.usage("--period", "2026-11")["totals"], E["month"]["2026-11"])
        with rs.fixed_now():
            self.assertEqual(self.usage("--since", "30d")["totals"], E["month"]["2026-11"])
            self.assertEqual(self.usage("--since", "20d")["totals"], E["since_20d"])
            self.assertEqual(self.usage("--since", "20")["filters"]["cutoff"], "2026-11-11T12:00:00Z")
        self.assertEqual(self.usage("--person", rs.ANN)["totals"], E["person"][rs.ANN])
        self.assertEqual(self.usage("--person", "Bo.Kim@example.com")["totals"], E["person"][rs.BO])
        both = self.usage("--person", rs.CY, "--person", rs.ANN, "--by", "person")
        self.assertEqual([g["key"] for g in both["groups"]], [rs.ANN, rs.CY])
        self.assertEqual(both["totals"]["tool_calls"], 230)
        self.assertEqual(self.usage("--team", "web")["totals"], E["team"]["web"])
        self.assertEqual(self.usage("--team", "platform")["totals"], E["team"]["platform"])
        self.assertEqual(self.usage("--team", "web")["scope"]["missing"], [rs.DEE])
        self.assertEqual(self.usage("--source", "codex")["totals"], E["source"]["codex"])
        self.assertEqual(self.usage("--work-type", "Bug fix")["totals"], E["work_type"]["Bug fix"])
        self.assertEqual(self.usage("--activity", "coding")["totals"], E["activity"]["coding"])
        # Filters combine: Ann's feature work in November is one episode.
        combo = self.usage("--person", rs.ANN, "--period", "2026-11", "--work-type", "Feature work")
        self.assertEqual(combo["totals"], {"episodes": 1, "sessions": 1, "tool_calls": 50, "tokens": 2000,
                                           "active_minutes": 40, "people": 1})
        self.assertEqual(self.usage("--source", "nothing")["totals"]["episodes"], 0)

    def test_episodes_limit_and_fields(self):
        doc = self.run_json("query", "episodes")
        self.assertEqual((doc["total"], doc["returned"], doc["truncated"]), (12, 12, False))
        started = [e["started"] for e in doc["episodes"]]
        self.assertEqual(started, sorted(started, reverse=True))
        self.assertEqual(doc["episodes"][0], rs.episodes_for(rs.CY, "2026-11")[-1])
        cut = self.run_json("query", "episodes", "--limit", "3", "--fields", "person,started,tool_calls")
        self.assertEqual((cut["total"], cut["returned"], cut["truncated"]), (12, 3, True))
        self.assertEqual(cut["episodes"], [
            {"person": rs.CY, "started": "2026-11-24T09:00:00Z", "tool_calls": 35},
            {"person": rs.BO, "started": "2026-11-18T09:00:00Z", "tool_calls": 15},
            {"person": rs.ANN, "started": "2026-11-17T09:00:00Z", "tool_calls": 5}])
        only = self.run_json("query", "episodes", "--activity", "writing", "--limit", "1")
        self.assertEqual((only["total"], only["returned"]), (2, 1))
        code, _, err = self.cli("query", "episodes", "--fields", "prompt_text")
        self.assertEqual(code, 1)
        self.assertIn("unknown episode field", err)

    def test_coverage(self):
        doc = self.run_json("query", "coverage")
        self.assertEqual([(r["person"], r["source"], r["captured_start"][:7]) for r in doc["coverage"]],
                         [(rs.ANN, "claude-code", "2026-10"), (rs.ANN, "claude-code", "2026-11"),
                          (rs.BO, "claude-code", "2026-10"), (rs.BO, "codex", "2026-11"),
                          (rs.CY, "cursor", "2026-10"), (rs.CY, "cursor", "2026-11")])
        self.assertEqual(sum(r["sessions"] for r in doc["coverage"]), 10)
        with rs.fixed_now():
            recent = self.run_json("query", "coverage", "--since", "20d")
        self.assertEqual([(r["person"], r["captured_end"][:10]) for r in recent["coverage"]],
                         [(rs.ANN, "2026-11-30"), (rs.BO, "2026-11-30"), (rs.CY, "2026-11-25")])
        self.assertEqual(len(self.run_json("query", "coverage", "--period", "2026-10")["coverage"]), 3)
        self.assertEqual(len(self.run_json("query", "coverage", "--source", "cursor")["coverage"]), 2)
        self.assertEqual(len(self.run_json("query", "coverage", "--team", "platform")["coverage"]), 4)

    def test_people_and_summaries(self):
        people = self.run_json("query", "people")
        self.assertEqual([p["person"] for p in people["people"]], [rs.ANN, rs.BO, rs.CY, rs.DEE])
        self.assertEqual(people["counts"], {"published": 3, "unreadable": 0, "missing": 1, "readers": 0})
        web = self.run_json("query", "people", "--team", "web")
        self.assertEqual([(p["person"], p["state"]) for p in web["people"]],
                         [(rs.CY, "published"), (rs.DEE, "missing")])
        docs = self.run_json("query", "summaries")["summaries"]
        self.assertEqual([(d["person"], d["period"]) for d in docs],
                         [(p, period) for p in rs.PEOPLE for period in rs.PERIODS])
        self.assertEqual(sum(d["totals"]["tool_calls"] for d in docs), E["totals"]["tool_calls"])
        nov = self.run_json("query", "summaries", "--period", "2026-11", "--person", rs.BO)["summaries"]
        self.assertEqual(nov, [rs.summary_for(rs.BO, "2026-11")])
        with rs.fixed_now():
            self.assertEqual(len(self.run_json("query", "summaries", "--since", "20d")["summaries"]), 3)

    def test_augmentation_adoption(self):
        doc = self.run_json("query", "augmentations")
        self.assertEqual(doc["people_total"], 3)
        self.assertEqual(doc["periods"], rs.PERIODS)
        self.assertEqual([(a["kind"], a["name"]) for a in doc["augmentations"]], sorted(E["augmentations"]))
        for item in doc["augmentations"]:
            calls, sessions, who = E["augmentations"][(item["kind"], item["name"])]
            self.assertEqual((item["calls"], item["sessions"], item["people"], item["people_list"]),
                             (calls, sessions, len(who), who))
        nov = self.run_json("query", "augmentations", "--period", "2026-11")
        self.assertEqual([(a["kind"], a["name"], a["calls"], a["sessions"], a["people_list"])
                          for a in nov["augmentations"]],
                         [("agent", "explorer", 2, 1, [rs.ANN]), ("mcp", "tracker", 6, 2, [rs.BO]),
                          ("skill", "docs-style", 2, 1, [rs.CY]), ("skill", "review", 5, 2, [rs.ANN])])
        platform = self.run_json("query", "augmentations", "--team", "platform")
        self.assertEqual(platform["people_total"], 2)
        self.assertNotIn(("skill", "docs-style"), [(a["kind"], a["name"]) for a in platform["augmentations"]])
        self.assert_people_sorted(doc)

    def test_habit_medians(self):
        doc = self.run_json("query", "habits", "--period", "2026-11")
        self.assertEqual(doc["period"], "2026-11")
        self.assertEqual([p["person"] for p in doc["people"]], rs.PEOPLE)
        for name, value in E["habit_medians_2026-11"].items():
            self.assertEqual(doc["medians"][name], value, name)
        self.assertEqual(doc["counted"]["verified_edit_share"], 2)
        self.assertEqual(doc["counted"]["test_runs"], 3)
        self.assertEqual([p["habits"]["test_runs"] for p in doc["people"]], [6, 2, 0])
        self.assertIsNone(doc["people"][2]["habits"]["verified_edit_share"])
        self.assertEqual(doc["without_summary"], [])
        self.assertEqual(self.run_json("query", "habits")["period"], "2026-11")
        october = self.run_json("query", "habits", "--period", "2026-10", "--team", "platform")
        self.assertEqual(october["medians"]["test_runs"], 2.5)
        self.assertEqual(october["medians"]["verified_edit_share"], 0.3)
        empty = self.run_json("query", "habits", "--period", "2026-09")
        self.assertEqual((empty["people"], empty["medians"], empty["without_summary"]), ([], {}, rs.PEOPLE))

    def test_no_output_orders_people_by_a_metric(self):
        seen = 0
        for argv in (["people"], ["coverage"], ["episodes"], ["summaries"], ["augmentations"],
                     ["habits", "--period", "2026-11"], ["habits", "--period", "2026-10"]) + tuple(
                         ["usage", "--by", by] for by in ("person", "team", "week", "source")):
            seen += len(self.assert_people_sorted(self.run_json("query", *argv)))
        self.assertGreater(seen, 20)
        # Bo has the fewest tool calls and Cy the fewest tokens; neither moves from slug order.
        by_person = self.usage("--by", "person")["groups"]
        self.assertEqual([g["key"] for g in by_person], rs.PEOPLE)
        self.assertEqual([g["tool_calls"] for g in by_person], [125, 70, 105])

    def test_readers_who_publish_nothing_are_listed_apart_from_missing(self):
        # Tom becomes a platform-scoped reader (any key will do: he never reads here), and both
        # readers are on the roster the way `vault join` puts them there.
        with open(self.made["outsider_key"], encoding="utf-8") as handle:
            public = [line.split(": ")[1].strip() for line in handle if line.startswith("# public key: ")][0]
        self.run_json("readers", "add", "--name", "Tom Ito", "--email", "tom@example.com", "--key", public,
                      "--scope", "platform")
        self.assertEqual(rs.readers_join_roster(self.made, tom=True), [rs.RAE, rs.TOM])
        self.run_json("sync")
        people = self.run_json("query", "people")
        self.assertEqual(people["counts"], {"published": 3, "unreadable": 0, "missing": 1, "readers": 2})
        self.assertEqual([(p["person"], p["state"]) for p in people["people"]],
                         [(rs.ANN, "published"), (rs.BO, "published"), (rs.CY, "published"), (rs.DEE, "missing"),
                          (rs.RAE, "reader"), (rs.TOM, "reader")])
        scope = {"published": rs.PEOPLE, "unreadable": [], "missing": [rs.DEE], "readers": [rs.RAE, rs.TOM]}
        for what in ("coverage", "episodes", "usage", "summaries", "augmentations", "habits"):
            self.assertEqual(self.run_json("query", what)["scope"], scope, what)
        self.assertEqual(self.usage()["totals"], E["totals"])
        platform = self.run_json("query", "people", "--team", "platform")
        self.assertEqual(platform["counts"], {"published": 2, "unreadable": 0, "missing": 0, "readers": 1})
        self.assertEqual(self.usage("--team", "platform")["scope"]["readers"], [rs.TOM])
        self.assertEqual(self.run_json("query", "habits", "--period", "2026-11")["without_summary"], [])
        code, out, _ = self.cli("query", "usage")
        self.assertEqual(code, 0)
        self.assertIn("Nothing published: %s\n" % rs.DEE, out)
        self.assertIn("Readers (read only, nothing to publish): %s, %s" % (rs.RAE, rs.TOM), out)
        code, out, _ = self.cli("query", "people")
        self.assertRegex(out, r"%s\s.*\sreader\s" % rs.RAE)

    def test_handled_failures(self):
        for argv in (["usage", "--person", "nobody@example.com"], ["coverage", "--by", "week"],
                     ["usage", "--since", "soon"], ["usage", "--since", "7d", "--period", "2026-11"],
                     ["usage", "--period", "November"], ["augmentations", "--source", "codex"],
                     ["habits", "--activity", "coding"], ["people", "--limit", "3"],
                     ["coverage", "--work-type", "Docs"], ["people", "--source", "codex"]):
            code, out, err = self.cli("query", *(argv + ["--json"]))
            self.assertEqual((code, out), (1, ""), argv)
            self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_plain_tables(self):
        for what in ("people", "coverage", "episodes", "usage", "summaries", "augmentations", "habits"):
            code, out, err = self.cli("query", what)
            self.assertEqual(code, 0, err)
            self.assertFalse(out.lstrip().startswith("{"), what)
            self.assertIn(rs.ANN if what != "usage" else "total", out)
        code, out, _ = self.cli("query", "usage", "--by", "team")
        self.assertEqual(out.splitlines()[0].split(), ["team", "episodes", "sessions", "tool_calls", "tokens",
                                                       "active_minutes", "people"])
        self.assertEqual(out.splitlines()[1].split(), ["platform", "8", "7", "195", "4850", "180", "2"])
        self.assertIn("Nothing published: " + rs.DEE, out)


if __name__ == "__main__":
    unittest.main()
