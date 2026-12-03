"""The Claude Code plugin manifests and the router skill agree with the code and with each other."""

import argparse
import contextlib
import glob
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
SKILL_DIR = os.path.join(ROOT, ".agents", "skills", "agentscan")
SKILL = os.path.join(SKILL_DIR, "SKILL.md")
CLAUDE_LINK = os.path.join(ROOT, ".claude", "skills", "agentscan")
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


def project_root_from(start):
    """The router's Project Root rule: walk up from a directory, without resolving links, to the
    nearest one that holds both AGENTS.md and modes/."""
    folder = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(folder, "AGENTS.md")) and os.path.isdir(os.path.join(folder, "modes")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


class ClaudeCodeSkillLinkTest(unittest.TestCase):
    """Claude Code finds project skills under .claude/skills/, so a plain clone carries a link there."""

    def test_link_exists_is_relative_and_resolves_to_the_skill_directory(self):
        self.assertTrue(os.path.islink(CLAUDE_LINK), "%s must be a symbolic link" % CLAUDE_LINK)
        target = os.readlink(CLAUDE_LINK)
        self.assertEqual(target.replace(os.sep, "/"), "../../.agents/skills/agentscan")
        self.assertFalse(os.path.isabs(target))
        self.assertEqual(os.path.realpath(CLAUDE_LINK), os.path.realpath(SKILL_DIR))
        self.assertTrue(os.path.isfile(os.path.join(CLAUDE_LINK, "SKILL.md")))
        self.assertEqual(read(os.path.join(CLAUDE_LINK, "SKILL.md")), read(SKILL))
        # The link is the only thing under .claude/: no copy of the skill to drift from the original.
        found = [os.path.relpath(os.path.join(folder, name), os.path.join(ROOT, ".claude"))
                 for folder, dirs, names in os.walk(os.path.join(ROOT, ".claude")) for name in dirs + names]
        self.assertEqual(sorted(found), ["skills", os.path.join("skills", "agentscan")])

    def test_project_root_rule_gives_the_repository_through_either_path(self):
        self.assertEqual(project_root_from(CLAUDE_LINK), ROOT)          # as Claude Code reaches it
        self.assertEqual(project_root_from(SKILL_DIR), ROOT)            # as the plugin and other agents do
        self.assertEqual(project_root_from(os.path.realpath(CLAUDE_LINK)), os.path.realpath(ROOT))
        self.assertIn("nearest directory containing both `AGENTS.md` and `modes/`", read(SKILL))

    def test_readme_names_both_ways_into_claude_code(self):
        """The README names the command and links docs/modes.md, which carries the detail of both ways in."""
        readme = read(os.path.join(ROOT, "README.md"))
        self.assertIn("`/agentscan <mode>`", readme)
        self.assertIn("(docs/modes.md)", readme)
        text = read(os.path.join(ROOT, "docs", "modes.md"))
        for phrase in ("`/agentscan <mode>`", "`.claude/skills/agentscan`", "/plugin install agentscan@agentscan",
                       "`/agentscan:agentscan <mode>`"):
            self.assertIn(phrase, text)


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
        for mode in ("dashboard", "schedule", "update", "auto"):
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

    def test_session_start_asks_automatic_mode_first(self):
        section = read(SKILL).split("## Session start", 1)[1].split("\n## ", 1)[0]
        self.assertLess(section.index("auto status --json"), section.index("schedule status --json"))
        self.assertIn("python3 scripts/agentscan.py auto notice", section)
        self.assertIn("at most one line", section)
        self.assertIn("a stopped publish waits for the user", section)
        # A change of readers reaches a person who never turned automatic mode on, too.
        self.assertIn("whether automatic mode is on or off", section)
        self.assertLess(section.index("whether automatic mode is on or off"), section.index("auto notice"))
        self.assertIn("the readers of your data changed", section)

    def test_the_auto_mode_is_routed_and_says_what_is_never_skipped(self):
        status = dict((mode, state) for mode, _rel, state in routing_rows())
        self.assertEqual(status.get("auto"), "ready")
        text = read(os.path.join(ROOT, "modes", "auto.md"))
        for phrase in ("The privacy gate runs before every publish.", "A new reader does not stop anything, and is never silent.",
                       "A replaced key follows the vault's policy.",
                       "Sensitive episodes never leave the machine.", "A stop is never silent.",
                       "uses their model quota or tokens", "auto disable", "share show", "auto log",
                       "--dry-run"):
            self.assertIn(phrase, text)

    def test_setup_asks_about_automatic_mode_and_says_all_of_it(self):
        text = read(os.path.join(ROOT, "modes", "setup.md"))
        section = text.split("## 6. Automatic mode: ask once", 1)[1].split("\n## ", 1)[0]
        self.assertLess(text.index("## 5. Show who can read"), text.index("## 6. Automatic mode"))
        for phrase in ("after a coding-agent session ends and once an hour", "running their coding agent in the "
                       "background", "model quota or tokens without them watching", "publishes on its own",
                       "List the readers by name", "after the same privacy gate", "shown to them at their next session",
                       "when unsure, sensitive", "Nobody reviews each publish", "trusting that judgment",
                       "Teammates can see that they publish, and when", "`auto disable`", "`share show`, `auto log`",
                       "auto enable --share on --analyze on --json", "auto enable --share off --analyze on --json",
                       "--dry-run"):
            self.assertIn(phrase, section)

    def test_the_unattended_prompt_is_marked_and_never_asks_or_shares(self):
        from collect.core import AUTO_MARKER  # noqa: PLC0415
        text = read(os.path.join(ROOT, "modes", "auto-analyze.md"))
        self.assertTrue(text.startswith(AUTO_MARKER + " "))
        for phrase in ("Never ask.", "mark it `sensitive`", "do not publish anything", "Write nowhere else",
                       "not in the work order", "use exactly those labels, or `Other`", "modes/analyze.md"):
            self.assertIn(phrase, text)
        self.assertNotIn("share publish", text)

    def test_hooks_document_says_what_was_verified_for_every_harness(self):
        import headless  # noqa: PLC0415
        import hooks  # noqa: PLC0415
        text = read(os.path.join(ROOT, "docs", "HOOKS.md"))
        self.assertIn("December 2, 2026", text)
        for harness in hooks.HARNESSES:
            self.assertIn("### %s" % harness.label, text.replace("GitHub Copilot CLI", harness.label)
                          if harness.name == "copilot" else text, harness.name)
            self.assertIn("scripts/hooks/%s.py" % harness.name, text)
            self.assertIn(harness.doc_url.rstrip("/"), text, harness.name)
            for event, _verb in harness.events:
                self.assertIn("`%s`" % event, text, (harness.name, event))
        self.assertEqual(len(re.findall(r"^### .*: (verified against docs|partly verified)", text, re.M)),
                         len(hooks.HARNESSES))
        for row in headless.describe():
            self.assertIn("| `%s` | `%s " % (row["harness"], row["binary"]), text, row["harness"])
            self.assertIn(row["docs"].rstrip("/"), text, row["harness"])
        self.assertIn("--permission-mode dontAsk", text)
        for flag in ("--dangerously-skip-permissions", "--yolo", "--force"):
            self.assertNotIn(flag, " ".join(" ".join(row["command"]) for row in headless.describe()))
        self.assertNotRegex(text, "[\u2014\U0001F300-\U0001FAFF]")

    def test_readme_is_honest_about_status(self):
        """The README's Status section is short and links docs/status.md, which carries every caveat."""
        readme = read(os.path.join(ROOT, "README.md"))
        for phrase in ("synthetic fixtures", "stand-in", "3.9 and 3.13", "Windows is unsupported", "(docs/status.md)",
                       "Apache-2.0", "career-ops", "sx"):
            self.assertIn(phrase, readme)
        status = read(os.path.join(ROOT, "docs", "status.md"))
        for phrase in ("synthetic fixtures", "stand-in", "3.9 and 3.13", "third-party parser",
                       "not been run on a real Mac", "real GitHub remote", "Windows is unsupported", "fcntl",
                       "untested by this project"):
            self.assertIn(phrase, status)
        for text in (readme, status):
            self.assertNotRegex(text, "[\u2014\U0001F300-\U0001FAFF]")

    def test_the_guides_say_what_was_not_tested(self):
        """A guide that tells someone to rely on a hook or a GitHub setting says how far it was tried."""
        admin = read(os.path.join(ROOT, "docs", "admin.md"))
        for phrase in ("has not tested it against a real GitHub repository", "has not verified which GitHub plans",
                       "local bare git repositories", "kept a copy of the repository and their key",
                       "would block every publish"):
            self.assertIn(phrase, admin)
        auto = read(os.path.join(ROOT, "docs", "automatic-mode.md"))
        for phrase in ("No hook has yet fired inside a real tool", "uses your model quota or tokens",
                       "The privacy gate runs before every publish.", "Sensitive episodes never leave the machine.",
                       "A stop is never silent.", "auto disable", "auto log", "share show --since-last-publish",
                       "--dry-run", "(HOOKS.md)"):
            self.assertIn(phrase, auto)
        tools = read(os.path.join(ROOT, "docs", "supported-tools.md"))
        for phrase in ("synthetic fixtures", "third-party parser", "No hook has yet fired inside a real tool"):
            self.assertIn(phrase, tools)
        privacy = read(os.path.join(ROOT, "docs", "privacy.md"))
        for phrase in ("fewer than four people", "--allow-small-team", "(../DATA_CONTRACT.md)", "(../SECURITY.md)",
                       "synthetic data only"):
            self.assertIn(phrase, privacy)

    def test_schedule_mode_states_the_rule(self):
        text = read(os.path.join(ROOT, "modes", "schedule.md"))
        self.assertIn("hourly tick", text)                           # and says what it is under automatic mode
        self.assertIn("fallback trigger", text)
        self.assertIn("The schedule only collects.", text)
        self.assertIn("next runs the `analyze` mode", text)
        self.assertIn("Publishing always needs their explicit yes.", text)


# ---------------------------------------------------------------- documented commands

# A command is written `python3 scripts/agentscan.py ...` (in a clone or the app directory) or, after the
# installer, `agentscan ...` (the launcher). Both forms are checked.
PREFIX = re.compile(r"^(?:python3 )?(?:(?:scripts/)?agentscan\.py|agentscan)\s+")
FENCED = re.compile(r"^\s*python3 scripts/agentscan\.py ([^\n`]+)$", re.M)
BASH_FENCE = re.compile(r"^```bash\n(.*?)^```", re.S | re.M)
LAUNCHED = re.compile(r"^\s*agentscan ([^\n`]+)$", re.M)
SPAN = re.compile(r"`([^`\n]+)`")
FLAG = re.compile(r"^--[a-z][a-z0-9-]*")
NUMBER_PLACEHOLDERS = ("N", "H", "X")
# Flags of other programs that the documents mention inside code.
FOREIGN_FLAGS = set(["--ff-only", "--stat",
                     # install.sh's own flags; the rest of its flags are flags of `install`, which it passes on
                     "--dir", "--from",
                     # flags of the coding agents' own command lines, quoted in docs/HOOKS.md
                     "--permission-mode", "--no-session-persistence", "--add-dir", "--sandbox",
                     "--allowed",       # `--allowedTools`: the pattern below reads lowercase letters only
                     "--skip-git-repo-check", "--ephemeral", "--approval-mode", "--include-directories",
                     "--no-ask-user", "--allow-tool", "--dangerously-skip-permissions", "--yolo", "--force",
                     "--allow-all"])
# Code spans that start with a command's name and are not a command: (document, span).
NOT_COMMANDS = set([("modes/ask.md", "report ID")])      # a value for `memory add --source`


# The user guides under docs/ that the README links to. Each shows commands a person will type.
GUIDES = ("docs/admin.md", "docs/automatic-mode.md", "docs/install.md", "docs/modes.md", "docs/privacy.md",
          "docs/status.md", "docs/supported-tools.md", "docs/team-guide.md")
# The fewest full command lines (`python3 scripts/agentscan.py ...`, or `agentscan ...` in a bash block) each
# document must show.
MIN_COMMAND_LINES = {"README.md": 19, "docs/install.md": 6, "docs/admin.md": 18, "docs/automatic-mode.md": 8, "docs/team-guide.md": 8,
                     "docs/privacy.md": 1, "docs/supported-tools.md": 1, "modes/auto.md": 1,
                     ".agents/skills/agentscan/SKILL.md": 2}


def documents():
    """Every document whose command lines must stay true: the README, every Markdown file under docs/
    (the user guides, the spec, the hooks reference, the plan), CONTRIBUTING.md, the agent guide, the
    data contract, the router skill and every mode file, references included."""
    paths = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "AGENTS.md"), os.path.join(ROOT, "CONTRIBUTING.md"),
             os.path.join(ROOT, "DATA_CONTRACT.md"), SKILL]
    paths += sorted(glob.glob(os.path.join(ROOT, "docs", "*.md")))
    paths += sorted(glob.glob(os.path.join(ROOT, "modes", "**", "*.md"), recursive=True))
    return paths


def subcommands(parser):
    """{name: parser} of an argparse parser's sub-commands, {} when it has none."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def flags_of(parser):
    return set(option for action in parser._actions for option in action.option_strings)


def positional_choices(parser):
    """The choices of the parser's first positional when it has any (`query`'s `what`), or None."""
    for action in parser._actions:
        if not action.option_strings and not isinstance(action, argparse._SubParsersAction):
            return set(action.choices) if action.choices else None
    return None


def every_flag(parser, found=None):
    found = set() if found is None else found
    found |= flags_of(parser)
    for child in subcommands(parser).values():
        every_flag(child, found)
    return found


def synopsis_tokens(text):
    """Tokens of a command as the documents write it: `[optional]`, `(a | b)`, `a\\|b` in a table cell and a
    trailing `...` are notation, not arguments."""
    text = text.replace("\\|", "|")
    text = re.sub(r"[\[\]()]", " ", text).replace("...", " ")
    return [token for token in text.split() if token != "|"]


def check_synopsis(parser, text):
    """None when `text` names a real command path and only flags that command accepts, else what is wrong.
    Required flags may be absent and values are not checked: a synopsis or a mention is not a full line."""
    tokens = synopsis_tokens(text)
    current, path = parser, []
    if tokens and tokens[0].startswith("--"):                   # `agentscan.py --version`
        return None if tokens[0] in flags_of(parser) else "no top-level flag %s" % tokens[0]
    while tokens and subcommands(current):
        children = subcommands(current)
        if tokens[0] not in children:
            break
        current = children[tokens[0]]
        path.append(tokens[0])
        tokens = tokens[1:]
    if not path:
        return "`%s` is not a command" % (tokens[0] if tokens else "")
    if subcommands(current) and tokens and not tokens[0].startswith("-"):
        return "`%s` has no sub-command `%s`" % (" ".join(path), tokens[0])
    choices = positional_choices(current)
    if choices and tokens and not tokens[0].startswith("-"):
        bad = [name for name in tokens[0].split("|") if name not in choices]
        if bad:
            return "`%s` does not take `%s`" % (" ".join(path), bad[0])
    accepted = flags_of(current)
    for token in tokens:
        match = FLAG.match(token)
        if match and match.group(0) not in accepted:
            return "`%s` has no flag %s" % (" ".join(path), match.group(0))
    return None


class DocumentedCommandsTest(unittest.TestCase):
    """Every command the documents show exists, with the flags they show."""

    @classmethod
    def setUpClass(cls):
        cls.parser = agentscan.build_parser()
        cls.commands = subcommands(cls.parser)

    def test_the_documents_are_the_ones_expected(self):
        names = [os.path.relpath(path, ROOT).replace(os.sep, "/") for path in documents()]
        for expected in ("README.md", "AGENTS.md", "docs/SPEC.md", "docs/HOOKS.md", "DATA_CONTRACT.md",
                         ".agents/skills/agentscan/SKILL.md", "modes/setup.md", "modes/_shared.md", "modes/auto.md",
                         "modes/auto-analyze.md", "modes/references/patterns.md", "CONTRIBUTING.md",
                         "docs/PLAN.md") + GUIDES:
            self.assertIn(expected, names)
        self.assertEqual(len(names), len(set(names)))
        for mode, rel, _status in routing_rows():
            self.assertIn(rel, names, mode)

    def test_full_command_lines_parse(self):
        """A line that starts `python3 scripts/agentscan.py`, or `agentscan` inside a bash block, is something
        a person or an agent will run as written: it must parse, required flags and value types included."""
        seen, per_file, problems = 0, {}, []
        for path in documents():
            name = os.path.relpath(path, ROOT).replace(os.sep, "/")
            text = read(path).replace("\\\n", " ")                             # a trailing backslash continues the line
            launched = [line for block in BASH_FENCE.findall(text) for line in LAUNCHED.findall(block)]
            for line in FENCED.findall(text) + launched:
                argv = ["1" if token in NUMBER_PLACEHOLDERS else token for token in shlex.split(line.split("  #")[0])]
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    try:
                        args = self.parser.parse_args(argv)
                        self.assertTrue(getattr(args, "func", None), "%s: %s" % (name, line))
                    except SystemExit:
                        problems.append("%s: `%s`: %s" % (name, line, err.getvalue().strip().splitlines()[-1]))
                seen += 1
                per_file[name] = per_file.get(name, 0) + 1
        self.assertEqual(problems, [])
        self.assertGreaterEqual(seen, 90, per_file)
        for document, fewest in MIN_COMMAND_LINES.items():
            self.assertGreaterEqual(per_file.get(document, 0), fewest, (document, per_file))

    def test_commands_named_in_code_spans_exist_with_those_flags(self):
        """Inline mentions and the spec's synopses (`vault init --type path|git --url URL [--org NAME]`): the
        command path is real and so is every flag."""
        seen, problems = 0, []
        for path in documents():
            name = os.path.relpath(path, ROOT).replace(os.sep, "/")
            for span in SPAN.findall(read(path)):
                text, prefixed = PREFIX.subn("", span.strip())
                tokens = synopsis_tokens(text)
                if not tokens:
                    continue
                if not prefixed and tokens[0] not in self.commands:
                    continue                                    # not about a command at all
                if tokens[0].startswith("<") or (name, span) in NOT_COMMANDS:
                    continue                                    # the usage line itself; a known non-command
                problem = check_synopsis(self.parser, text)
                if problem:
                    problems.append("%s: `%s`: %s" % (name, span, problem))
                seen += 1
        self.assertEqual(problems, [])
        self.assertGreaterEqual(seen, 450)

    def test_every_flag_in_a_code_span_or_block_is_a_real_flag(self):
        """`--since Nd` in a flags table has no command beside it; it must still be a flag of some command."""
        known = every_flag(self.parser) | FOREIGN_FLAGS
        problems = []
        for path in documents():
            text = read(path)
            code = SPAN.findall(text) + re.findall(r"^```[a-z]*\n(.*?)^```", text, re.S | re.M)
            for chunk in code:
                for flag in re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", chunk):
                    if flag not in known:
                        problems.append("%s: %s" % (os.path.relpath(path, ROOT).replace(os.sep, "/"), flag))
        self.assertEqual(sorted(set(problems)), [])

    def test_the_checker_catches_what_it_should(self):
        ok = ["vault init --type path\\|git --url URL [--org NAME]", "query people\\|coverage --person P",
              "report inputs (--since Nd \\| --period YYYY-MM) [--person P]... [--team T]", "sync", "stats",
              "trends set-status ID detected\\|notified\\|dismissed", "vault policy --share-projects on",
              "schedule install [--weekday mon\\|sun] [--hour H] [--dry-run]", "report save --team-md", "--version",
              "auto enable [--share on\\|off] [--analyze on\\|off] [--harness NAME] [--dry-run]",
              "auto tick [--detach] [--trigger NAME] [--quiet]", "auto run", "auto notice --trigger NAME",
              "auto log --publishes 5", "auto disable", "vault work-types [--set \"A,B,C\"]",
              "share show --since-last-publish", "report save --team-md --allow-small-team",
              "install [--dry-run] [--no-path] [--add-to-path] [--agents A,B] [--copy]", "install status", "root",
              "uninstall [--dry-run] [--with-auto] [--purge-data --yes-delete-my-data]", "auto repair --dry-run"]
        for text in ok:
            self.assertIsNone(check_synopsis(self.parser, text), text)
        bad = {"vault destroy": "no sub-command", "vault init --kind path": "no flag --kind",
               "query rankings": "does not take", "sync --force": "no flag --force", "frobnicate": "not a command",
               "schedule install --share": "no flag --share", "share publish --yes --force": "no flag --force",
               "auto enable --yes": "no flag --yes", "auto publish": "no sub-command",
               "auto run --detach": "no flag --detach", "share publish --standing": "no flag --standing",
               "query people\\|scores": "does not take", "--verbose": "no top-level flag",
               "install --dir /x": "no flag --dir", "uninstall --purge": "no flag --purge",
               "auto repair --force": "no flag --force"}
        for text, why in bad.items():
            self.assertIn(why, check_synopsis(self.parser, text) or "", text)
