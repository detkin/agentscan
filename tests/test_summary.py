"""`summary build`: hand-computed totals over a hand-built data root, schema, narrative merge."""

import itertools
import json
import os
from unittest import mock

from tests.fixtures.case import FixtureHomeCase
from tests.fixtures.analysis import write_analysis, write_narrative
from tests.helpers import TempHomeCase

import jsonio  # noqa: E402
import paths  # noqa: E402
import schema  # noqa: E402

EMAIL = "ann.lee@example.com"
PERSON = "ann-lee-example-com"
A, B, C, D, E = ("a" * 16, "b" * 16, "c" * 16, "d" * 16, "e" * 16)


def _thread(thread, source, project, started, ended, minutes, prompts, **extra):
    record = {"schema_version": 1, "id": "native-" + thread[0], "thread": thread, "source": source,
              "project": project, "started": started, "ended": ended, "active_minutes": minutes,
              "models": ["model-a"], "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0},
              "prompts": [{"n": i, "ts": ts, "text": text, "work": work}
                          for i, (ts, text, work) in enumerate(prompts, 1)],
              "subagents": [], "tools": {}, "skills": {}, "mcp_servers": {}, "slash": {}, "signals": {},
              "automated": False, "first_prompt_fingerprint": ""}
    record.update(extra)
    return record


def _line(thread, ordinal, first, last, work_type, activity, sensitivity="ok", ticket=""):
    return {"thread": thread, "ordinal": ordinal, "first_prompt": first, "last_prompt": last,
            "objective": "Objective %s %d" % (thread[0], ordinal), "summary": "Summary.",
            "sensitivity": sensitivity, "work_type": work_type, "activity": activity, "ticket": ticket}


class HandBuiltCase(TempHomeCase):
    """Three November threads, one December thread and one automated thread, written by hand.

    A (claude-code, alpha, 10:00-10:30 on the 10th, 20 active minutes, 1100 input + output tokens and
    200 cache-read tokens that are not counted), five prompts:
        1 10:00  edit:code 2, bash:test 1, skill 1      4 calls
        2 10:05  edit:code 1                            1
        3 10:10  read 2, sub:read 1, subagent 1         4
        4 10:20  /clear                                 0
        5 10:21  edit:docs 1, bash:build 1              2
      episodes A1 = prompts 1-3 (9 calls), A2 = prompts 4-5 (2 calls).
      tokens 1100 by calls 9:2 -> 900, 200.
      time weights 300 + 300 + 600 | 60 + 540 = 1200 : 600 of 20 minutes -> 13.3, 6.7.
    B (codex, beta, 10:15-10:45 on the 10th, 10 active minutes, no tokens), two prompts:
        1 10:15  edit:code 1         ok
        2 10:40  mcp 2               sensitive
      time weights min(1500, 900) = 900 : 300 of 10 minutes -> 7.5, 2.5.
    C (cursor, alpha, the 12th, one prompt with no recorded work).
    D (claude-code, gamma, 1 December): must not count in November.
    E automated: never analysed.
    """

    def setUp(self):
        super().setUp()
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        day = "2026-11-10T"
        threads = [
            _thread(A, "claude-code", "alpha", day + "10:00:00Z", day + "10:30:00Z", 20, [
                (day + "10:00:00Z", "first task", {"edit:code": 2, "bash:test": 1, "skill": 1}),
                (day + "10:05:00Z", "more", {"edit:code": 1}),
                (day + "10:10:00Z", "look around", {"read": 2, "sub:read": 1, "subagent": 1}),
                (day + "10:20:00Z", "/clear", {}),
                (day + "10:21:00Z", "write it up", {"edit:docs": 1, "bash:build": 1})],
                tokens={"input": 700, "output": 400, "cache_read": 200, "cache_create": 0},
                skills={"deploy-check": 2}, subagents=[{"type": "explorer", "goal": ""}],
                signals={"test": 1, "build": 1, "subagent": 1, "clear": 1, "interrupt": 2},
                tools={"Edit": 4, "Bash": 2, "Read": 3}, slash={"/clear": 1}),
            _thread(B, "codex", "beta", day + "10:15:00Z", day + "10:45:00Z", 10, [
                (day + "10:15:00Z", "fix it", {"edit:code": 1}),
                (day + "10:40:00Z", "private matter", {"mcp": 2})],
                mcp_servers={"bank": 2}, tools={"apply_patch": 1, "bank": 2}),
            _thread(C, "cursor", "alpha", "2026-11-12T09:00:00Z", "2026-11-12T09:00:00Z", 0, [
                ("2026-11-12T09:00:00Z", "explain this", {})]),
            _thread(D, "claude-code", "gamma", "2026-12-01T09:00:00Z", "2026-12-01T09:10:00Z", 5, [
                ("2026-12-01T09:00:00Z", "december work", {"edit:code": 5})]),
            _thread(E, "claude-code", "alpha", day + "03:00:00Z", day + "03:01:00Z", 1, [
                (day + "03:00:00Z", "nightly job", {"bash:test": 9})], automated=True, signals={"test": 9}),
        ]
        for t in threads:
            jsonio.write_json(os.path.join(paths.threads_dir(), t["source"], t["thread"] + ".json"), t)
        self.lines = [
            _line(A, 1, 1, 3, "Feature work", "coding"),
            _line(A, 2, 4, 5, "Docs", "writing"),
            _line(B, 1, 1, 1, "Bug fixing", "debugging"),
            _line(B, 2, 2, 2, "Personal", "other", sensitivity="sensitive"),
            _line(C, 1, 1, 1, "Feature work", "research"),
            _line(D, 1, 1, 1, "Feature work", "coding"),
        ]
        jsonio.write_jsonl(paths.analysis_episodes(), self.lines)
        code, _out, err = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 0, err)

    def summary(self, period="2026-11"):
        code, out, err = self.cli("summary", "build", "--period", period, "--json")
        self.assertEqual(code, 0, err)
        return jsonio.read_json(paths.summary_file(period)), json.loads(out)


class HandComputedTest(HandBuiltCase):
    def test_episode_numbers(self):
        eps = {e["id"]: e for e in jsonio.read_jsonl(paths.episodes_file())}
        a1, a2, b1, b2 = eps[A + ":1"], eps[A + ":2"], eps[B + ":1"], eps[B + ":2"]
        self.assertEqual((a1["tool_calls"], a2["tool_calls"]), (9, 2))
        self.assertEqual((a1["tokens"], a2["tokens"]), (900, 200))
        self.assertEqual((a1["active_minutes"], a2["active_minutes"]), (13.3, 6.7))
        self.assertEqual((b1["active_minutes"], b2["active_minutes"]), (7.5, 2.5))
        self.assertEqual(a1["work_mix"], {"bash:test": 1, "edit:code": 3, "read": 3, "skill": 1, "subagent": 1})
        self.assertEqual(a1["signals"], {"interrupt": 2, "subagent": 1, "test": 1})
        self.assertEqual(a2["signals"], {"build": 1, "clear": 1})
        self.assertEqual((a1["started"], a1["ended"]), ("2026-11-10T10:00:00Z", "2026-11-10T10:20:00Z"))
        self.assertEqual((a2["started"], a2["ended"]), ("2026-11-10T10:20:00Z", "2026-11-10T10:30:00Z"))
        self.assertEqual((a1["skills"], a2["skills"]), (["deploy-check"], []))
        self.assertEqual((b1["mcp_servers"], b2["mcp_servers"]), ([], ["bank"]))
        self.assertEqual(a1["session_id"], "native-a")

    def test_november_summary_matches_the_hand_count(self):
        doc, result = self.summary()
        self.assertEqual(schema.validate(doc, schema.load("summary")), [])
        self.assertEqual(doc["person"], PERSON)
        self.assertEqual(doc["period"], "2026-11")
        self.assertEqual(doc["scanner_version"], "0.1.0")
        self.assertEqual(doc["sources"], [
            {"source": "claude-code", "sessions": 1, "episodes": 2, "tool_calls": 11, "tokens": 1100,
             "has_token_data": True},
            {"source": "codex", "sessions": 1, "episodes": 1, "tool_calls": 1, "tokens": 0, "has_token_data": False},
            {"source": "cursor", "sessions": 1, "episodes": 1, "tool_calls": 0, "tokens": 0, "has_token_data": False}])
        self.assertEqual(doc["totals"], {"sessions": 3, "episodes": 4, "prompts": 7, "tool_calls": 12,
                                         "tokens": 1100, "active_minutes": 27.5, "active_days": 2, "projects": 2})
        self.assertEqual(doc["work_mix"], {"bash:build": 1, "bash:test": 1, "edit:code": 4, "edit:docs": 1,
                                           "read": 3, "skill": 1, "subagent": 1})
        self.assertEqual(doc["work_types"], [
            {"label": "Feature work", "episodes": 2, "tool_calls": 9, "active_minutes": 13.3},
            {"label": "Docs", "episodes": 1, "tool_calls": 2, "active_minutes": 6.7},
            {"label": "Bug fixing", "episodes": 1, "tool_calls": 1, "active_minutes": 7.5}])
        self.assertEqual(doc["task_types"], [
            {"activity": "coding", "episodes": 1, "tool_calls": 9, "active_minutes": 13.3},
            {"activity": "writing", "episodes": 1, "tool_calls": 2, "active_minutes": 6.7},
            {"activity": "debugging", "episodes": 1, "tool_calls": 1, "active_minutes": 7.5},
            {"activity": "research", "episodes": 1, "tool_calls": 0, "active_minutes": 0}])
        self.assertEqual(doc["augmentations"], [
            {"kind": "agent", "name": "explorer", "calls": 1, "sessions": 1},
            {"kind": "skill", "name": "deploy-check", "calls": 2, "sessions": 1}])
        self.assertEqual(doc["habits"], {
            "tool_calls_per_prompt": 1.71, "verified_edit_share": 0.5, "plan_mode_uses": 0, "todo_uses": 0,
            "subagent_launches": 1, "peak_parallel_sessions": 2, "test_runs": 1, "build_runs": 1, "commits": 0,
            "prs": 0, "interrupts": 2, "clears": 1, "compactions": 0})
        self.assertEqual(doc["private"], {"episodes": 1, "sessions": 1, "tool_calls": 2})
        self.assertEqual(doc["narrative"], {"workflows": [], "patterns": [], "try_next": []})
        self.assertEqual(result["totals"], doc["totals"])
        self.assertEqual(result["private"], doc["private"])
        self.assertFalse(result["has_narrative"])
        self.assertEqual(result["summary_file"], paths.summary_file("2026-11"))

    def test_sensitive_work_shows_only_under_private(self):
        doc, _result = self.summary()
        text = json.dumps(doc)
        self.assertNotIn("bank", text)
        self.assertNotIn("Personal", text)
        self.assertNotIn("mcp", doc["work_mix"])

    def test_december_holds_only_the_december_thread(self):
        doc, _result = self.summary("2026-12")
        self.assertEqual(doc["totals"], {"sessions": 1, "episodes": 1, "prompts": 1, "tool_calls": 5, "tokens": 0,
                                         "active_minutes": 5, "active_days": 1, "projects": 1})
        self.assertEqual(doc["habits"]["peak_parallel_sessions"], 1)
        self.assertEqual(doc["habits"]["verified_edit_share"], 0.0)

    def test_an_empty_month_is_a_valid_summary(self):
        doc, _result = self.summary("2026-10")
        self.assertEqual(schema.validate(doc, schema.load("summary")), [])
        self.assertEqual(doc["totals"]["episodes"], 0)
        self.assertEqual(doc["sources"], [])
        self.assertIsNone(doc["habits"]["verified_edit_share"])
        self.assertEqual(doc["habits"]["tool_calls_per_prompt"], 0.0)

    def test_rebuilding_unchanged_data_keeps_the_file_and_a_change_restamps_it(self):
        ticks = itertools.count(10)                       # every call to now_iso() is an hour later
        with mock.patch.object(jsonio, "now_iso", side_effect=lambda: "2026-12-01T%02d:00:00Z" % next(ticks)):
            first, _r = self.summary()
            with open(paths.summary_file("2026-11"), encoding="utf-8") as f:
                text_one = f.read()
            self.cli("episodes", "build", "--json")
            self.summary()
            with open(paths.summary_file("2026-11"), encoding="utf-8") as f:
                text_two = f.read()
            # Nothing changed, so the file is byte for byte the same and a publish has nothing to send.
            self.assertEqual(text_one, text_two)
            self.assertEqual(json.loads(text_two)["generated_at"], "2026-12-01T10:00:00Z")
            # A real change gets the time of the build that made it.
            jsonio.write_json(paths.narrative_file("2026-11"),
                              {"workflows": [], "patterns": [{"name": "Small steps", "evidence": "Short episodes."}],
                               "try_next": []})
            self.summary()
            changed = jsonio.read_json(paths.summary_file("2026-11"))
            self.assertGreater(changed["generated_at"], "2026-12-01T10:00:00Z")
            self.assertEqual(dict(changed, generated_at="", narrative=None),
                             dict(json.loads(text_one), generated_at="", narrative=None))

    def test_bad_period_and_missing_episodes(self):
        code, _out, err = self.cli("summary", "build", "--period", "2026-13")
        self.assertEqual(code, 1)
        self.assertIn("--period", err)
        os.remove(paths.episodes_file())
        code, _out, err = self.cli("summary", "build", "--period", "2026-11")
        self.assertEqual(code, 1)
        self.assertIn("episodes build", err)
        self.assertFalse(os.path.exists(paths.summary_file("2026-11")))


class NarrativeTest(HandBuiltCase):
    GOOD = {"workflows": [{"title": "Spec then build", "description": "A spec comes first.", "episodes": 2}],
            "patterns": [{"name": "Checks its work", "evidence": "0.5 of edit prompts ran a test or build."}],
            "try_next": [{"title": "Plan first", "why": "Plan mode was not used."}]}

    def write(self, doc):
        jsonio.write_json(paths.narrative_file("2026-11"), doc)

    def assert_rejected(self, doc, needle):
        self.write(doc)
        code, out, err = self.cli("summary", "build", "--period", "2026-11", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("malformed", err)
        self.assertIn(needle, err)
        self.assertFalse(os.path.exists(paths.summary_file("2026-11")))

    def test_narrative_is_merged(self):
        self.write(self.GOOD)
        doc, result = self.summary()
        self.assertEqual(doc["narrative"], self.GOOD)
        self.assertTrue(result["has_narrative"])
        self.assertEqual(schema.validate(doc, schema.load("summary")), [])
        other, _r = self.summary("2026-12")
        self.assertEqual(other["narrative"], {"workflows": [], "patterns": [], "try_next": []})

    def test_unknown_keys_are_rejected(self):
        bad = json.loads(json.dumps(self.GOOD))
        bad["patterns"][0]["score"] = 9
        self.assert_rejected(bad, "score")
        bad = dict(self.GOOD, grades=[])
        self.assert_rejected(bad, "grades")

    def test_missing_keys_and_wrong_types_are_rejected(self):
        self.assert_rejected({"workflows": [], "patterns": []}, "try_next")
        bad = json.loads(json.dumps(self.GOOD))
        del bad["workflows"][0]["episodes"]
        self.assert_rejected(bad, "episodes")
        bad = json.loads(json.dumps(self.GOOD))
        bad["workflows"][0]["episodes"] = "many"
        self.assert_rejected(bad, "episodes")
        self.assert_rejected(["not", "an", "object"], "expected object")

    def test_empty_text_and_too_many_suggestions_are_rejected(self):
        bad = json.loads(json.dumps(self.GOOD))
        bad["try_next"][0]["why"] = " "
        self.assert_rejected(bad, "try_next[0].why")
        bad = dict(self.GOOD, try_next=[{"title": "T%d" % i, "why": "W"} for i in range(4)])
        self.assert_rejected(bad, "more than 3")

    def test_invalid_json_is_rejected(self):
        os.makedirs(os.path.dirname(paths.narrative_file("2026-11")), exist_ok=True)
        with open(paths.narrative_file("2026-11"), "w", encoding="utf-8") as f:
            f.write("{nope")
        code, _out, err = self.cli("summary", "build", "--period", "2026-11")
        self.assertEqual(code, 1)
        self.assertIn("not valid JSON", err)


class FixtureSummaryTest(FixtureHomeCase):
    """The same build over the synthetic home, where the month depends on today's date."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        self.collect()
        write_analysis(self.data)
        code, out, err = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 0, err)
        self.periods = json.loads(out)["periods"]
        self.episodes = jsonio.read_jsonl(paths.episodes_file())

    def test_every_period_validates_and_counts_only_ok_episodes(self):
        seen = {"episodes": 0, "tool_calls": 0, "private": 0}
        for period in self.periods:
            narrative = write_narrative(self.data, period)
            code, _out, err = self.cli("summary", "build", "--period", period, "--json")
            self.assertEqual(code, 0, err)
            doc = jsonio.read_json(paths.summary_file(period))
            self.assertEqual(schema.validate(doc, schema.load("summary")), [])
            self.assertEqual(doc["narrative"], narrative)
            mine = [e for e in self.episodes if e["started"][:7] == period]
            ok = [e for e in mine if e["sensitivity"] == "ok"]
            self.assertEqual(doc["totals"]["episodes"], len(ok))
            self.assertEqual(doc["totals"]["sessions"], len({e["thread"] for e in ok}))
            self.assertEqual(doc["totals"]["prompts"], sum(e["prompts"] for e in ok))
            self.assertEqual(doc["totals"]["tool_calls"], sum(e["tool_calls"] for e in ok))
            self.assertEqual(doc["totals"]["tokens"], sum(e["tokens"] for e in ok))
            self.assertEqual(sum(s["episodes"] for s in doc["sources"]), len(ok))
            self.assertEqual(sum(s["tool_calls"] for s in doc["sources"]), doc["totals"]["tool_calls"])
            self.assertEqual(sum(w["episodes"] for w in doc["work_types"]), len(ok))
            self.assertEqual(sum(t["episodes"] for t in doc["task_types"]), len(ok))
            self.assertEqual(sum(doc["work_mix"].values()), doc["totals"]["tool_calls"])
            self.assertEqual(doc["private"]["episodes"], len(mine) - len(ok))
            self.assertNotIn("Personal", [w["label"] for w in doc["work_types"]])
            for source in doc["sources"]:
                self.assertEqual(source["has_token_data"], source["source"] in ("claude-code", "codex"))
            seen["episodes"] += doc["totals"]["episodes"]
            seen["tool_calls"] += doc["totals"]["tool_calls"]
            seen["private"] += doc["private"]["episodes"]
        self.assertEqual(seen["private"], 1)
        self.assertEqual(seen["episodes"], len(self.episodes) - 1)
        self.assertEqual(seen["tool_calls"], sum(e["tool_calls"] for e in self.episodes))

    def test_overlapping_sessions_and_habit_counts(self):
        debug = [e for e in self.episodes if e["session_id"] == "s-debug"][0]
        period = debug["started"][:7]
        self.cli("summary", "build", "--period", period)
        habits = jsonio.read_json(paths.summary_file(period))["habits"]
        self.assertGreaterEqual(habits["peak_parallel_sessions"], 2)   # s-debug and s-docs overlap
        self.assertGreaterEqual(habits["interrupts"], 1)
        self.assertGreaterEqual(habits["clears"], 1)

    def test_rebuild_is_byte_identical_apart_from_generated_at(self):
        period = self.periods[0]
        texts = []
        for _ in range(2):
            self.cli("episodes", "build")
            self.cli("summary", "build", "--period", period)
            with open(paths.summary_file(period), encoding="utf-8") as f:
                text = f.read()
            texts.append(text.replace(json.loads(text)["generated_at"], "T"))
        self.assertEqual(texts[0], texts[1])
