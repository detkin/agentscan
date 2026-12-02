"""Run the person's coding agent without anyone watching, to do the analyze mode's reading.

One adapter per harness that documents a non-interactive mode. Each gives the exact command line,
with the narrowest permissions that harness can express: read files, write under the analysis
folder of the data root, and, where the harness can allow single commands, the four agentscan
commands the analyze mode uses. Nothing here grants blanket approval ("yolo", "force",
"skip permissions"): a harness that can only run unattended that way has no adapter.

The agent is given a fixed prompt (modes/auto-analyze.md) plus the paths of this run. Everything
deterministic (batches before, `episodes build` and `summary build` after) is done by the tick
itself, so the least an agent needs is to read the batches and write the analysis file.

docs/HOOKS.md records where each command line was checked.
"""

import os
import shutil
import signal
import subprocess
import time

import paths
from collect.core import AUTO_MARKER

CHILD_ENV = "AGENTSCAN_AUTO_CHILD"      # set for the agent's process tree: hooks it fires do nothing
PROMPT_FILE = os.path.join(paths.REPO, "modes", "auto-analyze.md")
RUNNER = "python3 scripts/agentscan.py"
ALLOWED_COMMANDS = ("batches", "episodes build", "stats", "summary build")


def prompt_text(work_file):
    """The fixed prompt, then the one path that differs per run. No session content."""
    with open(PROMPT_FILE, "r", encoding="utf-8") as handle:
        fixed = handle.read().strip()
    if not fixed.startswith(AUTO_MARKER):
        raise ValueError("modes/auto-analyze.md must start with %s" % AUTO_MARKER)
    return "%s\n\nWork order for this run: %s\n" % (fixed, work_file)


def _claude(prompt, data_root, analysis_dir):
    allowed = ["Read", "Edit(/%s/**)" % analysis_dir]
    allowed += ["Bash(%s %s *)" % (RUNNER, command) for command in ALLOWED_COMMANDS]
    return ["claude", "-p", prompt, "--permission-mode", "dontAsk", "--no-session-persistence",
            "--add-dir", data_root, "--allowedTools"] + allowed


def _codex(prompt, data_root, analysis_dir):
    return ["codex", "exec", "--sandbox", "workspace-write", "--skip-git-repo-check", "--ephemeral",
            "--add-dir", data_root, prompt]


def _gemini(prompt, data_root, analysis_dir):
    return ["gemini", "-p", prompt, "--approval-mode", "auto_edit", "--include-directories", data_root]


def _qwen(prompt, data_root, analysis_dir):
    return ["qwen", "-p", prompt, "--approval-mode", "auto-edit", "--include-directories", data_root]


def _copilot(prompt, data_root, analysis_dir):
    return ["copilot", "-p", prompt, "-s", "--no-ask-user", "--add-dir", data_root, "--allow-tool=write"]


def _opencode(prompt, data_root, analysis_dir):
    return ["opencode", "run", prompt]


# name -> (binary, argv builder, what the agent may do, docs URL). Order is the order of preference
# when the person named no harness.
ADAPTERS = (
    ("claude", "claude", _claude,
     "read files; edit only under the analysis folder; run only the four agentscan commands; everything else "
     "is denied (permission mode dontAsk); the session is not saved",
     "https://code.claude.com/docs/en/headless"),
    ("codex", "codex", _codex,
     "the workspace-write sandbox: writes limited to this checkout and the data root; the session is not saved",
     "https://developers.openai.com/codex/noninteractive"),
    ("gemini", "gemini", _gemini,
     "file edits approved automatically (auto_edit); the docs do not say what a shell command does unattended",
     "https://geminicli.com/docs/cli/cli-reference/"),
    ("copilot", "copilot", _copilot,
     "the write tool only; any other request that needs approval is denied",
     "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference"),
    ("qwen", "qwen", _qwen,
     "file edits approved automatically (auto-edit); the docs do not say what a shell command does unattended",
     "https://qwenlm.github.io/qwen-code-docs/en/users/features/headless"),
    ("opencode", "opencode", _opencode,
     "whatever the person's own OpenCode permission config allows; no flag widens it",
     "https://opencode.ai/docs/cli/"),
)
NAMES = tuple(row[0] for row in ADAPTERS)
# Named in the request for this work, and left out on purpose (docs/HOOKS.md says why).
NOT_BUILT = {"cursor": "its documented print mode could not be checked: the docs page would not open"}


def which(binary):
    return shutil.which(binary)


def describe():
    """Every adapter with its command line, shown with placeholders."""
    return [{"harness": name, "binary": binary, "on_path": bool(which(binary)), "may": may, "docs": url,
             "command": build("PROMPT", "DATA_ROOT", "DATA_ROOT/local/analysis")}
            for name, binary, build, may, url in ADAPTERS]


def resolve(wanted=""):
    """(name, binary path) of the harness to use, or (None, reason).

    `wanted` is the person's choice; without one the first adapter whose CLI is on PATH is used."""
    if wanted:
        for name, binary, _build, _may, _url in ADAPTERS:
            if name == wanted:
                found = which(binary)
                return (name, found) if found else (None, "the `%s` command is not on PATH" % binary)
        return None, "no unattended adapter for `%s` (supported: %s)" % (wanted, ", ".join(NAMES))
    for name, binary, _build, _may, _url in ADAPTERS:
        found = which(binary)
        if found:
            return name, found
    return None, "none of these commands is on PATH: %s" % ", ".join(row[1] for row in ADAPTERS)


def command(name, prompt):
    for adapter, _binary, build, _may, _url in ADAPTERS:
        if adapter == name:
            return build(prompt, paths.home(), paths.analysis_dir())
    raise KeyError(name)


def run(name, binary, work_file, timeout_seconds):
    """Run the agent with cwd at the repository, a hard timeout and the data root in its environment.

    Its output goes nowhere: an agent's reply can quote what it read. Returns
    {"exit": code or None, "timed_out": bool, "seconds": float, "error": "" or a message}."""
    argv = command(name, prompt_text(work_file))
    argv[0] = binary
    env = dict(os.environ)
    env["AGENTSCAN_HOME"] = paths.home()
    env[CHILD_ENV] = "1"
    started = time.time()
    try:
        child = subprocess.Popen(argv, cwd=paths.REPO, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return {"exit": None, "timed_out": False, "seconds": 0.0, "error": "%s: %s" % (type(exc).__name__, exc)}
    try:
        code = child.wait(timeout=timeout_seconds)
        return {"exit": code, "timed_out": False, "seconds": round(time.time() - started, 1), "error": ""}
    except subprocess.TimeoutExpired:
        _stop(child)
        return {"exit": None, "timed_out": True, "seconds": round(time.time() - started, 1), "error": ""}


def _stop(child):
    """End the agent and everything it started."""
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(child.pid, sig)
        except (OSError, ProcessLookupError):
            pass
        try:
            child.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue
