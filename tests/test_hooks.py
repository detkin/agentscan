"""Lifecycle hooks, one harness at a time, in a fake HOME: install, status, remove. What must hold for
each: every other key of the person's config survives, their own hooks on the same event survive, our
entries are recognizable and are the only thing removal takes out, installing twice changes nothing,
and one backup of the original file is kept."""

import json
import os
import shlex
import sys
from unittest import mock

from tests.helpers import TempHomeCase

import agentscan
import hooks
from hooks import base, codex

PY = "/opt/py thon/bin/python3"
USER_HOOK = {"type": "command", "command": "echo mine"}


def style(doc):
    """JSON text as this project writes a harness file: two-space indent, order kept, final newline."""
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


class HookCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(base, "interpreter", lambda: PY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cli_path = base.cli_path()

    def home(self, *parts):
        return os.path.join(self.fake_home, *parts)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def backups(self, path):
        folder = os.path.dirname(path)
        return sorted(n for n in os.listdir(folder) if n.startswith(os.path.basename(path) + ".agentscan-backup-"))

    def expected(self, verb, name):
        parts = ["AGENTSCAN_HOME=" + self.data, shlex.quote(PY), self.cli_path, "auto", verb]
        return " ".join(parts + (["--detach"] if verb == "tick" else []) + ["--trigger", name])


class CommandLineTest(HookCase):
    def test_the_command_a_hook_runs(self):
        self.assertEqual(base.command_line("tick", "claude"),
                         "AGENTSCAN_HOME=%s '%s' %s auto tick --detach --trigger claude" % (self.data, PY,
                                                                                         self.cli_path))
        self.assertTrue(os.path.isabs(self.cli_path))
        self.assertTrue(os.path.isfile(self.cli_path))
        self.assertTrue(base.command_line("notice", "gemini").endswith(" auto notice --trigger gemini"))
        del os.environ["AGENTSCAN_HOME"]                               # the default data root is not written in
        self.assertEqual(base.command_line("notice", "codex"),
                         "'%s' %s auto notice --trigger codex" % (PY, self.cli_path))

    def test_what_counts_as_ours(self):
        for command in (base.command_line("tick", "claude"), base.command_line("notice", "kiro"),
                        "python3 '/a b/scripts/agentscan.py' auto tick --detach"):
            self.assertTrue(base.is_ours(command), command)
        for command in ("echo mine", "python3 scripts/agentscan.py collect", "agentscan.py schedule run",
                        "python3 /x/agentscan.py autopilot tick", None, 7):
            self.assertFalse(base.is_ours(command), command)

    def test_every_installed_command_line_is_one_the_cli_accepts(self):
        parser = agentscan.build_parser()
        for harness in hooks.HARNESSES:
            for entry in harness.entries():
                argv = shlex.split(entry["command"])
                self.assertEqual(argv[:3], ["AGENTSCAN_HOME=" + self.data, PY, self.cli_path])
                args = parser.parse_args(argv[3:])
                self.assertEqual(args.trigger, harness.name)
                self.assertEqual(argv[3], "auto")
                self.assertIn(argv[4], ("tick", "notice"))
                if argv[4] == "tick":
                    self.assertTrue(args.detach)                       # a hook never waits for the tick

    def test_only_what_is_on_this_machine_is_hooked(self):
        self.assertEqual(hooks.install_all(), [])
        self.assertEqual(os.listdir(self.fake_home), [])
        states = dict((row["harness"], row["state"]) for row in hooks.overview())
        self.assertEqual(set(states.values()), {"absent"})
        os.makedirs(self.home(".claude"))
        os.makedirs(self.home(".local", "share", "goose", "sessions"))
        self.write(self.home(".local", "share", "goose", "sessions", "sessions.db"), "")
        self.assertEqual([c["harness"] for c in hooks.install_all()], ["claude"])
        states = dict((row["harness"], row) for row in hooks.overview())
        self.assertEqual(states["claude"]["state"], "hooked")
        self.assertEqual(states["codex"]["state"], "absent")
        self.assertEqual(states["goose"]["state"], "present, no hook mechanism")
        self.assertTrue(states["goose"]["note"])
        self.assertEqual(states["amp"]["state"], "absent")
        self.assertEqual(sorted(states), sorted(set(states)))          # one row per tool
        self.assertEqual(len(states), 15)                              # every tool the collector reads
        self.assertEqual([c["action"] for c in hooks.remove_all(created=[self.home(".claude", "settings.json")])],
                         ["delete"])
        self.assertEqual(os.listdir(self.home(".claude")), [])


class JsonFileHarnessTest(HookCase):
    """The harnesses whose hooks live in a JSON file the person may already have filled."""

    def cases(self):
        """(harness, config file, a document the person already has there, the event their own hook is on)."""
        groups = {"SessionEnd": [{"hooks": [dict(USER_HOOK)]}],
                  "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "true"}]}]}
        return [
            (hooks.BY_NAME["claude"], self.home(".claude", "settings.json"),
             {"model": "sonnet", "permissions": {"allow": ["Bash(ls *)"], "deny": []}, "hooks": groups,
              "env": {"A": "ü"}}, "SessionEnd"),
            (hooks.BY_NAME["gemini"], self.home(".gemini", "settings.json"),
             {"theme": "dark", "hooks": {"SessionEnd": [{"hooks": [dict(USER_HOOK, name="mine", timeout=5000)]}]},
              "mcpServers": {"tracker": {"command": "x"}}}, "SessionEnd"),
            (hooks.BY_NAME["qwen"], self.home(".qwen", "settings.json"),
             {"model": {"name": "q"}, "hooks": {"SessionEnd": [{"hooks": [dict(USER_HOOK)]}]}}, "SessionEnd"),
            (hooks.BY_NAME["codex"], self.home(".codex", "hooks.json"),
             {"description": "my hooks", "hooks": {"SessionEnd": [{"hooks": [dict(USER_HOOK)]}],
                                                   "Stop": [{"hooks": [dict(USER_HOOK)]}]}}, "SessionEnd"),
            (hooks.BY_NAME["cursor"], self.home(".cursor", "hooks.json"),
             {"version": 1, "hooks": {"stop": [{"command": "echo mine"}], "afterFileEdit": [{"command": "fmt"}]}},
             "stop"),
            (hooks.BY_NAME["antigravity"], self.home(".gemini", "config", "hooks.json"),
             {"my-linter": {"PostToolUse": [{"matcher": "run_command", "hooks": [dict(USER_HOOK, timeout=10)]}]},
              "other": {"Stop": [dict(USER_HOOK)], "enabled": False}}, None),
        ]

    def test_install_keeps_everything_else_and_remove_takes_out_only_ours(self):
        for harness, path, mine, event in self.cases():
            with self.subTest(harness=harness.name):
                original = style(mine)
                self.write(path, original)
                self.assertTrue(harness.present())
                self.assertEqual(harness.status()["state"], "present")

                planned = harness.install(dry_run=True)
                self.assertEqual((planned["action"], planned["path"], planned["backup"]), ("update", path, None))
                self.assertEqual(self.read(path), original)
                self.assertEqual(self.backups(path), [])

                done = harness.install()
                self.assertEqual(done["action"], "update")
                self.assertEqual([e["event"] for e in done["entries"]], [e for e, _verb in harness.events])
                self.assertEqual(done["entries"], planned["entries"])
                now = json.loads(self.read(path))
                # Every key the person had is still there with the same value, in the same order.
                if harness.name == "antigravity":
                    self.assertEqual(dict((k, v) for k, v in now.items() if k != "agentscan"), mine)
                    self.assertEqual(list(now), list(mine) + ["agentscan"])
                    ours = [h["command"] for handlers in now["agentscan"].values() for h in handlers]
                else:
                    self.assertEqual(dict(now, hooks=None), dict(mine, hooks=None))
                    self.assertEqual(list(now), list(mine))
                    for name, groups in mine["hooks"].items():
                        self.assertEqual(now["hooks"][name][:len(groups)], groups, name)   # theirs first, untouched
                    self.assertEqual(len(now["hooks"][event]), len(mine["hooks"][event]) + 1)
                    flat = json.dumps(now["hooks"])
                    ours = [e["command"] for e in done["entries"]]
                    for command in ours:
                        self.assertIn(json.dumps(command), flat)
                self.assertEqual(sorted(ours), sorted([self.expected("notice", harness.name),
                                                       self.expected("tick", harness.name)]))
                self.assertTrue(all(base.is_ours(command) for command in ours))
                # One backup, holding the file exactly as it was.
                self.assertEqual(len(self.backups(path)), 1)
                self.assertEqual(done["backup"], os.path.join(os.path.dirname(path), self.backups(path)[0]))
                self.assertEqual(self.read(done["backup"]), original)

                status = harness.status()
                self.assertEqual((status["state"], status["events"]),
                                 ("hooked", sorted(e for e, _verb in harness.events)))
                # Installing again changes nothing: same bytes, no second backup.
                installed = self.read(path)
                self.assertEqual(harness.install()["action"], "unchanged")
                self.assertEqual(self.read(path), installed)
                self.assertEqual(len(self.backups(path)), 1)
                # A moved checkout is noticed, and the next install replaces our entries instead of adding more.
                with mock.patch.object(base, "cli_path", lambda: "/moved/scripts/agentscan.py"):
                    self.assertIn("another checkout", harness.status()["note"])
                    self.assertEqual(harness.install()["action"], "update")
                    moved = self.read(path)
                    self.assertEqual(moved.count("auto tick"), 1)
                    self.assertIn("/moved/scripts/agentscan.py", moved)
                    self.assertNotIn(self.cli_path + " auto", moved)
                self.assertEqual(len(self.backups(path)), 1)

                gone = harness.remove()
                self.assertEqual(gone["action"], "update")
                self.assertEqual(json.loads(self.read(path)), mine)        # semantically as it was,
                self.assertEqual(self.read(path), original)                # and here byte for byte
                self.assertEqual(harness.status()["state"], "present")
                self.assertEqual(harness.remove()["action"], "unchanged")
                self.assertEqual(self.read(path), original)

    def test_a_file_we_created_is_deleted_again_and_one_we_did_not_is_kept(self):
        for harness, path, _mine, _event in self.cases():
            with self.subTest(harness=harness.name):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if os.path.exists(path):
                    os.remove(path)
                made = harness.install()
                self.assertEqual((made["action"], made["backup"]), ("create", None))
                self.assertEqual(self.backups(path), [])
                self.assertEqual(harness.status()["state"], "hooked")
                doc = json.loads(self.read(path))
                if harness.name == "cursor":
                    self.assertEqual(doc["version"], 1)
                self.assertEqual(harness.remove(created=True)["action"], "delete")
                self.assertFalse(os.path.exists(path))
                # The same file, had the person made it (empty) themselves, stays.
                self.write(path, "{}\n")
                harness.install()
                self.assertEqual(harness.remove(created=False)["action"], "update")
                self.assertEqual(json.loads(self.read(path)), {} if harness.name != "cursor" else {"version": 1})
                os.remove(path)
                for name in self.backups(path):
                    os.remove(os.path.join(os.path.dirname(path), name))

    def test_a_file_that_is_not_plain_json_or_not_the_expected_shape_is_left_alone(self):
        for harness, path, _mine, _event in self.cases():
            for text in ('{\n  // my settings\n  "model": "x",\n}\n', '["not", "an", "object"]\n',
                         '{"hooks": ["a list where the events go"]}\n'):
                if harness.name == "antigravity" and "hooks" in text:
                    text = '{"agentscan": {"Stop": [{"type": "command", "command": "echo not yours"}]}}\n'
                with self.subTest(harness=harness.name, text=text[:20]):
                    self.write(path, text)
                    refused = harness.install()
                    self.assertEqual(refused["action"], "refused")
                    self.assertEqual(self.read(path), text)
                    self.assertEqual(self.backups(path), [])
                    self.assertIn("by hand", refused["note"])
                    self.assertIn(self.expected("tick", harness.name).replace('"', '\\"'),
                                  refused["note"].replace("\\'", "'"))
                    self.assertNotEqual(harness.status()["state"], "hooked")
                    self.assertIn(harness.remove()["action"], ("unchanged", "refused"))
                    self.assertEqual(self.read(path), text)
                    os.remove(path)

    def test_the_shapes_written(self):
        os.makedirs(self.home(".claude"))
        os.makedirs(self.home(".gemini"))
        os.makedirs(self.home(".cursor"))
        os.makedirs(self.home(".codex"))
        hooks.install_all()
        claude = json.loads(self.read(self.home(".claude", "settings.json")))
        self.assertEqual(claude, {"hooks": {
            "SessionStart": [{"matcher": "startup|resume", "hooks": [
                {"type": "command", "command": self.expected("notice", "claude"), "timeout": 10}]}],
            "SessionEnd": [{"hooks": [
                {"type": "command", "command": self.expected("tick", "claude"), "timeout": 10}]}]}})
        gemini = json.loads(self.read(self.home(".gemini", "settings.json")))
        handler = gemini["hooks"]["SessionEnd"][0]["hooks"][0]
        self.assertEqual((handler["name"], handler["timeout"], handler["type"]),
                         ("agentscan-auto-tick", 10000, "command"))                 # milliseconds there
        cursor = json.loads(self.read(self.home(".cursor", "hooks.json")))
        self.assertEqual(cursor, {"version": 1, "hooks": {"sessionStart": [{"command": self.expected("notice",
                                                                                                    "cursor")}],
                                                          "stop": [{"command": self.expected("tick", "cursor")}]}})
        codex_doc = json.loads(self.read(self.home(".codex", "hooks.json")))
        self.assertEqual(codex_doc["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"], 3)   # Codex's cap there
        self.assertEqual(codex_doc["hooks"]["SessionStart"][0]["matcher"], "startup|resume")
        self.assertIn("/hooks", hooks.BY_NAME["codex"].status()["note"])              # it has to be trusted


class OwnFileHarnessTest(HookCase):
    """Copilot CLI and Kiro read every JSON file in a hooks folder: ours is a file of its own."""

    def test_copilot_and_kiro(self):
        for name, folder in (("copilot", ".copilot"), ("kiro", ".kiro")):
            with self.subTest(harness=name):
                harness = hooks.BY_NAME[name]
                self.assertEqual(harness.status()["state"], "absent")
                os.makedirs(self.home(folder, "hooks"))
                self.write(self.home(folder, "hooks", "mine.json"), '{"version": 1, "hooks": {}}\n')
                path = self.home(folder, "hooks", "agentscan.json")
                self.assertEqual(harness.install(dry_run=True)["action"], "create")
                self.assertFalse(os.path.exists(path))
                self.assertEqual(harness.install()["action"], "create")
                doc = json.loads(self.read(path))
                if name == "copilot":
                    self.assertEqual(doc, {"version": 1, "hooks": {
                        "sessionStart": [{"type": "command", "bash": self.expected("notice", name), "timeoutSec": 10}],
                        "sessionEnd": [{"type": "command", "bash": self.expected("tick", name), "timeoutSec": 10}]}})
                else:
                    self.assertEqual(doc["version"], "v1")
                    self.assertEqual([(h["name"], h["trigger"], h["action"]) for h in doc["hooks"]],
                                     [("agentscan-auto-notice", "SessionStart",
                                       {"type": "command", "command": self.expected("notice", name)}),
                                      ("agentscan-auto-tick", "SessionEnd",
                                       {"type": "command", "command": self.expected("tick", name)})])
                self.assertEqual(harness.install()["action"], "unchanged")
                self.assertEqual(harness.status()["state"], "hooked")
                self.assertEqual(harness.remove()["action"], "delete")
                self.assertEqual(os.listdir(self.home(folder, "hooks")), ["mine.json"])   # their file, and so the folder
                self.assertEqual(harness.remove()["action"], "unchanged")
                # A file of that name that is not ours is neither overwritten nor deleted.
                self.write(path, '{"version": 1, "hooks": {"sessionEnd": []}}\n')
                self.assertEqual(harness.install()["action"], "refused")
                self.assertEqual(harness.remove()["action"], "unchanged")
                self.assertEqual(self.read(path), '{"version": 1, "hooks": {"sessionEnd": []}}\n')

    def test_the_config_folder_follows_the_tools_own_variable(self):
        os.environ["COPILOT_HOME"] = self.home("elsewhere")
        self.addCleanup(os.environ.pop, "COPILOT_HOME", None)
        os.makedirs(self.home("elsewhere"))
        self.assertEqual(hooks.BY_NAME["copilot"].install()["path"], self.home("elsewhere", "hooks", "agentscan.json"))
        # A folder that exists only for our file goes with it; the tool's own folder stays.
        hooks.BY_NAME["copilot"].remove()
        self.assertEqual(os.listdir(self.home("elsewhere")), [])
        os.makedirs(self.home(".gemini", "antigravity"))
        antigravity = hooks.BY_NAME["antigravity"]
        self.assertEqual(antigravity.install()["action"], "create")
        self.assertEqual(antigravity.remove(created=True)["action"], "delete")
        self.assertEqual(os.listdir(self.home(".gemini")), ["antigravity"])


INLINE = '''model = "o5"   # my model

[features]
web_search = true

[[hooks.Stop]]

[[hooks.Stop.hooks]]
type = "command"
command = "echo mine"

[mcp_servers.tracker]
command = "tracker"
'''


class CodexTomlTest(HookCase):
    """config.toml is edited as text, one marked block at the end, and only when that is safe."""

    def setUp(self):
        super().setUp()
        self.harness = hooks.BY_NAME["codex"]
        self.toml = self.home(".codex", "config.toml")
        self.json = self.home(".codex", "hooks.json")
        os.makedirs(self.home(".codex"))

    def test_hooks_json_is_used_unless_the_person_keeps_hooks_inline(self):
        self.write(self.toml, 'model = "o5"\n\n[mcp_servers.tracker]\ncommand = "tracker"\n')
        done = self.harness.install()
        self.assertEqual((done["action"], done["path"]), ("create", self.json))
        self.assertEqual(self.read(self.toml), 'model = "o5"\n\n[mcp_servers.tracker]\ncommand = "tracker"\n')
        self.assertEqual(self.backups(self.toml), [])
        self.harness.remove(created=True)
        # With inline hooks and a hooks.json both there, the JSON file is still the one edited.
        self.write(self.toml, INLINE)
        self.write(self.json, "{}\n")
        self.assertEqual(self.harness.install()["path"], self.json)
        self.assertEqual(self.read(self.toml), INLINE)

    def test_the_marked_block_is_appended_and_removed_exactly(self):
        self.write(self.toml, INLINE)
        planned = self.harness.install(dry_run=True)
        self.assertEqual((planned["action"], planned["path"]), ("update", self.toml))
        self.assertEqual(self.read(self.toml), INLINE)
        done = self.harness.install()
        self.assertEqual((done["action"], done["path"]), ("update", self.toml))
        self.assertFalse(os.path.exists(self.json))
        text = self.read(self.toml)
        self.assertTrue(text.startswith(INLINE))                       # every byte of theirs, untouched
        block = text[len(INLINE):]
        self.assertEqual(block.strip().splitlines()[0], codex.BEGIN)
        self.assertEqual(block.strip().splitlines()[-1], codex.END)
        self.assertEqual(block.count("[[hooks.SessionStart]]"), 1)
        self.assertEqual(block.count("[[hooks.SessionEnd.hooks]]"), 1)
        self.assertIn('command = %s' % json.dumps(self.expected("tick", "codex")), block)
        self.assertIn('matcher = "startup|resume"', block)
        self.assertEqual(len(self.backups(self.toml)), 1)
        self.assertEqual(self.read(done["backup"]), INLINE)
        if sys.version_info >= (3, 11):                                # where Python can check the result
            import tomllib  # noqa: PLC0415
            doc = tomllib.loads(text)
            self.assertEqual(doc["model"], "o5")
            self.assertEqual(doc["mcp_servers"], {"tracker": {"command": "tracker"}})
            self.assertEqual(doc["hooks"]["Stop"], [{"hooks": [{"type": "command", "command": "echo mine"}]}])
            self.assertEqual(doc["hooks"]["SessionEnd"], [{"hooks": [
                {"type": "command", "command": self.expected("tick", "codex"), "timeout": 3}]}])
            self.assertEqual(doc["hooks"]["SessionStart"][0]["hooks"][0]["command"], self.expected("notice", "codex"))
        status = self.harness.status()
        self.assertEqual((status["state"], status["path"]), ("hooked", self.toml))
        # Idempotent; a moved checkout replaces the block instead of adding a second one.
        self.assertEqual(self.harness.install()["action"], "unchanged")
        self.assertEqual(self.read(self.toml), text)
        with mock.patch.object(base, "cli_path", lambda: "/moved/scripts/agentscan.py"):
            self.assertEqual(self.harness.install()["action"], "update")
        moved = self.read(self.toml)
        self.assertEqual((moved.count(codex.BEGIN), moved.count(codex.END)), (1, 1))
        self.assertTrue(moved.startswith(INLINE))
        self.assertEqual(len(self.backups(self.toml)), 1)
        self.assertEqual(self.harness.remove()["action"], "update")
        self.assertEqual(self.read(self.toml), INLINE)                 # byte for byte as it was
        self.assertEqual(self.harness.remove()["action"], "unchanged")
        self.assertEqual(self.harness.status()["state"], "present")

    def test_anything_that_could_make_the_block_wrong_is_refused(self):
        conflicts = {
            "hooks are switched off": INLINE.replace("web_search = true", "web_search = true\nhooks = false"),
            "hooks are switched off in": 'model = "o5"\n\n[features]\ncodex_hooks = false\n',
            "sets `hooks` as a key": 'hooks = { Stop = [] }\nmodel = "o5"\n',
            "plain `[hooks]` table": INLINE + "\n[hooks]\nStop = []\n",
            "not one matching pair": INLINE + "\n" + codex.BEGIN + "\n[[hooks.SessionEnd]]\n",
        }
        for why, text in conflicts.items():
            with self.subTest(why=why):
                self.write(self.toml, text)
                refused = self.harness.install()
                self.assertEqual((refused["action"], refused["path"]), ("refused", self.toml))
                self.assertIn(why, refused["note"])
                self.assertIn("by hand", refused["note"])
                self.assertIn("[[hooks.SessionEnd.hooks]]", refused["note"])       # what to add, exactly
                self.assertIn(self.expected("tick", "codex"), refused["note"].replace('\\"', '"'))
                self.assertEqual(self.read(self.toml), text)
                self.assertFalse(os.path.exists(self.json))
                self.assertEqual(self.backups(self.toml), [])
                self.assertNotEqual(self.harness.status()["state"], "hooked")
        # `hooks = false` under another table is somebody else's key, not the feature switch.
        self.write(self.toml, INLINE + "\n[profiles.quiet]\nhooks = false\n")
        self.assertEqual(self.harness.install()["action"], "update")
