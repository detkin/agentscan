"""The weekly schedule: launchd plist and crontab line, install/remove/status with the OS layer stubbed,
and the scheduled run itself against a fixture HOME. No test touches a real crontab or launchd."""

import json
import os
import plistlib
from unittest import mock

from tests.fixtures.case import FixtureHomeCase
from tests.helpers import TempHomeCase

import paths
import schedule

PY = "/opt/py thon/bin/python3"
CLI = "/opt/agentscan/scripts/agentscan.py"
OTHER_LINES = "# my own jobs\nMAILTO=me\n15 3 * * * /usr/local/bin/backup --all\n\n30 4 * * 0 echo 100% done\n"


class FakeOS(object):
    """Stands in for every function in schedule.py's OS layer."""

    def __init__(self, case, platform="linux", crontab="", bootstrap_code=0, have_crontab=True):
        self.platform = platform
        self.have_crontab = have_crontab
        self.crontab = crontab
        self.crontab_writes = []
        self.launchctl_calls = []
        self.loaded = False
        self.bootstrap_code = bootstrap_code
        self.agents = os.path.join(case.tmp, "LaunchAgents")
        patches = {"platform_name": lambda: self.platform, "interpreter": lambda: PY, "cli_path": lambda: CLI,
                   "launch_agents_dir": lambda: self.agents, "user_id": lambda: 501,
                   "launchctl": self._launchctl, "have_crontab": lambda: self.have_crontab,
                   "read_crontab": self._read_crontab,
                   "write_crontab": self._write_crontab}
        for name, fn in patches.items():
            patcher = mock.patch.object(schedule, name, fn)
            patcher.start()
            case.addCleanup(patcher.stop)

    def _read_crontab(self):
        if not self.have_crontab:
            raise schedule.UserError(schedule.NO_CRONTAB)
        return self.crontab

    def _write_crontab(self, text):
        self.crontab_writes.append(text)
        self.crontab = text

    def _launchctl(self, *args):
        self.launchctl_calls.append(args)
        if args[0] == "bootstrap":
            if self.bootstrap_code:
                return self.bootstrap_code, "Bootstrap failed: 5: Input/output error"
            self.loaded = True
            return 0, ""
        if args[0] == "bootout":
            was, self.loaded = self.loaded, False
            return (0, "") if was else (3, "No such process")
        if args[0] == "print":
            return (0, "state = waiting") if self.loaded else (113, "Could not find service")
        return 1, "unexpected"


class ScheduleCase(TempHomeCase):
    def json(self, *argv, code=0):
        got, out, err = self.cli(*(argv + ("--json",)))
        self.assertEqual(got, code, err)
        return json.loads(out) if out.strip() else err


class GenerationTest(ScheduleCase):
    def setUp(self):
        super().setUp()
        self.os = FakeOS(self)

    def test_command_uses_the_interpreter_and_absolute_cli_and_never_publishes(self):
        self.assertEqual(schedule.command(8), [PY, CLI, "schedule", "run", "--days", "8"])
        for word in ("share", "publish", "analyze"):
            self.assertNotIn(word, schedule.command(8))

    def test_cron_line_for_options(self):
        line = schedule.cron_line("wed", 7, 14, home="/data/my home")
        self.assertTrue(line.startswith("0 7 * * 3 AGENTSCAN_HOME='/data/my home' '%s' %s schedule run --days 14 >> "
                                        % (PY, CLI)), line)
        self.assertIn(">> %s 2>&1 " % paths.local("schedule.log"), line)
        self.assertTrue(line.endswith(schedule.CRON_MARK))
        self.assertNotIn("\n", line)

    def test_cron_line_default_has_no_home_and_sunday_is_zero(self):
        self.assertTrue(schedule.cron_line("mon", 9, 8).startswith("0 9 * * 1 '%s' " % PY))
        self.assertTrue(schedule.cron_line("sun", 0, 1).startswith("0 0 * * 0 "))

    def test_cron_escapes_percent(self):
        with mock.patch.object(schedule, "cli_path", lambda: "/opt/100%/agentscan.py"):
            line = schedule.cron_line("mon", 9, 8)
        self.assertIn("/opt/100\\%/agentscan.py", line)
        self.assertNotRegex(line, r"[^\\]%")

    def test_plist_content(self):
        doc = plistlib.loads(schedule.plist_text("fri", 18, 10, home="/data/home").encode("utf-8"))
        self.assertEqual(doc["Label"], "io.agentscan.collect")
        self.assertEqual(doc["ProgramArguments"], [PY, CLI, "schedule", "run", "--days", "10"])
        self.assertEqual(doc["StartCalendarInterval"], {"Weekday": 5, "Hour": 18, "Minute": 0})
        self.assertEqual(doc["EnvironmentVariables"], {"AGENTSCAN_HOME": "/data/home"})
        self.assertEqual(doc["StandardOutPath"], paths.local("schedule.log"))
        self.assertEqual(doc["StandardErrorPath"], paths.local("schedule.log"))
        self.assertIs(doc["RunAtLoad"], False)
        self.assertNotIn("EnvironmentVariables", schedule.plist_document("mon", 9, 8))

    def test_bad_options(self):
        for argv in (("--hour", "24"), ("--hour", "-1"), ("--days", "0")):
            code, _out, err = self.cli("schedule", "install", *argv)
            self.assertEqual(code, 1, argv)
            self.assertIn(argv[0], err)
        self.assertEqual(self.os.crontab_writes, [])


class CronTest(ScheduleCase):
    def setUp(self):
        super().setUp()
        self.os = FakeOS(self, crontab=OTHER_LINES)

    def test_install_defaults_and_sets_home_from_the_environment(self):
        doc = self.json("schedule", "install")
        self.assertEqual((doc["mechanism"], doc["weekday"], doc["hour"], doc["days"]), ("cron", "mon", 9, 8))
        self.assertEqual(doc["agentscan_home"], self.data)
        self.assertTrue(doc["installed"])
        self.assertFalse(doc["dry_run"])
        self.assertEqual(self.os.crontab, OTHER_LINES + doc["entry"] + "\n")
        self.assertIn("AGENTSCAN_HOME=" + self.data, doc["entry"])
        self.assertTrue(os.path.isdir(paths.local()))

    def test_a_relative_home_is_written_absolute_and_one_inside_the_repository_is_refused(self):
        previous = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, previous)
        os.environ["AGENTSCAN_HOME"] = os.path.join("data", "..", "data")
        doc = self.json("schedule", "install", "--dry-run")
        self.assertEqual(doc["agentscan_home"], paths.home())
        self.assertTrue(os.path.isabs(doc["agentscan_home"]))
        self.assertEqual(os.path.realpath(doc["agentscan_home"]), os.path.realpath(self.data))
        self.assertNotIn("..", doc["agentscan_home"])
        self.assertIn("AGENTSCAN_HOME=" + doc["agentscan_home"], doc["entry"])

        os.environ["AGENTSCAN_HOME"] = os.path.join(paths.REPO, "tests", "not-a-data-root")
        code, out, err = self.cli("schedule", "install", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("inside the agentscan repository", err)
        self.assertEqual(self.os.crontab, OTHER_LINES)
        self.assertFalse(os.path.exists(os.path.join(paths.REPO, "tests", "not-a-data-root")))

    def test_no_home_in_the_line_when_the_variable_is_unset(self):
        del os.environ["AGENTSCAN_HOME"]
        os.environ["HOME"] = self.fake_home
        doc = self.json("schedule", "install")
        self.assertIsNone(doc["agentscan_home"])
        self.assertNotIn("AGENTSCAN_HOME", doc["entry"])

    def test_install_is_idempotent_and_replaces_only_its_own_line(self):
        self.json("schedule", "install")
        self.json("schedule", "install")
        self.assertEqual(len(self.os.crontab_writes), 1, "an identical install must not rewrite the crontab")
        doc = self.json("schedule", "install", "--weekday", "thu", "--hour", "6", "--days", "3")
        lines = self.os.crontab.splitlines()
        self.assertEqual(lines[:len(OTHER_LINES.splitlines())], OTHER_LINES.splitlines())
        mine = [line for line in lines if schedule.CRON_MARK in line]
        self.assertEqual(mine, [doc["entry"]])
        self.assertTrue(mine[0].startswith("0 6 * * 4 "))
        self.assertEqual(len(lines), len(OTHER_LINES.splitlines()) + 1)

    def test_install_into_an_empty_crontab(self):
        self.os.crontab = ""
        doc = self.json("schedule", "install")
        self.assertEqual(self.os.crontab, doc["entry"] + "\n")

    def test_existing_crontab_without_trailing_newline(self):
        self.os.crontab = "5 5 * * * true"
        doc = self.json("schedule", "install")
        self.assertEqual(self.os.crontab, "5 5 * * * true\n" + doc["entry"] + "\n")

    def test_dry_run_writes_nothing(self):
        doc = self.json("schedule", "install", "--dry-run", "--hour", "5")
        self.assertTrue(doc["dry_run"])
        self.assertFalse(doc["installed"])
        self.assertTrue(doc["entry"].startswith("0 5 * * 1 "))
        self.assertEqual(self.os.crontab_writes, [])
        self.assertEqual(self.os.crontab, OTHER_LINES)
        self.assertFalse(os.path.exists(paths.local()))
        code, out, _err = self.cli("schedule", "install", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Nothing was written", out)
        self.assertIn(doc["entry"].replace("0 5 ", "0 9 ", 1), out)
        self.assertFalse(self.json("schedule", "status")["installed"])

    def test_status_and_remove(self):
        self.assertFalse(self.json("schedule", "status")["installed"])
        self.json("schedule", "install", "--weekday", "sat", "--hour", "22", "--days", "15")
        doc = self.json("schedule", "status")
        self.assertTrue(doc["installed"])
        self.assertEqual(doc["mechanism"], "cron")
        found = doc["schedule"]
        self.assertEqual((found["weekday"], found["hour"], found["days"]), ("sat", 22, 15))
        self.assertEqual(found["command"], [PY, CLI, "schedule", "run", "--days", "15"])
        self.assertEqual(found["agentscan_home"], self.data)
        self.assertIsNone(doc["last_run"])
        self.assertIsNone(doc["pending"])
        self.assertIn("only collects", doc["rule"])
        removed = self.json("schedule", "remove")
        self.assertTrue(removed["removed"])
        self.assertEqual(self.os.crontab, OTHER_LINES)
        self.assertFalse(self.json("schedule", "remove")["removed"])
        self.assertFalse(self.json("schedule", "status")["installed"])

    def test_remove_the_only_line_leaves_an_empty_crontab(self):
        self.os.crontab = ""
        self.json("schedule", "install")
        self.json("schedule", "remove")
        self.assertEqual(self.os.crontab, "")


class LaunchdTest(ScheduleCase):
    def setUp(self):
        super().setUp()
        self.os = FakeOS(self, platform="darwin")
        self.plist = os.path.join(self.os.agents, "io.agentscan.collect.plist")

    def test_install_writes_the_plist_and_bootstraps_it(self):
        doc = self.json("schedule", "install", "--weekday", "tue", "--hour", "8")
        self.assertEqual((doc["mechanism"], doc["target"]), ("launchd", self.plist))
        with open(self.plist, "rb") as handle:
            written = plistlib.load(handle)
        self.assertEqual(written["StartCalendarInterval"], {"Weekday": 2, "Hour": 8, "Minute": 0})
        self.assertEqual(written["EnvironmentVariables"], {"AGENTSCAN_HOME": self.data})
        self.assertEqual(self.os.launchctl_calls[-1], ("bootstrap", "gui/501", self.plist))
        self.assertEqual(self.os.crontab_writes, [])
        status = self.json("schedule", "status")
        self.assertTrue(status["installed"])
        self.assertTrue(status["schedule"]["loaded"])
        self.assertEqual((status["schedule"]["weekday"], status["schedule"]["hour"], status["schedule"]["days"]),
                         ("tue", 8, 8))

    def test_reinstall_boots_out_the_old_job_first(self):
        self.json("schedule", "install")
        self.os.launchctl_calls[:] = []
        self.json("schedule", "install", "--hour", "10")
        self.assertEqual([c[0] for c in self.os.launchctl_calls], ["bootout", "bootstrap"])
        self.assertEqual(self.os.launchctl_calls[0], ("bootout", "gui/501/io.agentscan.collect"))
        self.assertEqual(os.listdir(self.os.agents), ["io.agentscan.collect.plist"])

    def test_bootstrap_failure_is_a_clear_error(self):
        self.os.bootstrap_code = 5
        code, out, err = self.cli("schedule", "install", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("launchd did not load it", err)
        self.assertIn("Input/output error", err)
        self.assertNotIn("Traceback", err)
        status = self.json("schedule", "status")
        self.assertTrue(status["installed"])
        self.assertFalse(status["schedule"]["loaded"])

    def test_dry_run_writes_nothing(self):
        doc = self.json("schedule", "install", "--dry-run")
        self.assertIn("<key>Label</key>", doc["entry"])
        self.assertFalse(os.path.exists(self.os.agents))
        self.assertEqual(self.os.launchctl_calls, [])

    def test_remove(self):
        self.json("schedule", "install")
        self.assertTrue(self.json("schedule", "remove")["removed"])
        self.assertFalse(os.path.exists(self.plist))
        self.assertFalse(self.os.loaded)
        self.assertFalse(self.json("schedule", "remove")["removed"])


class UnsupportedPlatformTest(ScheduleCase):
    def setUp(self):
        super().setUp()
        self.os = FakeOS(self, platform="win32")

    def test_install_and_remove_explain_how_to_schedule_by_hand(self):
        for sub in ("install", "remove"):
            code, _out, err = self.cli("schedule", sub)
            self.assertEqual(code, 1)
            self.assertIn("by hand", err)
            self.assertIn("schedule run --days 8", err)
            self.assertIn("win32", err)

    def test_status_reports_unsupported_without_failing(self):
        doc = self.json("schedule", "status")
        self.assertFalse(doc["supported"])
        self.assertFalse(doc["installed"])
        self.assertIsNone(doc["mechanism"])


class RunTest(FixtureHomeCase):
    def setUp(self):
        super().setUp()
        self.os = FakeOS(self)

    def json(self, *argv):
        code, out, err = self.cli(*(argv + ("--json",)))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_run_collects_and_writes_pending(self):
        doc = self.json("schedule", "run", "--days", "30")
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["sessions"], len(self.thread_files()))
        self.assertGreater(doc["sessions"], 0)
        with open(paths.local("pending.json"), encoding="utf-8") as handle:
            pending = json.load(handle)
        self.assertRegex(pending["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(pending["sessions"], doc["sessions"])
        self.assertEqual(pending["human_sessions"] + pending["automated_sessions"], pending["sessions"])
        self.assertEqual(sum(pending["sources"].values()), pending["sessions"])
        self.assertEqual((pending["days"], pending["runs"]), (30, 1))
        status = self.json("schedule", "status")
        self.assertEqual(status["pending"], pending)
        self.assertTrue(status["last_run"]["ok"])
        self.assertEqual(status["last_run"]["sessions"], doc["sessions"])

    def test_pending_holds_counts_and_names_only(self):
        self.json("schedule", "run", "--days", "30")
        with open(paths.local("pending.json"), encoding="utf-8") as handle:
            text = handle.read()
        for thread in self.threads():
            for prompt in thread["prompts"]:
                if len(prompt["text"]) > 12:
                    self.assertNotIn(prompt["text"], text)

    def test_run_does_not_touch_shared_or_any_vault(self):
        self.json("schedule", "run", "--days", "30")
        self.assertFalse(os.path.exists(paths.shared_dir()))
        self.assertFalse(os.path.exists(paths.cache()))
        self.assertFalse(os.path.exists(paths.analysis_episodes()))

    def test_second_run_counts_runs_and_ack_clears(self):
        first = self.json("schedule", "run")
        self.json("schedule", "run")
        pending = self.json("schedule", "status")["pending"]
        self.assertEqual(pending["runs"], 2)
        self.assertEqual(pending["first_collected_at"], first["at"])
        self.assertTrue(self.json("schedule", "ack")["cleared"])
        status = self.json("schedule", "status")
        self.assertIsNone(status["pending"])
        self.assertIsNotNone(status["last_run"])
        self.assertFalse(self.json("schedule", "ack")["cleared"])

    def test_failed_run_is_recorded_and_exits_1(self):
        def boom(days, sources):
            raise RuntimeError("store unreadable")
        result, ok = schedule.run(8, collect=boom)
        self.assertFalse(ok)
        self.assertIn("store unreadable", result["error"])
        self.assertFalse(os.path.exists(paths.local("pending.json")))
        status = self.json("schedule", "status")
        self.assertFalse(status["last_run"]["ok"])
        with mock.patch("collect.run.collect", boom):
            code, out, _err = self.cli("schedule", "run")
        self.assertEqual(code, 1)
        self.assertIn("failed", out)


class NoCrontabTest(ScheduleCase):
    """Linux without the `crontab` command: nothing can be scheduled, and the status says so."""

    def test_status_does_not_claim_cron_without_the_crontab_command(self):
        fake = FakeOS(self, platform="linux", have_crontab=False)
        found = schedule.status()
        self.assertEqual((found["supported"], found["mechanism"], found["installed"], found["target"]),
                         (False, None, False, None))
        self.assertIn("`crontab` command is not installed", found["unsupported_reason"])
        code, out, _err = self.cli("schedule", "status")
        self.assertEqual(code, 0)
        self.assertIn("Scheduling is not available on this machine: the `crontab` command is not installed", out)
        code, out, err = self.cli("schedule", "install")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("`crontab` command is not installed", err)
        self.assertEqual(fake.crontab_writes, [])
        fake.have_crontab = True
        found = schedule.status()
        self.assertEqual((found["supported"], found["mechanism"], found["unsupported_reason"]), (True, "cron", ""))
