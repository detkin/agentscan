"""Shared test plumbing: put scripts/ on the path and give each test a throwaway data root."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)


def run_cli(*argv, home=None):
    """Run the CLI in-process, as `agentscan.py ARGV` would. Returns (exit_code, stdout, stderr).

    `home` switches AGENTSCAN_HOME for this one call."""
    import agentscan  # noqa: PLC0415
    prev = os.environ.get("AGENTSCAN_HOME")
    if home:
        os.environ["AGENTSCAN_HOME"] = home
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = agentscan.main(list(argv))
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        if home:
            if prev is None:
                os.environ.pop("AGENTSCAN_HOME", None)
            else:
                os.environ["AGENTSCAN_HOME"] = prev
    return code, out.getvalue(), err.getvalue()


class TempHomeCase(unittest.TestCase):
    """Runs each test with AGENTSCAN_HOME and HOME pointing at fresh temp directories."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agentscan-test-")
        self.data = os.path.join(self.tmp, "data")
        self.fake_home = os.path.join(self.tmp, "home")
        os.makedirs(self.fake_home)
        self._env = {k: os.environ.get(k) for k in ("AGENTSCAN_HOME", "HOME", "XDG_CONFIG_HOME",
                                                    "XDG_DATA_HOME", "APPDATA", "CODEX_HOME")}
        os.environ["AGENTSCAN_HOME"] = self.data
        os.environ["HOME"] = self.fake_home
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "CODEX_HOME"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *argv, home=None):
        """Run the CLI in-process. Returns (exit_code, stdout, stderr)."""
        return run_cli(*argv, home=home)
