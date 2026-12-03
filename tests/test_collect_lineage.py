"""Lineage, and each source that hands it forks, copies and children: every prompt is counted once,
in the session it was typed in, and a child's work lands in the session that started it."""

import json
import sqlite3
from datetime import timedelta

from tests.helpers import TempHomeCase
from tests.fixtures.make_fixtures import _Home, iso, ms

from collect import run as collector  # noqa: E402  (tests.helpers puts scripts/ on the path)
from collect.core import Session  # noqa: E402
from collect.lineage import Lineage  # noqa: E402


def _session(sid, prompts, start):
    s = Session(sid, "x")
    for i, (text, tool) in enumerate(prompts):
        ts = start + timedelta(minutes=i)
        s.add_prompt(text, ts)
        if tool:
            s.add_tool(tool, {"command": "pytest"} if tool == "bash" else {}, ts=ts)
    return s


class LineageTest(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.t = _Home(self.fake_home).at(days=1)

    def test_copied_needs_the_origin_on_disk(self):
        lin = Lineage()
        lin.know("a")
        self.assertTrue(lin.copied("a", "b"))
        self.assertFalse(lin.copied("a", "a"))
        self.assertFalse(lin.copied("gone", "b"))
        self.assertFalse(lin.copied("", "b"))

    def test_children_fold_at_any_depth_and_orphans_are_dropped(self):
        lin = Lineage()
        lin.add(_session("root", [("build it", "bash")], self.t))
        lin.add_child(_session("kid", [("survey the code", "grep")], self.t), "explorer", parent="root")
        lin.add_child(_session("grandkid", [("read one file", "read")], self.t), "reader", parent="kid")
        lin.add_child(_session("orphan", [("lost", "read")], self.t), "x", parent="gone")
        (s,) = lin.sessions()
        self.assertEqual([p["text"] for p in s.prompts], ["build it"])
        self.assertEqual(s.prompts[0]["work"], {"bash:test": 1, "sub:read": 2})
        self.assertEqual(s.subagents, [{"type": "explorer", "goal": "survey the code"},
                                       {"type": "reader", "goal": "read one file"}])
        self.assertEqual(s.tools, {"bash": 1, "grep": 1, "read": 1})

    def test_the_same_session_twice_keeps_the_later_copy(self):
        lin = Lineage()
        lin.add(_session("a", [("one", None), ("two", None)], self.t))
        lin.add(_session("a", [("one", None)], self.t))
        self.assertEqual(len(lin.sessions()[0].prompts), 2)

    def test_the_earliest_session_owns_a_message_id(self):
        lin = Lineage()
        lin.claim("m1", "fork", self.t + timedelta(hours=1))
        lin.claim("m1", "parent", self.t)
        lin.claim("m1", "undated", None)
        self.assertEqual(lin.owner("m1"), "parent")
        self.assertTrue(lin.copied(lin.owner("m1"), "fork"))
        self.assertFalse(lin.copied(lin.owner("m1"), "parent"))
        self.assertEqual(lin.owner("unknown"), "")


class SourceCase(TempHomeCase):

    def setUp(self):
        super().setUp()
        self.h = _Home(self.fake_home)
        self.t = self.h.at(days=2)

    def at(self, minutes):
        return self.t + timedelta(minutes=minutes)

    def threads(self, sources):
        collector.collect(30, sources)
        return {t["id"]: t for t in collector.load_threads()}

    def texts(self, t):
        return [p["text"] for p in t["prompts"]]


class GeminiQwenTest(SourceCase):

    def chat(self, parts, rows):
        self.h.jsonl((".gemini", "tmp", "proj", "chats") + parts, rows)

    def head(self, sid):
        return {"sessionId": sid, "startTime": iso(self.at(0)), "lastUpdated": iso(self.at(0))}

    def test_a_rewritten_message_counts_once_and_a_rewind_drops_what_follows(self):
        self.chat(("session-1.jsonl",), [
            self.head("g1"),
            {"id": "u1", "timestamp": iso(self.at(0)), "type": "user", "content": "plan the gateway"},
            {"id": "a1", "timestamp": iso(self.at(1)), "type": "gemini", "toolCalls": []},
            {"id": "a1", "timestamp": iso(self.at(1)), "type": "gemini",
             "toolCalls": [{"name": "read_file", "args": {}}]},
            {"id": "u2", "timestamp": iso(self.at(2)), "type": "user", "content": "abandoned turn"},
            {"$rewindTo": "u2"},
            {"id": "u3", "timestamp": iso(self.at(3)), "type": "user", "content": "write the note"}])
        t = self.threads("gemini")["g1"]
        self.assertEqual(self.texts(t), ["plan the gateway", "write the note"])
        self.assertEqual(t["tools"], {"read_file": 1})

    def test_a_resumed_session_is_kept_once_with_its_continuation(self):
        msgs = [{"id": "u1", "timestamp": iso(self.at(0)), "type": "user", "content": "first"}]
        self.h.json((".gemini", "tmp", "proj", "chats", "session-old.json"), dict(self.head("g1"), messages=msgs))
        self.chat(("session-new.jsonl",), [self.head("g1")] + msgs + [
            {"id": "u2", "timestamp": iso(self.at(5)), "type": "user", "content": "after the resume"}])
        self.assertEqual(self.texts(self.threads("gemini")["g1"]), ["first", "after the resume"])

    def test_a_subagent_chat_is_folded_into_its_session(self):
        self.chat(("session-1.jsonl",), [
            self.head("g1"), {"id": "u1", "timestamp": iso(self.at(0)), "type": "user", "content": "fix it"}])
        self.chat(("g1", "sub-1.jsonl"), [
            self.head("sub-1"), {"id": "s1", "timestamp": iso(self.at(1)), "type": "user", "content": "find the bug"},
            {"id": "s2", "timestamp": iso(self.at(1)), "type": "gemini", "toolCalls": [{"name": "grep", "args": {}}]}])
        t = self.threads("gemini")
        self.assertEqual(sorted(t), ["g1"])
        self.assertEqual(t["g1"]["subagents"], [{"type": "subagent", "goal": "find the bug"}])

    def test_qwen_branch_copies_and_sidechains_are_not_prompts(self):
        chats = (".qwen", "projects", "-home-u-x", "chats")

        def line(sid, kind, text, minute, **extra):
            row = {"type": kind, "timestamp": iso(self.at(minute)), "sessionId": sid,
                   "message": {"parts": [{"text": text}] if kind == "user" else
                               [{"functionCall": {"name": "grep", "args": {}}}]}}
            row.update(extra)
            return row
        self.h.jsonl(chats + ("parent.jsonl",), [
            line("q-parent", "user", "build the report", 0),
            line("q-parent", "user", "sub-agent instruction", 1, isSidechain=True),
            line("q-parent", "assistant", "", 1, isSidechain=True)])
        self.h.jsonl(chats + ("fork.jsonl",), [
            line("q-fork", "user", "build the report", 0, forkedFrom={"sessionId": "q-parent", "messageUuid": "x"}),
            line("q-fork", "user", "now a chart", 4)])
        t = self.threads("qwen")
        self.assertEqual(self.texts(t["q-parent"]), ["build the report"])
        self.assertEqual(t["q-parent"]["prompts"][0]["work"], {"sub:read": 1})
        self.assertEqual(self.texts(t["q-fork"]), ["now a chart"])


class OpenCodeGooseTest(SourceCase):

    def test_opencode_fork_copies_and_grandchildren(self):
        con = sqlite3.connect(self.h.path(".local", "share", "opencode", "opencode.db"))
        con.executescript("""
CREATE TABLE session_v2 (id TEXT PRIMARY KEY, parent_id TEXT, directory TEXT, time_created INTEGER,
                         fork_session_id TEXT);
CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, data TEXT);
""")
        for row in (("root", None, "/r", self.at(0), None), ("kid", "root", "/r", self.at(1), None),
                    ("grandkid", "kid", "/r", self.at(2), None), ("fork", None, "/r", self.at(10), "root")):
            con.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?)", row[:3] + (ms(row[3]), row[4]))
        tool = {"content": [{"type": "tool", "name": "grep", "state": {"input": {}}}]}
        for mid, sid, typ, minute, data in (
                ("m1", "root", "user", 0, {"text": "route the traffic"}),
                ("m2", "kid", "user", 1, {"text": "survey"}), ("m3", "kid", "assistant", 1, tool),
                ("m4", "grandkid", "user", 2, {"text": "read one"}), ("m5", "grandkid", "assistant", 2, tool),
                ("c1", "fork", "user", 0, {"text": "route the traffic"}),
                ("f1", "fork", "user", 11, {"text": "add a canary"})):
            con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?)",
                        (mid, sid, typ, 1, ms(self.at(minute)), json.dumps(data)))
        con.commit()
        con.close()
        t = self.threads("opencode")
        self.assertEqual(sorted(t), ["fork", "root"])
        self.assertEqual(self.texts(t["fork"]), ["add a canary"])
        self.assertEqual([a["goal"] for a in t["root"]["subagents"]], ["survey", "read one"])
        self.assertEqual(t["root"]["prompts"][0]["work"], {"sub:read": 2})

    def test_goose_subagents_and_forks(self):
        con = sqlite3.connect(self.h.path(".local", "share", "goose", "sessions", "sessions.db"))
        con.executescript("""
CREATE TABLE sessions (id TEXT PRIMARY KEY, working_dir TEXT, created_at TIMESTAMP, session_type TEXT,
                       parent_session_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY, message_id TEXT, session_id TEXT, role TEXT, content_json TEXT,
                       created_timestamp INTEGER);
""")
        fmt = "%Y-%m-%d %H:%M:%S"
        for row in (("g-main", self.at(0), "user", None), ("g-sub", self.at(1), "sub_agent", "g-main"),
                    ("g-fork", self.at(10), "user", None)):
            con.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (row[0], "/r", row[1].strftime(fmt), row[2], row[3]))

        def text(t):
            return json.dumps([{"type": "text", "text": t}])
        shell = json.dumps([{"type": "toolRequest", "toolCall": {"value": {
            "name": "developer__shell", "arguments": {"command": "ls"}}}}])
        for mid, sid, role, content, minute in (
                ("u1", "g-main", "user", text("fix the build"), 0), ("s1", "g-sub", "user", text("look around"), 1),
                ("s2", "g-sub", "assistant", shell, 1), ("u1", "g-fork", "user", text("fix the build"), 0),
                ("u9", "g-fork", "user", text("try another way"), 11)):
            con.execute("INSERT INTO messages (message_id, session_id, role, content_json, created_timestamp) "
                        "VALUES (?,?,?,?,?)", (mid, sid, role, content, int(self.at(minute).timestamp())))
        con.commit()
        con.close()
        t = self.threads("goose")
        self.assertEqual(sorted(t), ["g-fork", "g-main"])
        self.assertEqual(self.texts(t["g-main"]), ["fix the build"])
        self.assertEqual(t["g-main"]["subagents"], [{"type": "subagent", "goal": "look around"}])
        self.assertEqual(self.texts(t["g-fork"]), ["try another way"])


class EditorAgentsTest(SourceCase):

    def test_cursor_child_composers_fold_into_their_parent(self):
        con = sqlite3.connect(self.h.path(".config", "Cursor", "User", "globalStorage", "state.vscdb"))
        con.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
        for cid, extra, text in (("c-main", {"subagentComposerIds": ["c-sub"]}, "design the page"),
                                 ("c-sub", {}, "explore the styles")):
            comp = dict({"composerId": cid, "createdAt": ms(self.at(0)), "lastUpdatedAt": ms(self.at(5))}, **extra)
            con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:" + cid, json.dumps(comp)))
            con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (
                "bubbleId:%s:b1" % cid, json.dumps({"type": 1, "text": text, "createdAt": iso(self.at(0))})))
        con.commit()
        con.close()
        t = self.threads("cursor")
        self.assertEqual(sorted(t), ["c-main"])
        self.assertEqual(t["c-main"]["subagents"], [{"type": "subagent", "goal": "explore the styles"}])

    def test_roo_subtasks_fold_into_the_task_that_started_them(self):
        tasks = (".config", "Code", "User", "globalStorage", "rooveterinaryinc.roo-cline", "tasks")
        self.h.json(tasks + ("t-main", "ui_messages.json"), [
            {"ts": ms(self.at(0)), "type": "say", "say": "text", "text": "ship the feature"}])
        self.h.json(tasks + ("t-sub", "ui_messages.json"), [
            {"ts": ms(self.at(1)), "type": "say", "say": "text", "text": "write the tests"},
            {"ts": ms(self.at(2)), "type": "ask", "ask": "command", "text": "npm test"}])
        self.h.json(tasks + ("t-sub", "history_item.json"), {"id": "t-sub", "parentTaskId": "t-main"})
        t = self.threads("cline")
        self.assertEqual(sorted(t), ["t-main"])
        self.assertEqual(t["t-main"]["prompts"][0]["work"], {"sub:bash:test": 1})
        self.assertEqual(t["t-main"]["subagents"], [{"type": "subtask", "goal": "write the tests"}])

    def test_copilot_forks_keep_requests_and_events_with_their_first_session(self):
        ws = (".config", "Code", "User", "workspaceStorage", "w1", "chatSessions")
        req = {"requestId": "r1", "message": {"text": "explain the cache"}, "timestamp": ms(self.at(0))}
        self.h.json(ws + ("a.json",), {"sessionId": "vs-a", "creationDate": ms(self.at(0)), "requests": [req]})
        self.h.json(ws + ("b.json",), {"sessionId": "vs-b", "creationDate": ms(self.at(9)), "requests": [
            req, {"requestId": "r2", "message": {"text": "now shrink it"}, "timestamp": ms(self.at(10))}]})
        cli = (".copilot", "session-state")
        ev = {"id": "e1", "type": "user.message", "timestamp": iso(self.at(0)), "data": {"content": "tidy the repo"}}
        self.h.jsonl(cli + ("c1", "events.jsonl"), [ev])
        self.h.jsonl(cli + ("c2", "events.jsonl"), [
            dict(ev, timestamp=iso(self.at(9))),
            {"id": "e2", "type": "user.message", "timestamp": iso(self.at(10)), "data": {"content": "and lint it"}}])
        t = self.threads("copilot")
        self.assertEqual(self.texts(t["vs-a"]), ["explain the cache"])
        self.assertEqual(self.texts(t["vs-b"]), ["now shrink it"])
        self.assertEqual(self.texts(t["c1"]), ["tidy the repo"])
        self.assertEqual(self.texts(t["c2"]), ["and lint it"])

    def test_droid_fork_keeps_its_own_id_and_turns(self):
        def msg(text, minute):
            return {"type": "message", "timestamp": iso(self.at(minute)),
                    "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
        parent = [{"type": "session_start", "id": "d-parent", "cwd": "/r"}, msg("add a queue", 0)]
        sessions = (".factory", "sessions", "-r")
        self.h.jsonl(sessions + ("d-parent.jsonl",), parent)
        self.h.jsonl(sessions + ("d-fork.jsonl",), [{"type": "session_start", "id": "d-fork", "cwd": "/r"}]
                     + [dict(r, timestamp=iso(self.at(8))) if "timestamp" in r else r for r in parent]
                     + [msg("retry with backoff", 9)])
        t = self.threads("droid")
        self.assertEqual(self.texts(t["d-parent"]), ["add a queue"])
        self.assertEqual(self.texts(t["d-fork"]), ["retry with backoff"])
