"""The installer, end to end: install.sh under a real shell, the launcher, update, repair, uninstall.

Every test runs with HOME and AGENTSCAN_HOME in a temp folder that holds stand-in folders for a few
coding agents. The real home folder is checked before and after each test: nothing the installer
could write there may appear or change. A `crontab` stand-in is first on PATH, so the machine's own
crontab is never read or written.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import ROOT, TempHomeCase
from tests.test_plugin import SKILL, project_root_from, read
from tests.vault_support import needs_git

import apppaths  # noqa: E402
import install as installer  # noqa: E402
import schedule  # noqa: E402
from errors import VERSION, UserError  # noqa: E402
from hooks import base as hook_base  # noqa: E402

REAL_HOME = os.path.expanduser("~")
INSTALL_SH = os.path.join(ROOT, "install.sh")
GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.com", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0"}
# Stand-in config folders, relative to the fake home: the agents "installed" on the test machine.
AGENT_DIRS = (".claude", ".codex", ".gemini", ".cursor", os.path.join(".config", "opencode"), ".cline", ".kiro")
# What the research table says gets written for exactly those agents (docs/INSTALL-RESEARCH.md).
EXPECTED = {os.path.join(".agents", "skills", "agentscan"): "symlink",
            os.path.join(".claude", "skills", "agentscan"): "symlink",
            os.path.join(".cursor", "skills", "agentscan"): "copy",
            os.path.join(".kiro", "skills", "agentscan"): "symlink",
            os.path.join(".cline", "skills", "agentscan"): "symlink"}
# Folders of agents that are not on the test machine: nothing may be created for them.
NOT_INSTALLED = (".copilot", ".roo", ".kilo", ".qwen", ".factory", os.path.join(".gemini", "config"),
                 os.path.join(".config", "amp"), os.path.join(".config", "goose"), os.path.join(".gemini", "skills"),
                 os.path.join(".codex", "skills"), os.path.join(".config", "opencode", "skills"))
REAL_MARKERS = [os.path.join(REAL_HOME, *parts) for parts in (
    (".agents", "skills", "agentscan"), (".claude", "skills", "agentscan"), (".cursor", "skills", "agentscan"),
    (".kiro", "skills", "agentscan"), (".cline", "skills", "agentscan"), (".local", "bin", "agentscan"),
    (".local", "share", "agentscan"), (".zshrc",), (".bashrc",), (".bash_profile",), (".profile",),
    (".config", "fish", "config.fish"), (".claude", "settings.json"))] + [os.path.join(os.path.dirname(ROOT),
                                                                                      "install.json")]
CRONTAB_STUB = """#!/bin/sh
store="$(dirname "$0")/crontab.txt"
case "${1:-}" in
  -l) if [ -f "$store" ]; then cat "$store"; else echo "no crontab for user" >&2; exit 1; fi ;;
  -) cat > "$store" ;;
  *) exit 2 ;;
esac
"""
SHELLS = [name for name in ("sh", "dash") if shutil.which(name)]


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def slurp(path):
    """A file's text, or "" when it is not there."""
    try:
        return read(path)
    except OSError:
        return ""


def fingerprint(path):
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (stat.S_IFMT(info.st_mode), info.st_size, info.st_mtime_ns)


def tree(folder):
    """Every path under a folder with its kind, size and link target: what a dry run must not change."""
    found = {}
    for base, dirs, names in os.walk(folder):
        for name in dirs + names:
            path = os.path.join(base, name)
            found[os.path.relpath(path, folder)] = (os.readlink(path) if os.path.islink(path) else
                                                    (os.path.getsize(path) if os.path.isfile(path) else "dir"))
    return found


def run_git(cwd, *args):
    env = dict(os.environ, **GIT_ENV)
    done = subprocess.run(["git", "-C", cwd] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, env=env)
    if done.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(args), done.stderr))
    return done.stdout.strip()


def snapshot(dest):
    """A git repository holding this checkout as it is on disk now, uncommitted files included, as one
    commit on `main`. The tests install from it the way a user installs from GitHub."""
    names = run_git(ROOT, "ls-files", "-c", "-o", "--exclude-standard").splitlines()
    for name in names:
        src, dst = os.path.join(ROOT, name), os.path.join(dest, name)
        if not os.path.lexists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.islink(src):
            os.symlink(os.readlink(src), dst)
        else:
            shutil.copy2(src, dst)
    run_git(dest, "init", "--quiet", "--initial-branch=main")
    run_git(dest, "add", "-A")
    run_git(dest, "commit", "--quiet", "-m", "chore: snapshot for the install tests")
    return dest


@needs_git
class InstallCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.real_before = dict((path, fingerprint(path)) for path in REAL_MARKERS)
        for rel in AGENT_DIRS:
            os.makedirs(os.path.join(self.fake_home, rel))
        self.stub = os.path.join(self.tmp, "stub")
        os.makedirs(self.stub)
        with open(os.path.join(self.stub, "crontab"), "w", encoding="utf-8") as handle:
            handle.write(CRONTAB_STUB)
        os.chmod(os.path.join(self.stub, "crontab"), 0o755)
        self.app = os.path.join(self.fake_home, ".local", "share", "agentscan", "app")
        self.state = os.path.join(self.fake_home, ".local", "share", "agentscan", "install.json")
        self.bin = os.path.join(self.fake_home, ".local", "bin")
        self.launcher = os.path.join(self.bin, "agentscan")

    def tearDown(self):
        after = dict((path, fingerprint(path)) for path in REAL_MARKERS)
        super().tearDown()
        self.assertEqual(after, self.real_before, "something under the real home folder changed")

    def env(self, bin=False, **extra):  # noqa: A002
        """The environment of a child process. `bin` puts the launcher's folder on PATH."""
        env = {"HOME": self.fake_home, "AGENTSCAN_HOME": self.data, "SHELL": "/bin/zsh", "LC_ALL": "C",
               "PATH": os.pathsep.join(([self.bin] if bin else []) + [self.stub, os.environ.get("PATH", "")]),
               "AGENTSCAN_PYTHON": sys.executable, "TMPDIR": tempfile.gettempdir()}
        env.update(GIT_ENV)
        env.update(extra)
        return dict((key, value) for key, value in env.items() if value is not None)

    def sh(self, *args, shell="sh", code=0, env=None, stdin=None):
        done = subprocess.run([shell] + (["-s", "--"] if stdin is not None else [INSTALL_SH]) + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                              env=env or self.env(), input=stdin, cwd=self.tmp, timeout=300)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def install(self, *args, **kwargs):
        return self.sh("--from", ROOT, *args, **kwargs)

    def run_cmd(self, argv, code=0, env=None):
        done = subprocess.run(list(argv), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                              env=env or self.env(), cwd=self.tmp, timeout=300)
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout, done.stderr

    def agentscan(self, *args, **kwargs):
        """Run the installed launcher by name, found on PATH."""
        kwargs.setdefault("env", self.env(bin=True))
        return self.run_cmd(["agentscan"] + list(args), **kwargs)

    def json(self, *args, **kwargs):
        return json.loads(self.agentscan(*(args + ("--json",)), **kwargs)[0])

    def home(self, *parts):
        return os.path.join(self.fake_home, *parts)

    def assert_links(self, app=None):
        app = app or self.app
        source = os.path.join(app, ".agents", "skills", "agentscan")
        for rel, method in EXPECTED.items():
            path = self.home(rel)
            self.assertEqual(os.path.islink(path), method == "symlink", rel)
            if method == "symlink":
                self.assertEqual(os.readlink(path), source, rel)
            self.assertEqual(read(os.path.join(path, "SKILL.md")), read(os.path.join(source, "SKILL.md")), rel)
        for rel in NOT_INSTALLED:
            self.assertFalse(os.path.lexists(self.home(rel)), "%s was created for an agent that is not installed" % rel)
        found = sorted(os.path.relpath(os.path.join(base, name), self.fake_home)
                       for base, dirs, names in os.walk(self.fake_home) if os.path.basename(base) == "skills"
                       and app not in base for name in dirs + names)
        self.assertEqual(found, sorted(EXPECTED))


class ShellScriptTest(unittest.TestCase):
    def test_the_script_parses_under_every_posix_shell_here(self):
        self.assertTrue(SHELLS)
        for shell in SHELLS:
            done = subprocess.run([shell, "-n", INSTALL_SH], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  universal_newlines=True)
            self.assertEqual(done.returncode, 0, "%s -n: %s" % (shell, done.stdout))

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_shellcheck_has_nothing_to_say(self):
        done = subprocess.run(["shellcheck", "--shell=sh", INSTALL_SH], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_no_bashisms_no_sudo_and_one_entry_point(self):
        text = read(INSTALL_SH)
        self.assertTrue(text.startswith("#!/bin/sh\n"))
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for bashism in ("[[", "]]", "<<<", "$'", "&>", "pipefail", "${!", "=~"):
            self.assertNotIn(bashism, code, bashism)
        self.assertNotRegex(code, r"(?m)^\s*(local|declare|function|source|typeset|shopt)\s")
        self.assertNotRegex(code, r"\w+=\(")                # no arrays
        self.assertNotRegex(code, r"(^|[;&|]\s*)sudo\s")
        self.assertNotRegex(code, r"curl|wget")              # it downloads nothing but the git clone
        self.assertTrue(text.rstrip().endswith('main "$@"'))  # a cut-off download runs nothing
        self.assertIn(apppaths.INSTALLER_URL, text)
        self.assertEqual(apppaths.INSTALLER_URL, "https://raw.githubusercontent.com/detkin/agentscan/main/install.sh")


class InstallShTest(InstallCase):
    def test_install_from_a_checkout_into_a_chosen_directory_under_each_shell(self):
        head = run_git(ROOT, "rev-parse", "HEAD")
        for shell in SHELLS:
            base = os.path.join(self.tmp, "chosen-" + shell)
            app = os.path.join(base, "app")
            out = self.install("--dir", app, shell=shell)
            self.assertIn("Installed agentscan.", out)
            self.assertEqual(run_git(app, "rev-parse", "HEAD"), head)
            self.assertEqual(os.path.realpath(run_git(app, "rev-parse", "--show-toplevel")), os.path.realpath(app))
            for rel in ("AGENTS.md", "modes/setup.md", "scripts/agentscan.py", "scripts/install.py", "install.sh"):
                self.assertTrue(os.path.isfile(os.path.join(app, rel)), rel)
            self.assert_links(app)
            record = load(os.path.join(base, "install.json"))
            self.assertEqual(record["app"], app)
            self.assertEqual(record["ref"], run_git(ROOT, "symbolic-ref", "--short", "HEAD"))
            self.assertEqual(sorted(row["path"] for row in record["links"]), sorted(self.home(rel) for rel in EXPECTED))
            self.assertFalse(os.path.exists(os.path.join(app, "install.json")))       # never inside the checkout
            self.assertTrue(os.access(self.launcher, os.X_OK))
            self.assertEqual(self.agentscan("--version")[0].strip(), VERSION)
            self.assertEqual(self.agentscan("root")[0].strip(), app)
            doctor = self.json("doctor")
            self.assertTrue(doctor["ok"], doctor)
            self.assertIn("layers", [check["check"] for check in doctor["checks"]])
            self.agentscan("uninstall")
            self.assertFalse(os.path.lexists(self.launcher))

    def test_the_default_directory_and_the_data_root_stay_apart(self):
        self.install()
        self.assertTrue(os.path.isfile(os.path.join(self.app, "scripts", "agentscan.py")))
        self.assertTrue(os.path.isfile(self.state))
        self.assert_links()
        self.assertFalse(os.path.exists(self.data))            # installing creates no data root
        self.assertFalse(os.path.exists(self.home(".agentscan")))
        # XDG_DATA_HOME moves the app; AGENTSCAN_APP names it outright.
        other = os.path.join(self.tmp, "xdg")
        self.agentscan("uninstall")
        self.install(env=self.env(XDG_DATA_HOME=other))
        self.assertTrue(os.path.isfile(os.path.join(other, "agentscan", "app", "scripts", "agentscan.py")))
        self.assertTrue(os.path.isfile(os.path.join(other, "agentscan", "install.json")))
        # An app directory inside the data root, or around it, is refused before anything is cloned.
        for app, data in ((os.path.join(self.tmp, "d", "app"), os.path.join(self.tmp, "d")),
                          (os.path.join(self.tmp, "e"), os.path.join(self.tmp, "e", "data"))):
            out = self.install("--dir", app, env=self.env(AGENTSCAN_HOME=data), code=1)
            self.assertIn("data root", out)
            self.assertFalse(os.path.exists(app))

    def test_running_it_again_changes_nothing(self):
        self.install("--add-to-path")
        first = load(self.state)
        def outside_git(found):                  # a fetch rewrites FETCH_HEAD; the working tree must not move
            return dict((path, what) for path, what in found.items() if os.sep + ".git" + os.sep not in path)

        before = outside_git(tree(self.fake_home))
        profile = read(self.home(".zshrc"))
        out = self.install("--add-to-path")
        self.assertIn("nothing to pull", out)
        self.assertNotIn("symlink created", out)
        self.assertNotIn("copy created", out)
        self.assertIn("already in place: %s" % self.launcher, out)
        second = load(self.state)
        for doc in (first, second):
            doc.pop("updated_at")
        self.assertEqual(first, second)
        self.assertEqual(outside_git(tree(self.fake_home)), before)
        self.assertEqual(read(self.home(".zshrc")), profile)
        self.assertEqual(profile.count(apppaths.PATH_MARK), 1)
        self.assert_links()

    def test_dry_run_changes_nothing_before_and_after_an_install(self):
        before = tree(self.tmp)
        out = self.install("--dry-run", "--add-to-path")
        self.assertIn("would clone", out)
        self.assertIn("Nothing was changed.", out)
        self.assertEqual(tree(self.tmp), before)
        self.install()
        shutil.rmtree(self.home(".cursor", "skills"))
        os.makedirs(self.home(".qwen"))
        before = tree(self.tmp)
        out = self.install("--dry-run", "--add-to-path")
        self.assertIn("Dry run. Nothing was written.", out)
        self.assertIn("copy would be created: %s" % self.home(".cursor", "skills", "agentscan"), out)
        self.assertEqual(tree(self.tmp), before)

    def test_a_skill_somebody_else_put_there_is_left_alone_and_reported(self):
        foreign = self.home(".claude", "skills", "agentscan")
        os.makedirs(foreign)
        with open(os.path.join(foreign, "SKILL.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nname: agentscan\ndescription: somebody else's\n---\n")
        link = self.home(".kiro", "skills", "agentscan")
        os.makedirs(os.path.dirname(link))
        os.symlink(self.tmp, link)
        os.makedirs(self.bin)
        with open(self.launcher, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho mine\n")
        out = self.install()
        self.assertIn("%s exists and was not created by this installer; it was left alone" % foreign, out)
        self.assertIn("%s exists and is not the agentscan launcher; it was left alone" % self.launcher, out)
        self.assertEqual(read(os.path.join(foreign, "SKILL.md")).count("somebody else's"), 1)
        self.assertEqual(os.readlink(link), self.tmp)
        self.assertEqual(read(self.launcher), "#!/bin/sh\necho mine\n")
        record = load(self.state)
        self.assertNotIn(foreign, [row["path"] for row in record["links"]])
        self.assertIsNone(record["launcher"])
        cli = [sys.executable, os.path.join(self.app, "scripts", "agentscan.py")]
        status = json.loads(self.run_cmd(cli + ["install", "status", "--json"])[0])
        states = dict((row["agent"], row["state"]) for row in status["agents"])
        self.assertEqual((states["claude"], states["kiro"], states["codex"]), ("foreign", "foreign", "linked"))
        self.assertEqual(status["launcher"]["state"], "foreign")
        # Uninstall removes ours and still leaves theirs.
        self.run_cmd(cli + ["uninstall"])
        self.assertTrue(os.path.isfile(os.path.join(foreign, "SKILL.md")))
        self.assertEqual(os.readlink(link), self.tmp)
        self.assertEqual(read(self.launcher), "#!/bin/sh\necho mine\n")
        self.assertFalse(os.path.lexists(self.home(".agents")))

    def test_missing_age_is_explained_and_does_not_stop_the_install(self):
        tools = os.path.join(self.tmp, "no-age-bin")
        os.makedirs(tools)
        for name in ("sh", "dirname", "id", "pwd", "cat", "ls", "git", "grep", "mkdir", "rm", "cp", "mv", "basename"):
            found = shutil.which(name)
            if found:
                os.symlink(found, os.path.join(tools, name))
        with open(os.path.join(tools, "brew"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(tools, "brew"), 0o755)
        out = self.install("--dry-run", env=self.env(PATH=tools))
        self.assertIn("age:           not found", out)
        self.assertIn("Install it with: brew install age", out)
        self.assertIn("ssh-keygen:    missing or older than OpenSSH 8.1", out)

    def test_missing_python_or_git_stops_with_a_clear_message(self):
        empty = os.path.join(self.tmp, "empty-bin")
        os.makedirs(empty)
        for name in ("sh", "dirname", "id", "pwd", "cat", "ls"):
            found = shutil.which(name)
            if found:
                os.symlink(found, os.path.join(empty, name))
        out = self.install(env=self.env(PATH=empty, AGENTSCAN_PYTHON=None), code=1)
        self.assertIn("git is not installed", out)
        os.symlink(shutil.which("git"), os.path.join(empty, "git"))
        out = self.install(env=self.env(PATH=empty, AGENTSCAN_PYTHON=None), code=1)
        self.assertIn("Python 3.9 or newer is needed", out)
        with open(os.path.join(empty, "python3"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 1\n")                          # a Python that is too old
        os.chmod(os.path.join(empty, "python3"), 0o755)
        out = self.install(env=self.env(PATH=empty, AGENTSCAN_PYTHON=None), code=1)
        self.assertIn("Python 3.9 or newer is needed", out)
        self.assertFalse(os.path.exists(self.app))
        out = self.sh("--from", self.tmp, code=1)
        self.assertIn("is not an agentscan git checkout", out)
        os.makedirs(self.app)
        with open(os.path.join(self.app, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        out = self.install(code=1)
        self.assertIn("exists and is not an agentscan checkout", out)
        self.assertEqual(os.listdir(self.app), ["notes.txt"])


class PathTest(InstallCase):
    def test_path_is_never_edited_unless_asked_and_the_exact_line_is_printed(self):
        out = self.install()
        _shell, profile, line = self.profile("/bin/zsh")
        self.assertIn("is not on your PATH. Add this line to %s (zsh):" % profile, out)
        self.assertIn(line, out)
        for name in (".zshrc", ".bashrc", ".bash_profile", ".profile", os.path.join(".config", "fish")):
            self.assertFalse(os.path.exists(self.home(name)), name)
        self.assertIsNone(load(self.state)["path_entry"])
        out = self.install(env=self.env(bin=True))
        self.assertIn("%s is on your PATH." % self.bin, out)

    def profile(self, shell):
        with mock.patch.dict(os.environ, {"SHELL": shell}):
            return apppaths.profile()

    def test_add_to_path_writes_one_marked_line_per_shell_and_uninstall_removes_exactly_it(self):
        self.install()
        cli = [sys.executable, os.path.join(self.app, "scripts", "agentscan.py")]
        for shell, rel in (("/bin/zsh", ".zshrc"), ("/usr/bin/bash", ".bashrc" if sys.platform != "darwin"
                                                    else ".bash_profile"),
                           ("/usr/bin/fish", os.path.join(".config", "fish", "config.fish")),
                           ("/bin/ksh", ".profile")):
            path = self.home(rel)
            kept = "# my own line\nexport EDITOR=vi"                      # no trailing newline, on purpose
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(kept)
            env = self.env(SHELL=shell)
            out, _err = self.run_cmd(cli + ["install", "--add-to-path"], env=env)
            self.assertIn("added one line to %s" % path, out)
            line = self.profile(shell)[2]
            self.assertEqual(read(path), kept + "\n" + line + "\n", shell)
            self.assertTrue(line.endswith(apppaths.PATH_MARK))
            self.assertIn('"$HOME/.local/bin', line)
            self.run_cmd(cli + ["install", "--add-to-path"], env=env)     # again: still one line
            self.assertEqual(read(path).count(apppaths.PATH_MARK), 1, shell)
            status = json.loads(self.run_cmd(cli + ["install", "status", "--json"], env=env)[0])
            self.assertEqual(status["path"]["entry"]["file"], path)
            if shell != "/usr/bin/fish":                                  # the line does what it says
                probe = subprocess.run(["sh", "-c", '. "%s"; command -v agentscan' % path], stdout=subprocess.PIPE,
                                       universal_newlines=True, env=self.env(PATH="/usr/bin:/bin"))
                self.assertEqual(probe.stdout.strip(), self.launcher)
            self.run_cmd(cli + ["uninstall"], env=env)
            self.assertEqual(read(path), kept + "\n", shell)
            self.run_cmd(cli + ["install", "--here"], env=env)
            os.remove(path)

    def test_a_profile_the_installer_created_goes_again_and_a_changed_shell_moves_the_line(self):
        self.install("--add-to-path")
        self.assertEqual(read(self.home(".zshrc")).count("\n"), 1)
        self.agentscan("install", "--add-to-path", env=self.env(bin=True, SHELL="/bin/bash"))
        self.assertFalse(os.path.exists(self.home(".zshrc")))
        bash = self.home(".bashrc" if sys.platform != "darwin" else ".bash_profile")
        self.assertEqual(read(bash).count(apppaths.PATH_MARK), 1)
        self.agentscan("uninstall")
        self.assertFalse(os.path.exists(bash))

    def test_no_path_installs_no_launcher(self):
        out = self.install("--no-path")
        self.assertIn("not installed (--no-path)", out)
        self.assertFalse(os.path.exists(self.bin))
        self.assertNotIn("PATH.", out)
        self.assert_links()
        out, err = self.run_cmd([sys.executable, os.path.join(self.app, "scripts", "agentscan.py"), "install",
                                 "--no-path", "--add-to-path"], code=1)
        self.assertIn("do not go together", err)


class StatusAndUninstallTest(InstallCase):
    def test_status_says_where_everything_is(self):
        self.install()
        status = self.json("install", "status")
        self.assertTrue(status["installed"])
        self.assertTrue(status["stable"])
        self.assertEqual((status["app"], status["state_file"]), (self.app, self.state))
        self.assertEqual(status["commit"], run_git(ROOT, "rev-parse", "HEAD"))
        self.assertEqual(status["ref"], run_git(ROOT, "symbolic-ref", "--short", "HEAD"))
        self.assertEqual(status["launcher"], {"path": self.launcher, "state": "ok"})
        self.assertTrue(status["path"]["on_path"])
        states = dict((row["agent"], row["state"]) for row in status["agents"])
        self.assertEqual(states["claude"], "linked")
        self.assertEqual(states["codex"], "linked")
        self.assertEqual(states["cursor"], "copied")
        self.assertEqual(states["copilot"], "agent not installed")
        self.assertEqual(len(states), 15)
        self.assertEqual(status["auto"], [])
        self.assertTrue(status["hooks_point_here"])
        text = self.agentscan("install", "status")[0]
        self.assertIn("Claude Code          linked", text)
        self.assertIn("Hooks and scheduled job: none installed.", text)
        # A removed entry and a stale copy show up as such.
        os.unlink(self.home(".claude", "skills", "agentscan"))
        with open(os.path.join(self.app, ".agents", "skills", "agentscan", "SKILL.md"), "a", encoding="utf-8") as handle:
            handle.write("\nA line the copy does not have yet.\n")
        states = dict((row["agent"], row["state"]) for row in self.json("install", "status")["agents"])
        self.assertEqual((states["claude"], states["cursor"], states["kiro"]), ("missing", "stale", "linked"))
        self.agentscan("install", "--refresh")
        states = dict((row["agent"], row["state"]) for row in self.json("install", "status")["agents"])
        self.assertEqual((states["claude"], states["cursor"]), ("linked", "copied"))

    def test_uninstall_removes_exactly_what_was_installed_and_leaves_the_data(self):
        os.makedirs(self.home(".claude", "skills", "mine"))
        before = tree(self.fake_home)
        self.install("--add-to-path")
        self.agentscan("config", "set", "--email", "ann.lee@example.com", "--name", "Ann Lee")
        self.assertTrue(os.path.isfile(os.path.join(self.data, "config.json")))
        dry = self.agentscan("uninstall", "--dry-run")[0]
        self.assertIn("would remove: %s" % self.launcher, dry)
        self.assertTrue(os.path.isfile(self.state))
        _out, err = self.agentscan("uninstall", "--purge-data", code=1)
        self.assertIn("--yes-delete-my-data", err)
        self.assertTrue(os.path.isfile(self.launcher))
        out = self.agentscan("uninstall")[0]
        self.assertIn("your data root was not touched: %s" % self.data, out)
        self.assertIn("rm -rf %s" % self.app, out)
        after = tree(self.fake_home)
        left = sorted(path for path in after if path not in before and path != ".local"
                      and not path.startswith(os.path.join(".local", "share")))
        self.assertEqual(left, [])                                         # nothing of ours outside the app
        self.assertEqual(sorted(path for path in before if path not in after), [])
        self.assertTrue(os.path.isdir(self.home(".claude", "skills", "mine")))
        self.assertFalse(os.path.exists(self.state))
        self.assertTrue(os.path.isfile(os.path.join(self.app, "scripts", "agentscan.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.data, "config.json")))
        cli = [sys.executable, os.path.join(self.app, "scripts", "agentscan.py")]
        _out, err = self.run_cmd(cli + ["uninstall"], code=1)
        self.assertIn("nothing to remove", err)

    def test_purge_data_needs_its_second_flag_and_then_deletes_the_data_root(self):
        self.install()
        self.agentscan("config", "set", "--email", "ann.lee@example.com", "--name", "Ann Lee")
        out = self.agentscan("uninstall", "--purge-data", "--yes-delete-my-data")[0]
        self.assertIn("deleted the data root %s" % self.data, out)
        self.assertFalse(os.path.exists(self.data))
        self.assertTrue(os.path.isdir(self.app))

    def test_a_checkout_is_not_made_the_app_by_accident(self):
        cli = [sys.executable, os.path.join(ROOT, "scripts", "agentscan.py")]
        _out, err = self.run_cmd(cli + ["install", "--dry-run"], code=1)
        self.assertIn("--here", err)
        self.assertIn("install.sh --from", err)
        _out, err = self.run_cmd(cli + ["install"], code=1)
        self.assertFalse(os.path.exists(self.home(".agents")))
        status = json.loads(self.run_cmd(cli + ["install", "status", "--json"])[0])
        self.assertFalse(status["installed"])
        self.assertEqual(json.loads(self.run_cmd(cli + ["root", "--json"])[0])["root"], ROOT)
        with self.assertRaises(UserError):
            installer.install(dry_run=True)
        with self.assertRaises(UserError):
            installer.install(dry_run=True, here=True, only=["nosuchagent"])


class AutoTest(InstallCase):
    """A person who started from a clone: their hooks record the clone's path until they are repaired."""

    def clone_cli(self):
        return [sys.executable, os.path.join(ROOT, "scripts", "agentscan.py")]

    def test_install_reports_hooks_of_another_copy_and_auto_repair_points_them_here(self):
        self.run_cmd(self.clone_cli() + ["auto", "enable", "--share", "off", "--analyze", "off"])
        settings = self.home(".claude", "settings.json")
        clone_script = os.path.join(ROOT, "scripts", "agentscan.py")
        self.assertIn(clone_script, read(settings))
        out = self.install()
        self.assertIn("run another copy of agentscan (%s)" % clone_script, out)
        self.assertIn("agentscan auto repair", out)
        self.assertIn(clone_script, read(settings))                        # install suggests; it does not repair
        status = self.json("install", "status")
        self.assertFalse(status["hooks_point_here"])
        self.assertGreaterEqual(len(status["auto"]), 2)
        dry = self.json("auto", "repair", "--dry-run")
        self.assertTrue(dry["repaired"])
        self.assertIn(clone_script, read(settings))
        done = self.json("auto", "repair")
        app_script = os.path.join(self.app, "scripts", "agentscan.py")
        self.assertEqual(done["script"], app_script)
        self.assertTrue(done["repaired"])
        for path in (settings, self.home(".codex", "hooks.json"), self.home(".gemini", "settings.json")):
            self.assertIn(app_script, read(path), path)
            self.assertNotIn(clone_script, read(path), path)
        if sys.platform.startswith("linux"):
            crontab = read(os.path.join(self.stub, "crontab.txt"))
            self.assertIn(app_script, crontab)
            self.assertNotIn(clone_script, crontab)
            self.assertEqual(len([row for row in crontab.splitlines() if "auto tick" in row]), 1)
        status = self.json("install", "status")
        self.assertTrue(status["hooks_point_here"])
        self.assertEqual(status["notes"], [])
        again = self.json("auto", "repair")
        self.assertFalse(again["repaired"])
        auto = self.json("auto", "status")
        self.assertTrue(auto["enabled"])                                   # the choices were not touched
        self.assertFalse(auto["share"])
        # Uninstall will not leave hooks pointing at an app the person is about to delete.
        _out, err = self.agentscan("uninstall", code=1)
        self.assertIn("agentscan auto disable", err)
        self.assertTrue(os.path.isfile(self.state))
        self.agentscan("uninstall", "--with-auto")
        self.assertNotIn("agentscan.py", slurp(settings))
        if sys.platform.startswith("linux"):
            self.assertNotIn("agentscan", slurp(os.path.join(self.stub, "crontab.txt")))
        self.assertFalse(os.path.exists(self.state))

    def test_repair_keeps_notices_only_and_refuses_another_data_root(self):
        self.run_cmd(self.clone_cli() + ["auto", "enable", "--notices-only"])
        self.install()
        other = os.path.join(self.tmp, "other-data")
        _out, err = self.agentscan("auto", "repair", env=self.env(bin=True, AGENTSCAN_HOME=other), code=1)
        self.assertIn("another data root", err)
        done = self.json("auto", "repair")
        self.assertTrue(done["repaired"])
        text = read(self.home(".claude", "settings.json"))
        self.assertIn(os.path.join(self.app, "scripts", "agentscan.py"), text)
        self.assertIn("auto notice", text)
        self.assertNotIn("auto tick", text)                                # still the session-start notice only
        self.assertTrue(self.json("auto", "status")["notices_only"])
        nothing = self.json("auto", "repair", env=self.env(bin=True, HOME=os.path.join(self.tmp, "nobody")))
        self.assertTrue(nothing["nothing_installed"])


class PluginCacheTest(InstallCase):
    """A copy inside a plugin cache works for every mode, and is refused as the home of hooks."""

    def plugin_copy(self):
        cache = self.home(".claude", "plugins", "cache", "agentscan", "agentscan", VERSION)
        names = run_git(ROOT, "ls-files", "-c", "-o", "--exclude-standard").splitlines()
        for name in names:
            src, dst = os.path.join(ROOT, name), os.path.join(cache, name)
            if os.path.isfile(src) and not os.path.islink(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        return cache

    def test_the_plugin_cache_pattern(self):
        self.assertTrue(apppaths.plugin_cache("/Users/ann/.claude/plugins/cache/agentscan/0.1.0/scripts/agentscan.py"))
        self.assertTrue(apppaths.unstable_reason("/home/ann/.claude/plugins/marketplaces/agentscan/scripts/agentscan.py"))
        for fine in ("/home/ann/.local/share/agentscan/app/scripts/agentscan.py", "/home/ann/code/agentscan/scripts/x",
                     os.path.join(tempfile.gettempdir(), "agentscan", "scripts", "agentscan.py"),
                     "/home/ann/.claude/skills/agentscan"):
            self.assertEqual(apppaths.unstable_reason(fine), "", fine)
        self.assertEqual(apppaths.unstable_reason(), "")                   # this checkout itself

    def test_auto_enable_and_schedule_install_refuse_a_plugin_cache_path_in_process(self):
        import auto  # noqa: PLC0415
        inside = "/home/ann/.claude/plugins/cache/agentscan/agentscan/0.1.0/scripts/agentscan.py"
        with mock.patch.object(hook_base, "cli_path", lambda: inside), \
                mock.patch.object(schedule, "cli_path", lambda: inside):
            for call in (lambda: auto.enable(dry_run=True), lambda: auto.enable_notices_only(dry_run=True),
                         lambda: auto.repair(dry_run=True), lambda: schedule.install(dry_run=True),
                         lambda: schedule.install_auto(dry_run=True)):
                with self.assertRaises(UserError) as caught:
                    call()
                self.assertIn("plugin cache", str(caught.exception))
                self.assertIn(apppaths.INSTALL_ONE_LINER, str(caught.exception))
        self.assertFalse(os.path.exists(self.home(".claude", "settings.json")))

    def test_a_copy_in_a_plugin_cache_runs_modes_and_points_to_the_installer(self):
        cache = self.plugin_copy()
        cli = [sys.executable, os.path.join(cache, "scripts", "agentscan.py")]
        self.assertEqual(self.run_cmd(cli + ["--version"])[0].strip(), VERSION)
        self.assertTrue(json.loads(self.run_cmd(cli + ["doctor", "--json"])[0])["ok"])
        view = json.loads(self.run_cmd(cli + ["root", "--json"])[0])
        self.assertEqual(view["root"], cache)
        self.assertFalse(view["stable"])
        self.assertIn(apppaths.INSTALL_ONE_LINER, view["hint"])
        self.assertEqual(len(view["hint"].splitlines()), 1)
        for argv in (["auto", "enable", "--dry-run"], ["auto", "enable", "--notices-only"],
                     ["schedule", "install", "--dry-run"], ["install", "--here"]):
            _out, err = self.run_cmd(cli + argv, code=1)
            self.assertIn("plugin cache", err, argv)
            self.assertIn("install.sh | sh", err, argv)
        self.assertFalse(os.path.exists(self.home(".claude", "settings.json")))
        self.assertFalse(os.path.exists(self.home(".agents")))
        # Once a stable install exists, the router is sent there and the hint stops.
        self.install()
        view = json.loads(self.run_cmd(cli + ["root", "--json"])[0])
        self.assertEqual((view["root"], view["hint"], view["stable_install"]), (self.app, "", self.app))
        self.assertEqual(view["running_from"], cache)


class RouterRootTest(InstallCase):
    """The router's Project root rule, through a user-level entry: resolved, unresolved, and a copy."""

    def test_root_resolution_through_the_link_the_command_and_the_record(self):
        self.install()
        link = self.home(".claude", "skills", "agentscan")
        real_app = os.path.realpath(self.app)
        # 1. The agent resolves the link first: walking up from the real path ends at the app.
        self.assertEqual(project_root_from(os.path.realpath(link)), real_app)
        self.assertEqual(project_root_from(os.path.realpath(self.home(".agents", "skills", "agentscan"))), real_app)
        # 2. The agent sees only the link's own path, or the skill is a copy: the walk finds nothing ...
        self.assertIsNone(project_root_from(link))
        copy = self.home(".cursor", "skills", "agentscan")
        self.assertIsNone(project_root_from(os.path.realpath(copy)))
        # ... and the fallbacks name the same root.
        self.assertEqual(self.agentscan("root")[0].strip(), self.app)
        self.assertEqual(load(self.state)["app"], self.app)
        self.assertEqual(self.state, os.path.join(self.fake_home, ".local", "share", "agentscan", "install.json"))
        root = self.json("root")
        self.assertEqual((root["root"], root["installed"], root["stable"], root["hint"]), (self.app, True, True, ""))
        for rel in ("AGENTS.md", "modes"):
            self.assertTrue(os.path.exists(os.path.join(self.app, rel)))
        # Inside a clone nothing changed: either path gives the clone.
        self.assertEqual(project_root_from(os.path.join(ROOT, ".claude", "skills", "agentscan")), ROOT)

    def test_the_router_text_states_the_rule_and_its_fallbacks(self):
        section = read(SKILL).split("## Project root", 1)[1].split("\n## ", 1)[0]
        for phrase in ("follow symbolic links", "nearest directory containing both `AGENTS.md` and `modes/`",
                       "`agentscan root`", "`~/.local/share/agentscan/install.json`", "$XDG_DATA_HOME",
                       apppaths.INSTALL_ONE_LINER, "python3 scripts/agentscan.py root --json", "`hint`",
                       "plugin cache", "never against the current working directory"):
            self.assertIn(phrase, section)
        self.assertLess(section.index("follow symbolic links"), section.index("`agentscan root`"))


class UpdateTest(InstallCase):
    """`update apply` through the launcher works on the installed app, and refreshes a copied skill."""

    def test_update_apply_pulls_the_app_and_refreshes_the_copy(self):
        work = snapshot(os.path.join(self.tmp, "work"))
        origin = os.path.join(self.tmp, "origin.git")
        run_git(self.tmp, "clone", "--quiet", "--bare", work, origin)
        run_git(work, "remote", "add", "origin", origin)
        # The curl route, with the script on stdin and a local repository standing in for GitHub.
        out = self.sh(stdin=read(INSTALL_SH), env=self.env(AGENTSCAN_REPO_URL=origin))
        self.assertIn("Installed agentscan.", out)
        self.assertEqual(run_git(self.app, "rev-parse", "HEAD"), run_git(work, "rev-parse", "HEAD"))
        self.assertEqual(run_git(self.app, "status", "--porcelain"), "")
        self.assert_links()
        check = self.json("update", "check")
        self.assertEqual((check["repo"], check["state"]), (self.app, "up_to_date"))
        skill = os.path.join(".agents", "skills", "agentscan", "SKILL.md")
        with open(os.path.join(work, skill), "a", encoding="utf-8") as handle:
            handle.write("\nA line from the next release.\n")
        os.makedirs(self.home(".qwen"))                    # and an agent that was installed in the meantime
        run_git(work, "commit", "--quiet", "-am", "docs: a newer router")
        run_git(work, "push", "--quiet", "origin", "main")
        self.assertEqual(self.json("update", "check")["state"], "behind")
        copy = self.home(".cursor", "skills", "agentscan", "SKILL.md")
        self.assertNotIn("next release", read(copy))
        done = self.json("update", "apply")
        self.assertTrue(done["updated"])
        self.assertEqual(done["repo"], self.app)
        self.assertTrue(done["install"]["ran"])
        self.assertIn({"path": os.path.dirname(copy), "method": "copy", "action": "update"}, done["install"]["links"])
        self.assertIn("next release", read(copy))
        self.assertIn("next release", read(self.home(".claude", "skills", "agentscan", "SKILL.md")))
        self.assertEqual(run_git(self.app, "rev-parse", "HEAD"), run_git(work, "rev-parse", "HEAD"))
        self.assertEqual(run_git(self.app, "status", "--porcelain"), "")
        states = dict((row["agent"], row["state"]) for row in self.json("install", "status")["agents"])
        self.assertEqual((states["cursor"], states["qwen"]), ("copied", "linked"))
        # The installer itself is the other way to update: it fast-forwards the same directory.
        with open(os.path.join(work, "README.md"), "a", encoding="utf-8") as handle:
            handle.write("\n")
        run_git(work, "commit", "--quiet", "-am", "docs: one more")
        run_git(work, "push", "--quiet", "origin", "main")
        out = self.sh(env=self.env(AGENTSCAN_REPO_URL=origin))
        self.assertIn("updated ", out)
        self.assertEqual(run_git(self.app, "rev-parse", "HEAD"), run_git(work, "rev-parse", "HEAD"))
        # Local changes in the app stop the installer, the same way they stop `update apply`.
        with open(os.path.join(self.app, "README.md"), "a", encoding="utf-8") as handle:
            handle.write("edited in place\n")
        out = self.sh(env=self.env(AGENTSCAN_REPO_URL=origin), code=1)
        self.assertIn("has local changes", out)

    def test_a_contributors_clone_is_still_what_update_looks_at(self):
        import commands.update as update  # noqa: PLC0415
        self.assertEqual(update.repo_root(), ROOT)
        self.assertIsNone(update.refresh_install(ROOT))                    # a clone has no install to refresh
        self.assertIsNone(installer.refresh())


class AppPathsTest(TempHomeCase):
    def test_the_app_lives_in_the_data_home_and_never_in_the_data_root(self):
        import paths  # noqa: PLC0415
        self.assertEqual(apppaths.default_app(), os.path.join(self.fake_home, ".local", "share", "agentscan", "app"))
        self.assertEqual(apppaths.default_state_file(),
                         os.path.join(self.fake_home, ".local", "share", "agentscan", "install.json"))
        self.assertFalse(paths.inside(apppaths.default_app(), os.path.join(self.fake_home, ".agentscan")))
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp, "xdg")
        self.assertEqual(apppaths.default_app(), os.path.join(self.tmp, "xdg", "agentscan", "app"))
        os.environ["XDG_DATA_HOME"] = "relative/is/ignored"
        self.assertEqual(apppaths.default_app(), os.path.join(self.fake_home, ".local", "share", "agentscan", "app"))
        with mock.patch.dict(os.environ, {"AGENTSCAN_APP": "~/elsewhere/app"}):
            self.assertEqual(apppaths.default_app(), os.path.join(self.fake_home, "elsewhere", "app"))
            self.assertEqual(apppaths.default_state_file(), os.path.join(self.fake_home, "elsewhere", "install.json"))
        self.assertEqual(apppaths.app(), ROOT)
        self.assertEqual(apppaths.state_file(), os.path.join(os.path.dirname(ROOT), "install.json"))
        self.assertEqual(apppaths.launcher(), os.path.join(self.fake_home, ".local", "bin", "agentscan"))

    def test_an_app_inside_the_data_root_is_refused(self):
        os.environ["AGENTSCAN_HOME"] = os.path.dirname(ROOT)
        with self.assertRaises(UserError) as caught:
            installer.check_layers()
        self.assertIn("inside the data root", str(caught.exception))

    def test_the_agent_table_matches_the_research_document(self):
        rows = apppaths.agents()
        self.assertEqual([row["name"] for row in rows],
                         ["claude", "codex", "gemini", "cursor", "copilot", "kiro", "opencode", "cline", "roo", "kilo",
                          "qwen", "antigravity", "amp", "goose", "droid"])
        doc = read(os.path.join(ROOT, "docs", "INSTALL-RESEARCH.md"))
        guide = read(os.path.join(ROOT, "docs", "install.md"))
        for row in rows:
            self.assertIn("| %s" % row["label"], doc, row["name"])
            for folder in row["detect"] + ([row["own"]] if row["own"] else []):
                self.assertTrue(folder.startswith(self.fake_home + os.sep), folder)
            if row["own"]:
                shown = "`~/" + os.path.relpath(row["own"], self.fake_home).replace(os.sep, "/") + "`"
                self.assertIn(shown, doc, row["name"])
                self.assertIn(shown, guide, row["name"])
            self.assertTrue(row["shared"] or row["own"], row["name"])       # every agent gets the skill somewhere
        self.assertEqual([row["name"] for row in rows if not row["shared"]],
                         ["claude", "cline", "roo", "antigravity", "droid"])
        self.assertEqual([row["name"] for row in rows if row["method"] == apppaths.COPY], ["cursor"])
        self.assertIn("December 3, 2026", doc)

    def test_the_launcher_falls_back_to_python3_when_its_interpreter_is_gone(self):
        text = installer.launcher_text(root="/opt/my app", python="/gone/python3")
        self.assertIn("APP='/opt/my app'", text)
        self.assertIn("if [ ! -x \"$PY\" ]; then PY=python3; fi", text)
        self.assertTrue(text.startswith("#!/bin/sh\n"))
        folder = os.path.join(self.tmp, "launch")
        os.makedirs(folder)
        path = os.path.join(folder, "agentscan")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(installer.launcher_text(root=ROOT, python="/gone/python3"))
        os.chmod(path, 0o755)
        env = dict(os.environ, PATH=os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")]))
        if not shutil.which("python3", path=env["PATH"]):
            self.skipTest("no python3 on PATH to fall back to")
        done = subprocess.run([path, "--version"], stdout=subprocess.PIPE, universal_newlines=True, env=env)
        self.assertEqual(done.stdout.strip(), VERSION)


if __name__ == "__main__":
    unittest.main()
