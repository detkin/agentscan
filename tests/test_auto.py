"""Automatic mode: the tick (collect, analyze, build, publish) against a real git vault with a stub
coding agent, its safeguards, and enabling and disabling it. Everything runs in fake HOMEs: no real
crontab, launchd, harness config or coding agent is touched or started."""

import datetime
import json
import os
import subprocess
import sys
import time
from unittest import mock

from tests.auto_support import (PLANTED_SECRET, AutoCase, acting_as, cli, plant_session, read_tree, run, set_mode,
                                stub_calls, wait_for)
from tests.fixtures import analysis
from tests.helpers import SCRIPTS, TempHomeCase
from tests.vault_support import needs_age, needs_git

import auto
import config
import headless
import publish
import schedule
from collect import run as collector
from collect.core import AUTO_MARKER
from errors import Blocked

CLI = os.path.join(SCRIPTS, "agentscan.py")


class OffByDefaultTest(TempHomeCase):
    def test_a_tick_does_nothing_until_automatic_mode_is_turned_on(self):
        self.assertFalse(config.auto()["enabled"])
        with mock.patch("subprocess.Popen", side_effect=AssertionError("nothing may be started")):
            code, out, err = self.cli("auto", "tick", "--json")
            self.assertEqual((code, err), (0, ""))
            doc = json.loads(out)
            self.assertFalse(doc["ran"])
            self.assertIn("off", doc["reason"])
            self.assertEqual(self.cli("auto", "tick", "--detach", "--trigger", "claude"), (0, "", ""))
            self.assertEqual(self.cli("auto", "run", "--json")[0], 0)
            self.assertEqual(self.cli("auto", "notice"), (0, "", ""))
            self.assertEqual(self.cli("auto", "notice", "--trigger", "gemini"), (0, "{}\n", ""))
        self.assertEqual(os.listdir(self.data), ["config.json"])       # nothing collected, no state, no log
        status = json.loads(self.cli("auto", "status", "--json")[1])
        self.assertEqual((status["enabled"], status["share"], status["analyze"]), (False, False, False))
        self.assertIsNone(status["last_tick"])
        self.assertIn("off", status["waiting_for"])

    def test_standing_consent_is_refused_without_the_config_that_holds_it(self):
        with self.assertRaises(publish.ConsentRefused) as caught:
            publish.publish(publish.STANDING)
        self.assertIsInstance(caught.exception, Blocked)
        cfg = config.load()
        cfg["auto"] = dict(config.auto(cfg), enabled=True, share=False)      # on, but collect and analyze only
        config.save(cfg)
        with self.assertRaises(publish.ConsentRefused):
            publish.publish(publish.STANDING)
        with self.assertRaises(Exception) as caught:
            publish.publish("because-i-said-so")
        self.assertIn("consent must be one of", str(caught.exception))

    def test_the_hook_entry_points_answer_without_the_other_command_modules(self):
        """`auto notice` and `auto tick --detach` run at every session start and end: they must be cheap."""
        code = ("import sys; sys.argv = ['agentscan.py', 'auto', 'tick', '--detach', '--trigger', 'claude'];"
                "sys.path.insert(0, %r); import agentscan; rc = agentscan.main();"
                "print(rc, 'commands.dashboard' in sys.modules, 'commands.vault' in sys.modules)" % SCRIPTS)
        started = time.time()
        done = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(done.stdout.split(), ["0", "False", "False"])
        self.assertLess(time.time() - started, 5)


@needs_git
@needs_age
class TickTest(AutoCase):
    def test_throttle_and_lock(self):
        self.enable("--analyze", "off")
        first = self.auto("tick")
        self.assertTrue(first["ran"])
        self.assertEqual(first["steps"]["collect"]["status"], "ok")
        self.assertGreater(first["steps"]["collect"]["sessions"], 0)
        at = self.state()["last_tick"]["at"]
        again = self.auto("tick")
        self.assertFalse(again["ran"])
        self.assertIn("less than 60 minutes", again["reason"])
        self.assertEqual(self.state()["last_tick"]["at"], at)
        self.assertTrue(self.auto("run")["ran"])                       # `auto run` ignores the throttle
        with acting_as(self.ann):
            later = auto.now() + datetime.timedelta(minutes=61)
            with mock.patch.object(auto, "now", lambda: later):
                self.assertTrue(auto.tick()["ran"])                    # and so does an hour passing
            # Only one tick at a time: while one holds the lock, another returns at once.
            self.assertFalse(auto.status()["tick_running"])
            with auto.lock() as held:
                self.assertTrue(held)
                self.assertTrue(auto.status()["tick_running"])
                self.assertEqual(auto.tick(force=True), {"ran": False, "reason": "another tick is running"})
                started = time.time()
                env = dict(os.environ)
                other = subprocess.run([sys.executable, CLI, "auto", "run", "--json"], env=env,
                                       stdout=subprocess.PIPE, universal_newlines=True, timeout=30)
                self.assertEqual(other.returncode, 0)
                self.assertEqual(json.loads(other.stdout)["reason"], "another tick is running")
                self.assertLess(time.time() - started, 10)
            with auto.lock() as held:
                self.assertTrue(held)                                  # released again
        # With analysis off, the collect leaves the usual "not analyzed yet" note for the next session.
        self.assertTrue(os.path.exists(self.ann.path("local", "pending.json")))
        self.assertEqual(stub_calls(self.bin), [])

    def test_the_whole_loop_unattended_from_the_installed_hook(self):
        """Session ends -> hook -> detached tick -> collect, analyze, build, gate, publish -> reader syncs."""
        self.settings(analyze_max_sessions=100)
        enabled = self.enable("--share", "on", "--analyze", "on")
        self.assertEqual((enabled["share"], enabled["analyze"], enabled["harness_used"]), (True, True, "claude"))
        self.assertEqual([r["email"] for r in enabled["readers"]], [self.rae.email])
        with open(os.path.join(self.ann.home, ".claude", "settings.json"), encoding="utf-8") as handle:
            hooks = json.load(handle)["hooks"]
        command = hooks["SessionEnd"][0]["hooks"][0]["command"]
        self.assertTrue(command.endswith(" auto tick --detach --trigger claude"), command)
        self.assertIn("AGENTSCAN_HOME=" + self.ann.data, command)

        env = dict(os.environ, HOME=self.ann.home)          # a harness runs its hooks as the user
        env.pop("AGENTSCAN_HOME", None)                     # the data root comes from the hook line itself
        started = time.time()
        done = subprocess.run(command, shell=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=30)
        took = time.time() - started
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertLess(took, 3, "the hook must return at once; it took %.2fs" % took)

        state = wait_for(lambda: os.path.exists(self.ann.path("local", "auto.json")) and
                         self.state()["last_tick"].get("finished") and self.state())
        self.assertEqual(state["last_tick"]["trigger"], "claude")
        self.assertEqual(state["last_tick"]["steps"], {"collect": "ok", "analyze": "ok", "build": "ok",
                                                       "publish": "ok"})
        # The stub agent was started the way the adapter says: headless, narrow permissions, in the repository.
        calls = stub_calls(self.bin)
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertEqual(argv[0], "-p")
        self.assertTrue(argv[1].startswith(AUTO_MARKER))
        self.assertTrue(argv[1].rstrip().endswith(self.ann.path("local", "auto-analyze.json")))
        self.assertEqual(argv[2:6], ["--permission-mode", "dontAsk", "--no-session-persistence", "--add-dir"])
        allowed = argv[argv.index("--allowedTools") + 1:]
        self.assertEqual(allowed[:2], ["Read", "Edit(/%s/**)" % self.ann.path("local", "analysis")])
        self.assertEqual(sorted(allowed[2:]), sorted("Bash(python3 scripts/agentscan.py %s *)" % c for c in
                                                     ("batches", "episodes build", "stats", "summary build")))
        for word in ("bypassPermissions", "--dangerously-skip-permissions", "share", "publish"):
            self.assertNotIn(word, " ".join(argv[2:]))
        self.assertEqual((calls[0]["home"], calls[0]["child"]), (self.ann.data, "1"))
        self.assertEqual(os.path.realpath(calls[0]["cwd"]), os.path.realpath(os.path.dirname(SCRIPTS)))

        # The vault got one encrypted publish from Ann, with standing consent on the audit line.
        mine = [name for name in self.remote_files() if name.startswith("people/%s/" % self.ann.person)]
        self.assertIn("people/%s/status.json" % self.ann.person, mine)
        data_files = [name for name in mine if not name.endswith("status.json")]
        self.assertGreaterEqual(len(data_files), 4)
        self.assertTrue(all(name.endswith(".age") for name in data_files), data_files)
        last = self.audit()[-1]
        self.assertEqual((last["event"], last["actor"], last["data"]["consent"]),
                         ("share.publish", self.ann.email, "standing"))
        # The reader can open it, sees every ok episode and nothing of the sensitive session.
        with open(self.ann.path("local", "episodes.jsonl"), encoding="utf-8") as handle:
            local = [json.loads(line) for line in handle if line.strip()]
        ok = [e for e in local if e["sensitivity"] == "ok"]
        self.assertGreater(len(local), len(ok))
        self.assertEqual(run(self.rae, "sync")["counts"]["published"], 1)
        seen = run(self.rae, "query", "episodes", "--person", self.ann.person, "--limit", "500")["episodes"]
        self.assertEqual(sorted(e["id"] for e in seen), sorted(e["id"] for e in ok))
        cache = b"".join(read_tree(self.rae.path("cache", "reader")).values())
        for word in ("mortgage", "Personal finance question"):
            self.assertNotIn(word.encode("utf-8"), cache)

        # Nothing the tick wrote about itself holds prompt text. The log names every step.
        texts = self.local_texts()
        self.assertEqual(sorted(texts), ["auto-analyze.json", "auto-notice.json", "auto.json", "auto.log"])
        with open(self.ann.path("local", "auto-publishes.jsonl"), encoding="utf-8") as handle:
            texts["auto-publishes.jsonl"] = handle.read()        # objectives are in there; prompts are not
        self.assertGreater(len(self.prompts()), 20)
        for prompt in self.prompts():
            for name, text in texts.items():
                self.assertNotIn(prompt, text, name)
        for line in ("tick: start (trigger claude)", "collect: ok", "analyze: ok", "build: ok", "publish: ok",
                     "tick: done"):
            self.assertIn(line, texts["auto.log"])
        self.assertNotIn("Personal finance question", texts["auto-publishes.jsonl"])
        work = json.loads(texts["auto-analyze.json"])
        self.assertEqual(sorted(work["threads"][0]), ["prompts", "source", "status", "thread"])

        # `auto status` and `auto log` say what happened; a second session end inside the hour starts nothing.
        status = self.auto("status")
        self.assertEqual((status["enabled"], status["share"], status["analyze"]), (True, True, True))
        self.assertEqual(status["last_publish"]["status"], "ok")
        self.assertEqual(status["last_publish"]["consent"], "standing")
        self.assertEqual(status["last_analysis"]["harness"], "claude")
        self.assertEqual(status["last_collect"]["status"], "ok")
        self.assertTrue(status["last_published"])
        self.assertEqual([n["kind"] for n in status["notices"]], ["enabled"])
        self.assertIn("next tick", status["waiting_for"])
        claude = [row for row in status["harnesses"] if row["harness"] == "claude"][0]
        self.assertEqual((claude["state"], claude["events"]), ("hooked", ["SessionEnd", "SessionStart"]))
        self.assertTrue(status["schedule"]["installed"])
        logged = self.auto("log", "--publishes", "1")
        self.assertEqual(len(logged["publishes"]), 1)
        sent = logged["publishes"][0]
        self.assertEqual((sent["consent"], sent["readers"]), ("standing", [self.rae.email]))
        self.assertEqual(len(sent["changes"]["episodes"]["new"]), len(ok))
        code, out, _ = cli(self.ann, "auto", "log", "--publishes", "1")
        self.assertIn("Build a CSV export for a billing report", out)       # their own data, on their machine
        self.assertNotIn("Personal finance question", out)
        subprocess.run(command, shell=True, env=env, check=True, timeout=30)
        time.sleep(0.5)
        self.assertEqual(self.state()["last_tick"]["at"], state["last_tick"]["at"])
        self.assertEqual(len(stub_calls(self.bin)), 1)
        # The session-start hook says once that automatic mode is on, then nothing.
        notice = hooks["SessionStart"][0]["hooks"][0]["command"]
        first = subprocess.run(notice, shell=True, env=env, stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(list(json.loads(first.stdout)), ["systemMessage"])
        self.assertIn("automatic mode is on (collect, analyze, share)", json.loads(first.stdout)["systemMessage"])
        second = subprocess.run(notice, shell=True, env=env, stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(second.stdout, "")

    def test_analysis_waits_for_enough_sessions_and_for_sessions_to_go_quiet(self):
        with acting_as(self.ann):
            collector.collect(30, None)
        analysis.write_analysis(self.ann.data)                       # everything so far is analyzed
        self.enable("--analyze", "on")
        plant_session(self.ann.home, "new-1", "planted session one, about a parser", ended_minutes_ago=120)
        waiting = self.tick()["steps"]["analyze"]
        self.assertEqual((waiting["status"], waiting["waiting"]), ("skipped", 1))
        self.assertIn("1 new session(s); analysis starts at 3", waiting["reason"])
        self.assertIn("1 new session(s)", self.auto("status")["waiting_for"])
        plant_session(self.ann.home, "new-2", "planted session two, about a cache", ended_minutes_ago=90)
        plant_session(self.ann.home, "new-3", "planted session three, still going", ended_minutes_ago=5)
        busy = self.tick()["steps"]["analyze"]
        self.assertEqual((busy["status"], busy["waiting"]), ("skipped", 3))
        self.assertIn("1 session(s) had activity in the last 30 minutes", busy["reason"])
        self.assertEqual(stub_calls(self.bin), [])                   # nothing was started so far
        self.assertEqual(self.state()["analysis"].get("failures", 0), 0)
        # Half an hour later the third session is quiet, and three sessions are enough.
        with acting_as(self.ann):
            later = auto.now() + datetime.timedelta(minutes=45)
            with mock.patch.object(auto, "now", lambda: later):
                done = auto.tick(force=True)["steps"]
        self.assertEqual((done["analyze"]["status"], done["analyze"]["sessions_analyzed"]), ("ok", 3))
        self.assertEqual(len(stub_calls(self.bin)), 1)
        self.assertEqual(done["build"]["status"], "ok")
        self.assertEqual(done["publish"]["status"], "skipped")       # sharing was not turned on
        self.assertIn("waits for your yes", done["publish"]["reason"])
        self.assertFalse(any(n.startswith("people/%s/" % self.ann.person) for n in self.remote_files()))
        # One session on its own is analyzed once it is a day old.
        plant_session(self.ann.home, "new-4", "planted session four, a lone one", ended_minutes_ago=30 * 60)
        lone = self.tick()["steps"]["analyze"]
        self.assertEqual((lone["status"], lone["sessions_analyzed"]), ("ok", 1))

    def test_analysis_is_skipped_not_failed_when_no_coding_agent_is_installed(self):
        self.enable("--analyze", "on")
        with acting_as(self.ann), mock.patch.object(headless, "which", lambda binary: None):
            steps = auto.tick(force=True)["steps"]
            status = auto.status()
        self.assertEqual(steps["analyze"]["status"], "skipped")
        self.assertIn("the `claude` command is not on PATH", steps["analyze"]["reason"])
        self.assertEqual(steps["collect"]["status"], "ok")
        self.assertEqual(self.state()["analysis"].get("failures", 0), 0)
        self.assertEqual([n["kind"] for n in status["notices"]], ["enabled"])
        self.assertIsNone(status["harness_used"])
        # With no harness named, the first adapter whose CLI exists is used; with none, it says which it looked for.
        with mock.patch.object(headless, "which", lambda binary: "/x/" + binary if binary == "codex" else None):
            self.assertEqual(headless.resolve(""), ("codex", "/x/codex"))
        with mock.patch.object(headless, "which", lambda binary: None):
            name, why = headless.resolve("")
        self.assertIsNone(name)
        for binary in ("claude", "codex", "gemini", "opencode"):
            self.assertIn(binary, why)

    def test_the_agents_own_session_is_set_aside_by_the_collector(self):
        prompt = headless.prompt_text("/data/local/auto-analyze.json")
        self.assertTrue(prompt.startswith(AUTO_MARKER + " "))
        plant_session(self.ann.home, "own-run", prompt, ended_minutes_ago=600)
        plant_session(self.ann.home, "a-person", "please look at the " + AUTO_MARKER + " marker", 600)
        with acting_as(self.ann):
            found = collector.collect(30, None)
            threads = dict((t["id"], t) for t in collector.load_threads())
            self.assertTrue(threads["own-run"]["automated"])
            self.assertFalse(threads["a-person"]["automated"])         # only a first prompt that starts with it
            self.assertEqual(found["automated_sessions"], 7)           # the fixture's six scripted ones, and this
            from collect import batches  # noqa: PLC0415
            import paths  # noqa: PLC0415
            batches.write_batches()
            batched = set()
            for name in os.listdir(paths.batches_dir()):
                with open(os.path.join(paths.batches_dir(), name), encoding="utf-8") as handle:
                    batched |= set(s["thread"] for s in json.load(handle)["sessions"])
            self.assertNotIn(threads["own-run"]["thread"], batched)
            self.assertIn(threads["a-person"]["thread"], batched)
            waiting = set(row["thread"] for row in auto.analysis_plan(dict(config.auto(), analyze_max_sessions=999,
                                                                           analyze_min_new_sessions=1))["threads"])
            self.assertNotIn(threads["own-run"]["thread"], waiting)

    def test_a_tick_inside_the_agents_own_run_does_nothing(self):
        self.enable("--analyze", "on")
        os.environ["AGENTSCAN_AUTO_CHILD"] = "1"
        try:
            self.assertEqual(self.auto("run")["ran"], False)
            self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))
            self.assertEqual(cli(self.ann, "auto", "tick", "--detach", "--trigger", "claude"), (0, "", ""))
        finally:
            del os.environ["AGENTSCAN_AUTO_CHILD"]
        self.assertFalse(os.path.exists(self.ann.path("local", "threads")))


@needs_git
@needs_age
class PublishBatchingTest(AutoCase):
    """Every publish is a commit the whole team pulls: automatic ones are batched to one a day."""

    def test_a_second_publish_within_the_day_waits(self):
        self.settings(analyze_max_sessions=100)
        self.enable("--share", "on")
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "ok")
        with acting_as(self.ann):
            cfg = config.load()
            state = self.state()
            waited = auto._publish(cfg, config.auto(cfg), state, {"status": "ok"})
            self.assertEqual(waited["status"], "skipped")
            self.assertIn("at most every 24 hours", waited["reason"])
            cfg["auto"] = dict(config.auto(cfg), publish_every_hours=0)
            went = auto._publish(cfg, config.auto(cfg), state, {"status": "ok"})
            self.assertEqual(went["status"], "ok", went)


class SafeguardTest(AutoCase):
    def setUp(self):
        AutoCase.setUp(self)
        self.settings(analyze_max_sessions=100, publish_every_hours=0)  # these tests publish tick after tick

    def published(self):
        return [n for n in self.remote_files() if n.startswith("people/%s/" % self.ann.person)]

    def add_tom(self):
        tom = self.rae.__class__(self.root, "tom", "tom.ito@example.com", "Tom Ito")
        run(tom, "config", "set", "--email", tom.email, "--name", tom.name)
        key = run(tom, "readers", "keygen")["public_key"]
        run(tom, "vault", "join", *self.git)
        run(self.rae, "readers", "add", "--name", tom.name, "--email", tom.email, "--key", key, "--scope", "all")
        return tom, key

    def test_an_added_reader_stops_nothing_reads_at_once_and_is_announced_once(self):
        self.enable("--share", "on")
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "ok")
        cli(self.ann, "auto", "notice")                                # the one-time "it is on" note is read
        tom, key = self.add_tom()
        after_add = self.remote_head()
        # Tom opens what Ann sent before he was added, before Ann's machine has done anything.
        synced = run(tom, "sync")
        self.assertEqual((synced["counts"]["published"], synced["counts"]["unreadable"]), (1, 0))

        went = self.tick()
        self.assertEqual(went["steps"]["publish"]["status"], "ok")
        self.assertEqual(went["steps"]["publish"]["reader_changes"], 1)
        self.assertFalse(went["steps"]["publish"]["reencrypted_all"])
        self.assertEqual(self.remote_head(), after_add)                # nothing was re-encrypted or re-sent
        self.assertEqual([n["kind"] for n in went["notices"]], ["readers-changed"])
        status = self.auto("status")
        self.assertEqual([n["kind"] for n in status["notices"]], ["readers-changed"])
        self.assertNotIn("you:", status["waiting_for"])                # nothing is asked of Ann
        self.assertIn("For you to know: the readers of your data changed", cli(self.ann, "auto", "status")[1])
        code, out, err = cli(self.ann, "auto", "notice")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("the readers of your data changed: Tom Ito <tom.ito@example.com> was added as a reader (all) "
                      "and can open what you publish, including what is already in the vault", out)
        self.assertNotIn(key, out)
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))  # told once
        again = self.tick()
        self.assertEqual((again["steps"]["publish"]["status"], again["notices"]), ("ok", []))
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))

    def test_a_tick_with_nothing_to_publish_still_notices_a_new_reader(self):
        self.enable("--share", "on", "--analyze", "off")               # nothing gets analyzed, so nothing is built
        first = self.tick()
        self.assertEqual(first["steps"]["publish"]["status"], "skipped")
        cli(self.ann, "auto", "notice")
        self.add_tom()
        self.assertEqual([n["kind"] for n in self.tick()["notices"]], ["readers-changed"])
        # Turning automatic mode off clears what it was waiting for. News about who can read is kept.
        self.auto("disable")
        self.assertEqual([n["kind"] for n in self.auto("status")["notices"]], ["readers-changed"])
        self.assertIn("Tom Ito <tom.ito@example.com> was added as a reader", cli(self.ann, "auto", "notice")[1])
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))

    def test_a_rotation_keeps_publishing_and_says_who_rotated(self):
        self.enable("--share", "on")
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "ok")
        cli(self.ann, "auto", "notice")
        rotated = run(self.rae, "readers", "rotate", "--scope", "all")["rotated"]
        self.assertEqual([(r["scope"], r["from_generation"], r["generation"]) for r in rotated], [("all", 1, 2)])
        went = self.tick()["steps"]["publish"]
        # A routine rotation re-encrypts nothing: what is already there stays on generation 1, which Rae holds.
        self.assertEqual((went["status"], went["reencrypted_all"]), ("ok", False))
        code, out, _err = cli(self.ann, "auto", "notice", "--trigger", "claude")
        message = json.loads(out)["systemMessage"]
        self.assertIn("the key of scope `all` was rotated from generation 1 to 2 by Rae Diaz <rae.diaz@example.com> on "
                      "20", message)
        self.assertIn("(git author); the new key is held by Rae Diaz <rae.diaz@example.com>", message)
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))  # one notice, shown once
        self.assertEqual(self.tick()["notices"], [])
        synced = run(self.rae, "sync")                                 # Rae still reads what was there
        self.assertEqual((synced["counts"]["published"], synced["counts"]["unreadable"]), (1, 0))

    def test_a_recovered_key_stops_publishing_until_confirmed(self):
        self.enable("--share", "on")
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "ok")
        cli(self.ann, "auto", "notice")                                # the one-time "it is on" note is read
        tom, key = self.add_tom()                                      # an addition does not stop anything
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "ok")
        cli(self.ann, "auto", "notice")
        run(self.rae, "readers", "remove", "--email", tom.email)       # rotates `all`, which would not stop anything
        self.recover_all()                                             # nothing signs this key
        after_remove = self.remote_head()

        stopped = self.tick()
        self.assertEqual(stopped["steps"]["publish"]["status"], "blocked")
        self.assertIn("not the ones you confirmed", stopped["steps"]["publish"]["reason"])
        self.assertEqual(self.remote_head(), after_remove)             # nothing was written
        # What stops the publish comes first; that Tom no longer reads is news beside it.
        self.assertEqual([n["kind"] for n in stopped["notices"]], ["readers", "readers-changed"])
        code, out, err = cli(self.ann, "auto", "notice")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("automatic sharing is paused: the keys your files are encrypted to changed", out)
        self.assertIn("(and 1 more: agentscan.py auto status)", out)
        self.assertIn("generation 3 was started with `readers recover` by Rae Diaz", out)
        self.assertNotIn(key, out)
        shown = json.loads(cli(self.ann, "auto", "notice", "--trigger", "claude")[1])
        self.assertEqual(list(shown), ["systemMessage"])
        self.assertEqual(json.loads(cli(self.ann, "auto", "notice", "--trigger", "copilot")[1]),
                         {"additionalContext": out.strip()})
        self.assertEqual(cli(self.ann, "auto", "notice", "--trigger", "cursor")[1], "{}\n")
        self.assertIn("confirm the keys your files are encrypted to", self.auto("status")["waiting_for"])
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "blocked")       # still stopped, still told
        self.assertEqual(len(cli(self.ann, "auto", "notice")[1].splitlines()), 1)
        # Turning sharing on again does not get around it either.
        code, _out, err = cli(self.ann, "auto", "enable", "--share", "on")
        self.assertEqual(code, 1)
        self.assertIn("not the ones you confirmed", err)

        run(self.ann, "readers", "confirm")
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))  # answered, so the note is gone at once
        resumed = self.tick()["steps"]["publish"]
        self.assertEqual((resumed["status"], resumed["reencrypted_all"], resumed["readers"]), ("ok", True, 1))
        self.assertEqual(self.tick()["notices"], [])
        synced = run(self.rae, "sync")
        self.assertEqual((synced["counts"]["published"], synced["counts"]["unreadable"]), (1, 0))
        self.assertEqual([e["data"]["consent"] for e in self.audit() if e["event"] == "share.publish"],
                         ["standing", "standing"])

    def test_a_gate_finding_stops_the_publish_and_names_only_the_rule(self):
        set_mode(self.bin, "secret")
        self.enable("--share", "on")
        cli(self.ann, "auto", "notice")
        head = self.remote_head()
        stopped = self.tick()
        self.assertEqual(stopped["steps"]["analyze"]["status"], "ok")
        self.assertEqual(stopped["steps"]["build"]["status"], "ok")
        publish_step = stopped["steps"]["publish"]
        self.assertEqual(publish_step["status"], "blocked")
        self.assertEqual(publish_step["rules"], {"secret:sk-key": 1})
        self.assertEqual(self.published(), [])                         # nothing reached the vault
        self.assertEqual(self.remote_head(), head)
        notes = stopped["notices"]
        self.assertEqual([(n["kind"], n["detail"]) for n in notes], [("gate", {"rules": {"secret:sk-key": 1}})])
        self.assertIn("the privacy gate found 1 problem(s) (secret:sk-key 1)", notes[0]["message"])
        line = cli(self.ann, "auto", "notice")[1]
        self.assertEqual(len(line.splitlines()), 1)
        self.assertIn("agentscan.py validate", line)
        for name, text in self.local_texts().items():                  # rule names and counts, never content
            self.assertNotIn(PLANTED_SECRET, text, name)
            self.assertNotIn(PLANTED_SECRET[:8], text, name)
            self.assertNotIn("Rotated the key", text, name)
        self.assertIn("privacy gate", self.auto("status")["waiting_for"])
        self.assertEqual(self.tick()["steps"]["publish"]["status"], "blocked")
        self.assertEqual(self.published(), [])
        # Once the analysis no longer carries the secret, the next tick publishes and the note goes.
        analysis.write_analysis(self.ann.data)
        fixed = self.tick()
        self.assertEqual(fixed["steps"]["publish"]["status"], "ok")
        self.assertEqual(fixed["notices"], [])
        self.assertTrue(self.published())
        everything = b"".join(read_tree(self.ann.path("cache")).values())
        self.assertNotIn(PLANTED_SECRET.encode("utf-8"), everything)

    def test_a_publish_that_cannot_be_written_is_retried_and_said_after_a_while(self):
        from vault.base import Conflict  # noqa: PLC0415
        from errors import UserError  # noqa: PLC0415
        self.enable("--share", "on")
        cli(self.ann, "auto", "notice")
        with acting_as(self.ann):
            with mock.patch.object(publish, "publish", side_effect=Conflict("someone else pushed")):
                step = auto.tick(force=True)["steps"]["publish"]
            self.assertEqual((step["status"], step["failures"]), ("failed", 1))
            self.assertEqual([n["kind"] for n in auto.notices()], ["conflict"])     # said at once
            offline = UserError("could not reach the vault's remote\nfatal: unable to access")
            with mock.patch.object(publish, "publish", side_effect=offline):
                for expected in (2, 3):
                    step = auto.tick(force=True)["steps"]["publish"]
                    self.assertEqual((step["status"], step["failures"]), ("failed", expected))
                    self.assertEqual(step["reason"], "could not reach the vault's remote")   # the first line only
            self.assertEqual(sorted(n["kind"] for n in auto.notices()), ["conflict", "publish"])
            self.assertEqual(self.published(), [])
            done = auto.tick(force=True)
        self.assertEqual(done["steps"]["publish"]["status"], "ok")
        self.assertEqual(done["notices"], [])
        self.assertEqual(self.state()["publish"]["failures"], 0)
        self.assertTrue(self.published())

    def test_sharing_cannot_be_turned_on_without_an_identity_a_vault_and_confirmed_readers(self):
        stranger = self.rae.__class__(self.root, "sol", "sol.oh@example.com", "Sol Oh")
        for expect, prepare in (("identity is not set", lambda: None),
                                ("no vault is configured",
                                 lambda: run(stranger, "config", "set", "--email", stranger.email, "--name", "Sol"))):
            prepare()
            code, _out, err = cli(stranger, "auto", "enable", "--share", "on")
            self.assertEqual(code, 1)
            self.assertIn(expect, err)
            self.assertFalse(run(stranger, "auto", "status")["enabled"])
        self.assertFalse(run(stranger, "auto", "enable")["share"])       # without --share it is not sharing
        code, _out, err = cli(self.ann, "auto", "enable", "--harness", "cursor")
        self.assertEqual(code, 1)
        self.assertIn("no unattended adapter for `cursor`", err)
        code, _out, err = cli(self.ann, "auto", "enable", "--share", "maybe")
        self.assertEqual(code, 1)

    def test_a_timeout_is_recorded_and_retried_later_with_backoff(self):
        set_mode(self.bin, "sleep")
        self.settings(analyze_timeout_minutes=0.02)                     # 1.2 seconds
        self.enable("--analyze", "on")
        cli(self.ann, "auto", "notice")
        first = self.tick()["steps"]
        self.assertEqual(first["analyze"]["status"], "failed")
        self.assertIn("claude timed out", first["analyze"]["reason"])
        self.assertTrue(first["analyze"]["timed_out"])
        self.assertEqual(first["analyze"]["failures"], 1)
        self.assertEqual(first["collect"]["status"], "ok")
        self.assertEqual(self.auto("status")["notices"], [])            # once is not "repeatedly"
        soon = self.tick()["steps"]["analyze"]                          # inside the backoff: no new attempt
        self.assertEqual(soon["status"], "skipped")
        self.assertIn("next attempt after", soon["reason"])
        self.assertEqual(len(stub_calls(self.bin)), 1)
        self.assertIn("next analysis attempt", self.auto("status")["waiting_for"])
        waits = []
        with acting_as(self.ann):
            clock = auto.now()
            for expected in (2, 3):
                clock += datetime.timedelta(minutes=auto._backoff(expected - 1) + 1)
                with mock.patch.object(auto, "now", lambda: clock):
                    step = auto.tick(force=True)["steps"]["analyze"]
                self.assertEqual((step["status"], step["failures"]), ("failed", expected))
                retry = datetime.datetime.strptime(step["retry_after"], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=datetime.timezone.utc)
                waits.append(round((retry - clock).total_seconds() / 60))
            self.assertEqual(waits, [120, 240])                         # 60, then doubled each time
            notes = auto.notices()
            self.assertEqual([n["kind"] for n in notes], ["analysis"])
            self.assertIn("failed 3 times in a row", notes[0]["message"])
            # The agent recovers: the next attempt succeeds, the count resets and the note goes.
            set_mode(self.bin, "ok")
            clock += datetime.timedelta(minutes=241)
            with mock.patch.object(auto, "now", lambda: clock):
                done = auto.tick(force=True)
        self.assertEqual(done["steps"]["analyze"]["status"], "ok")
        self.assertEqual(done["notices"], [])
        self.assertEqual(self.state()["analysis"]["failures"], 0)
        self.assertEqual(len(stub_calls(self.bin)), 4)
        subprocess.run(["pkill", "-f", os.path.join(self.bin, "claude")], check=False)   # none should be left
        self.assertNotIn("sleep", " ".join(c["mode"] for c in stub_calls(self.bin)[3:]))

    def test_what_an_agent_writes_is_checked_and_undone_when_it_cannot_be_trusted(self):
        self.enable("--analyze", "on")
        target = self.ann.path("local", "analysis", "episodes.jsonl")
        set_mode(self.bin, "fail")
        failed = self.tick()["steps"]["analyze"]
        self.assertEqual(failed["status"], "failed")
        self.assertIn("exited with code 3", failed["reason"])
        self.assertFalse(os.path.exists(target))
        self.settings(min_interval_minutes=0)
        with acting_as(self.ann):
            clock = auto.now()

            def later(mode, minutes):
                nonlocal clock
                set_mode(self.bin, mode)
                clock += datetime.timedelta(minutes=minutes)
                with mock.patch.object(auto, "now", lambda: clock):
                    return auto.tick(force=True)["steps"]

            bad = later("bad", 61)
            self.assertEqual(bad["analyze"]["status"], "failed")
            self.assertIn("had 1 problem(s); they were discarded", bad["analyze"]["reason"])
            self.assertFalse(os.path.exists(target))                    # back to how it was: absent
            self.assertEqual(bad["build"]["status"], "skipped")
            good = later("narrative", 200)
            self.assertEqual(good["analyze"]["status"], "ok")
            self.assertEqual(good["analyze"]["narratives_rejected"], 1)  # the malformed one was removed
            self.assertEqual(good["build"]["status"], "ok")
            self.assertFalse(os.path.exists(self.ann.path("local", "analysis", "narrative", "1999-01.json")))
            with open(target, "rb") as handle:
                before = handle.read()
            # A new session arrives, and this time the agent also rewrites one it was not asked about.
            plant_session(self.ann.home, "late-1", "planted late session about a queue", ended_minutes_ago=30 * 60)
            tampered = later("tamper", 30)
            self.assertEqual(tampered["analyze"]["status"], "failed")
            self.assertIn("outside its work order", tampered["analyze"]["reason"])
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), before)
        self.assertEqual(self.published_count(), 0)

    def published_count(self):
        return len(self.published())


@needs_git
@needs_age
class EnableDisableTest(AutoCase):
    crontab = "# my own jobs\nMAILTO=me\n15 3 * * * /usr/local/bin/backup --all\n"

    def trees(self):
        return (read_tree(self.ann.home), read_tree(self.ann.data, skip=("cache",)), self.os.crontab)

    def test_dry_run_changes_nothing_and_shows_every_entry(self):
        settings = os.path.join(self.ann.home, ".claude", "settings.json")
        with open(settings, "w", encoding="utf-8") as handle:
            handle.write('{\n  "model": "sonnet"\n}\n')
        present = sorted(name for name, folder in (("claude", ".claude"), ("codex", ".codex"), ("gemini", ".gemini"),
                                                   ("cursor", ".cursor"), ("copilot", ".copilot"),
                                                   ("kiro", ".kiro"), ("qwen", ".qwen"),
                                                   ("antigravity", os.path.join(".gemini", "antigravity")))
                         if os.path.isdir(os.path.join(self.ann.home, folder)))
        self.assertIn("codex", present)
        before = self.trees()
        doc = self.enable("--share", "on", "--dry-run")
        self.assertEqual(self.trees(), before)
        self.assertEqual(self.os.crontab_writes, [])
        self.assertEqual((doc["dry_run"], doc["enabled"], doc["share"], doc["analyze"]), (True, False, True, True))
        self.assertFalse(self.auto("status")["enabled"])
        by_harness = dict((c["harness"], c) for c in doc["changes"])
        self.assertEqual(sorted(by_harness), present)                       # the ones on this machine
        self.assertEqual((by_harness["claude"]["action"], by_harness["claude"]["path"]), ("update", settings))
        self.assertEqual(by_harness["codex"]["action"], "create")
        self.assertEqual([e["event"] for e in by_harness["claude"]["entries"]], ["SessionStart", "SessionEnd"])
        for change in doc["changes"]:
            for entry in change["entries"]:
                self.assertIn(" auto ", entry["command"])
                self.assertIn("--trigger %s" % change["harness"], entry["command"])
        self.assertEqual((doc["schedule"]["dry_run"], doc["schedule"]["kind"]), (True, "auto-tick"))
        self.assertIn(" auto tick --trigger schedule --quiet >> ", doc["schedule"]["entry"])
        self.assertTrue(doc["schedule"]["entry"].startswith("7 * * * * "))
        # The plain output shows the same, and says in plain words what turning it on means.
        code, out, _ = cli(self.ann, "auto", "enable", "--share", "on", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.trees(), before)
        for phrase in ("Dry run. Nothing was written.", "would change " + settings, "SessionEnd: ",
                       "after a session ends and once an hour", "uses your model quota or tokens",
                       "Rae Diaz <rae.diaz@example.com>", "Nobody reviews each publish", "when unsure, sensitive",
                       "shown to you at your next session start", "can see that you publish, and when",
                       "auto disable", "share show", "auto log", doc["schedule"]["entry"]):
            self.assertIn(phrase, out)

    def test_enable_then_disable_removes_what_was_installed_and_nothing_else(self):
        settings = os.path.join(self.ann.home, ".claude", "settings.json")
        mine = {"model": "sonnet", "permissions": {"allow": ["Bash(ls *)"]},
                "hooks": {"SessionEnd": [{"hooks": [{"type": "command", "command": "echo goodbye"}]}],
                          "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "true"}]}]}}
        with open(settings, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(mine, indent=2) + "\n")
        with open(settings, "rb") as handle:
            original = handle.read()
        os.makedirs(os.path.join(self.ann.home, ".cursor"), exist_ok=True)
        home_before = read_tree(self.ann.home)

        done = self.enable("--share", "on")
        self.assertTrue(done["enabled"])
        self.assertTrue(done["consented_at"])
        cfg = run(self.ann, "config", "show")["auto"]
        self.assertEqual((cfg["enabled"], cfg["share"], cfg["analyze"], cfg["harness"], cfg["consented_at"]),
                         (True, True, True, "claude", done["consented_at"]))
        with open(settings, encoding="utf-8") as handle:
            now = json.load(handle)
        self.assertEqual(dict(now, hooks=None), dict(mine, hooks=None))          # every other key as it was
        self.assertEqual(now["hooks"]["PreToolUse"], mine["hooks"]["PreToolUse"])
        self.assertEqual(now["hooks"]["SessionEnd"][0], mine["hooks"]["SessionEnd"][0])   # their hook stays first
        self.assertEqual(len(now["hooks"]["SessionEnd"]), 2)
        backups = [n for n in os.listdir(os.path.dirname(settings)) if ".agentscan-backup-" in n]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(os.path.dirname(settings), backups[0]), "rb") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(self.os.crontab.splitlines()[:3], self.crontab.splitlines())
        self.assertEqual(len(self.os.crontab.splitlines()), 4)
        status = self.auto("status")
        states = dict((row["harness"], row["state"]) for row in status["harnesses"])
        self.assertEqual((states["claude"], states["cursor"], states["gemini"]), ("hooked", "hooked", "hooked"))
        self.assertEqual(states["opencode"], "present, no hook mechanism")
        self.assertEqual(states["goose"], "present, no hook mechanism")          # the fixture HOME has its store
        self.assertEqual(states["qwen"], "hooked")
        self.assertEqual((status["schedule"]["installed"], status["schedule"]["kind"]), (True, "auto-tick"))
        # Enabling again is idempotent: no second backup, no rewrite, the crontab untouched.
        writes = len(self.os.crontab_writes)
        again = self.enable("--share", "on")
        self.assertEqual(set(c["action"] for c in again["changes"]), {"unchanged"})
        self.assertEqual(len(self.os.crontab_writes), writes)
        self.assertEqual(len([n for n in os.listdir(os.path.dirname(settings)) if ".agentscan-backup-" in n]), 1)

        off = self.auto("disable")
        self.assertEqual((off["enabled"], off["was_enabled"]), (False, True))
        self.assertIn("stays in the vault", off["note"])
        with open(settings, "rb") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(self.os.crontab, self.crontab)
        after = read_tree(self.ann.home)
        extra = sorted(set(after) - set(home_before))
        self.assertEqual(extra, [".claude/" + backups[0]])                       # only the backup copy remains
        for folder in ((".copilot", "hooks"), (".kiro", "hooks"), (".gemini", "config")):
            self.assertFalse(os.path.exists(os.path.join(self.ann.home, *folder)), folder)   # no empty folders left
        self.assertEqual(dict((k, v) for k, v in after.items() if k in home_before), home_before)
        cfg = run(self.ann, "config", "show")["auto"]
        self.assertEqual((cfg["enabled"], cfg["share"], cfg["analyze"], cfg["consented_at"]),
                         (False, False, False, ""))
        self.assertFalse(self.auto("tick")["ran"])
        self.assertEqual(self.auto("disable")["was_enabled"], False)
        with acting_as(self.ann):
            with self.assertRaises(publish.ConsentRefused):
                publish.publish(publish.STANDING)

    def test_the_schedule_switches_between_the_weekly_collect_and_the_hourly_tick(self):
        weekly = run(self.ann, "schedule", "install", "--weekday", "fri", "--hour", "18")
        self.assertIn("schedule run --days 8", weekly["entry"])
        self.assertEqual(run(self.ann, "schedule", "status")["schedule"]["kind"], "weekly-collect")
        on = self.enable()
        self.assertTrue(on["schedule"]["replaces_weekly_collect"])
        marked = [line for line in self.os.crontab.splitlines() if "# agentscan:" in line]
        self.assertEqual(len(marked), 1)                                         # one entry, now the hourly one
        self.assertTrue(marked[0].startswith("7 * * * * AGENTSCAN_HOME=%s " % self.ann.data), marked[0])
        self.assertIn("auto tick --trigger schedule --quiet", marked[0])
        self.assertTrue(marked[0].endswith(schedule.CRON_MARK_AUTO))
        self.assertIn(">> %s 2>&1" % self.ann.path("local", "auto.log"), marked[0])
        found = run(self.ann, "schedule", "status")
        self.assertEqual((found["installed"], found["schedule"]["kind"], found["schedule"]["minute"],
                          found["schedule"]["weekday"], found["schedule"]["hour"]),
                         (True, "auto-tick", 7, None, None))
        self.assertIn("Automatic mode is on", found["rule"])
        self.assertIn("every hour at minute 07", cli(self.ann, "schedule", "status")[1])
        # While automatic mode is on, the weekly collect cannot take the entry back.
        code, _out, err = cli(self.ann, "schedule", "install")
        self.assertEqual(code, 1)
        self.assertIn("auto disable", err)
        self.assertEqual([line for line in self.os.crontab.splitlines() if "# agentscan:" in line], marked)
        off = self.auto("disable")
        self.assertTrue(off["schedule"]["removed"])
        self.assertEqual(self.os.crontab, self.crontab)
        self.assertFalse(run(self.ann, "schedule", "status")["installed"])
        # Off again, the weekly collect installs as before, and `auto disable` leaves a weekly entry alone.
        run(self.ann, "schedule", "install")
        self.assertFalse(self.auto("disable")["schedule"]["removed"])
        self.assertEqual(run(self.ann, "schedule", "status")["schedule"]["kind"], "weekly-collect")

    def test_the_hourly_entry_on_macos_and_on_a_platform_without_a_scheduler(self):
        import plistlib  # noqa: PLC0415
        self.os.platform = "darwin"
        on = self.enable()
        self.assertEqual((on["schedule"]["mechanism"], on["schedule"]["kind"]), ("launchd", "auto-tick"))
        with open(on["schedule"]["target"], "rb") as handle:
            plist = plistlib.load(handle)
        self.assertEqual(plist["StartCalendarInterval"], {"Minute": 7})
        self.assertEqual(plist["ProgramArguments"][2:], ["auto", "tick", "--trigger", "schedule", "--quiet"])
        self.assertEqual(plist["EnvironmentVariables"], {"AGENTSCAN_HOME": self.ann.data})
        self.assertEqual(plist["StandardOutPath"], self.ann.path("local", "auto.log"))
        self.assertTrue(self.os.loaded)
        calls = len(self.os.launchctl_calls)
        self.enable()
        self.assertEqual([c[0] for c in self.os.launchctl_calls[calls:]], ["print", "print"])   # nothing reloaded
        self.assertTrue(self.auto("status")["schedule"]["installed"])
        self.assertTrue(self.auto("disable")["schedule"]["removed"])
        self.assertFalse(os.path.exists(on["schedule"]["target"]))
        # Elsewhere the hooks are still installed and the missing fallback is said, not hidden.
        self.os.platform = "win32"
        on = self.enable()
        self.assertTrue(on["enabled"])
        self.assertFalse(on["schedule"]["installed"])
        self.assertIn("once an hour", on["schedule"]["error"])
        self.assertTrue([c for c in on["changes"] if c["harness"] == "claude"])
        self.assertFalse(self.auto("status")["schedule"]["installed"])
        self.auto("disable")


def _watch_is_due(user):
    """Make the hourly look at the vault due again for this user: tests cannot wait an hour."""
    path = user.path("cache", "readers-watch.json")
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    doc["checked_at"] = "2026-01-01T00:00:00Z"
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(doc, handle)


@needs_git
@needs_age
class FallbackTest(AutoCase):
    """`auto enable` on a machine where the hourly fallback cannot be installed."""

    def test_no_crontab_is_said_plainly_and_only_fatal_without_a_hook(self):
        self.os.have_crontab = False
        on = self.enable()
        self.assertTrue(on["enabled"])
        self.assertEqual(on["fallback"], "unavailable")
        self.assertIn("`crontab` command is not installed", on["fallback_reason"])
        self.assertIn("auto tick --trigger schedule", on["fallback_reason"])      # what to schedule by hand
        self.assertIn("claude", on["hooked"])
        self.assertEqual(len(on["warnings"]), 1)
        self.assertIn("tools without a hook", on["warnings"][0])
        self.assertEqual(self.os.crontab_writes, [])
        status = self.auto("status")
        self.assertEqual((status["enabled"], status["fallback"]), (True, "unavailable"))
        self.assertIn("`crontab` command is not installed", status["fallback_reason"])
        self.assertIn("tools without a hook", status["warnings"][0])
        code, out, _err = cli(self.ann, "auto", "status")
        self.assertEqual(code, 0)
        self.assertIn("Hourly fallback: unavailable", out)
        self.assertIn("Warning: The hourly fallback is unavailable", out)
        code, out, _err = cli(self.ann, "auto", "enable", "--harness", "claude")
        self.assertEqual(code, 0)                                # a hook is installed: not fatal
        self.assertIn("fallback: unavailable", out)
        self.assertIn("Warning: The hourly fallback is unavailable", out)
        # `schedule status` no longer claims cron on a machine without the crontab command.
        found = run(self.ann, "schedule", "status")
        self.assertEqual((found["supported"], found["mechanism"], found["installed"]), (False, None, False))
        self.assertIn("`crontab` command is not installed", found["unsupported_reason"])
        self.auto("disable")
        # With no hook either, nothing would ever start a tick: exit 1, and nothing is turned on.
        import hooks  # noqa: PLC0415
        with mock.patch.object(hooks, "install_all", lambda **kwargs: []):
            code, out, err = cli(self.ann, "auto", "enable", "--harness", "claude")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("automatic mode cannot run on this machine", err)
        self.assertFalse(self.auto("status")["enabled"])

    def test_with_the_fallback_installed_there_is_no_warning(self):
        on = self.enable()
        self.assertEqual((on["fallback"], on["fallback_reason"], on["warnings"]), ("installed", "", []))
        status = self.auto("status")
        self.assertEqual((status["fallback"], status["warnings"]), ("installed", []))
        self.auto("disable")
        self.assertEqual(self.auto("status")["fallback"], "not-installed")


@needs_git
@needs_age
class NoticesWithoutAutomaticModeTest(AutoCase):
    """A person who shares by hand still hears at session start that who can read their data changed."""

    def add_tom(self, scope="all"):
        tom = self.rae.__class__(self.root, "tom", "tom.ito@example.com", "Tom Ito")
        run(tom, "config", "set", "--email", tom.email, "--name", tom.name)
        key = run(tom, "readers", "keygen")["public_key"]
        run(tom, "vault", "join", *self.git)
        run(self.rae, "readers", "add", "--name", tom.name, "--email", tom.email, "--key", key, "--scope", scope)
        return tom

    def test_auto_notice_looks_at_the_vault_itself_at_most_once_an_hour(self):
        self.assertFalse(self.auto("status")["enabled"])
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))        # the first look: nothing new
        stamp = self.ann.path("cache", "readers-watch.json")
        self.assertTrue(os.path.exists(stamp))
        self.add_tom()
        # Within the hour the vault is not looked at again, so nothing is said yet.
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))
        _watch_is_due(self.ann)
        code, out, err = cli(self.ann, "auto", "notice")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("the readers of your data changed: Tom Ito <tom.ito@example.com> was added as a reader", out)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))        # said once
        # No tick ran, nothing was collected and nothing was published.
        self.assertFalse(os.path.exists(self.ann.path("local", "auto.json")))
        self.assertFalse([n for n in self.remote_files() if n.startswith("people/")])

    def test_a_vault_that_cannot_be_reached_is_skipped_silently_and_not_retried_at_once(self):
        cli(self.ann, "auto", "notice")
        _watch_is_due(self.ann)
        os.rename(self.remote, self.remote + ".away")
        try:
            self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))
            with open(self.ann.path("cache", "readers-watch.json"), encoding="utf-8") as handle:
                seen = json.load(handle)
            self.assertFalse(seen["ok"])
            self.assertNotEqual(seen["checked_at"], "2026-01-01T00:00:00Z")   # throttled like a look that worked
        finally:
            os.rename(self.remote + ".away", self.remote)

    def test_a_key_that_needs_confirming_is_a_notice_that_stays_until_confirmed(self):
        run(self.ann, "readers", "confirm")
        cli(self.ann, "auto", "notice")
        self.recover_all()
        _watch_is_due(self.ann)
        for _ in range(2):
            out = cli(self.ann, "auto", "notice")[1]
            self.assertIn("the keys your files are encrypted to changed and need your confirmation", out)
            self.assertIn("generation 2 was started with `readers recover` by Rae Diaz", out)
        run(self.ann, "readers", "confirm")
        self.assertEqual(cli(self.ann, "auto", "notice"), (0, "", ""))

    def test_notices_only_installs_the_session_start_hook_and_nothing_else(self):
        os.makedirs(os.path.join(self.ann.home, ".cursor"), exist_ok=True)
        dry = self.auto("enable", "--notices-only", "--dry-run")
        self.assertFalse(os.path.exists(os.path.join(self.ann.home, ".claude", "settings.json")))
        self.assertFalse(dry["notices_only"])
        on = self.auto("enable", "--notices-only")
        self.assertEqual((on["enabled"], on["notices_only"], on["share"], on["analyze"]), (False, True, False, False))
        self.assertIn("claude", on["hooked"])
        self.assertNotIn("cursor", on["hooked"])                 # Cursor cannot show a hook's line: no hook there
        commands = [entry["command"] for change in on["changes"] for entry in change["entries"]]
        self.assertTrue(commands)
        for command in commands:
            self.assertIn(" auto notice --trigger ", command)
        for rel, raw in read_tree(self.ann.home).items():
            self.assertNotIn(b"auto tick", raw, rel)
        self.assertEqual(self.os.crontab_writes, [])             # no hourly job
        with acting_as(self.ann):
            block = config.auto()
        self.assertEqual((block["enabled"], block["notices_only"], block["consented_at"]), (False, True, ""))
        status = self.auto("status")
        self.assertEqual((status["enabled"], status["notices_only"], status["warnings"]), (False, True, []))
        claude = [row for row in status["harnesses"] if row["harness"] == "claude"][0]
        self.assertEqual((claude["state"], claude["events"], claude["note"]), ("hooked", ["SessionStart"], ""))
        self.assertFalse(self.auto("tick")["ran"])               # a tick does nothing: automatic mode is off
        # The installed hook, run the way Claude Code runs it, delivers the news.
        self.add_tom()
        if os.path.exists(self.ann.path("cache", "readers-watch.json")):
            _watch_is_due(self.ann)
        hook = [c for c in commands if "--trigger claude" in c][0]
        done = subprocess.run(hook, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=dict(os.environ, HOME=self.ann.home))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("Tom Ito <tom.ito@example.com> was added as a reader", json.loads(done.stdout)["systemMessage"])
        # It does not go with the automatic-mode flags, and disable removes it.
        code, _out, err = cli(self.ann, "auto", "enable", "--notices-only", "--share", "on")
        self.assertEqual(code, 1)
        self.assertIn("--notices-only installs the session-start notice and nothing else", err)
        off = self.auto("disable")
        self.assertTrue(off["was_notices_only"])
        self.assertIn("auto enable --notices-only", off["notices_note"])
        self.assertFalse(os.path.exists(os.path.join(self.ann.home, ".claude", "settings.json")))

    def test_notices_only_after_automatic_mode_turns_automatic_mode_off(self):
        self.enable()
        self.assertTrue(self.os.crontab)
        down = self.auto("enable", "--notices-only")
        self.assertTrue(down["was_enabled"])
        self.assertEqual(self.os.crontab, "")                    # the hourly entry is gone
        for rel, raw in read_tree(self.ann.home).items():
            if ".agentscan-backup-" not in rel:                  # the copy of a file as it was before any change
                self.assertNotIn(b"auto tick", raw, rel)
        with open(os.path.join(self.ann.home, ".claude", "settings.json"), encoding="utf-8") as handle:
            self.assertIn("auto notice", handle.read())
        self.assertFalse(self.auto("status")["enabled"])

    def test_with_no_coding_agent_that_can_show_a_line_it_says_where_the_notice_will_be_seen(self):
        import hooks  # noqa: PLC0415
        with mock.patch.object(hooks, "HARNESSES", []):
            code, out, _err = cli(self.ann, "auto", "enable", "--notices-only")
        self.assertEqual(code, 1)
        self.assertIn("Nothing was installed", out)
        self.assertIn("at your next `share show`, publish, or run of any agentscan mode", out)
