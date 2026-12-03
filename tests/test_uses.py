"""Per-prompt uses: the skills, MCP servers and sub-agent types each prompt's calls used. An episode
lists only what its own prompts used, with calls, and a summary counts from the episodes."""

import json
import os

from tests.helpers import TempHomeCase
from tests.test_summary import EMAIL, _line, _thread

from collect import connectors  # noqa: E402
from collect.core import Session  # noqa: E402
from collect.run import session_to_thread  # noqa: E402
import jsonio  # noqa: E402
import paths  # noqa: E402

A = "a" * 16
DAY = "2026-11-10T"


class UsesTest(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.assertEqual(self.cli("config", "set", "--email", EMAIL, "--name", "Ann Lee")[0], 0)
        t = _thread(A, "claude-code", "alpha", DAY + "10:00:00Z", DAY + "10:30:00Z", 20, [
            (DAY + "10:00:00Z", "plan it", {"skill": 1, "subagent": 1}),
            (DAY + "10:10:00Z", "check the tracker", {"mcp": 3}),
            (DAY + "10:20:00Z", "write it up", {"edit:docs": 1})],
            skills={"spec-writer": 1}, mcp_servers={"tracker": 3}, subagents=[{"type": "Explore", "goal": ""}])
        uses = [{"skill:spec-writer": 1, "agent:Explore": 1}, {"mcp:tracker": 3}, {}]
        for prompt, used in zip(t["prompts"], uses):
            prompt["uses"] = used
        jsonio.write_json(os.path.join(paths.threads_dir(), "claude-code", A + ".json"), t)
        jsonio.write_jsonl(paths.analysis_episodes(), [
            _line(A, 1, 1, 1, "Feature work", "planning"),
            _line(A, 2, 2, 3, "Docs", "writing")])
        code, _out, err = self.cli("episodes", "build", "--json")
        self.assertEqual(code, 0, err)

    def test_each_episode_lists_only_its_own_prompts_uses(self):
        rows = {e["ordinal"]: e for e in jsonio.read_jsonl(paths.episodes_file())}
        self.assertEqual(rows[1]["augmentations"], [{"kind": "agent", "name": "Explore", "calls": 1},
                                                    {"kind": "skill", "name": "spec-writer", "calls": 1}])
        self.assertEqual(rows[1]["skills"], ["spec-writer"])
        self.assertEqual(rows[1]["mcp_servers"], [])
        self.assertEqual(rows[2]["augmentations"], [{"kind": "mcp", "name": "tracker", "calls": 3}])
        self.assertEqual(rows[2]["skills"], [])

    def test_summary_counts_calls_from_the_episodes(self):
        code, out, err = self.cli("summary", "build", "--period", "2026-11", "--json")
        self.assertEqual(code, 0, err)
        doc = jsonio.read_json(paths.summary_file("2026-11"))
        self.assertEqual(doc["augmentations"], [
            {"kind": "agent", "name": "Explore", "calls": 1, "sessions": 1},
            {"kind": "mcp", "name": "tracker", "calls": 3, "sessions": 1},
            {"kind": "skill", "name": "spec-writer", "calls": 1, "sessions": 1}])
        self.assertTrue(json.loads(out)["summary_file"])


class CollectorUsesTest(TempHomeCase):

    def test_calls_are_counted_on_their_prompt(self):
        s = Session("x", "claude-code")
        s.add_prompt("first", None)
        s.add_tool("Skill", {"skill": "review"})
        s.add_tool("Task", {"subagent_type": "Explore"})
        s.add_prompt("second", None)
        s.add_tool("mcp__tracker__get_issue", {})
        t = session_to_thread(s, "salt")
        self.assertEqual([p["uses"] for p in t["prompts"]],
                         [{"agent:Explore": 1, "skill:review": 1}, {"mcp:tracker": 1}])

    def test_unnamed_connectors_get_a_label_everywhere(self):
        uid = "f68476be-035f-499b-8875-8b6d9276c5e6"
        s = Session("x", "claude-code")
        s.add_prompt("mail", None)
        s.add_tool("mcp__%s__search_threads" % uid, {})
        s.add_tool("mcp__%s__get_thread" % uid, {})
        s.models.add("<synthetic>")
        s.models.add("claude-opus-5-5")
        t = session_to_thread(s, "salt")
        self.assertEqual(t["mcp_servers"], {"Gmail (claude.ai connector)": 2})
        self.assertEqual(t["prompts"][0]["uses"], {"mcp:Gmail (claude.ai connector)": 2})
        self.assertEqual(t["models"], ["claude-opus-5-5"])

    def test_connector_labels(self):
        uid = "1a59c906-04da-521d-bda7-7f71b9f9e01c"
        self.assertEqual(connectors.label("linear", {"list_issues": 1}), "linear")
        self.assertEqual(connectors.label(uid, {"list_events": 2, "search_threads": 1}),
                         "Google Calendar (claude.ai connector)")
        self.assertEqual(connectors.label(uid, {"mystery": 4}), "connector 1a59c906 (claude.ai connector)")
