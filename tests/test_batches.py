"""The `batches` command: analysis input built from the human threads."""

import glob
import json
import os

from tests.fixtures import make_fixtures as fx
from tests.fixtures.case import FixtureHomeCase
from tests.helpers import TempHomeCase

import paths
from collect import batches


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class BatchesTest(FixtureHomeCase):

    def setUp(self):
        super().setUp()
        self.collect(30)

    def batch_files(self):
        return sorted(glob.glob(os.path.join(paths.batches_dir(), "*.json")))

    def entries(self):
        out = []
        for path in self.batch_files():
            with open(path, encoding="utf-8") as f:
                out += json.load(f)["sessions"]
        return out

    def test_only_human_sessions_keyed_by_thread_hash(self):
        summary = batches.write_batches()
        self.assertEqual(summary["sessions"], 29)
        human = {t["thread"]: t for t in self.threads() if not t["automated"]}
        automated = {t["thread"] for t in self.threads() if t["automated"]}
        entries = self.entries()
        self.assertEqual({e["thread"] for e in entries}, set(human))
        self.assertFalse({e["thread"] for e in entries} & automated)
        for e in entries:
            t = human[e["thread"]]
            self.assertEqual((e["source"], e["project"], e["started"]), (t["source"], t["project"], t["started"]))
            self.assertNotIn("id", e)
            self.assertLessEqual(set(e), {"thread", "source", "project", "started", "active_minutes", "prompts",
                                          "window", "subagents", "skills", "mcp_servers", "signals"})
        text = "".join(read(p) for p in self.batch_files())
        self.assertNotIn(fx.AUTOMATED_PROMPT, text)

    def test_long_session_splits_into_three_windows(self):
        batches.write_batches()
        long_thread = self.thread("claude-code", "s-long")
        self.assertEqual(len(long_thread["prompts"]), fx.LONG_SESSION_PROMPTS)
        parts = [e for e in self.entries() if e["thread"] == long_thread["thread"]]
        self.assertEqual([p["window"] for p in parts], ["1/3", "2/3", "3/3"])
        self.assertEqual([len(p["prompts"]) for p in parts], [40, 40, 15])
        self.assertEqual([q["n"] for p in parts for q in p["prompts"]], list(range(1, 96)))
        self.assertIn("signals", parts[0])
        self.assertNotIn("signals", parts[1])
        short = [e for e in self.entries() if e["thread"] == self.thread("codex", "cx-1")["thread"]]
        self.assertEqual(len(short), 1)
        self.assertNotIn("window", short[0])

    def test_prompt_digest_format(self):
        batches.write_batches()
        by_thread = {e["thread"]: e for e in self.entries() if "window" not in e}
        feature = by_thread[self.thread("claude-code", "s-feature")["thread"]]
        self.assertEqual(feature["prompts"][2]["work"], "bash:test×1 edit:code×3 skill×1 sub:read×2 subagent×1")
        self.assertNotIn("work", feature["prompts"][0])
        self.assertNotIn("gap_before", feature["prompts"][0])
        self.assertEqual(feature["skills"], {"export-patterns": 1})
        self.assertEqual(feature["subagents"][0]["type"], "code-reviewer")
        debug = by_thread[self.thread("claude-code", "s-debug")["thread"]]
        self.assertEqual(debug["prompts"][2]["marker"], "clear")
        self.assertEqual(debug["prompts"][2]["gap_before"], "1h")
        self.assertEqual(debug["prompts"][1]["gap_before"], "1m")
        self.assertEqual(debug["mcp_servers"], {"datadog": 2, "linear": 1})
        for p in debug["prompts"]:
            self.assertLessEqual(set(p), {"n", "text", "gap_before", "marker", "work"})
        cursor = by_thread[self.thread("cursor", "cur-1")["thread"]]
        self.assertEqual(cursor["prompts"][1]["gap_before"], "15m")

    def test_batches_are_numbered_and_sized(self):
        summary = batches.write_batches()
        files = self.batch_files()
        self.assertEqual([os.path.basename(p) for p in files], ["%03d.json" % i for i in range(1, len(files) + 1)])
        self.assertEqual(summary["batches"], len(files))
        self.assertEqual(summary["windows"], len(self.entries()))
        original = batches.BATCH_CHARS
        batches.BATCH_CHARS = 2000
        try:
            summary = batches.write_batches()
        finally:
            batches.BATCH_CHARS = original
        files = self.batch_files()
        self.assertGreater(len(files), 5)
        self.assertEqual(summary["batches"], len(files))
        seen = []
        for i, path in enumerate(files, 1):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            doc = json.loads(text)
            self.assertEqual((doc["batch"], doc["of"]), (i, len(files)))
            self.assertTrue(doc["sessions"])
            if len(doc["sessions"]) > 1:
                self.assertLessEqual(len(json.dumps(doc["sessions"], ensure_ascii=False)), 2400)
            self.assertEqual(text, json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
            seen += [e["started"] for e in doc["sessions"]]
        self.assertEqual(seen, sorted(seen))  # oldest first, across batches

    def test_rewrite_removes_stale_batches_and_is_idempotent(self):
        batches.write_batches()
        first = {p: read(p) for p in self.batch_files()}
        stale = os.path.join(paths.batches_dir(), "099.json")
        with open(stale, "w") as f:
            f.write("{}")
        keep = os.path.join(paths.batches_dir(), "notes.txt")
        with open(keep, "w") as f:
            f.write("mine")
        batches.write_batches()
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(keep))
        self.assertEqual({p: read(p) for p in self.batch_files()}, first)

    def test_no_secrets_in_batches(self):
        batches.write_batches()
        for secret in list(fx.PLANTED_SECRETS.values()) + [fx.PLANTED_EMAIL]:
            self.assert_absent_from_data(secret)

    def test_command(self):
        code, out, err = self.cli("batches", "--json")
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["sessions"], 29)
        self.assertEqual(doc["prompts"], sum(len(t["prompts"]) for t in self.threads() if not t["automated"]))
        self.assertEqual(doc["batches"], len(self.batch_files()))
        for t in self.threads():
            for p in t["prompts"]:
                if len(p["text"]) > 6:
                    self.assertNotIn(p["text"], out)
        code, out, _err = self.cli("batches")
        self.assertEqual(code, 0)
        self.assertIn("29 human session(s)", out)

    def test_since(self):
        code, out, _err = self.cli("batches", "--since", "3d", "--json")
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertTrue(0 < doc["sessions"] < 29)
        self.assertNotIn("goose", {e["source"] for e in self.entries()})
        code, out, _err = self.cli("batches", "--since", "3", "--json")
        self.assertEqual(json.loads(out)["sessions"], doc["sessions"])
        code, out, err = self.cli("batches", "--since", "lately")
        self.assertEqual(code, 1)
        self.assertIn("--since", err)


class NoThreadsTest(TempHomeCase):

    def test_no_threads_writes_no_batches(self):
        code, out, err = self.cli("batches", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["batches"], 0)
        self.assertEqual(glob.glob(os.path.join(paths.batches_dir(), "*.json")), [])
        code, _out, err = self.cli("batches")
        self.assertIn("Run collect first", err)
