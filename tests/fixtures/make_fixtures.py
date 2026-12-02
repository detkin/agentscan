"""Build a fake HOME holding synthetic session stores for every source the collector reads.

Everything here is invented. The Claude Code, Codex and Cowork shapes follow those tools' own
logs. The shapes for every other tool were written from a third-party parser's source (CodeBurn,
github.com/getagentseal/codeburn) and each tool's published storage layout, not from real
machines, so a passing test says the collector agrees with these fixtures and nothing more.

Use:  from tests.fixtures.make_fixtures import build; build(home_dir)
      python3 tests/fixtures/make_fixtures.py <dir> [--corrupt]

The planted secrets are assembled from pieces so no scanner mistakes this file for a leak."""

import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

PLANTED_SECRETS = {
    "anthropic-style key": "sk-ant-api03-" + "FAKE" * 6,
    "sk key": "sk-" + "fakefake" * 3,
    "aws access key id": "AKIA" + "FAKE" * 4,
    "github token": "ghp_" + "FAKE" * 9,
}
PLANTED_EMAIL = "dev@example.com"
AUTOMATED_PROMPT = "Run the nightly flaky-test triage and file issues for new failures"
AUTOMATED_COUNT = 6
LONG_SESSION_PROMPTS = 95
# Text that must never reach a thread: duplicates of a session read from a better store, sessions
# older than any test window, and a file under a folder the collector must not walk into.
DUPLICATE_MARKERS = ("cursor DUPLICATE", "opencode DUPLICATE", "vscode chat DUPLICATE flat")
OLD_MARKERS = ("old work", "gemini OLD", "cursor OLD", "goose OLD")
SKIPPED_MARKERS = ("NOISE should be skipped",)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def iso(t):
    return t.isoformat().replace("+00:00", "Z")


def ms(t):
    return int(t.timestamp() * 1000)


def _touch(p, when):
    if when:
        os.utime(p, (when.timestamp(), when.timestamp()))


class _Home:
    def __init__(self, root):
        self.root = root
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.old = self.now - timedelta(days=60)

    def at(self, days=0, hours=0, minutes=0):
        return self.now - timedelta(days=days, hours=hours) + timedelta(minutes=minutes)

    def path(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    def json(self, parts, obj, when=None):
        p = self.path(*parts)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        _touch(p, when)
        return p

    def jsonl(self, parts, rows, when=None):
        p = self.path(*parts)
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        _touch(p, when)
        return p

    def text(self, parts, text):
        p = self.path(*parts)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p


# ---------------------------------------------------------------- Claude Code

class _ClaudeSession:
    def __init__(self, home, sid, cwd, start):
        self.home, self.sid, self.cwd, self.t, self.rows, self.mid = home, sid, cwd, start, [], 0

    def tick(self, s=20):
        self.t += timedelta(seconds=s)
        return iso(self.t)

    def user(self, text, gap=20):
        self.rows.append({"type": "user", "timestamp": self.tick(gap), "cwd": self.cwd, "gitBranch": "main",
                          "sessionId": self.sid, "message": {"role": "user", "content": text}})

    def tools(self, *calls):
        self.mid += 1
        content = [{"type": "text", "text": "Working on it."}]
        for name, inp in calls:
            content.append({"type": "tool_use", "id": "tu%d" % len(self.rows), "name": name, "input": inp})
        self.rows.append({"type": "assistant", "timestamp": self.tick(), "cwd": self.cwd, "sessionId": self.sid,
                          "message": {"id": "msg_%s_%d" % (self.sid, self.mid), "role": "assistant",
                                      "model": "claude-opus-5-5", "content": content,
                                      "usage": {"input_tokens": 1200, "output_tokens": 400,
                                                "cache_read_input_tokens": 20000,
                                                "cache_creation_input_tokens": 300}}})
        # Tool results come back as user messages holding tool_result blocks and no text.
        self.rows.append({"type": "user", "timestamp": self.tick(5), "cwd": self.cwd, "sessionId": self.sid,
                          "message": {"role": "user", "content": [
                              {"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}})

    def save(self, proj, when=None):
        return self.home.jsonl((".claude", "projects", proj, self.sid + ".jsonl"), self.rows, when)


def _edit(p):
    return ("Edit", {"file_path": p, "old_string": "a", "new_string": "b"})


def _bash(c):
    return ("Bash", {"command": c})


def _read(p):
    return ("Read", {"file_path": p})


def _claude_code(h):
    now = h.now
    billing = "-Users-dev-src-billing-api"

    # Feature work with plan mode, a skill, tests, a PR and a sub-agent. 5 prompts (/plan is one).
    s = _ClaudeSession(h, "s-feature", "/Users/dev/src/billing-api", (now - timedelta(days=12)).replace(hour=17))
    s.user("<command-name>/plan</command-name><command-args></command-args>")
    s.user("Let's add CSV export to the invoice report. Write a short spec first in docs/csv-export.md")
    s.tools(_read("/Users/dev/src/billing-api/app/report.py"), ("Write", {"file_path": "docs/csv-export.md"}),
            ("ExitPlanMode", {"plan": "..."}))
    s.user("looks good, build it. use the export skill")
    s.tools(("Skill", {"skill": "export-patterns"}), _edit("app/report.py"), _edit("app/csv.py"),
            _edit("app/api.py"), _bash("pytest tests/test_report.py -q"),
            ("Task", {"subagent_type": "code-reviewer", "prompt": "review"}))
    t3 = s.t
    s.user("tests fail on the empty case, fix and rerun. my token is %s fyi"
           % PLANTED_SECRETS["anthropic-style key"])
    s.tools(_edit("app/csv.py"), _bash("pytest -q"), _bash("ruff check ."))
    s.user("ship it: commit and open a PR for BILL-412")
    s.tools(_bash("git commit -am 'csv export'"), _bash("gh pr create --fill"))
    s.save(billing)
    sub = (".claude", "projects", billing, "s-feature", "subagents")
    h.jsonl(sub + ("agent-1.jsonl",), [
        {"type": "user", "timestamp": iso(t3 + timedelta(seconds=3)),
         "message": {"role": "user", "content": "Review the CSV export diff for edge cases"}},
        {"type": "assistant", "timestamp": iso(t3 + timedelta(seconds=9)),
         "message": {"id": "sub1", "role": "assistant", "content": [
             {"type": "tool_use", "name": "Read", "input": {"file_path": "app/csv.py"}},
             {"type": "tool_use", "name": "Grep", "input": {"pattern": "csv"}},
             {"type": "text", "text": "Found one edge case: empty invoices."}]}}])
    h.json(sub + ("agent-1.meta.json",), {"agentType": "code-reviewer"})

    # Debugging with two MCP servers, an interrupt and a /clear. 4 prompts.
    s = _ClaudeSession(h, "s-debug", "/Users/dev/src/deploy-tools", (now - timedelta(days=8)).replace(hour=15, minute=0))
    s.user("Investigate why model deploys time out on the GPU nodes. Check datadog logs for the last day")
    s.tools(("mcp__datadog__search_logs", {"query": "timeout"}), ("mcp__datadog__get_metric", {}),
            _read("/Users/dev/src/deploy-tools/deploy/runner.go"))
    s.user("[Request interrupted by user]")
    s.user("no, look at the readiness probe config instead")
    s.tools(_read("deploy/k8s/probe.yaml"), _edit("deploy/k8s/probe.yaml"),
            _bash("kubectl apply --dry-run=client -f deploy/k8s"))
    s.user("<command-name>/clear</command-name>", gap=4000)
    s.user("Write up the root cause in the Linear ticket INFRA-88")
    s.tools(("mcp__linear__save_comment", {"issue": "INFRA-88"}))
    s.save("-Users-dev-src-deploy-tools")

    # A session running at the same time as the one above: docs. 2 prompts.
    s = _ClaudeSession(h, "s-docs", "/Users/dev/src/handbook", (now - timedelta(days=8)).replace(hour=15, minute=5))
    s.user("Update the on-call runbook with the new escalation steps")
    s.tools(_read("runbooks/oncall.md"), _edit("runbooks/oncall.md"), _edit("runbooks/escalation.md"))
    s.user("also add a section on GPU node drains")
    s.tools(_edit("runbooks/oncall.md"))
    s.save("-Users-dev-src-handbook")

    # A personal session, for the analysis to mark sensitive. 1 prompt, no tools.
    s = _ClaudeSession(h, "s-personal", "/Users/dev/tmp", (now - timedelta(days=5)).replace(hour=22))
    s.user("help me compare two mortgage refinance offers, rates 5.1% vs 4.8% with points")
    s.tools()
    s.save("-Users-dev-tmp")

    # Automated: the same first prompt six times.
    for i in range(AUTOMATED_COUNT):
        s = _ClaudeSession(h, "s-auto-%d" % i, "/Users/dev/src/billing-api",
                           (now - timedelta(days=10 - i)).replace(hour=3))
        s.user(AUTOMATED_PROMPT)
        s.tools(_bash("go test ./..."), ("mcp__linear__save_issue", {}))
        s.save(billing)

    # Outside any test window.
    s = _ClaudeSession(h, "s-old", "/Users/dev/src/billing-api", h.old)
    s.user("old work")
    s.tools(_edit("a.py"))
    s.save(billing, when=h.old)

    # A long session, to exercise batch windows.
    s = _ClaudeSession(h, "s-long", "/Users/dev/src/inference-bench", (now - timedelta(days=2)).replace(hour=9, minute=0))
    for i in range(LONG_SESSION_PROMPTS):
        s.user("step %d: tune batch size and rerun the latency benchmark" % i, gap=90)
        s.tools(_edit("bench/config.yaml"), _bash("make test"))
    s.save("-Users-dev-src-inference-bench")

    # Things the inventory lists by name.
    os.makedirs(h.path(".claude", "skills", "export-patterns", "x"), exist_ok=True)
    h.text((".claude", "commands", "plan.md"), "plan")
    h.text((".claude", "agents", "code-reviewer.md"), "review")
    h.json((".claude.json",), {"mcpServers": {"datadog": {}, "linear": {}},
                               "projects": {"/Users/dev/src/x": {"mcpServers": {"github": {}}}}})


# ---------------------------------------------------------------- Codex and Cowork

def _codex(h):
    t0 = h.at(days=4)

    def at(seconds):
        return iso(t0 + timedelta(seconds=seconds))

    h.jsonl((".codex", "sessions", "2026", "11", "25", "rollout-abc.jsonl"), [
        {"type": "session_meta", "timestamp": at(0),
         "payload": {"type": "session_meta", "id": "cx-1", "cwd": "/Users/dev/src/billing-api"}},
        {"type": "turn_context", "timestamp": at(0), "payload": {"type": "turn_context", "model": "gpt-5.5"}},
        {"type": "event_msg", "timestamp": at(5), "payload": {"type": "user_message", "message":
            "refactor the invoice totals into a pure function, keep tests green. AWS key %s"
            % PLANTED_SECRETS["aws access key id"]}},
        {"type": "event_msg", "timestamp": at(6), "payload": {"type": "token_count", "info": None}},
        {"type": "response_item", "timestamp": at(10),
         "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "c1",
                     "input": "*** Begin Patch\n*** Update File: app/totals.py\n@@\n*** End Patch"}},
        {"type": "event_msg", "timestamp": at(12), "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 5000, "cached_input_tokens": 1000, "output_tokens": 300,
                                  "reasoning_output_tokens": 100, "total_tokens": 5300},
            "last_token_usage": {"input_tokens": 5000, "cached_input_tokens": 1000, "output_tokens": 300,
                                 "reasoning_output_tokens": 100, "total_tokens": 5300}}}},
        {"type": "response_item", "timestamp": at(20),
         "payload": {"type": "function_call", "name": "exec_command", "call_id": "c2",
                     "arguments": json.dumps({"cmd": "pytest -q"})}},
        {"type": "response_item", "timestamp": at(30),
         "payload": {"type": "function_call", "name": "linear", "call_id": "c3", "arguments": "{}"}},
        {"type": "event_msg", "timestamp": at(31),
         "payload": {"type": "mcp_tool_call_end", "call_id": "c3",
                     "invocation": {"server": "linear", "tool": "get_issue"}}},
        # Cumulative: this last total is the session's.
        {"type": "event_msg", "timestamp": at(40), "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 9000, "cached_input_tokens": 4000, "output_tokens": 800,
                                  "reasoning_output_tokens": 250, "total_tokens": 9800},
            "last_token_usage": {"input_tokens": 4000, "cached_input_tokens": 3000, "output_tokens": 500,
                                 "reasoning_output_tokens": 150, "total_tokens": 4500}}}},
    ])
    h.text((".codex", "config.toml"), '[mcp_servers.linear]\ncommand = "x"\n')


def _cowork(h):
    t1 = h.at(days=3)
    cw = ("Library", "Application Support", "Claude", "local-agent-mode-sessions", "acct", "org", "local_S1")
    h.jsonl(cw + ("audit.jsonl",), [
        {"type": "user", "_audit_timestamp": iso(t1),
         "message": {"role": "user", "content": "Draft the Q1 hiring plan doc for the platform team"}},
        {"type": "assistant", "_audit_timestamp": iso(t1 + timedelta(seconds=30)),
         "message": {"id": "cw1", "role": "assistant", "model": "claude-opus-5-5", "content": [
             {"type": "tool_use", "name": "Write", "input": {"file_path": "outputs/hiring-plan.docx"}}]}},
    ])
    h.jsonl(cw + ("outputs", "audit.jsonl"), [
        {"type": "user", "_audit_timestamp": iso(t1),
         "message": {"role": "user", "content": "NOISE should be skipped"}}])


# ---------------------------------------------------------------- Gemini CLI and Qwen Code

def _gemini_qwen(h):
    t = h.at(days=3)
    h.json((".gemini", "tmp", "a" * 64, "chats", "session-g1.json"), {
        "sessionId": "gem-json-1", "projectHash": "a" * 64, "startTime": iso(t),
        "lastUpdated": iso(t + timedelta(minutes=12)),
        "messages": [
            {"id": "m1", "timestamp": iso(t), "type": "user", "content":
                "gemini: add retry with backoff to the model download client. key %s" % PLANTED_SECRETS["sk key"]},
            {"id": "m2", "timestamp": iso(t + timedelta(minutes=2)), "type": "gemini", "model": "gemini-3-pro",
             "toolCalls": [{"name": "read_file", "args": {"absolute_path": "/r/dl/client.go"}},
                           {"name": "replace", "args": {"file_path": "/r/dl/client.go"}}]},
            {"id": "m3", "timestamp": iso(t + timedelta(minutes=6)), "type": "user",
             "content": [{"text": "gemini: now run the tests"}]},
            {"id": "m4", "timestamp": iso(t + timedelta(minutes=12)), "type": "gemini",
             "toolCalls": [{"name": "run_shell_command", "args": {"command": "go test ./dl/..."}}]},
        ]}, when=t + timedelta(minutes=12))

    t = h.at(days=2)
    h.jsonl((".gemini", "tmp", "inference-gw", "chats", "session-g2.jsonl"), [
        {"sessionId": "gem-jsonl-2", "projectHash": "b" * 64, "startTime": iso(t), "lastUpdated": iso(t),
         "kind": "main"},
        {"id": "u1", "timestamp": iso(t), "type": "user",
         "content": [{"text": "gemini jsonl: write a design note for the gateway"}]},
        {"$set": {"lastUpdated": iso(t + timedelta(minutes=4))}},
        {"id": "a1", "timestamp": iso(t + timedelta(minutes=4)), "type": "gemini",
         "toolCalls": [{"name": "write_file", "args": {"file_path": "/r/docs/gateway.md"}}]},
    ], when=t + timedelta(minutes=4))

    h.json((".gemini", "tmp", "c" * 64, "chats", "session-old.json"), {
        "sessionId": "gem-old", "startTime": iso(h.old), "lastUpdated": iso(h.old),
        "messages": [{"id": "x", "timestamp": iso(h.old), "type": "user",
                      "content": "gemini OLD should be excluded"}]}, when=h.old)

    t = h.at(days=4)
    h.jsonl((".qwen", "projects", "-home-u-evals", "chats", "q1.jsonl"), [
        {"type": "user", "timestamp": iso(t), "cwd": "/home/u/evals", "sessionId": "qwen-1",
         "message": {"role": "user", "parts": [{"text": "qwen: add a latency percentile column to the eval report"}]}},
        {"type": "assistant", "timestamp": iso(t + timedelta(minutes=3)), "model": "qwen3-coder",
         "message": {"role": "model", "parts": [
             {"functionCall": {"name": "edit", "args": {"file_path": "/r/evals/report.py"}}},
             {"functionCall": {"name": "run_shell_command", "args": {"command": "pytest -q"}}}]}},
    ], when=t + timedelta(minutes=3))


# ---------------------------------------------------------------- Cursor: editor store and transcripts

def _cursor_stamp(t):
    """The timestamp tag Cursor puts in a prompt: "Monday, Nov 30, 2026, 9:05 AM (UTC-8)"."""
    local = t - timedelta(hours=8)
    hour = local.hour % 12 or 12
    return "%s, %s %d, %d, %d:%02d %s (UTC-8)" % (_DAYS[local.weekday()], _MONTHS[local.month - 1], local.day,
                                                  local.year, hour, local.minute, "AM" if local.hour < 12 else "PM")


def _cursor(h):
    con = sqlite3.connect(h.path(".config", "Cursor", "User", "globalStorage", "state.vscdb"))
    con.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    con.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    t = h.at(days=1)
    comp = {"composerId": "cur-1", "createdAt": ms(t), "lastUpdatedAt": ms(t + timedelta(minutes=20)),
            "modelConfig": {"modelName": "claude-4.5-sonnet"},
            "fullConversationHeadersOnly": [{"bubbleId": b, "type": 1 if b in ("b1", "b4") else 2}
                                            for b in ("b1", "b2", "b3", "b4", "b5")]}
    bubbles = {
        "b1": {"type": 1, "text": "cursor: make the billing page show usage per model", "createdAt": iso(t)},
        "b2": {"type": 2, "timingInfo": {"clientRpcSendTime": ms(t + timedelta(minutes=1))},
               "toolFormerData": {"name": "edit_file",
                                  "rawArgs": json.dumps({"target_file": "/r/web/billing/page.tsx"})}},
        "b3": {"type": 2, "timingInfo": {"clientRpcSendTime": ms(t + timedelta(minutes=3))},
               "toolFormerData": {"name": "run_terminal_cmd",
                                  "params": json.dumps({"command": "npm test -- billing"})}},
        "b4": {"type": 1, "text": "cursor: open a PR for it", "createdAt": iso(t + timedelta(minutes=15))},
        "b5": {"type": 2, "timingInfo": {"clientRpcSendTime": ms(t + timedelta(minutes=20))},
               "toolFormerData": {"name": "mcp_github_create_pull_request", "rawArgs": "{}"}},
    }
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:cur-1", json.dumps(comp)))
    for bid, b in bubbles.items():
        con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("bubbleId:cur-1:" + bid, json.dumps(b).encode()))
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:cur-old", json.dumps(
        {"composerId": "cur-old", "createdAt": ms(h.old), "lastUpdatedAt": ms(h.old)})))
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)",
                ("bubbleId:cur-old:b1", json.dumps({"type": 1, "text": "cursor OLD"})))
    con.commit()
    con.close()

    tdir = (".cursor", "projects", "home-u-api", "agent-transcripts")
    # Same id as the composer in the editor store: the collector must skip it.
    h.jsonl(tdir + ("cur-1.jsonl",), [
        {"role": "user", "message": {"content": [
            {"type": "text", "text": "<user_query>cursor DUPLICATE</user_query>"}]}}], when=h.at(days=1))
    t = h.at(days=2)
    h.jsonl(tdir + ("cur-cli-2", "cur-cli-2.jsonl"), [
        {"role": "user", "message": {"content": [{"type": "text", "text":
            "<user_query>cursor cli: find why the autoscaler flaps</user_query>\n<timestamp>%s</timestamp>"
            % _cursor_stamp(t)}]}},
        {"role": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Shell", "input": {"command": "kubectl get hpa"}},
            {"type": "tool_use", "name": "Task", "input": {"description": "explore"}}]}},
    ], when=t + timedelta(minutes=30))
    h.jsonl(tdir + ("cur-cli-2", "subagents", "s1.jsonl"), [
        {"role": "user", "message": {"content": [{"type": "text", "text": "subagent goal"}]}},
        {"role": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"path": "/r/hpa.yaml"}}]}},
    ], when=t + timedelta(minutes=30))


# ---------------------------------------------------------------- GitHub Copilot: CLI, agent host, VS Code chat

def _copilot(h):
    t = h.at(days=5)
    h.text((".copilot", "session-state", "cop-cli-1", "workspace.yaml"),
           "cwd: /home/u/infra\nclient_name: copilot-cli\n")
    h.jsonl((".copilot", "session-state", "cop-cli-1", "events.jsonl"), [
        {"type": "session.start", "timestamp": iso(t), "data": {"selectedModel": "gpt-5"}},
        {"type": "user.message", "timestamp": iso(t),
         "data": {"content": "copilot cli: bump the node pool size in terraform"}},
        {"type": "assistant.message", "timestamp": iso(t + timedelta(minutes=2)), "data": {"toolRequests": [
            {"name": "str_replace_editor", "arguments": {"command": "str_replace", "path": "/r/infra/main.tf"}},
            {"name": "bash", "arguments": {"command": "terraform plan"}}]}},
        {"type": "subagent.started", "timestamp": iso(t + timedelta(minutes=3)), "data": {"agentName": "explore"}},
        {"type": "session.compaction_complete", "timestamp": iso(t + timedelta(minutes=9)),
         "data": {"success": True}},
    ], when=t + timedelta(minutes=9))

    t = h.at(days=5, hours=2)
    h.text((".copilot", "session-state", "cop-vsc-2", "workspace.yaml"),
           "cwd: /home/u/web\nclient_name: vscode-agent-host\n")
    h.jsonl((".copilot", "session-state", "cop-vsc-2", "events.jsonl"), [
        {"type": "user.message", "timestamp": iso(t),
         "data": {"content": "copilot agent host: fix the flaky login test"}},
        {"type": "assistant.message", "timestamp": iso(t + timedelta(minutes=4)), "data": {"toolRequests": [
            {"name": "run_in_terminal", "arguments": {"command": "npx playwright test login"}}]}},
    ], when=t + timedelta(minutes=4))

    ws = (".config", "Code", "User", "workspaceStorage", "9f3a")
    h.json(ws + ("workspace.json",), {"folder": "file:///home/u/billing"})
    t = h.at(days=6)
    h.jsonl(ws + ("chatSessions", "vs-1.jsonl"), [
        {"kind": 0, "v": {"sessionId": "vs-1", "creationDate": ms(t), "requests": []}},
        {"kind": 2, "k": ["requests"], "v": [{
            "message": {"text": "vscode chat: refactor invoice rounding"}, "timestamp": ms(t),
            "modelId": "copilot/claude-sonnet-4.5",
            "result": {"metadata": {"toolCallRounds": [{"toolCalls": [
                {"name": "copilot_replaceString", "arguments": json.dumps({"filePath": "/r/billing/round.py"})},
                {"name": "run_in_terminal",
                 "arguments": json.dumps({"command": "pytest tests/test_round.py"})}]}]}}}]},
        {"kind": 2, "k": ["requests"], "v": [{
            "message": {"text": "vscode chat: second turn"}, "timestamp": ms(t + timedelta(minutes=8)),
            "response": [{"kind": "toolInvocationSerialized", "toolId": "copilot_readFile"}]}]},
        {"kind": 1, "k": ["customTitle"], "v": "Invoice rounding"},
    ], when=t + timedelta(minutes=8))
    # The flat file an older build left beside the journal: the journal wins.
    h.json(ws + ("chatSessions", "vs-1.json"), {"sessionId": "vs-1", "requests": [
        {"message": {"text": "vscode chat DUPLICATE flat"}, "timestamp": ms(t)}]}, when=t)
    t = h.at(days=7)
    h.json(ws + ("chatSessions", "vs-flat.json"), {"sessionId": "vs-flat", "creationDate": ms(t), "requests": [
        {"message": {"text": "vscode chat flat: explain this regex"}, "timestamp": ms(t)}]}, when=t)


# ---------------------------------------------------------------- Kiro: CLI, IDE 2.x, IDE 1.x

def _kiro(h):
    t = h.at(days=8)
    h.json((".kiro", "sessions", "cli", "kiro-cli-1.json"),
           {"session_id": "kiro-cli-1", "cwd": "/home/u/lambda", "created_at": iso(t),
            "updated_at": iso(t + timedelta(minutes=10))})
    h.jsonl((".kiro", "sessions", "cli", "kiro-cli-1.jsonl"), [
        {"kind": "Prompt", "data": {"content": [{"kind": "text", "data":
            "kiro cli: add input validation to the handler %s" % PLANTED_SECRETS["aws access key id"]}],
            "meta": {"timestamp": int(t.timestamp())}}},
        {"kind": "AssistantMessage", "data": {"content": [
            {"kind": "toolUse", "data": {"name": "fs_write", "input": {"path": "/r/lambda/handler.py"}}},
            {"kind": "toolUse", "data": {"name": "execute_bash", "input": {"command": "pytest tests/"}}}]}},
        {"kind": "Clear", "data": {}},
    ], when=t + timedelta(minutes=10))

    t = h.at(days=9)
    sd = (".kiro", "sessions", "ws-site", "sess_abc123")
    h.json(sd + ("session.json",), {"workspacePaths": ["/home/u/site"], "modelId": "claude-sonnet-4.5"})
    h.jsonl(sd + ("messages.jsonl",), [
        {"timestamp": iso(t), "payload": {"type": "turn_start"}},
        {"timestamp": iso(t), "payload": {"type": "user", "content": "kiro ide v2: write the spec for dark mode"}},
        {"timestamp": iso(t + timedelta(minutes=5)), "payload": {
            "type": "tool_call", "toolName": "fsWrite",
            "input": {"path": "/r/site/.kiro/specs/dark-mode/requirements.md"}}},
        {"timestamp": iso(t + timedelta(minutes=6)), "payload": {"type": "assistant", "content": "done"}},
    ], when=t + timedelta(minutes=6))

    t = h.at(days=10)
    h.json((".config", "Kiro", "User", "globalStorage", "kiro.kiroagent", "0123456789abcdef0123456789abcdef",
            "e1.chat"), {
        "executionId": "kiro-v1-e1",
        "metadata": {"startTime": ms(t), "endTime": ms(t + timedelta(minutes=7)), "modelId": "claude-4"},
        "chat": [{"role": "human", "content": "kiro ide v1: rename the config loader"},
                 {"role": "bot", "content": "ok <tool_use><name>fsWrite</name><input>...</input></tool_use>"}]},
        when=t + timedelta(minutes=7))


# ---------------------------------------------------------------- OpenCode (three generations) and Kilo CLI

_V1_SCHEMA = """
CREATE TABLE session (id TEXT PRIMARY KEY, parent_id TEXT, directory TEXT, time_created INTEGER);
CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT);
CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, data TEXT);
"""


def _opencode(h):
    con = sqlite3.connect(h.path(".local", "share", "opencode", "opencode.db"))
    con.executescript("""
CREATE TABLE session_v2 (id TEXT PRIMARY KEY, parent_id TEXT, directory TEXT, time_created INTEGER);
CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, data TEXT);
""")
    t = h.at(days=11)
    con.execute("INSERT INTO session_v2 VALUES (?,?,?,?)", ("oc-root", None, "/home/u/router", ms(t)))
    con.execute("INSERT INTO session_v2 VALUES (?,?,?,?)",
                ("oc-child", "oc-root", "/home/u/router", ms(t + timedelta(minutes=2))))
    rows = [
        ("m1", "oc-root", "user", 1, t, {"text": "opencode v2: add weighted routing between two model deployments"}),
        ("m2", "oc-root", "assistant", 2, t + timedelta(minutes=1), {"model": "claude-opus", "content": [
            {"type": "tool", "name": "edit", "state": {"input": {"filePath": "/r/router/weights.go"}}},
            {"type": "tool", "name": "task", "state": {"input": {}}}]}),
        ("m3", "oc-child", "user", 1, t + timedelta(minutes=2), {"text": "survey existing routing code"}),
        ("m4", "oc-child", "assistant", 2, t + timedelta(minutes=3), {"content": [
            {"type": "tool", "name": "grep", "state": {"input": {"pattern": "route"}}}]}),
        ("m5", "oc-root", "assistant", 3, t + timedelta(minutes=9), {"content": [
            {"type": "tool", "name": "bash", "state": {"input": {"command": "go test ./router/..."}}}]}),
    ]
    for mid, sid, typ, seq, ts, data in rows:
        con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?)", (mid, sid, typ, seq, ms(ts), json.dumps(data)))
    con.commit()
    con.close()

    con = sqlite3.connect(h.path(".local", "share", "opencode", "opencode-legacy.db"))
    con.executescript(_V1_SCHEMA)
    t = h.at(days=12)
    con.execute("INSERT INTO session VALUES (?,?,?,?)", ("oc-root", None, "/home/u/router", ms(t)))  # duplicate id
    con.execute("INSERT INTO session VALUES (?,?,?,?)", ("oc-v1", None, "/home/u/cli", ms(t)))
    con.execute("INSERT INTO message VALUES (?,?,?,?)", ("v1m1", "oc-v1", ms(t), json.dumps({"role": "user"})))
    con.execute("INSERT INTO message VALUES (?,?,?,?)",
                ("v1m2", "oc-v1", ms(t + timedelta(minutes=4)), json.dumps({"role": "assistant"})))
    con.execute("INSERT INTO message VALUES (?,?,?,?)", ("dupm", "oc-root", ms(t), json.dumps({"role": "user"})))
    con.execute("INSERT INTO part VALUES (?,?,?)",
                ("p1", "v1m1", json.dumps({"type": "text", "text": "opencode v1: add --json output flag"})))
    con.execute("INSERT INTO part VALUES (?,?,?)", ("p2", "v1m2", json.dumps(
        {"type": "tool", "tool": "write", "state": {"input": {"filePath": "/r/cli/flags.go"}}})))
    con.execute("INSERT INTO part VALUES (?,?,?)",
                ("p3", "dupm", json.dumps({"type": "text", "text": "opencode DUPLICATE"})))
    con.commit()
    con.close()

    st = (".local", "share", "opencode", "storage")
    t = h.at(days=13)
    h.json(st + ("session", "projhash", "oc-file.json"),
           {"id": "oc-file", "directory": "/home/u/notes", "time": {"created": ms(t)}}, when=t)
    h.json(st + ("message", "oc-file", "fm1.json"), {"id": "fm1", "role": "user", "time": {"created": ms(t)}})
    h.json(st + ("part", "fm1", "fp1.json"),
           {"type": "text", "text": "opencode files: summarize this week's incidents"})

    con = sqlite3.connect(h.path(".local", "share", "kilo", "kilo.db"))
    con.executescript(_V1_SCHEMA)
    t = h.at(days=14)
    con.execute("INSERT INTO session VALUES (?,?,?,?)", ("kilo-1", None, "/home/u/sdk", ms(t)))
    con.execute("INSERT INTO message VALUES (?,?,?,?)", ("k1", "kilo-1", ms(t), json.dumps({"role": "user"})))
    con.execute("INSERT INTO part VALUES (?,?,?)",
                ("kp1", "k1", json.dumps({"type": "text", "text": "kilo cli: regenerate the python sdk"})))
    con.commit()
    con.close()


# ---------------------------------------------------------------- Cline (in VS Code) and Roo Code (in Cursor)

def _cline(h):
    t = h.at(days=15)
    h.json((".config", "Code", "User", "globalStorage", "saoudrizwan.claude-dev", "tasks", "1732000000000",
            "ui_messages.json"), [
        {"ts": ms(t), "type": "say", "say": "text",
         "text": "cline: wire the metrics exporter, token %s" % PLANTED_SECRETS["github token"]},
        {"ts": ms(t + timedelta(minutes=1)), "type": "say", "say": "text", "text": "assistant narration, not a prompt"},
        {"ts": ms(t + timedelta(minutes=2)), "type": "ask", "ask": "tool",
         "text": json.dumps({"tool": "editedExistingFile", "path": "src/metrics.ts"})},
        {"ts": ms(t + timedelta(minutes=3)), "type": "ask", "ask": "command", "text": "npm test"},
        {"ts": ms(t + timedelta(minutes=4)), "type": "ask", "ask": "use_mcp_server",
         "text": json.dumps({"serverName": "postgres", "toolName": "query"})},
        {"ts": ms(t + timedelta(minutes=6)), "type": "say", "say": "user_feedback", "text": "cline: also add a histogram"},
    ], when=t + timedelta(minutes=6))
    t = h.at(days=16)
    h.json((".config", "Cursor", "User", "globalStorage", "rooveterinaryinc.roo-cline", "tasks", "roo-1",
            "ui_messages.json"), [
        {"ts": ms(t), "type": "say", "say": "text", "text": "roo: port the CSV importer to streaming"},
        {"ts": ms(t + timedelta(minutes=2)), "type": "ask", "ask": "tool",
         "text": json.dumps({"tool": "newFileCreated", "path": "importer/stream.py"})},
    ], when=t + timedelta(minutes=2))


# ---------------------------------------------------------------- Antigravity, Amp, Factory Droid, Goose

def _others(h):
    t = h.at(days=17)
    h.jsonl((".gemini", "antigravity", "brain", "ag-uuid-1", ".system_generated", "logs", "transcript_full.jsonl"), [
        {"type": "USER_INPUT", "timestamp": iso(t),
         "content": "<USER_REQUEST>antigravity: build a status page</USER_REQUEST>"},
        {"type": "PLANNER_RESPONSE", "timestamp": iso(t + timedelta(minutes=3)),
         "toolCalls": [{"name": "write_to_file", "args": {"TargetFile": "/r/status/index.html"}},
                       {"name": "run_command", "args": {"CommandLine": "npm run build"}}]},
    ], when=t + timedelta(minutes=3))

    t = h.at(days=18)
    h.json((".local", "share", "amp", "threads", "T-amp-1.json"), {
        "id": "T-amp-1", "created": ms(t), "env": {"initial": {"trees": [{"displayName": "checkout"}]}},
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "amp: speed up the checkout query"}],
             "meta": {"sentAt": ms(t)}},
            {"role": "assistant", "content": [
                {"type": "tool_use", "name": "edit_file", "input": {"path": "/r/checkout/query.sql"}},
                {"type": "tool_use", "name": "Bash", "input": {"cmd": "go test ./checkout"}}],
             "usage": {"timestamp": iso(t + timedelta(minutes=5)), "model": "claude-sonnet-4.5"}},
        ]}, when=t + timedelta(minutes=5))

    t = h.at(days=19)
    h.jsonl((".factory", "sessions", "-home-u-queue", "droid-1.jsonl"), [
        {"type": "session_start", "id": "droid-1", "cwd": "/home/u/queue"},
        {"type": "message", "timestamp": iso(t),
         "message": {"role": "user", "content": [{"type": "text", "text": "droid: add a dead letter queue"}]}},
        {"type": "message", "timestamp": iso(t + timedelta(minutes=6)), "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Create", "input": {"file_path": "/r/queue/dlq.go"}},
            {"type": "tool_use", "name": "Execute", "input": {"command": "go test ./queue/..."}}]}},
    ], when=t + timedelta(minutes=6))

    con = sqlite3.connect(h.path(".local", "share", "goose", "sessions", "sessions.db"))
    con.executescript("""
CREATE TABLE sessions (id TEXT PRIMARY KEY, name TEXT, working_dir TEXT, created_at TIMESTAMP, updated_at TIMESTAMP);
CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content_json TEXT, created_timestamp INTEGER);
""")
    t = h.at(days=20)
    fmt = "%Y-%m-%d %H:%M:%S"
    con.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                ("goose-1", "lib", "/home/u/rustlib", t.strftime(fmt), t.strftime(fmt)))
    con.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                ("goose-old", "old", "/home/u/x", h.old.strftime(fmt), h.old.strftime(fmt)))
    msgs = [
        ("goose-1", "user", [{"type": "text", "text": "goose: fix the lifetime error, ping me at %s" % PLANTED_EMAIL}], t),
        ("goose-1", "assistant", [
            {"type": "toolRequest", "toolCall": {"value": {
                "name": "developer__text_editor", "arguments": {"command": "str_replace", "path": "/r/src/lib.rs"}}}},
            {"type": "toolRequest", "toolCall": {"value": {
                "name": "developer__shell", "arguments": {"command": "cargo test"}}}},
            {"type": "toolRequest", "toolCall": {"value": {"name": "github__create_issue", "arguments": {}}}}],
         t + timedelta(minutes=4)),
        ("goose-old", "user", [{"type": "text", "text": "goose OLD"}], h.old),
    ]
    for sid, role, content, ts in msgs:
        con.execute("INSERT INTO messages (session_id, role, content_json, created_timestamp) VALUES (?,?,?,?)",
                    (sid, role, json.dumps(content), int(ts.timestamp())))
    con.commit()
    con.close()


# ---------------------------------------------------------------- entry points

def build(home_dir):
    """Write every synthetic store under home_dir (a fake HOME). Returns home_dir."""
    h = _Home(home_dir)
    for part in (_claude_code, _codex, _cowork, _gemini_qwen, _cursor, _copilot, _kiro, _opencode, _cline, _others):
        part(h)
    return home_dir


def build_corrupt(home_dir):
    """Stores that are damaged: files that are not SQLite where SQLite is expected, broken JSON,
    and a JSONL file with a junk line before one good prompt. Returns home_dir."""
    h = _Home(home_dir)
    h.text((".config", "Cursor", "User", "globalStorage", "state.vscdb"), "garbage\n")
    h.text((".local", "share", "goose", "sessions", "sessions.db"), "not sqlite\n")
    h.text((".local", "share", "opencode", "opencode.db"), "also not sqlite\n")
    h.text((".gemini", "tmp", "x", "chats", "session-1.json"), '{"broken')
    h.text((".kiro", "sessions", "cli", "a.jsonl"),
           'nope\n{"kind":"Prompt","data":{"content":"corrupt store: the one readable prompt"}}\n')
    return home_dir


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: make_fixtures.py <dir> [--corrupt]")
    (build_corrupt if "--corrupt" in sys.argv[2:] else build)(sys.argv[1])
    print("fixtures written under", sys.argv[1])
