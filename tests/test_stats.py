"""`stats`: the summary plus private detail, and never any prompt text."""

import json

from tests.fixtures.case import FixtureHomeCase
from tests.fixtures.analysis import write_analysis, write_narrative
from tests.fixtures.make_fixtures import AUTOMATED_PROMPT, PLANTED_SECRETS

from tests.test_summary import A, B, HandBuiltCase

import jsonio  # noqa: E402
import paths  # noqa: E402

EMAIL = "ann.lee@example.com"
DETAIL_KEYS = {"episodes", "projects", "days", "tools", "slash_commands", "sensitive_episodes", "unanalyzed",
               "partial", "thin_sources", "automated_sessions", "installed", "coverage"}


class HandBuiltStatsTest(HandBuiltCase):
    def stats(self, period="2026-11"):
        code, out, err = self.cli("stats", "--period", period, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_shape_and_summary_match(self):
        doc = self.stats()
        self.assertEqual(set(doc), {"period", "person", "summary", "detail"})
        self.assertEqual(set(doc["detail"]), DETAIL_KEYS)
        self.cli("summary", "build", "--period", "2026-11")
        saved = jsonio.read_json(paths.summary_file("2026-11"))
        for key in saved:
            if key != "generated_at":
                self.assertEqual(doc["summary"][key], saved[key], key)

    def test_stats_writes_nothing(self):
        self.stats()
        import os  # noqa: PLC0415
        self.assertFalse(os.path.exists(paths.summary_file("2026-11")))

    def test_hand_counted_detail(self):
        detail = self.stats()["detail"]
        self.assertEqual(detail["projects"], [
            {"project": "alpha", "sessions": 2, "episodes": 3, "prompts": 6, "tool_calls": 11, "active_minutes": 20},
            {"project": "beta", "sessions": 1, "episodes": 1, "prompts": 1, "tool_calls": 1, "active_minutes": 7.5}])
        self.assertEqual(detail["days"], [{"date": "2026-11-10", "sessions": 2, "prompts": 6},
                                          {"date": "2026-11-12", "sessions": 1, "prompts": 1}])
        self.assertEqual(detail["tools"][:2], [{"tool": "Edit", "calls": 4}, {"tool": "Read", "calls": 3}])
        self.assertEqual(detail["slash_commands"], [{"command": "/clear", "uses": 1}])
        self.assertEqual(detail["sensitive_episodes"], 1)
        self.assertEqual(detail["automated_sessions"], 1)
        self.assertEqual(detail["unanalyzed"], [])
        self.assertEqual(detail["thin_sources"], [{"source": "cursor", "prompts": 1, "tool_calls": 0}])
        self.assertEqual([e["id"] for e in detail["episodes"]], [A + ":1", B + ":1", A + ":2", "c" * 16 + ":1"])

    def test_sensitive_episode_is_a_count_and_nothing_else(self):
        text = json.dumps(self.stats()["detail"]["episodes"]) + json.dumps(self.stats()["detail"]["projects"])
        self.assertNotIn(B + ":2", text)
        self.assertNotIn("Personal", text)

    def test_unanalyzed_threads_are_listed_for_their_month(self):
        jsonio.write_jsonl(paths.analysis_episodes(), [row for row in self.lines if row["thread"] != "c" * 16])
        self.cli("episodes", "build")
        self.assertEqual([u["thread"] for u in self.stats()["detail"]["unanalyzed"]], ["c" * 16])
        self.assertEqual(self.stats("2026-12")["detail"]["unanalyzed"], [])

    def test_plain_output_and_errors(self):
        code, out, _err = self.cli("stats", "--period", "2026-11")
        self.assertEqual(code, 0)
        self.assertIn("sensitive episodes (counted only): 1", out)
        code, _out, err = self.cli("stats", "--period", "November")
        self.assertEqual(code, 1)
        self.assertIn("--period", err)


class FixtureStatsTest(FixtureHomeCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        self.collect()
        write_analysis(self.data)
        code, out, err = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 0, err)
        self.periods = json.loads(out)["periods"]

    def test_no_prompt_text_in_any_output(self):
        prompts = {p["text"] for t in self.threads() for p in t["prompts"]}
        needles = {text for text in prompts if not text.startswith("/")}
        needles |= {text[:40] for text in needles if len(text) > 40}
        needles |= {AUTOMATED_PROMPT, "mortgage", "refinance", "invoice report", "escalation steps", "step 3:"}
        needles |= set(PLANTED_SECRETS.values())
        self.assertGreater(len(needles), 30)
        outputs = []
        for period in self.periods:
            write_narrative(self.data, period)
            for argv in (("stats", "--period", period, "--json"), ("stats", "--period", period),
                         ("summary", "build", "--period", period, "--json"), ("episodes", "build", "--json")):
                code, out, err = self.cli(*argv)
                self.assertEqual(code, 0, err)
                outputs.append(out + err)
            with open(paths.summary_file(period), encoding="utf-8") as f:
                outputs.append(f.read())
        with open(paths.episodes_file(), encoding="utf-8") as f:
            outputs.append(f.read())
        blob = "\n".join(outputs)
        for needle in sorted(needles):
            self.assertNotIn(needle, blob)

    def test_detail_over_the_fixtures(self):
        seen_thin, sensitive, automated = set(), 0, 0
        for period in self.periods:
            code, out, err = self.cli("stats", "--period", period, "--json")
            self.assertEqual(code, 0, err)
            doc = json.loads(out)
            detail, summary = doc["detail"], doc["summary"]
            self.assertEqual(set(detail), DETAIL_KEYS)
            self.assertEqual(len(detail["episodes"]), summary["totals"]["episodes"])
            self.assertEqual(sum(p["episodes"] for p in detail["projects"]), summary["totals"]["episodes"])
            self.assertEqual(sum(d["prompts"] for d in detail["days"]), summary["totals"]["prompts"])
            self.assertEqual(len(detail["days"]), summary["totals"]["active_days"])
            self.assertEqual(detail["sensitive_episodes"], summary["private"]["episodes"])
            self.assertEqual(detail["installed"]["skills"], ["export-patterns"])
            self.assertIn("claude-code", detail["coverage"]["sources"])
            self.assertNotIn("tmp", [p["project"] for p in detail["projects"]])   # the personal session's folder
            seen_thin |= {s["source"] for s in detail["thin_sources"]}
            sensitive += detail["sensitive_episodes"]
            automated += detail["automated_sessions"]
        self.assertIn("kilo-code", seen_thin)
        self.assertNotIn("claude-code", seen_thin)
        self.assertEqual(sensitive, 1)
        self.assertEqual(automated, 6)
