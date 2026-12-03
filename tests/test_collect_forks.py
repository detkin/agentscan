"""Forks, branches and sub-agents: a new session file that starts with a copy of its parent's
history. Each prompt is counted once, in the session it was typed in, and a sub-agent's work is
folded into the session that spawned it."""

import json

from tests.helpers import TempHomeCase
from tests.fixtures.make_fixtures import _ClaudeSession, _Home, _bash, _edit, iso

from collect import run as collector  # noqa: E402  (tests.helpers puts scripts/ on the path)

PROJ = "-Users-dev-src-billing-api"
CWD = "/Users/dev/src/billing-api"


def _parent(h):
    s = _ClaudeSession(h, "s-parent", CWD, h.at(days=3))
    s.user("build the invoice export")
    s.tools(_edit("app/export.py"))
    s.user("add tests for the empty case")
    s.tools(_edit("tests/test_export.py"), _bash("pytest -q"))
    return s


def _fork(h, parent, sid, own_prompts):
    """A new session file holding a copy of `parent` and then `own_prompts` of its own."""
    s = _ClaudeSession(h, sid, CWD, parent.t)
    s.rows = [dict(r) for r in parent.rows]
    s.mid = parent.mid
    for text in own_prompts:
        s.user(text)
        s.tools(_bash("make lint"))
    return s


class ForkTest(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.h = _Home(self.fake_home)

    def threads(self):
        return {t["id"]: t for t in collector.load_threads()}

    def write_subagent(self, sid, session_id, name="agent-1"):
        sub = (".claude", "projects", PROJ, sid, "subagents")
        self.h.jsonl(sub + (name + ".jsonl",), [
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "sessionId": session_id, "isSidechain": True,
             "message": {"role": "user", "content": "Review the export"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:05Z", "sessionId": session_id,
             "isSidechain": True, "message": {"id": "sub-%s" % sid, "role": "assistant", "content": [
                 {"type": "tool_use", "name": "Read", "input": {"file_path": "app/export.py"}}]}}])
        self.h.json(sub + (name + ".meta.json",), {"agentType": "code-reviewer"})

    def test_fork_counts_only_its_own_prompts(self):
        parent = _parent(self.h)
        parent.save(PROJ)
        _fork(self.h, parent, "s-fork", ["now wire it into the API"]).save(PROJ)
        summary = collector.collect(30)
        t = self.threads()
        self.assertEqual([p["text"] for p in t["s-parent"]["prompts"]],
                         ["build the invoice export", "add tests for the empty case"])
        self.assertEqual([p["text"] for p in t["s-fork"]["prompts"]], ["now wire it into the API"])
        self.assertEqual(summary["prompts"], 3)
        self.assertEqual(t["s-fork"]["tokens"]["output"], 400)
        self.assertEqual(t["s-parent"]["tokens"]["output"], 800)

    def test_fork_with_nothing_of_its_own_writes_no_thread(self):
        parent = _parent(self.h)
        parent.save(PROJ)
        _fork(self.h, parent, "s-fork", []).save(PROJ)
        collector.collect(30)
        self.assertEqual(sorted(self.threads()), ["s-parent"])

    def test_copied_history_is_kept_when_the_parent_file_is_gone(self):
        parent = _parent(self.h)  # never saved
        _fork(self.h, parent, "s-fork", ["now wire it into the API"]).save(PROJ)
        collector.collect(30)
        self.assertEqual(len(self.threads()["s-fork"]["prompts"]), 3)

    def test_parent_out_of_window_still_owns_its_lines(self):
        parent = _parent(self.h)
        parent.save(PROJ, when=self.h.old)
        _fork(self.h, parent, "s-fork", ["now wire it into the API"]).save(PROJ)
        collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["s-fork"])
        self.assertEqual(len(t["s-fork"]["prompts"]), 1)

    def test_copied_subagents_are_not_folded_twice(self):
        parent = _parent(self.h)
        parent.save(PROJ)
        _fork(self.h, parent, "s-fork", ["now wire it into the API"]).save(PROJ)
        self.write_subagent("s-parent", "s-parent")
        self.write_subagent("s-fork", "s-parent")  # the copy
        self.write_subagent("s-fork", "s-fork", name="agent-2")  # its own
        collector.collect(30)
        t = self.threads()
        self.assertEqual(len(t["s-parent"]["subagents"]), 1)
        self.assertEqual(len(t["s-fork"]["subagents"]), 1)

    def test_sessions_in_other_projects_are_not_treated_as_parents(self):
        parent = _parent(self.h)
        parent.save("-Users-dev-src-other")
        _fork(self.h, parent, "s-fork", ["now wire it into the API"]).save(PROJ)
        collector.collect(30)
        self.assertEqual(len(self.threads()["s-fork"]["prompts"]), 3)

    def test_session_without_session_ids_is_read_whole(self):
        s = _ClaudeSession(self.h, "s-plain", CWD, self.h.at(days=1))
        s.user("one")
        s.tools(_edit("a.py"))
        for r in s.rows:
            r.pop("sessionId", None)
        s.save(PROJ)
        _parent(self.h).save(PROJ)
        collector.collect(30)
        self.assertEqual(len(self.threads()["s-plain"]["prompts"]), 1)


# ---------------------------------------------------------------- Codex

def _meta(sid, **extra):
    payload = {"type": "session_meta", "id": sid, "cwd": CWD}
    payload.update(extra)
    return {"type": "session_meta", "timestamp": "2026-01-01T00:00:00Z", "payload": payload}


def _codex_turn(at, text, cmd, tokens):
    return [
        {"type": "event_msg", "timestamp": at, "payload": {"type": "user_message", "message": text}},
        {"type": "response_item", "timestamp": at, "payload": {
            "type": "function_call", "name": "exec_command", "call_id": "c-" + text,
            "arguments": json.dumps({"cmd": cmd})}},
        {"type": "event_msg", "timestamp": at, "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": tokens, "cached_input_tokens": 0, "output_tokens": tokens // 10}}}},
    ]


class CodexForkTest(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.h = _Home(self.fake_home)
        self.t = [iso(self.h.at(days=2, minutes=m)) for m in range(10)]
        self.parent = [_meta("cx-parent")] + _codex_turn(self.t[0], "build the export", "pytest -q", 1000) \
            + _codex_turn(self.t[1], "add a test", "pytest -q", 3000)

    def save(self, name, rows):
        self.h.jsonl((".codex", "sessions", "2026", "11", "25", "rollout-%s.jsonl" % name), rows)

    def threads(self):
        return {t["id"]: t for t in collector.load_threads()}

    def fork_rows(self, sid, **meta):
        copied = [dict(r, timestamp=self.t[5]) for r in self.parent]
        return [_meta(sid, **meta)] + copied + _codex_turn(self.t[6], "now wire the API", "make lint", 3500)

    def test_fork_keeps_its_own_id_turns_and_tokens(self):
        self.save("parent", self.parent)
        self.save("fork", self.fork_rows("cx-fork", forked_from_id="cx-parent"))
        summary = collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["cx-fork", "cx-parent"])
        self.assertEqual([p["text"] for p in t["cx-fork"]["prompts"]], ["now wire the API"])
        self.assertEqual(len(t["cx-parent"]["prompts"]), 2)
        self.assertEqual(summary["prompts"], 3)
        self.assertEqual(t["cx-fork"]["tokens"]["input"], 500)
        self.assertEqual(t["cx-parent"]["tokens"]["input"], 3000)

    def test_fork_without_its_parent_file_keeps_the_copy(self):
        self.save("fork", self.fork_rows("cx-fork", forked_from_id="cx-parent"))
        collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["cx-fork"])
        self.assertEqual(len(t["cx-fork"]["prompts"]), 3)

    def test_subagent_is_folded_into_the_session_that_spawned_it(self):
        self.save("parent", self.parent)
        self.save("sub", [_meta("cx-sub", thread_source="subagent", parent_thread_id="cx-parent",
                                agent_role="explorer")]
                  + _codex_turn(self.t[2], "survey the routing code", "rg route", 900))
        summary = collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["cx-parent"])
        self.assertEqual(summary["prompts"], 2)
        self.assertEqual(t["cx-parent"]["subagents"], [{"type": "explorer", "goal": "survey the routing code"}])
        self.assertEqual(t["cx-parent"]["tokens"]["input"], 3000)
        self.assertEqual(t["cx-parent"]["prompts"][-1]["work"], {"bash:test": 1, "sub:bash": 1})

    def test_forked_subagent_folds_without_its_copy(self):
        self.save("parent", self.parent)
        self.save("sub", self.fork_rows("cx-sub", forked_from_id="cx-parent", thread_source="subagent"))
        collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["cx-parent"])
        self.assertEqual(t["cx-parent"]["subagents"], [{"type": "subagent", "goal": "now wire the API"}])
        self.assertEqual(t["cx-parent"]["tools"], {"exec_command": 3})

    def test_subagent_without_its_parent_is_left_out(self):
        self.save("sub", [_meta("cx-sub", thread_source="subagent", parent_thread_id="cx-gone")]
                  + _codex_turn(self.t[2], "survey the routing code", "rg route", 900))
        self.assertEqual(collector.collect(30)["sessions"], 0)


# ---------------------------------------------------------------- Claude Cowork

COWORK = ("Library", "Application Support", "Claude", "local-agent-mode-sessions", "acct", "org")


class CoworkTest(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.h = _Home(self.fake_home)
        self.at = [iso(self.h.at(days=2, minutes=m)) for m in range(10)]

    def user(self, uid, text, at, replay=False):
        row = {"type": "user", "uuid": uid, "message": {"role": "user", "content": text}}
        if replay:
            row["isReplay"] = True
        else:
            row["timestamp"] = at
        return row

    def tool(self, mid, name, at):
        return {"type": "assistant", "uuid": "a-" + mid, "timestamp": at, "message": {
            "id": mid, "role": "assistant", "content": [{"type": "tool_use", "name": name, "input": {}}]}}

    def threads(self):
        return {t["id"]: t for t in collector.load_threads()}

    def test_replayed_user_lines_count_once(self):
        self.h.jsonl(COWORK + ("local_S1", "audit.jsonl"), [
            self.user("u1", "draft the plan", self.at[0]), self.user("u1", "draft the plan", None, replay=True),
            self.tool("m1", "Write", self.at[1]),
            self.user("u2", "add a budget section", self.at[2]),
            self.user("u2", "add a budget section", None, replay=True)])
        collector.collect(30)
        self.assertEqual([p["text"] for p in self.threads()["local_S1"]["prompts"]],
                         ["draft the plan", "add a budget section"])

    def test_dispatched_child_is_folded_into_its_parent(self):
        self.h.jsonl(COWORK + ("agent", "local_ditto_P", "audit.jsonl"), [
            self.user("u1", "research the vendors", self.at[0]), self.tool("m1", "WebSearch", self.at[1])])
        self.h.json(COWORK + ("agent", "local_ditto_P.json"), {"sessionType": "agent"})
        self.h.jsonl(COWORK + ("local_C", "audit.jsonl"), [
            self.user("u1", "research the vendors", self.at[2]), self.tool("m2", "Read", self.at[3])])
        self.h.json(COWORK + ("local_C.json",), {"sessionType": "dispatch_child", "parentSessionId": "local_ditto_P"})
        summary = collector.collect(30)
        t = self.threads()
        self.assertEqual(sorted(t), ["local_ditto_P"])
        self.assertEqual(summary["prompts"], 1)
        self.assertEqual(t["local_ditto_P"]["subagents"], [{"type": "dispatch", "goal": "research the vendors"}])
        self.assertEqual(t["local_ditto_P"]["prompts"][0]["work"], {"read": 1, "sub:read": 1})

    def test_child_without_its_parent_is_left_out(self):
        self.h.jsonl(COWORK + ("local_C", "audit.jsonl"), [self.user("u1", "research", self.at[0])])
        self.h.json(COWORK + ("local_C.json",), {"parentSessionId": "local_gone"})
        self.assertEqual(collector.collect(30)["sessions"], 0)


class ReplayTest(TempHomeCase):

    def test_lines_written_again_after_a_compaction_count_once(self):
        h = _Home(self.fake_home)
        s = _ClaudeSession(h, "s-long", CWD, h.at(days=1))
        s.user("build the export")
        s.tools(_edit("app/export.py"))
        s.user("log it")
        s.tools(_bash("git commit -m x"))
        for i, r in enumerate(s.rows):
            r["uuid"] = "u%d" % i
        replay = [dict(r) for r in s.rows]
        s.user("<command-name>/compact</command-name>")
        s.rows[-1]["uuid"] = "compact"
        s.rows += replay
        s.user("log it")  # typed again: a new line, a new uuid
        s.rows[-1]["uuid"] = "again"
        s.save(PROJ)
        collector.collect(30)
        t = {x["id"]: x for x in collector.load_threads()}["s-long"]
        self.assertEqual([p["text"] for p in t["prompts"]], ["build the export", "log it", "/compact", "log it"])
        self.assertEqual(t["tools"], {"Bash": 1, "Edit": 1})
