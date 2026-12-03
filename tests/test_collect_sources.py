"""Each of the 15 sources, against its synthetic store: prompt counts and the work the agent did.

Only Claude Code, Codex and Cowork fixtures follow logs seen on real machines. The rest were
written from a third-party parser's source, so these tests pin the collector to the fixtures."""

from tests.fixtures.case import FixtureHomeCase

from collect.sources import SOURCE_IDS, SOURCES, THREAD_SOURCES


def works(thread):
    return [p["work"] for p in thread["prompts"]]


class SourcesTest(FixtureHomeCase):

    def setUp(self):
        super().setUp()
        self.summary = self.collect(30)

    def test_registry_has_fifteen_sources(self):
        self.assertEqual(len(SOURCES), 15)
        self.assertEqual(sorted(THREAD_SOURCES), sorted(SOURCE_IDS))

    def test_every_source_yields_a_thread(self):
        written = {t["source"] for t in self.threads()}
        for sid in SOURCE_IDS:
            self.assertTrue(written & set(THREAD_SOURCES[sid]), "no thread from source %s" % sid)
        self.assertEqual(self.summary["sources_present"], SOURCE_IDS)
        self.assertEqual(self.summary["sources_failed"], [])
        self.assertEqual(self.summary["notes"], [])

    def test_sessions_per_thread_source(self):
        counts = {name: row["sessions"] for name, row in self.summary["sources"].items()}
        self.assertEqual(counts, {
            "amp": 1, "antigravity": 1, "claude-code": 11, "claude-cowork": 1, "cline": 1, "codex": 1,
            "copilot-chat": 2, "copilot-cli": 1, "copilot-vscode": 1, "cursor": 1, "cursor-agent": 1,
            "factory-droid": 1, "gemini-cli": 2, "goose": 1, "kilo-code": 1, "kiro": 2, "kiro-cli": 1,
            "opencode": 3, "qwen-code": 1, "roo-code": 1})

    def test_claude_code_feature_session(self):
        t = self.thread("claude-code", "s-feature")
        self.assertEqual(t["project"], "billing-api")
        self.assertEqual(works(t), [
            {},
            {"edit:docs": 1, "plan": 1, "read": 1},
            {"bash:test": 1, "edit:code": 3, "skill": 1, "sub:read": 2, "subagent": 1},
            {"bash:test": 2, "edit:code": 1},
            {"bash:commit": 1, "bash:pr": 1}])
        self.assertEqual(t["prompts"][0]["text"], "/plan")
        self.assertEqual(t["slash"], {"/plan": 1})
        self.assertEqual(t["skills"], {"export-patterns": 1})
        self.assertEqual(t["subagents"], [{"type": "code-reviewer", "goal": "Review the CSV export diff for edge cases"}])
        self.assertEqual(t["signals"], {"commit": 1, "plan_mode": 1, "pr": 1, "subagent": 1, "test": 3})
        self.assertEqual(t["tools"]["Edit"], 4)
        self.assertEqual(t["models"], ["claude-opus-5-5"])

    def test_claude_code_debug_session(self):
        t = self.thread("claude-code", "s-debug")
        self.assertEqual(works(t), [{"mcp": 2, "read": 1}, {"bash": 1, "edit:config": 1, "read": 1}, {}, {"mcp": 1}])
        self.assertEqual(t["mcp_servers"], {"datadog": 2, "linear": 1})
        self.assertEqual(t["signals"], {"clear": 1, "interrupt": 1})
        self.assertEqual(t["slash"], {"/clear": 1})

    def test_claude_code_tokens(self):
        t = self.thread("claude-code", "s-docs")  # two assistant messages
        self.assertEqual(t["tokens"], {"input": 2400, "output": 800, "cache_read": 40000, "cache_create": 600})
        for t in self.threads():
            if t["source"] == "claude-code":
                self.assertGreater(t["tokens"]["input"] + t["tokens"]["output"], 0, t["id"])
                self.assertEqual(t["models"], ["claude-opus-5-5"])

    def test_cowork(self):
        t = self.thread("claude-cowork", "local_S1")
        self.assertEqual(works(t), [{"edit:docs": 1}])
        self.assertEqual(t["project"], "cowork")

    def test_codex(self):
        t = self.thread("codex", "cx-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1, "mcp": 1}])
        self.assertEqual(t["mcp_servers"], {"linear": 1})
        self.assertEqual(t["tools"], {"apply_patch": 1, "exec_command": 1, "mcp__linear__get_issue": 1})
        self.assertEqual(t["models"], ["gpt-5.5"])
        self.assertEqual(t["project"], "billing-api")
        # The last cumulative total: 9000 input of which 4000 cached.
        self.assertEqual(t["tokens"], {"input": 5000, "output": 800, "cache_read": 4000, "cache_create": 0})

    def test_gemini_json_and_jsonl(self):
        t = self.thread("gemini-cli", "gem-json-1")
        self.assertEqual(works(t), [{"edit:code": 1, "read": 1}, {"bash:test": 1}])
        self.assertEqual(t["models"], ["gemini-3-pro"])
        self.assertEqual(t["project"], "")  # a hashed folder name is not a project name
        t = self.thread("gemini-cli", "gem-jsonl-2")
        self.assertEqual(works(t), [{"edit:docs": 1}])
        self.assertEqual(t["project"], "inference-gw")

    def test_qwen(self):
        t = self.thread("qwen-code", "qwen-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}])
        self.assertEqual(t["models"], ["qwen3-coder"])
        self.assertEqual(t["project"], "evals")

    def test_cursor_ide_composer(self):
        t = self.thread("cursor", "cur-1")
        self.assertEqual(len(t["prompts"]), 2)
        # The second prompt opens a pull request through GitHub's MCP server (`mcp_github_create_pull_request`
        # in the fixture). It is an MCP call, and it counts as a pull request like `gh pr create` does.
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}, {"mcp:pr": 1}])
        self.assertEqual(t["mcp_servers"], {"github": 1})
        self.assertEqual(t["signals"].get("pr"), 1)
        self.assertEqual(t["models"], ["claude-4.5-sonnet"])
        self.assertEqual(t["active_minutes"], 20)

    def test_cursor_cli_transcript(self):
        t = self.thread("cursor-agent", "cur-cli-2")
        self.assertEqual(works(t), [{"bash": 1, "sub:read": 1, "subagent": 1}])
        self.assertEqual(t["prompts"][0]["text"], "cursor cli: find why the autoscaler flaps")
        self.assertEqual(len(t["subagents"]), 1)
        self.assertEqual(t["project"], "api")

    def test_copilot_cli_and_agent_host(self):
        t = self.thread("copilot-cli", "cop-cli-1")
        self.assertEqual(works(t), [{"bash": 1, "edit:config": 1}])
        self.assertEqual(t["signals"], {"compact": 1})
        self.assertEqual(t["subagents"], [{"type": "explore", "goal": ""}])
        self.assertEqual(t["models"], ["gpt-5"])
        t = self.thread("copilot-vscode", "cop-vsc-2")
        self.assertEqual(works(t), [{"bash:test": 1}])

    def test_copilot_vscode_chat(self):
        t = self.thread("copilot-chat", "vs-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}, {"read": 1}])
        self.assertEqual(t["project"], "billing")
        t = self.thread("copilot-chat", "vs-flat")
        self.assertEqual(works(t), [{}])

    def test_kiro_cli_and_both_ide_generations(self):
        t = self.thread("kiro-cli", "kiro-cli-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}])
        self.assertEqual(t["signals"], {"clear": 1, "test": 1})
        t = self.thread("kiro", "sess_abc123")
        self.assertEqual(works(t), [{"edit:docs": 1}])
        self.assertEqual(t["models"], ["claude-sonnet-4.5"])
        t = self.thread("kiro", "kiro-v1-e1")
        self.assertEqual(works(t), [{"edit:other": 1}])  # the old format names the tool, not the file

    def test_opencode_three_generations(self):
        t = self.thread("opencode", "oc-root")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1, "sub:read": 1, "subagent": 1}])
        self.assertEqual(t["subagents"], [{"type": "subagent", "goal": "survey existing routing code"}])
        self.assertEqual(works(self.thread("opencode", "oc-v1")), [{"edit:code": 1}])
        self.assertEqual(works(self.thread("opencode", "oc-file")), [{}])
        self.assertEqual([t["id"] for t in self.threads() if t["source"] == "opencode" and t["id"] == "oc-child"], [])

    def test_kilo_cli(self):
        t = self.thread("kilo-code", "kilo-1")
        self.assertEqual(len(t["prompts"]), 1)
        self.assertEqual(t["project"], "sdk")

    def test_cline_and_roo(self):
        t = self.thread("cline", "1732000000000")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1, "mcp": 1}, {}])
        self.assertEqual(t["mcp_servers"], {"postgres": 1})
        self.assertEqual(works(self.thread("roo-code", "roo-1")), [{"edit:code": 1}])

    def test_antigravity(self):
        t = self.thread("antigravity", "ag-uuid-1")
        self.assertEqual(works(t), [{"bash:build": 1, "edit:code": 1}])
        self.assertEqual(t["prompts"][0]["text"], "antigravity: build a status page")

    def test_amp(self):
        t = self.thread("amp", "T-amp-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}])
        self.assertEqual(t["project"], "checkout")
        self.assertEqual(t["models"], ["claude-sonnet-4.5"])

    def test_factory_droid(self):
        t = self.thread("factory-droid", "droid-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1}])
        self.assertEqual(t["project"], "queue")

    def test_goose(self):
        t = self.thread("goose", "goose-1")
        self.assertEqual(works(t), [{"bash:test": 1, "edit:code": 1, "mcp": 1}])
        self.assertEqual(t["mcp_servers"], {"github": 1})
        self.assertEqual(t["project"], "rustlib")
