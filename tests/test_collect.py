"""The collector run: thread shape, redaction, window, duplicates, automation, coverage,
inventory, idempotence, damaged stores and the `collect` command."""

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone

from tests.fixtures import make_fixtures as fx
from tests.fixtures.case import FixtureHomeCase
from tests.helpers import TempHomeCase

import paths
from collect import core
from collect import run as collector
from collect.sources import SOURCE_IDS

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
WORK_KIND = re.compile(r"^(sub:)?(edit:(code|docs|config|data|other)|bash(:(test|build|commit|pr))?|read|skill|mcp(:pr)?|"
                       r"subagent|plan|todo|other)$")
SPEC_THREAD_KEYS = {"id", "thread", "source", "project", "started", "ended", "active_minutes", "models", "tokens",
                    "prompts", "subagents", "tools", "skills", "mcp_servers", "slash", "signals", "automated",
                    "first_prompt_fingerprint"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_config(cfg):
    os.makedirs(os.path.dirname(paths.config_file()), exist_ok=True)
    with open(paths.config_file(), "w", encoding="utf-8") as f:
        json.dump(cfg, f)


class ThreadShapeTest(FixtureHomeCase):

    def setUp(self):
        super().setUp()
        self.summary = self.collect(30)

    def test_every_thread_has_the_spec_keys(self):
        threads = self.threads()
        self.assertEqual(len(threads), 35)
        for t in threads:
            self.assertEqual(set(t), SPEC_THREAD_KEYS | {"schema_version"}, t["id"])
            self.assertEqual(t["schema_version"], 1)
            self.assertEqual(set(t["tokens"]), {"input", "output", "cache_read", "cache_create"})
            for v in t["tokens"].values():
                self.assertIsInstance(v, int)
            self.assertIsInstance(t["active_minutes"], int)
            self.assertIsInstance(t["automated"], bool)
            self.assertIsInstance(t["models"], list)
            for key in ("tools", "skills", "mcp_servers", "slash", "signals"):
                self.assertIsInstance(t[key], dict)
                for v in t[key].values():
                    self.assertIsInstance(v, int)
            for a in t["subagents"]:
                self.assertEqual(set(a), {"type", "goal"})
            self.assertRegex(t["started"], ISO_Z)
            self.assertRegex(t["ended"], ISO_Z)
            self.assertLessEqual(t["started"], t["ended"])
            self.assertEqual([p["n"] for p in t["prompts"]], list(range(1, len(t["prompts"]) + 1)))
            for p in t["prompts"]:
                self.assertEqual(set(p), {"n", "ts", "text", "work", "uses"})
                self.assertRegex(p["ts"], ISO_Z)
                self.assertTrue(p["text"])
                self.assertLessEqual(len(p["text"]), core.MAX_PROMPT_CHARS + 3)
                self.assertIsInstance(p["work"], dict)
                for kind, n in p["work"].items():
                    self.assertRegex(kind, WORK_KIND)
                    self.assertGreater(n, 0)

    def test_thread_hash_and_file_location(self):
        salt = json.loads(read(paths.config_file()))["salt"]
        self.assertRegex(salt, r"^[0-9a-f]{32}$")
        for path in self.thread_files():
            t = json.loads(read(path))
            want = hashlib.sha256((salt + t["source"] + t["id"]).encode()).hexdigest()[:16]
            self.assertEqual(t["thread"], want)
            self.assertEqual(path, os.path.join(paths.threads_dir(), t["source"], want + ".json"))

    def test_files_follow_the_json_rules(self):
        for path in self.thread_files() + [paths.inventory_file()]:
            text = read(path)
            self.assertEqual(text, json.dumps(json.loads(text), indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        for line in read(paths.coverage_file()).splitlines():
            self.assertEqual(line, json.dumps(json.loads(line), sort_keys=True, separators=(",", ":"),
                                              ensure_ascii=False))

    def test_fingerprint_is_sha256_of_the_normalized_first_prompt(self):
        t = self.thread("claude-code", "s-docs")
        first = " ".join(t["prompts"][0]["text"].lower().split())[:400]
        self.assertEqual(t["first_prompt_fingerprint"], hashlib.sha256(first.encode()).hexdigest())

    def test_claude_code_and_codex_have_tokens_and_models(self):
        for t in self.threads():
            if t["source"] in ("claude-code", "codex"):
                self.assertGreater(sum(t["tokens"].values()), 0, t["id"])
                self.assertTrue(t["models"], t["id"])

    def test_summary_counts(self):
        s = self.summary
        self.assertEqual((s["sessions"], s["human_sessions"], s["automated_sessions"]), (35, 29, 6))
        self.assertEqual(s["threads_written"], 35)
        self.assertEqual(s["prompts"], sum(len(t["prompts"]) for t in self.threads()))
        self.assertEqual(s["sources_scanned"], SOURCE_IDS)


class PrivacyTest(FixtureHomeCase):

    def setUp(self):
        super().setUp()
        self.summary = self.collect(30)

    def test_planted_secrets_and_email_never_reach_the_data_root(self):
        self.assertTrue(self.thread_files())
        for name, secret in fx.PLANTED_SECRETS.items():
            self.assert_absent_from_data(secret)
        self.assert_absent_from_data(fx.PLANTED_EMAIL)

    def test_redactions_are_counted_and_marked(self):
        # anthropic-style key, sk key, the AWS key twice (Codex and Kiro), GitHub token, email.
        self.assertEqual(self.summary["secrets_redacted"], 6)
        self.assertEqual(self.summary["redactions"],
                         {"aws-access-key-id": 2, "email": 1, "github-token": 1, "sk-key": 2})
        self.assertIn("[REDACTED]", self.thread("codex", "cx-1")["prompts"][0]["text"])
        self.assertIn("[REDACTED EMAIL]", self.thread("goose", "goose-1")["prompts"][0]["text"])

    def test_sessions_older_than_the_window_are_skipped(self):
        for marker in fx.OLD_MARKERS:
            self.assert_absent_from_data(marker)
        ids = {t["id"] for t in self.threads()}
        self.assertFalse(ids & {"s-old", "gem-old", "cur-old", "goose-old"})

    def test_duplicates_are_skipped(self):
        for marker in fx.DUPLICATE_MARKERS:
            self.assert_absent_from_data(marker)
        by_id = {}
        for t in self.threads():
            by_id.setdefault(t["id"], []).append(t["source"])
        self.assertEqual(by_id["cur-1"], ["cursor"])            # editor store wins over the transcript
        self.assertEqual(by_id["oc-root"], ["opencode"])        # live database wins over the legacy one
        self.assertEqual(by_id["vs-1"], ["copilot-chat"])       # journal wins over the flat file
        self.assertEqual(len(self.thread("copilot-chat", "vs-1")["prompts"]), 2)

    def test_folders_the_collector_must_not_walk_are_skipped(self):
        for marker in fx.SKIPPED_MARKERS:
            self.assert_absent_from_data(marker)


class RedactTest(TempHomeCase):

    def test_patterns(self):
        cases = list(fx.PLANTED_SECRETS.values()) + [
            fx.PLANTED_EMAIL, "xoxb-" + "1234567890-abcdef", "Bearer " + "a1b2c3d4e5" * 3,
            "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----"]
        for secret in cases:
            out = core.redact("before %s after" % secret)
            self.assertNotIn(secret.split(" ")[-1], out)
            self.assertTrue(out.startswith("before ") and out.endswith(" after"))
        self.assertEqual(core.redact("DB_PASSWORD=hunter2 go"), "DB_PASSWORD=[REDACTED] go")
        self.assertEqual(core.redact("git clone https://bob:pw@example.org/x.git"),
                         "git clone https://[REDACTED]@example.org/x.git")
        self.assertEqual(core.redact("nothing secret here"), "nothing secret here")
        aws_example = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # AWS's documented example secret
        self.assertEqual(core.redact("key %s ok" % aws_example), "key [REDACTED] ok")
        self.assertEqual(core.redact("the secret is s3cr3tvalue, thanks"), "the secret is [REDACTED], thanks")
        sha = "0f4e297332f5e6130f4e297332f5e6130f4e2973"
        self.assertEqual(core.redact("commit %s" % sha), "commit %s" % sha)
        self.assertEqual(core.redact("the token is short"), "the token is short")

    def test_scrub_prompt_unwraps_and_drops_injected_context(self):
        self.assertEqual(core.scrub_prompt("<system-reminder>x</system-reminder>  do it "), "do it")
        self.assertEqual(core.scrub_prompt("<user_query>fix</user_query><timestamp>t</timestamp>"), "fix")
        self.assertEqual(core.scrub_prompt("<command-name>/review</command-name><command-args>a b</command-args>"),
                         "/review a b")


class AutomationTest(FixtureHomeCase):

    def test_repeated_first_prompt_is_flagged(self):
        summary = self.collect(30)
        auto = [t for t in self.threads() if t["automated"]]
        self.assertEqual(len(auto), fx.AUTOMATED_COUNT)
        self.assertEqual({t["id"] for t in auto}, {"s-auto-%d" % i for i in range(fx.AUTOMATED_COUNT)})
        self.assertEqual(len({t["first_prompt_fingerprint"] for t in auto}), 1)
        self.assertEqual(summary["automated_sessions"], fx.AUTOMATED_COUNT)
        self.assertEqual(summary["sources"]["claude-code"]["automated"], fx.AUTOMATED_COUNT)
        self.assertEqual(summary["sources"]["claude-code"]["human"], 5)

    def test_threads_already_on_disk_count_and_get_flagged(self):
        # Four earlier sessions of a nightly job are on disk, unflagged. A run that sees one
        # more makes five: the new thread and the four older files are all marked automated.
        salt = collector.ensure_salt()
        prompt = "codex: nightly dependency bump"
        when = datetime.now(timezone.utc) - timedelta(days=40)
        for i in range(4):
            s = core.Session("old-job-%d" % i, "codex")
            s.add_prompt(prompt, when + timedelta(hours=i))
            rec = collector.session_to_thread(s, salt)
            self.assertFalse(rec["automated"])
            collector._write_json(collector.thread_path(rec["source"], rec["thread"]), rec)
        os.makedirs(os.path.join(self.fake_home, ".codex", "sessions"), exist_ok=True)
        with open(os.path.join(self.fake_home, ".codex", "sessions", "rollout-job.jsonl"), "w") as f:
            f.write(json.dumps({"type": "event_msg", "timestamp": fx.iso(datetime.now(timezone.utc).replace(microsecond=0)),
                                "payload": {"type": "user_message", "message": prompt}}) + "\n")
        summary = self.collect(30, "codex")
        self.assertEqual(summary["older_threads_marked_automated"], 4)
        jobs = [t for t in self.threads() if t["id"].startswith(("old-job-", "rollout-job"))]
        self.assertEqual(len(jobs), 5)
        self.assertTrue(all(t["automated"] for t in jobs))
        self.assertFalse(self.thread("codex", "cx-1")["automated"])


class RerunTest(FixtureHomeCase):

    def test_recollecting_is_idempotent_and_coverage_grows(self):
        self.collect(30)
        first = {p: read(p) for p in self.thread_files()}
        lines = len(self.coverage())
        inventory = read(paths.inventory_file())
        self.collect(30)
        second = {p: read(p) for p in self.thread_files()}
        self.assertEqual(first, second)
        self.assertEqual(len(self.coverage()), 2 * lines)
        self.assertEqual(read(paths.inventory_file()), inventory)
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.thread_files()[0])) if ".tmp" in n], [])

    def test_a_shorter_window_never_deletes_threads(self):
        self.collect(30)
        before = self.thread_files()
        summary = self.collect(3)
        self.assertLess(summary["threads_written"], len(before))
        self.assertGreater(summary["threads_written"], 0)
        self.assertEqual(self.thread_files(), before)

    def test_window_keeps_only_recent_sessions(self):
        self.collect(3)
        cutoff = fx.iso(datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=3, minutes=1))
        threads = self.threads()
        self.assertTrue(threads)
        for t in threads:
            self.assertGreaterEqual(t["ended"], cutoff, t["id"])
        self.assertNotIn("goose", {t["source"] for t in threads})

    def test_sources_filter(self):
        summary = self.collect(30, "codex,goose")
        self.assertEqual({t["source"] for t in self.threads()}, {"codex", "goose"})
        self.assertEqual(summary["sources_scanned"], ["codex", "goose"])
        self.assertEqual({c["source"] for c in self.coverage()}, {"codex", "goose"})
        with self.assertRaises(collector.UnknownSource):
            self.collect(30, "codex,notatool")
        self.assertEqual(self.collect(30, ["all"])["sources_scanned"], SOURCE_IDS)


class ConfigTest(FixtureHomeCase):

    def test_salt_is_generated_once_and_other_keys_survive(self):
        write_config({"version": 1, "identity": {"email": "Ann.Lee@example.com", "name": "Ann", "role": "engineer",
                                                  "teams": ["platform"]}, "share": {"projects": False}})
        self.collect(30, "codex")
        cfg = json.loads(read(paths.config_file()))
        self.assertRegex(cfg["salt"], r"^[0-9a-f]{32}$")
        self.assertEqual(cfg["identity"]["teams"], ["platform"])
        self.assertEqual(cfg["share"], {"projects": False})
        self.collect(30, "codex")
        self.assertEqual(json.loads(read(paths.config_file())), cfg)

    def test_an_existing_salt_is_used(self):
        write_config({"salt": "ab" * 16})
        self.collect(30, "codex")
        t = self.thread("codex", "cx-1")
        self.assertEqual(t["thread"], hashlib.sha256(("ab" * 16 + "codex" + "cx-1").encode()).hexdigest()[:16])
        self.assertEqual(json.loads(read(paths.config_file())), {"salt": "ab" * 16})

    def test_a_broken_config_stops_the_run(self):
        os.makedirs(self.data)
        with open(paths.config_file(), "w") as f:
            f.write("{not json")
        code, _out, err = self.cli("collect", "--days", "30")
        self.assertEqual(code, 1)
        self.assertIn("config.json", err)
        self.assertEqual(read(paths.config_file()), "{not json")


class CoverageAndInventoryTest(FixtureHomeCase):

    def test_one_coverage_line_per_present_source(self):
        write_config({"identity": {"email": "Ann.Lee@example.com"}})
        summary = self.collect(30)
        rows = self.coverage()
        self.assertEqual(sorted(r["source"] for r in rows), sorted(summary["sources"]))
        self.assertEqual(len(rows), 20)
        for r in rows:
            self.assertEqual(set(r), {"schema_version", "person", "source", "captured_start", "captured_end",
                                      "sessions", "automated_sessions", "scanned_at"})
            self.assertEqual(r["person"], "ann-lee-example-com")
            self.assertEqual(r["schema_version"], 1)
            for key in ("captured_start", "captured_end", "scanned_at"):
                self.assertRegex(r[key], ISO_Z)
            self.assertEqual(r["captured_start"], summary["captured_start"])
            self.assertEqual(r["captured_end"], summary["captured_end"])
        start = datetime.strptime(rows[0]["captured_start"], "%Y-%m-%dT%H:%M:%SZ")
        end = datetime.strptime(rows[0]["captured_end"], "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(end - start, timedelta(days=30))
        cc = [r for r in rows if r["source"] == "claude-code"][0]
        self.assertEqual((cc["sessions"], cc["automated_sessions"]), (11, 6))

    def test_person_is_empty_without_an_identity(self):
        self.collect(30, "codex")
        self.assertEqual([r["person"] for r in self.coverage()], [""])
        self.assertEqual(json.loads(read(paths.inventory_file()))["person"], "")

    def test_a_present_store_with_nothing_in_the_window_is_still_covered(self):
        self.collect(3, "goose,codex")  # the Goose session is 20 days old, the Codex one 4
        rows = {r["source"]: r for r in self.coverage()}
        self.assertEqual(rows["goose"]["sessions"], 0)
        self.assertEqual(rows["codex"]["sessions"], 0)
        self.assertEqual(self.thread_files(), [])

    def test_inventory_shape(self):
        write_config({"identity": {"email": "ann@example.com"}})
        self.collect(30)
        inv = json.loads(read(paths.inventory_file()))
        self.assertEqual(inv, {"schema_version": 1, "person": "ann-example-com",
                               "skills": {"claude": ["export-patterns"]}, "commands": {"claude": ["plan"]},
                               "agents": ["code-reviewer"],
                               "mcp_servers": {"claude": ["datadog", "github", "linear"], "codex": ["linear"]}})


class EmptyAndCorruptTest(TempHomeCase):

    def test_nothing_on_the_machine(self):
        summary = collector.collect(30)
        self.assertEqual(summary["sessions"], 0)
        self.assertEqual(summary["sources_present"], [])
        self.assertEqual(summary["coverage_lines"], 0)
        self.assertEqual(read(paths.coverage_file()) if os.path.exists(paths.coverage_file()) else "", "")
        self.assertFalse(os.path.isdir(paths.threads_dir()))
        code, out, err = self.cli("collect", "--days", "30")
        self.assertEqual(code, 0)
        self.assertIn("No sessions found", err)

    def test_corrupt_stores_produce_notes_and_the_run_completes(self):
        fx.build_corrupt(self.fake_home)
        summary = collector.collect(30)
        notes = " | ".join(summary["notes"])
        self.assertIn("Cursor", notes)
        self.assertIn("Goose", notes)
        self.assertIn("opencode.db", notes)
        self.assertEqual(summary["sources_failed"], [])
        self.assertEqual(summary["sources_unreadable_in_part"], ["cursor", "opencode", "goose"])
        # No coverage is claimed for a store that could not be read.
        self.assertEqual(sorted(summary["sources"]), ["gemini-cli", "kiro-cli"])
        with open(paths.coverage_file(), encoding="utf-8") as f:
            self.assertEqual(sorted(json.loads(line)["source"] for line in f), ["gemini-cli", "kiro-cli"])
        # The readable prompt after a junk line in the Kiro file is still collected.
        self.assertEqual(summary["sources"]["kiro-cli"]["prompts"], 1)
        self.assertEqual(summary["sessions"], 1)
        code, out, err = self.cli("collect", "--days", "30")
        self.assertEqual(code, 0)
        self.assertIn("note: ", err)

    def test_a_source_that_raises_is_reported_and_gets_no_coverage(self):
        fx.build(self.fake_home)
        from collect import run as run_module  # noqa: PLC0415

        def boom(_since):
            raise RuntimeError("secret detail that must not be echoed")
        original = run_module.SOURCES
        run_module.SOURCES = [(sid, label, boom if sid == "codex" else fn) for sid, label, fn in original]
        try:
            summary = collector.collect(30, "codex,goose")
        finally:
            run_module.SOURCES = original
        self.assertEqual(summary["sources_failed"], ["codex"])
        self.assertEqual(sorted(summary["sources"]), ["goose"])
        self.assertIn("RuntimeError", summary["notes"][0])
        self.assertNotIn("secret detail", summary["notes"][0])


class LoadThreadsTest(FixtureHomeCase):

    def test_load_threads_filters_and_sorts(self):
        self.collect(30)
        everything = collector.load_threads()
        self.assertEqual(len(everything), 35)
        self.assertEqual([t["started"] for t in everything], sorted(t["started"] for t in everything))
        human = collector.load_threads(include_automated=False)
        self.assertEqual(len(human), 29)
        self.assertFalse(any(t["automated"] for t in human))
        self.assertEqual({t["source"] for t in collector.load_threads(sources=["codex", "goose"])}, {"codex", "goose"})
        recent = collector.load_threads(since=datetime.now(timezone.utc) - timedelta(days=3))
        self.assertTrue(0 < len(recent) < 35)
        one = everything[0]
        self.assertEqual(collector.load_thread(one["thread"]), one)
        self.assertIsNone(collector.load_thread("0" * 16))


class CollectCommandTest(FixtureHomeCase):

    def prompt_texts(self):
        texts = {p["text"] for t in self.threads() for p in t["prompts"]}
        return {t for t in texts if len(t) > 6}  # "/plan" and "/clear" are command names, also legitimately absent

    def test_json_output_is_one_document_without_prompt_text(self):
        code, out, err = self.cli("collect", "--days", "30", "--json")
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["sessions"], 35)
        self.assertEqual(doc["human_sessions"], 29)
        self.assertEqual(doc["automated_sessions"], 6)
        self.assertEqual(doc["secrets_redacted"], 6)
        self.assertEqual(doc["threads_written"], 35)
        self.assertEqual(doc["sources"]["cursor"], {"source_id": "cursor", "sessions": 1, "human": 1,
                                                    "automated": 0, "prompts": 2})
        texts = self.prompt_texts()
        self.assertGreater(len(texts), 30)
        for text in texts:
            self.assertNotIn(text, out)
            self.assertNotIn(text, err)
        self.assertNotIn(fx.AUTOMATED_PROMPT, out)
        for secret in list(fx.PLANTED_SECRETS.values()) + [fx.PLANTED_EMAIL]:
            self.assertNotIn(secret, out + err)

    def test_text_output_has_the_summary_and_no_prompt_text(self):
        code, out, err = self.cli("collect", "--days", "30", "--sources", "claude-code,codex,cursor")
        self.assertEqual(code, 0, err)
        self.assertIn("Sessions: 14 (8 human, 6 automated)", out)
        self.assertIn("Secrets redacted: 2", out)
        self.assertIn("Threads written: 14", out)
        self.assertRegex(out, r"claude-code\s+11\s+5\s+6\s+113")
        for text in self.prompt_texts():
            self.assertNotIn(text, out + err)

    def test_list_sources(self):
        code, out, _err = self.cli("collect", "--list-sources")
        self.assertEqual(code, 0)
        self.assertEqual([line.split()[0] for line in out.splitlines()], SOURCE_IDS)
        code, out, _err = self.cli("collect", "--list-sources", "--json")
        doc = json.loads(out)
        self.assertEqual([s["id"] for s in doc["sources"]], SOURCE_IDS)
        self.assertTrue(all(s["present"] for s in doc["sources"]))
        self.assertFalse(os.path.exists(paths.threads_dir()))

    def test_unknown_source_is_a_handled_failure(self):
        code, out, err = self.cli("collect", "--sources", "notatool")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("unknown source", err)
        self.assertEqual(len(err.strip().splitlines()), 1)


class CoverageRecordingTest(FixtureHomeCase):
    def test_a_collect_can_leave_the_scan_windows_alone(self):
        """The automatic tick collects hourly and records a scan window once a day."""
        first = self.collect(30)
        lines = len(self.coverage())
        self.assertEqual(first["coverage_lines"], lines)
        again = collector.collect(30, None, record_coverage=False)
        self.assertEqual(again["coverage_lines"], 0)
        self.assertEqual(again["sessions"], first["sessions"])         # everything else is as usual
        self.assertEqual(len(self.coverage()), lines)
        self.collect(30)
        self.assertEqual(len(self.coverage()), 2 * lines)
