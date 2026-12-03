"""Synthetic records and small helpers shared by the schema, vault and CLI tests. No real data."""

import contextlib
import os
import shutil
import subprocess
import tempfile
import unittest

from tests import helpers  # noqa: F401  (puts scripts/ on sys.path)

def _ssh_keygen_signs():
    """True when ssh-keygen is installed and signs and verifies (`-Y`, OpenSSH 8.1 or newer)."""
    import sigs  # noqa: PLC0415
    scratch = tempfile.mkdtemp(prefix="agentscan-sigs-")
    try:
        return sigs.check(scratch)[0]
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


HAVE_AGE_ONLY = bool(shutil.which("age") and shutil.which("age-keygen"))
HAVE_SSH_KEYGEN = _ssh_keygen_signs()
# Every scope key comes with a signing key, so anything that makes a reader needs both tools.
HAVE_AGE = HAVE_AGE_ONLY and HAVE_SSH_KEYGEN
HAVE_GIT = bool(shutil.which("git"))
needs_age_only = unittest.skipUnless(HAVE_AGE_ONLY, "the age and age-keygen binaries are not installed")
needs_ssh_keygen = unittest.skipUnless(
    HAVE_SSH_KEYGEN, "ssh-keygen is not installed or has no -Y sign/verify (OpenSSH 8.1 or newer is needed)")
needs_age = unittest.skipUnless(
    HAVE_AGE, "scope keys need the age and age-keygen binaries and an ssh-keygen with -Y sign/verify (OpenSSH 8.1 "
              "or newer); %s missing" % ("ssh-keygen is" if HAVE_AGE_ONLY else "age is"))
needs_git = unittest.skipUnless(HAVE_GIT, "the git binary is not installed")

TS = "2026-11-28T10:00:00Z"
PERSON = "ann-lee-example-com"
THREAD = "0123456789abcdef"

EXAMPLES = {
    "coverage": {"schema_version": 1, "person": PERSON, "source": "claude-code", "captured_start": TS,
                 "captured_end": TS, "sessions": 4, "automated_sessions": 1, "scanned_at": TS},
    "episode": {"schema_version": 1, "id": THREAD + ":1", "person": PERSON, "source": "claude-code",
                "thread": THREAD, "ordinal": 1, "objective": "Build the CSV export",
                "summary": "Added an export endpoint and tests.", "sensitivity": "ok",
                "work_type": "Feature work", "activity": "coding", "ticket": "", "project": "",
                "started": TS, "ended": TS, "active_minutes": 12, "prompts": 7, "tool_calls": 31, "tokens": 0,
                "models": ["model-a"], "work_mix": {"edit:code": 20, "bash:test": 2}, "skills": ["review"],
                "mcp_servers": [], "augmentations": [{"kind": "skill", "name": "review", "calls": 1}],
                "subagents": 0, "signals": {"test": 2}},
    "summary": {"schema_version": 1, "person": PERSON, "period": "2026-11", "generated_at": TS,
                "scanner_version": "0.1.0",
                "sources": [{"source": "claude-code", "sessions": 3, "episodes": 5, "tool_calls": 90, "tokens": 0,
                             "has_token_data": False}],
                "totals": {"sessions": 3, "episodes": 5, "prompts": 20, "tool_calls": 90, "tokens": 0,
                           "active_minutes": 140, "active_days": 2, "projects": 1},
                "work_mix": {"edit:code": 40},
                "work_types": [{"label": "Feature work", "episodes": 5, "tool_calls": 90, "active_minutes": 140}],
                "task_types": [{"activity": "coding", "episodes": 5, "tool_calls": 90, "active_minutes": 140}],
                "augmentations": [{"kind": "skill", "name": "review", "calls": 2, "sessions": 1}],
                "habits": {"tool_calls_per_prompt": 4.5, "verified_edit_share": None, "plan_mode_uses": 0,
                           "todo_uses": 1, "subagent_launches": 0, "peak_parallel_sessions": 1, "test_runs": 2,
                           "build_runs": 0, "commits": 1, "prs": 0, "interrupts": 0, "clears": 0,
                           "compactions": 0},
                "private": {"episodes": 1, "sessions": 1, "tool_calls": 3},
                "narrative": {"workflows": [{"title": "Test first", "description": "Writes a test.", "episodes": 2}],
                              "patterns": [{"name": "Small steps", "evidence": "Short episodes."}],
                              "try_next": [{"title": "Plan mode", "why": "Long tasks."}]}},
    "inventory": {"schema_version": 1, "person": PERSON, "skills": {"claude-code": ["review"]},
                  "commands": {"claude-code": ["/ship"]}, "agents": ["explorer"],
                  "mcp_servers": {"claude-code": ["tracker"]}},
    "status": {"schema_version": 1, "person": PERSON, "last_published": TS, "periods": ["2026-11"]},
    "manifest": {"schema_version": 1, "org": "Example Org", "created": TS,
                 "roster": [{"email": "ann.lee@example.com", "name": "Ann Lee", "role": "engineer",
                             "teams": ["platform"]}],
                 "policy": {"share_projects": False}},
    "readers": {"schema_version": 1,
                "readers": [{"name": "Rae", "email": "rae@example.com", "key": "age1" + "q" * 58, "scopes": ["all"]},
                            {"name": "Tom", "email": "tom@example.com", "key": "age1" + "p" * 58,
                             "scopes": ["platform"]}]},
    "scopes": {"schema_version": 1,
               "scopes": [{"scope": "all", "generation": 1, "public_key": "age1" + "s" * 58, "created": TS,
                           "created_by": "rae@example.com", "retired": TS},
                          {"scope": "all", "generation": 2, "public_key": "age1" + "t" * 58, "created": TS,
                           "created_by": "rae@example.com"}]},
    "holders": {"schema_version": 1, "scope": "all", "generation": 2, "mac": "0" * 64,
                "holders": [{"reader": "rae-example-com", "key": "age1" + "q" * 58}]},
    "report": {"schema_version": 1, "id": "2026-11-monthly", "title": "November", "focus": "",
               "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-30T23:59:59Z", "generated_at": TS,
               "generated_by": "rae-example-com", "people": [PERSON],
               "coverage": {"published": [PERSON], "missing": [], "unreadable": []},
               "totals": {"episodes": 5}, "sections": {"overview": "text"}},
    "fact": {"schema_version": 1, "id": "f1", "subject_type": "team", "subject": "platform",
             "fact": "Ships on Thursdays.", "source": "report 2026-11-monthly", "created": TS,
             "created_by": "rae-example-com", "deleted": False},
    "trend": {"schema_version": 1, "id": "t1", "title": "More test runs", "description": "", "category": "habits",
              "confidence": 0.7, "period_start": "2026-10-01T00:00:00Z", "period_end": "2026-11-30T23:59:59Z",
              "supporting_data": {"test_runs": [3, 9]}, "status": "detected", "created": TS},
    "audit": {"ts": TS, "actor": "ann.lee@example.com", "event": "share.publish", "target": PERSON,
              "data": {"files": 3}},
}


@contextlib.contextmanager
def as_home(path):
    """Act as the user whose data root is `path` for the duration of the block."""
    previous = os.environ.get("AGENTSCAN_HOME")
    os.environ["AGENTSCAN_HOME"] = path
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop("AGENTSCAN_HOME", None)
        else:
            os.environ["AGENTSCAN_HOME"] = previous


def make_identity(email, name, teams=()):
    """Write an identity into the current data root's config and return the config."""
    import config  # noqa: PLC0415
    cfg = config.load()
    cfg["identity"] = {"email": email, "name": name, "role": "engineer", "teams": list(teams)}
    config.save(cfg)
    return cfg


def grant(vault, name, email, key, scope):
    """Add a reader the way `readers add` does, without the commit: returns the vault paths written.
    The acting data root's reader key must hold any scope that already has a key."""
    import grants  # noqa: PLC0415
    return grants.add(vault, name, email, key, scope)["changed"]


def bare_repo(parent, name="remote.git"):
    """Create an empty bare repository and return its path, which works as a git URL."""
    path = os.path.join(parent, name)
    subprocess.run(["git", "init", "-q", "--bare", path], check=True)
    return path


def remote_git(remote, *args):
    """Run a git command against the bare repository and return its stdout."""
    proc = subprocess.run(["git", "--git-dir", remote] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True)
    return proc.stdout.decode("utf-8", "replace")


def remote_files(remote, branch="main"):
    return sorted(remote_git(remote, "ls-tree", "-r", "--name-only", branch).split())
