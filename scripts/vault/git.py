"""A vault that is a git repository. The working copy is a clone under the local cache directory."""

import contextlib
import datetime
import fcntl
import hashlib
import os
import shutil
import subprocess

import paths
from errors import UserError
from vault.base import Conflict, Vault

DEFAULT_BRANCH = "main"


class GitVault(Vault):
    kind = "git"

    def __init__(self, url, config=None):
        self.url = url
        name = "vault-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        Vault.__init__(self, paths.cache(name), config)
        self.lock_path = paths.cache(name + ".lock")

    # --- plumbing ---

    @contextlib.contextmanager
    def _lock(self):
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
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
        proc = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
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

    def _clone(self):
        if os.path.isdir(self.root):
            shutil.rmtree(self.root)
        os.makedirs(os.path.dirname(self.root), exist_ok=True)
        self._git("clone", "-q", self.url, self.root, cwd=os.path.dirname(self.root))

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
        if self._remote_has(branch) and not self._rebase(branch):
            raise UserError("the vault clone at %s has local commits that conflict with the remote; "
                            "delete that folder and run the command again" % self.root)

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
            code, _, err = self._git("push", "-q", "origin", refspec, check=False)
            if code == 0:
                return
            # Someone else pushed first (or the remote is unreachable): fetch, rebase, push once more.
            fetch_code, _, fetch_err = self._git("fetch", "-q", "origin", check=False)
            if fetch_code != 0:
                raise UserError("could not push to the vault: %s" % ((fetch_err or err).splitlines() or ["?"])[-1])
            if self._remote_has(branch) and not self._rebase(branch):
                self._git("reset", "-q", "--hard", "origin/" + branch)
                raise Conflict("someone else changed the same vault file at the same time; nothing was "
                                "published and the local clone was reset. Run the command again.")
            code, _, err = self._git("push", "-q", "origin", refspec, check=False)
            if code != 0:
                raise UserError("could not push to the vault after a rebase: %s"
                                % ((err or "no output").splitlines()[-1]))
