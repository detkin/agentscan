"""Plumbing for the automatic-mode tests: a stub coding agent on PATH, a small team around a git
vault, and a way to plant a Claude Code session in a fake HOME. Nothing here runs a real agent."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

from tests import helpers
from tests.fixtures.make_fixtures import _ClaudeSession, _Home, build
from tests.test_e2e import ENV_KEYS, User, acting_as, cli, run
from tests.test_schedule import FakeOS
from tests.vault_support import bare_repo

PLANTED_SECRET = "sk-" + "a1B2c3D4" * 5          # shaped like a key; the stub can write it into a summary

# The stand-in for `claude` (or any harness CLI): it plays the unattended agent. What it does is read
# from a `mode` file beside it, so one test can change its behavior between ticks.
STUB = r'''#!%(python)s
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.getcwd())                      # the tick starts the agent in the repository root
mode = open(os.path.join(here, "mode")).read().strip()
data = os.environ.get("AGENTSCAN_HOME", "")
with open(os.path.join(here, "calls.jsonl"), "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "home": data, "mode": mode,
                          "child": os.environ.get("AGENTSCAN_AUTO_CHILD", "")}) + "\n")
if mode == "sleep":
    time.sleep(120)
if mode == "fail":
    sys.exit(3)
from tests.fixtures import analysis
target = os.path.join(data, "local", "analysis", "episodes.jsonl")
before = open(target).read() if os.path.exists(target) else ""
rows = analysis.write_analysis(data)                 # what a careful agent would write, every time the same
if mode == "secret":
    lines = open(target).read().split("\n")
    row = json.loads(lines[0])
    row["summary"] = "Rotated the key %(secret)s and reran the suite."
    lines[0] = json.dumps(row, sort_keys=True, separators=(",", ":"))
    open(target, "w").write("\n".join(lines))
if mode == "bad":
    open(target, "a").write("this is not json\n")
if mode == "tamper":                                 # rewrite a session that was already analyzed
    lines = before.split("\n")
    row = json.loads(lines[0])
    row["sensitivity"] = "ok" if row["sensitivity"] == "sensitive" else "sensitive"
    lines[0] = json.dumps(row, sort_keys=True, separators=(",", ":"))
    open(target, "w").write("\n".join(lines))
if mode == "narrative":
    period = time.strftime("%%Y-%%m", time.gmtime())
    analysis.write_narrative(data, period)
    open(os.path.join(data, "local", "analysis", "narrative", "1999-01.json"), "w").write('{"workflows": 1}')
'''


def install_stub(folder, name="claude", mode="ok"):
    """Write the stub agent as an executable named `name` in `folder`. Returns its path."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(STUB % {"python": sys.executable, "secret": PLANTED_SECRET})
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    set_mode(folder, mode)
    return path


def set_mode(folder, mode):
    with open(os.path.join(folder, "mode"), "w", encoding="utf-8") as handle:
        handle.write(mode)


def stub_calls(folder):
    try:
        with open(os.path.join(folder, "calls.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
    except FileNotFoundError:
        return []


def plant_session(home, sid, first_prompt, ended_minutes_ago, prompts=2, project="-Users-dev-src-planted"):
    """A Claude Code session in the fake HOME whose last activity was `ended_minutes_ago` minutes ago."""
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=ended_minutes_ago + prompts)
    session = _ClaudeSession(_Home(home), sid, "/Users/dev/src/planted", start)
    session.user(first_prompt)
    for index in range(1, prompts):
        session.tools(("Edit", {"file_path": "app/planted.py", "old_string": "a", "new_string": "b"}))
        session.user("planted follow-up number %d for %s" % (index, sid))
    return session.save(project)


def read_tree(root, skip=()):
    """{relative path: bytes} of a folder, without the folders named in `skip`."""
    found = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and d != ".git"]
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, root).replace(os.sep, "/")] = handle.read()
    return found


def wait_for(check, seconds=90, what="the background tick"):
    deadline = time.time() + seconds
    while time.time() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.2)
    raise AssertionError("timed out waiting for %s" % what)


class AutoCase(unittest.TestCase):
    """A reader (Rae) with a key and a git vault, and an engineer (Ann) with a fake HOME full of sessions,
    joined to the vault. A stub `claude` is first on PATH, and launchd and cron are the fakes of
    tests/test_schedule.py. Every command runs as one of the two users."""

    crontab = ""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agentscan-auto-")
        self._env = dict((key, os.environ.get(key)) for key in ENV_KEYS + ("PATH", "AGENTSCAN_AUTO_CHILD"))
        os.environ.pop("AGENTSCAN_AUTO_CHILD", None)
        self.tmp = self.root                                  # FakeOS keeps its LaunchAgents folder here
        self.os = FakeOS(self, crontab=self.crontab)
        self.bin = os.path.join(self.root, "bin")
        install_stub(self.bin)
        os.environ["PATH"] = self.bin + os.pathsep + self._env["PATH"]
        self.remote = bare_repo(self.root, "vault.git")
        self.git = ("--type", "git", "--url", self.remote)
        self.rae = User(self.root, "rae", "rae.diaz@example.com", "Rae Diaz", role="manager")
        self.ann = User(self.root, "ann", "ann.lee@example.com", "Ann Lee", teams=["platform"])
        run(self.rae, "config", "set", "--email", self.rae.email, "--name", self.rae.name)
        key = run(self.rae, "readers", "keygen")["public_key"]
        run(self.rae, "vault", "init", "--org", "Example Org", *self.git)
        run(self.rae, "readers", "add", "--name", self.rae.name, "--email", self.rae.email, "--key", key,
            "--scope", "all")
        run(self.rae, "readers", "confirm")
        build(self.ann.home)
        os.makedirs(os.path.join(self.ann.home, ".claude"), exist_ok=True)
        run(self.ann, "config", "set", "--email", self.ann.email, "--name", self.ann.name, "--team", "platform")
        run(self.ann, "vault", "join", *self.git)

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.root, ignore_errors=True)

    # --- acting as Ann ---

    def auto(self, *argv):
        return run(self.ann, "auto", *argv)

    def enable(self, *argv):
        return self.auto("enable", "--harness", "claude", *argv)

    def tick(self):
        """A tick now, whatever the throttle says."""
        return self.auto("run")

    def state(self):
        with open(self.ann.path("local", "auto.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def settings(self, **values):
        """Change thresholds in Ann's config, as a person editing nothing by hand would not: tests only."""
        import config  # noqa: PLC0415
        with acting_as(self.ann):
            cfg = config.load()
            cfg["auto"] = dict(config.auto(cfg), **values)
            config.save(cfg)

    def recover_all(self):
        """Rae loses her reader key and replaces the key of `all` without it: nothing can sign the new key,
        so everyone has to confirm it before they publish again."""
        os.rename(self.rae.path("keys", "reader.key"), self.rae.path("keys", "reader.key") + ".lost")
        run(self.rae, "readers", "keygen")
        return run(self.rae, "readers", "recover", "--scope", "all", "--accept-lost-history")

    def remote_files(self):
        out = subprocess.run(["git", "--git-dir", self.remote, "ls-tree", "-r", "--name-only", "main"],
                             stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")
        return sorted(out.split())

    def remote_head(self):
        return subprocess.run(["git", "--git-dir", self.remote, "rev-parse", "main"], stdout=subprocess.PIPE,
                              check=True).stdout.decode("utf-8").strip()

    def audit(self):
        names = [n for n in self.remote_files() if n.startswith(".agentscan/audit/")]
        rows = []
        for name in names:
            text = subprocess.run(["git", "--git-dir", self.remote, "show", "main:" + name],
                                  stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")
            rows += [json.loads(line) for line in text.split("\n") if line.strip()]
        return rows

    def local_texts(self):
        """The text of every file automatic mode writes about its own runs."""
        texts = {}
        for name in ("auto.json", "auto.log", "auto-notice.json", "auto-analyze.json"):
            path = self.ann.path("local", name)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as handle:
                    texts[name] = handle.read()
        return texts

    def prompts(self):
        """Every recognizable prompt in Ann's collected threads."""
        found = set()
        for rel, raw in read_tree(self.ann.path("local", "threads")).items():
            for prompt in json.loads(raw.decode("utf-8")).get("prompts") or []:
                text = (prompt.get("text") or "").strip()
                if len(text) >= 16:
                    found.add(text)
        return found


__all__ = ["AutoCase", "PLANTED_SECRET", "acting_as", "cli", "helpers", "install_stub", "plant_session",
           "read_tree", "run", "set_mode", "stub_calls", "wait_for"]
