"""`episodes build`: validation of the analysis, computed numbers, reconciliation with the threads."""

import json
import os

from tests.fixtures.case import FixtureHomeCase
from tests.fixtures.analysis import write_analysis
from tests.helpers import TempHomeCase

import episodes  # noqa: E402
import jsonio  # noqa: E402
import paths  # noqa: E402
import schema  # noqa: E402


def io_tokens(thread):
    """What an episode's `tokens` are apportioned from: input + output, cache reads and writes left out."""
    return thread["tokens"]["input"] + thread["tokens"]["output"]

EMAIL = "ann.lee@example.com"
PERSON = "ann-lee-example-com"


class ApportionTest(TempHomeCase):
    def test_parts_sum_to_the_total(self):
        self.assertEqual(episodes.apportion(10, [1, 1, 1]), [4, 3, 3])
        self.assertEqual(episodes.apportion(1100, [9, 2]), [900, 200])
        self.assertEqual(episodes.apportion(7, [0, 5, 0]), [0, 7, 0])
        for total, weights in ((2080500, [80, 60, 50]), (1, [3, 3, 3, 3]), (999, [1, 2, 3, 4, 5])):
            self.assertEqual(sum(episodes.apportion(total, weights)), total)

    def test_no_weight_or_no_total_gives_zeros(self):
        self.assertEqual(episodes.apportion(10, [0, 0]), [0, 0])
        self.assertEqual(episodes.apportion(0, [1, 2]), [0, 0])

    def test_fold_strips_the_subagent_prefix(self):
        self.assertEqual(episodes.fold("sub:edit:code"), "edit:code")
        self.assertEqual(episodes.fold("bash:test"), "bash:test")


class EpisodesCase(FixtureHomeCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        self.collect()
        self.rows = write_analysis(self.data)

    def write_rows(self, rows):
        jsonio.write_jsonl(paths.analysis_episodes(), rows)

    def build(self):
        code, out, err = self.cli("episodes", "build", "--json")
        return code, (json.loads(out) if out.strip() else None), err

    def built(self):
        return jsonio.read_jsonl(paths.episodes_file())

    def native(self, native_id):
        found = [t for t in self.threads() if t["id"] == native_id]
        self.assertEqual(len(found), 1)
        return found[0]


class HappyPathTest(EpisodesCase):
    def test_builds_one_episode_per_analysis_line(self):
        code, doc, _err = self.build()
        self.assertEqual(code, 0)
        self.assertEqual(doc["problems"], [])
        self.assertTrue(doc["written"])
        self.assertEqual(doc["episodes"], len(self.rows))
        self.assertEqual(doc["unanalyzed"], [])
        self.assertEqual(doc["partial"], [])
        self.assertEqual(doc["sensitive"], 1)
        self.assertEqual(doc["ok"], len(self.rows) - 1)
        human = [t for t in self.threads() if not t["automated"]]
        self.assertEqual(doc["threads"], len(human))
        built = self.built()
        self.assertEqual(len(built), len(self.rows))
        self.assertEqual(sorted(doc["periods"]), sorted({e["started"][:7] for e in built}))
        for e in built:
            self.assertEqual(e["person"], PERSON)
            self.assertEqual(e["id"], "%s:%d" % (e["thread"], e["ordinal"]))

    def test_a_line_separator_inside_an_objective_does_not_split_the_analysis_line(self):
        objective = "one\u2028two\u2029three\x85four\x0cfive"
        self.rows[0]["objective"] = objective
        self.write_rows(self.rows)
        with open(paths.analysis_episodes(), "a", encoding="utf-8") as f:
            f.write("{not json\n")
        code, doc, _err = self.build()
        self.assertEqual(code, 1)
        self.assertEqual([(p["line"], p["problem"]) for p in doc["problems"]],
                         [(len(self.rows) + 1, "line is not valid JSON")])
        self.write_rows(self.rows)
        code, doc, _err = self.build()
        self.assertEqual((code, doc["problems"], doc["episodes"]), (0, [], len(self.rows)))
        self.assertIn(objective, [e["objective"] for e in self.built()])

    def test_long_session_is_three_episodes_and_personal_one_is_sensitive(self):
        self.build()
        built = self.built()
        long_eps = [e for e in built if e["session_id"] == "s-long"]
        self.assertEqual([(e["first_prompt"], e["last_prompt"]) for e in long_eps], [(1, 40), (41, 70), (71, 95)])
        self.assertEqual([e["prompts"] for e in long_eps], [40, 30, 25])
        self.assertEqual(long_eps[0]["ended"], long_eps[1]["started"])
        self.assertEqual(long_eps[2]["ended"], self.native("s-long")["ended"])
        personal = [e for e in built if e["session_id"] == "s-personal"]
        self.assertEqual([e["sensitivity"] for e in personal], ["sensitive"])
        self.assertEqual(len([e for e in built if e["session_id"] == "s-debug"]), 2)

    def test_computed_fields_of_the_feature_session(self):
        self.build()
        (e,) = [e for e in self.built() if e["session_id"] == "s-feature"]
        thread = self.native("s-feature")
        self.assertEqual(e["started"], thread["prompts"][0]["ts"])
        self.assertEqual(e["ended"], thread["ended"])
        self.assertEqual(e["prompts"], 5)
        self.assertEqual(e["tool_calls"], 16)
        self.assertEqual(e["work_mix"], {"bash:commit": 1, "bash:pr": 1, "bash:test": 3, "edit:code": 4,
                                         "edit:docs": 1, "plan": 1, "read": 3, "skill": 1, "subagent": 1})
        self.assertNotIn("sub:read", e["work_mix"])
        self.assertEqual(e["signals"], {"commit": 1, "plan_mode": 1, "pr": 1, "subagent": 1, "test": 3})
        self.assertEqual(e["subagents"], 1)
        self.assertEqual(e["skills"], ["export-patterns"])
        self.assertEqual(e["mcp_servers"], [])
        self.assertEqual(e["ticket"], "BILL-412")
        self.assertEqual(e["project"], "billing-api")
        self.assertEqual(e["tokens"], io_tokens(thread))
        self.assertEqual(e["active_minutes"], thread["active_minutes"])

    def test_signals_follow_the_prompts_and_interrupts_go_to_the_first_episode(self):
        self.build()
        first, second = [e for e in self.built() if e["session_id"] == "s-debug"]
        self.assertEqual(first["signals"], {"interrupt": 1})
        self.assertEqual(second["signals"], {"clear": 1})
        self.assertEqual(second["ticket"], "INFRA-88")

    def test_totals_reconcile_with_each_thread(self):
        self.build()
        by_thread = {}
        for e in self.built():
            by_thread.setdefault(e["thread"], []).append(e)
        for thread in self.threads():
            if thread["automated"]:
                continue
            eps = by_thread[thread["thread"]]
            calls = sum(sum(p["work"].values()) for p in thread["prompts"])
            self.assertEqual(sum(e["tool_calls"] for e in eps), calls, thread["id"])
            self.assertEqual(sum(e["prompts"] for e in eps), len(thread["prompts"]), thread["id"])
            self.assertEqual(sum(e["tokens"] for e in eps), io_tokens(thread), thread["id"])
            self.assertAlmostEqual(sum(e["active_minutes"] for e in eps), thread["active_minutes"], places=6)
            for name, count in thread["signals"].items():
                self.assertEqual(sum(e["signals"].get(name, 0) for e in eps), count, (thread["id"], name))
            for e in eps:
                self.assertIsInstance(e["tokens"], int)

    def test_tokens_are_input_plus_output_and_leave_cache_out(self):
        # The Claude Code fixture reports 1200 input, 400 output, 20000 cache read and 300 cache
        # write tokens per assistant message; only the first two are counted.
        self.build()
        thread = self.native("s-feature")
        self.assertGreater(thread["tokens"]["cache_read"], thread["tokens"]["input"])
        self.assertGreater(thread["tokens"]["cache_create"], 0)
        (e,) = [e for e in self.built() if e["session_id"] == "s-feature"]
        self.assertEqual(e["tokens"], thread["tokens"]["input"] + thread["tokens"]["output"])
        self.assertEqual(episodes.thread_tokens({"tokens": {"input": 5, "output": 7, "cache_read": 1000,
                                                            "cache_create": 100}}), 12)
        self.assertEqual(episodes.thread_tokens({"tokens": {"cache_read": 1000}}), 0)

    def test_tokens_follow_tool_call_share(self):
        self.build()
        thread = self.native("s-long")
        total = io_tokens(thread)
        eps = [e for e in self.built() if e["session_id"] == "s-long"]
        self.assertEqual([e["tool_calls"] for e in eps], [80, 60, 50])
        for e in eps:
            self.assertLessEqual(abs(e["tokens"] - total * e["tool_calls"] / 190.0), 1)

    def test_every_episode_fits_the_schema_without_local_keys(self):
        self.build()
        spec = schema.load("episode")
        for e in self.built():
            for key in episodes.LOCAL_ONLY:
                self.assertIn(key, e)
            self.assertEqual(schema.validate(episodes.shareable(e), spec), [])
            self.assertNotEqual(schema.validate(e, spec), [], "local-only keys must not fit the shared schema")

    def test_automated_threads_are_left_out(self):
        code, doc, _err = self.build()
        self.assertEqual(code, 0)
        automated = {t["thread"] for t in self.threads() if t["automated"]}
        self.assertEqual(len(automated), 6)
        self.assertFalse(automated & {e["thread"] for e in self.built()})
        self.assertFalse(automated & {u["thread"] for u in doc["unanalyzed"]})

    def test_rebuilding_gives_the_same_bytes(self):
        self.build()
        with open(paths.episodes_file(), "rb") as f:
            first = f.read()
        self.build()
        with open(paths.episodes_file(), "rb") as f:
            self.assertEqual(f.read(), first)

    def test_threads_without_analysis_are_reported_not_refused(self):
        thread = self.native("s-docs")["thread"]
        self.write_rows([r for r in self.rows if r["thread"] != thread])
        code, doc, _err = self.build()
        self.assertEqual(code, 0)
        self.assertEqual([u["thread"] for u in doc["unanalyzed"]], [thread])
        self.assertEqual(doc["unanalyzed"][0]["prompts"], 2)
        self.assertEqual(set(doc["unanalyzed"][0]), {"thread", "source", "started", "prompts"})
        self.assertNotIn(thread, {e["thread"] for e in self.built()})

    def test_partly_covered_thread_is_reported_and_keeps_its_share(self):
        thread = self.native("s-long")
        rows = [r for r in self.rows if not (r["thread"] == thread["thread"] and r["ordinal"] == 3)]
        self.write_rows(rows)
        code, doc, _err = self.build()
        self.assertEqual(code, 0)
        self.assertEqual([(p["thread"], p["covered"], p["prompts"]) for p in doc["partial"]],
                         [(thread["thread"], 70, 95)])
        eps = [e for e in self.built() if e["thread"] == thread["thread"]]
        self.assertLess(sum(e["tokens"] for e in eps), io_tokens(thread))
        self.assertLess(sum(e["active_minutes"] for e in eps), thread["active_minutes"])

    def test_plain_output_has_no_json_and_no_prompt_text(self):
        code, out, _err = self.cli("episodes", "build")
        self.assertEqual(code, 0)
        self.assertIn("episode(s)", out)
        self.assertNotIn("mortgage", out)

    def test_identity_is_required(self):
        cfg = jsonio.read_json(paths.config_file())
        cfg["identity"]["email"] = ""
        jsonio.write_json(paths.config_file(), cfg)
        code, _out, err = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 1)
        self.assertIn("identity", err)
        self.assertFalse(os.path.exists(paths.episodes_file()))


class ValidationTest(EpisodesCase):
    def row_of(self, native_id, ordinal=1):
        thread = self.native(native_id)["thread"]
        (row,) = [r for r in self.rows if r["thread"] == thread and r["ordinal"] == ordinal]
        return row

    def assert_rejected(self, *needles):
        code, doc, err = self.build()
        self.assertEqual(code, 1, doc)
        self.assertFalse(doc["written"])
        self.assertEqual(doc["episodes"], 0)
        text = " | ".join(p["problem"] for p in doc["problems"])
        for needle in needles:
            self.assertIn(needle, text)
        self.assertIn("nothing was written", err)
        self.assertFalse(os.path.exists(paths.episodes_file()))
        return doc

    def test_unknown_thread_hash(self):
        self.rows[0]["thread"] = "f" * 16
        self.write_rows(self.rows)
        doc = self.assert_rejected("unknown thread hash")
        self.assertEqual(doc["problems"][0]["line"], 1)

    def test_automated_thread(self):
        auto = [t for t in self.threads() if t["automated"]][0]
        self.rows.append({"thread": auto["thread"], "ordinal": 1, "first_prompt": 1, "last_prompt": 1,
                          "objective": "Triage", "summary": "", "sensitivity": "ok", "work_type": "Tooling",
                          "activity": "ops", "ticket": ""})
        self.write_rows(self.rows)
        doc = self.assert_rejected("automated")
        self.assertEqual(doc["problems"][0]["line"], len(self.rows))

    def test_overlapping_ranges(self):
        self.row_of("s-long", 2)["first_prompt"] = 40
        self.write_rows(self.rows)
        self.assert_rejected("overlaps")

    def test_out_of_range(self):
        self.row_of("s-long", 3)["last_prompt"] = 96
        self.write_rows(self.rows)
        self.assert_rejected("out of range", "95 prompts")

    def test_range_before_the_first_prompt_or_reversed(self):
        self.row_of("s-docs")["first_prompt"] = 0
        self.row_of("s-feature").update(first_prompt=4, last_prompt=2)
        self.write_rows(self.rows)
        doc = self.assert_rejected("prompt range 0..2", "prompt range 4..2")
        self.assertEqual(len(doc["problems"]), 2)

    def test_ordinals_not_starting_at_one(self):
        for row in [self.row_of("s-debug", 1), self.row_of("s-debug", 2)]:
            row["ordinal"] += 1
        self.write_rows(self.rows)
        self.assert_rejected("ordinals must run 1..2")

    def test_repeated_ordinal(self):
        self.row_of("s-debug", 2)["ordinal"] = 1
        self.write_rows(self.rows)
        self.assert_rejected("ordinals must run 1..2")

    def test_bad_sensitivity_and_activity(self):
        self.row_of("s-docs")["sensitivity"] = "private"
        self.row_of("s-feature")["activity"] = "hacking"
        self.write_rows(self.rows)
        self.assert_rejected("sensitivity must be one of", "activity must be one of")

    def test_empty_objective(self):
        self.row_of("s-docs")["objective"] = "   "
        self.write_rows(self.rows)
        self.assert_rejected("objective is empty")

    def test_missing_and_unknown_keys_and_wrong_types(self):
        del self.row_of("s-docs")["summary"]
        self.row_of("s-feature")["text"] = "anything"
        self.row_of("cx-1")["ordinal"] = "1"
        self.row_of("cur-1")["first_prompt"] = True
        self.write_rows(self.rows)
        self.assert_rejected("missing key 'summary'", "unknown key 'text'", "ordinal must be a whole number",
                             "must be whole numbers")

    def test_line_that_is_not_json(self):
        with open(paths.analysis_episodes(), "a", encoding="utf-8") as f:
            f.write("{not json\n[1, 2]\n")
        doc = self.assert_rejected("not valid JSON", "not a JSON object")
        self.assertEqual([p["line"] for p in doc["problems"]], [len(self.rows) + 1, len(self.rows) + 2])

    def test_every_problem_is_listed_at_once(self):
        self.rows[0]["thread"] = "f" * 16
        self.row_of("s-docs")["objective"] = ""
        self.row_of("s-long", 3)["last_prompt"] = 200
        self.row_of("s-feature")["activity"] = "x"
        self.write_rows(self.rows)
        doc = self.assert_rejected("unknown thread hash", "objective is empty", "out of range", "activity")
        self.assertEqual(len(doc["problems"]), 4)

    def test_a_rejected_build_leaves_the_previous_file_alone(self):
        self.assertEqual(self.build()[0], 0)
        with open(paths.episodes_file(), "rb") as f:
            before = f.read()
        self.row_of("s-docs")["objective"] = ""
        self.write_rows(self.rows)
        self.assertEqual(self.build()[0], 1)
        with open(paths.episodes_file(), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_problems_go_to_stderr_without_json(self):
        self.row_of("s-docs")["objective"] = ""
        self.write_rows(self.rows)
        code, out, err = self.cli("episodes", "build")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("objective is empty", err)


class AnalysisFolderTest(TempHomeCase):
    def test_build_creates_the_folders_the_analyze_mode_writes_into(self):
        # The mode appends to the analysis file and writes narratives beside it right after this command.
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        code, out, _ = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertTrue(os.path.isdir(os.path.dirname(doc["analysis_file"])))
        self.assertTrue(os.path.isdir(paths.narrative_dir()))
        self.assertFalse(os.path.exists(doc["analysis_file"]))


class NothingAnalyzedTest(EpisodesCase):
    def test_no_analysis_lines_writes_nothing_and_leaves_an_existing_file_alone(self):
        # Nothing analyzed yet and no episodes file: none is created, and the result says so.
        self.write_rows([])
        code, doc, _err = self.build()
        self.assertEqual(code, 0)
        self.assertEqual((doc["written"], doc["episodes"], doc["problems"]), (False, 0, []))
        self.assertFalse(os.path.exists(paths.episodes_file()))
        self.assertTrue(doc["unanalyzed"])                       # the sessions still waiting are reported
        code, out, _err = self.cli("episodes", "build")
        self.assertEqual(code, 0)
        self.assertIn("Nothing was written", out)
        self.assertNotIn("Wrote 0 episode(s)", out)
        # A file from an earlier build survives an analysis file that has been emptied or removed.
        self.write_rows(self.rows)
        self.assertTrue(self.build()[1]["written"])
        with open(paths.episodes_file(), "rb") as handle:
            before = handle.read()
        self.assertTrue(before)
        for emptied in (lambda: self.write_rows([]), lambda: os.remove(paths.analysis_episodes())):
            emptied()
            code, doc, _err = self.build()
            self.assertEqual((code, doc["written"]), (0, False))
            with open(paths.episodes_file(), "rb") as handle:
                self.assertEqual(handle.read(), before)


class PullRequestSignalTest(EpisodesCase):
    def test_a_pull_request_opened_through_an_mcp_server_counts_like_gh_pr_create(self):
        # The Cursor fixture session opens a pull request with GitHub's MCP tool in its second prompt.
        thread = self.native("cur-1")
        self.assertEqual(thread["signals"].get("pr"), 1)
        self.assertEqual(thread["prompts"][1]["work"], {"mcp:pr": 1})
        self.assertEqual(self.build()[0], 0)
        mine = [e for e in self.built() if e["thread"] == thread["thread"]]
        self.assertTrue(mine)
        self.assertEqual(sum(e["signals"].get("pr", 0) for e in mine), 1)
        # In what is shared it is an MCP call like any other: no new work kind leaves the machine.
        self.assertEqual(sum(e["work_mix"].get("mcp", 0) for e in mine), 1)
        for episode in mine:
            self.assertNotIn("mcp:pr", episode["work_mix"])
        self.assertEqual(self.cli("summary", "build", "--period", mine[0]["started"][:7])[0], 0)
        summary = jsonio.read_json(paths.summary_file(mine[0]["started"][:7]))
        shell_prs = sum(e["work_mix"].get("bash:pr", 0) for e in self.built()
                        if e["started"][:7] == mine[0]["started"][:7] and e["sensitivity"] == "ok")
        self.assertEqual(summary["habits"]["prs"], shell_prs + 1)
