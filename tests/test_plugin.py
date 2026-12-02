"""The Claude Code plugin manifests and the router skill agree with the code and with each other."""

import contextlib
import io
import json
import os
import re
import shlex
import unittest

from tests.helpers import ROOT

import agentscan

PLUGIN = os.path.join(ROOT, ".claude-plugin", "plugin.json")
MARKET = os.path.join(ROOT, ".claude-plugin", "marketplace.json")
SKILL = os.path.join(ROOT, ".agents", "skills", "agentscan", "SKILL.md")
ROW = re.compile(r"^\|\s*`([a-z_-]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]*?)\s*\|\s*$")


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def routing_rows():
    """(mode, mode file, status) for every row of SKILL.md's routing table."""
    return [match.groups() for match in (ROW.match(line) for line in read(SKILL).splitlines()) if match]


class PluginTest(unittest.TestCase):
    def test_plugin_manifest(self):
        doc = load(PLUGIN)
        self.assertEqual(doc["name"], "agentscan")
        self.assertEqual(doc["version"], agentscan.VERSION)
        self.assertTrue(doc["description"])
        self.assertEqual(doc["author"], {"name": "agentscan contributors"})
        self.assertEqual(doc["skills"], ["./.agents/skills/agentscan"])

    def test_skill_path_exists(self):
        for rel in load(PLUGIN)["skills"]:
            self.assertTrue(rel.startswith("./"), rel)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel, "SKILL.md")), rel)

    def test_marketplace_lists_this_one_plugin(self):
        doc = load(MARKET)
        self.assertEqual(doc["owner"], {"name": "agentscan contributors"})
        self.assertEqual(len(doc["plugins"]), 1)
        entry = doc["plugins"][0]
        self.assertEqual(entry["name"], load(PLUGIN)["name"])
        self.assertEqual(entry["source"], "./")
        self.assertEqual(entry["version"], agentscan.VERSION)
        self.assertEqual(entry["description"], load(PLUGIN)["description"])

    def test_manifests_hold_nothing_private(self):
        for path in (PLUGIN, MARKET):
            text = read(path)
            self.assertNotRegex(text, r"@[a-z0-9-]+\.[a-z]{2,}")
            self.assertNotIn("token", text.lower())


class RouterTest(unittest.TestCase):
    def test_every_ready_mode_has_a_file(self):
        rows = routing_rows()
        self.assertGreaterEqual(len(rows), 15)
        for mode, rel, status in rows:
            if status == "ready":
                self.assertEqual(rel, "modes/%s.md" % mode)
                self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), "%s is ready but %s is missing" % (mode, rel))

    def test_phase_6_modes_are_ready(self):
        status = dict((mode, state) for mode, _rel, state in routing_rows())
        for mode in ("dashboard", "schedule", "update"):
            self.assertEqual(status.get(mode), "ready", mode)

    def test_argument_hint_names_every_mode(self):
        hint = re.search(r'^argument-hint: "\[(.*)\]"$', read(SKILL), re.M)
        self.assertIsNotNone(hint)
        hinted = set(part.strip() for part in hint.group(1).split("|"))
        self.assertEqual(hinted, set(mode for mode, _rel, _state in routing_rows()))

    def test_session_start_checks_the_schedule_and_states_the_rule(self):
        text = read(SKILL)
        self.assertIn("## Session start", text)
        section = text.split("## Session start", 1)[1].split("\n## ", 1)[0]
        self.assertIn("schedule status --json", section)
        self.assertIn("once", section)
        self.assertIn("only collects", section)

    def test_documented_commands_parse(self):
        """Every `python3 scripts/agentscan.py ...` line in the README and the phase 6 modes is a real command
        with real flags."""
        parser = agentscan.build_parser()
        files = [os.path.join(ROOT, "README.md")] + [os.path.join(ROOT, "modes", mode + ".md")
                                                     for mode in ("dashboard", "schedule", "update")]
        seen = 0
        for path in files:
            for line in re.findall(r"^\s*python3 scripts/agentscan\.py ([^\n]+)$", read(path), re.M):
                argv = shlex.split(line.split("  #")[0])
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    try:
                        args = parser.parse_args(argv)
                    except SystemExit:
                        self.fail("%s: `%s` does not parse: %s" % (os.path.basename(path), line, err.getvalue()))
                self.assertTrue(getattr(args, "func", None), line)
                seen += 1
        self.assertGreaterEqual(seen, 20)

    def test_readme_is_honest_about_status(self):
        text = read(os.path.join(ROOT, "README.md"))
        for phrase in ("synthetic fixtures", "3.9 and 3.13", "third-party parser", "not been run on a real Mac",
                       "real GitHub remote", "Windows is unsupported", "fcntl", "Apache-2.0", "career-ops", "sx"):
            self.assertIn(phrase, text)
        self.assertNotRegex(text, "[\u2014\U0001F300-\U0001FAFF]")

    def test_schedule_mode_states_the_rule(self):
        text = read(os.path.join(ROOT, "modes", "schedule.md"))
        self.assertIn("The schedule only collects.", text)
        self.assertIn("next runs the `analyze` mode", text)
        self.assertIn("Publishing always needs their explicit yes.", text)
