"""A vault that is a git repository. The working copy is a clone under the local cache directory."""

import contextlib
import datetime
import fcntl
import hashlib
import os
import random
import shutil
import subprocess
import time

import paths
from errors import UserError
from vault.base import Conflict, Vault

DEFAULT_BRANCH = "main"


PUSH_ATTEMPTS = 8           # a vault many people publish to: pushes race, and each loser rebases and retries
BACKOFF_BASE, BACKOFF_CAP = 0.5, 15.0
_REJECTED = ("rejected", "non-fast-forward", "fetch first", "failed to update ref", "cannot lock ref")


def _rejected(err):
    """True when the remote turned a push away because it moved on, not because it could not be reached."""
    text = (err or "").lower()
    return any(marker in text for marker in _REJECTED)


def _backoff(attempt):
    """Seconds to wait before attempt `attempt` (1-based): doubling, capped, with full jitter."""
    return random.uniform(0, min(BACKOFF_CAP, BACKOFF_BASE * (2 ** attempt)))


class GitVault(Vault):
    kind = "git"

    def __init__(self, url, config=None):
        self.url = url
        name = "vault-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        Vault.__init__(self, paths.cache(name), config)
        self.lock_path = paths.cache(name + ".lock")
        self.timeout = None     # seconds one git call may take; set by a caller that must not hang (a hook)
        self.head_note = ""     # set by commit() when the remote's HEAD names a branch that does not exist

    # --- plumbing ---

    @contextlib.contextmanager
    def _lock(self):
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as handle:
            if self.timeout is None:
                fcntl.flock(handle, fcntl.LOCK_EX)
            else:
                # A caller that must not hang (a session-start hook) does not queue behind a publish.
                deadline = time.time() + self.timeout
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.time() >= deadline:
                            raise UserError("the vault clone is in use by another agentscan command")
                        time.sleep(0.1)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _identity_args(self):
        ident = self.config.get("identity") or {}
        email = (ident.get("email") or "").strip()
        if not email:
            return []
        return ["-c", "user.name=%s" % ((ident.get("name") or "").strip() or email), "-c", "user.email=%s" % email]

    def _git(self, *args, **kwargs):
        """Run git in the clone. Returns (returncode, stdout, stderr); raises UserError when check fails."""
        check = kwargs.pop("check", True)
        cwd = kwargs.pop("cwd", self.root)
        if not shutil.which("git"):
            raise UserError("the `git` binary is not installed")
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        argv = ["git"] + self._identity_args() + list(args)
        try:
            proc = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  check=False, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise UserError("git %s did not finish within %s seconds" % (args[0], self.timeout))
        out = proc.stdout.decode("utf-8", "replace").strip()
        err = proc.stderr.decode("utf-8", "replace").strip()
        if check and proc.returncode != 0:
            raise UserError("git %s failed: %s" % (args[0], (err or out or "no output").splitlines()[-1]))
        return proc.returncode, out, err

    def _has_commits(self):
        return self._git("rev-parse", "--verify", "-q", "HEAD", check=False)[0] == 0

    def _remote_has(self, branch):
        return self._git("rev-parse", "--verify", "-q", "refs/remotes/origin/" + branch, check=False)[0] == 0

    def _branch(self):
        code, out, _ = self._git("symbolic-ref", "--short", "-q", "HEAD", check=False)
        return out if code == 0 and out else DEFAULT_BRANCH

    def _remote_branches(self):
        _, out, _ = self._git("for-each-ref", "--format=%(refname:strip=3)", "refs/remotes/origin")
        return [name for name in out.split() if name and name != "HEAD"]

    def _remote_head_problem(self, branch):
        """After the first push to an empty remote: "" when the remote's HEAD resolves, otherwise what
        to do about it. A repository created with another default branch (say `master`) keeps a HEAD
        that names a branch nobody pushed, and a plain `git clone` of it then checks out nothing.
        agentscan does not change the remote's HEAD; `vault join` checks out `main` itself."""
        code, out, _ = self._git("ls-remote", "--symref", "origin", "HEAD", check=False)
        if code != 0:
            return ""
        target, resolves = "", False
        for line in out.splitlines():
            if line.startswith("ref:") and line.rstrip().endswith("HEAD"):
                target = line.split()[1]
            elif line.rstrip().endswith("HEAD"):
                resolves = True
        if resolves and target in ("", "refs/heads/" + branch):
            return ""
        code, heads, _ = self._git("ls-remote", "--heads", "origin", check=False)
        names = [row.split("refs/heads/", 1)[1] for row in heads.splitlines() if "refs/heads/" in row]
        if code != 0 or (target and target.split("refs/heads/", 1)[-1] in names):
            return ""
        named = "`%s`" % target.split("refs/heads/", 1)[-1] if target else "a branch that does not exist"
        local = self.url if os.path.isabs(os.path.expanduser(self.url)) else "/path/to/the/repository.git"
        return ("The repository's default branch (its HEAD) names %s, and agentscan pushed `%s`. Until that is "
                "fixed a plain `git clone` of the vault checks out nothing. agentscan does not change it for "
                "you. On a server you manage, run there: git --git-dir %s symbolic-ref HEAD refs/heads/%s . On "
                "a hosting service, set the repository's default branch to `%s` in its settings. `vault join` "
                "works either way: it checks out `%s` itself." % (named, branch, local, branch, branch, branch))

    def _clone(self):
        if os.path.isdir(self.root):
            shutil.rmtree(self.root)
        os.makedirs(os.path.dirname(self.root), exist_ok=True)
        # Clone beside the final folder and move it in, so a clone that is cut short leaves nothing
        # that looks like a working copy.
        building = "%s.cloning-%d" % (self.root, os.getpid())
        shutil.rmtree(building, ignore_errors=True)
        try:
            # A partial clone: every commit, but file contents only for the version checked out. Encrypted
            # records do not delta, so the history of every month ever republished is most of a vault's
            # size; git fetches an old version on demand (`introduced` reads keys/scopes.json history).
            self._git("clone", "-q", "--filter=blob:none", self.url, building, cwd=os.path.dirname(self.root))
            os.replace(building, self.root)
        finally:
            shutil.rmtree(building, ignore_errors=True)

    def _rebase(self, branch):
        """Replay local commits on top of origin/{branch}. False (and nothing changed) on a conflict."""
        code, _, _ = self._git("-c", "rebase.autoStash=true", "rebase", "-q", "origin/" + branch, check=False)
        if code != 0:
            self._git("rebase", "--abort", check=False)
            return False
        return True

    def _update(self):
        """After a clone or fetch: land on the right branch and take in what the remote has."""
        if not self._has_commits():
            remote = self._remote_branches()
            branch = DEFAULT_BRANCH if (not remote or DEFAULT_BRANCH in remote) else remote[0]
            if branch in remote:
                self._git("checkout", "-q", "-B", branch, "origin/" + branch)
            else:
                self._git("symbolic-ref", "HEAD", "refs/heads/" + branch)
            return
        branch = self._branch()
        if self._remote_has(branch) and self._rewritten(branch):
            # The vault's owner replaced its history (`vault compact`). Nothing in a clone is unpublished:
            # every command commits and pushes in one go, and a failed push resets the clone. So it is
            # replaced by a fresh one rather than rebased onto a history it shares nothing with.
            self._clone()
            self._update()
            return
        if self._remote_has(branch) and not self._rebase(branch):
            raise UserError("the vault clone at %s has local commits that conflict with the remote; "
                            "delete that folder and run the command again" % self.root)

    def history_length(self):
        """Commits on this clone's branch."""
        if not self._has_commits():
            return 0
        _, count, _ = self._git("rev-list", "--count", "HEAD")
        return int(count.strip() or 0)

    def compact(self, message):
        """Replace the remote branch's history with one commit holding the current tree. Pushed with a lease:
        when anyone pushed since this clone's last fetch, nothing is replaced and Conflict is raised. Returns
        the number of commits the history had."""
        with self._lock():
            branch = self._branch()
            if not self._has_commits() or not self._remote_has(branch):
                return 0
            count = self.history_length()
            _, remote_head, _ = self._git("rev-parse", "origin/" + branch)
            self._git("checkout", "-q", "--orphan", "agentscan-compact")
            self._git("commit", "-q", "-m", message)
            self._git("branch", "-M", "agentscan-compact", branch)
            code, _, err = self._git("push", "-q", "--force-with-lease=%s:%s" % (branch, remote_head.strip()),
                                     "origin", "HEAD:refs/heads/" + branch, check=False)
            if code != 0:
                self._git("fetch", "-q", "origin", check=False)
                self._git("reset", "-q", "--hard", "origin/" + branch, check=False)
                if _rejected(err) or "stale info" in (err or ""):
                    raise Conflict("someone published while the history was being replaced; nothing was changed. "
                                   "Run the command again.")
                raise UserError("could not replace the vault's history: %s" % ((err or "no output").splitlines()[-1]))
            self._git("fetch", "-q", "--prune", "origin", check=False)
            return count

    def _rewritten(self, branch):
        """True when the remote branch shares no commit with this clone: its history was replaced."""
        code, _, _ = self._git("merge-base", "HEAD", "origin/" + branch, check=False)
        return code != 0

    def introduced(self, rel, text):
        self._abs(rel)
        if not os.path.isdir(os.path.join(self.root, ".git")) or not self._has_commits():
            return None
        code, out, _ = self._git("log", "--format=%H%x1f%an%x1f%ae%x1f%at", "-S" + text, "--", rel, check=False)
        rows = [line.split("\x1f") for line in out.splitlines() if line.count("\x1f") == 3]
        if code != 0 or not rows:
            return None
        commit, name, email, stamp = rows[-1]
        try:
            date = datetime.datetime.fromtimestamp(int(stamp), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            date = ""
        return {"commit": commit, "name": name, "email": email, "date": date}

    # --- Vault interface ---

    def sync(self):
        """Clone when there is no clone yet, else fetch and rebase onto the remote branch."""
        with self._lock():
            if not os.path.isdir(os.path.join(self.root, ".git")):
                self._clone()
            else:
                self._git("fetch", "-q", "--prune", "origin")
            self._update()

    def commit(self, message, paths):  # noqa: A002 - the spec names this argument
        """Stage only `paths`, commit, push. A rejected push gets one fetch, rebase and second push."""
        if isinstance(paths, str):
            paths = [paths]
        with self._lock():
            if not os.path.isdir(os.path.join(self.root, ".git")):
                raise UserError("the vault has no local clone yet; sync it first")
            for rel in paths:
                self._abs(rel)
                if os.path.lexists(os.path.join(self.root, rel)):
                    self._git("add", "-A", "--", rel)
                else:
                    self._git("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", rel)
            if self._git("diff", "--cached", "--quiet", check=False)[0] != 0:
                self._git("commit", "-q", "-m", message)
            if not self._has_commits():
                return
            branch = self._branch()
            if self._remote_has(branch):
                _, ahead, _ = self._git("rev-list", "--count", "origin/%s..HEAD" % branch)
                if ahead == "0":
                    return
            refspec = "HEAD:refs/heads/" + branch
            first = not self._remote_branches()
            for attempt in range(PUSH_ATTEMPTS):
                code, _, err = self._git("push", "-q", "origin", refspec, check=False)
                if code == 0:
                    if first:
                        self.head_note = self._remote_head_problem(branch)
                    return
                if not _rejected(err) and attempt:
                    break
                # Someone else pushed first: wait a little (more each time, never in step with the others
                # who are doing the same), take in what they pushed, and try again. Everyone writes their
                # own folder and the audit log merges by union, so this almost never conflicts.
                if attempt:
                    time.sleep(_backoff(attempt))
                fetch_code, _, fetch_err = self._git("fetch", "-q", "origin", check=False)
                if fetch_code != 0:
                    raise UserError("could not push to the vault: %s"
                                    % ((fetch_err or err).splitlines() or ["?"])[-1])
                if self._remote_has(branch) and not self._rebase(branch):
                    self._git("reset", "-q", "--hard", "origin/" + branch)
                    raise Conflict("someone else changed the same vault file at the same time; nothing was "
                                    "published and the local clone was reset. Run the command again.")
            raise UserError("could not push to the vault after %d attempts: %s"
                            % (PUSH_ATTEMPTS, ((err or "no output").splitlines() or ["?"])[-1]))
