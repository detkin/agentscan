"""The vault interface. Backends differ only in sync() and commit()."""

import os
import shutil
import subprocess

from errors import UserError


class Conflict(UserError):
    """Another writer changed the same file first. Nothing was published; sync and try again."""


class Vault(object):
    """A directory tree of records. `root` is the local directory holding the working copy."""

    kind = "base"

    def __init__(self, root, config=None):
        self.root = os.path.abspath(root)
        self.config = config or {}

    # --- backend hooks ---

    def sync(self):
        """Bring the working copy up to date. path: no-op. git: clone or pull."""

    def commit(self, message, paths):
        """Record and publish the given vault-relative paths. path: no-op."""

    def introduced(self, rel, text):
        """Who first committed `text` into the file `rel`: {"name", "email", "date", "commit"}, or None
        when the backend keeps no history (a folder vault) or the text was never committed. The name
        and email are what the commit says about itself; a host's push log is the authority on who
        pushed it."""
        return None

    # --- file access, shared by every backend ---

    def _abs(self, rel):
        rel = (rel or "").replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if rel.startswith("/") or ".." in parts or (parts and parts[0] == ".git"):
            raise UserError("path is outside the vault: %r" % (rel,))
        return os.path.join(self.root, *parts)

    def read(self, rel):
        """File contents as bytes. Raises FileNotFoundError when absent."""
        with open(self._abs(rel), "rb") as handle:
            return handle.read()

    def write(self, rel, data):
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("vault.write needs bytes")
        path = self._abs(rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.tmp-%d" % (path, os.getpid())
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)

    def exists(self, rel):
        return os.path.exists(self._abs(rel))

    def list(self, rel_dir):
        """Names directly inside a directory, sorted; [] when the directory is absent."""
        path = self._abs(rel_dir)
        if not os.path.isdir(path):
            return []
        return sorted(name for name in os.listdir(path) if name != ".git")

    def remove(self, rel):
        """Delete a file or a directory tree. Absent is fine."""
        path = self._abs(rel)
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)

    def actor(self):
        """Who is acting: the config identity email, else `git config user.email`."""
        email = ((self.config.get("identity") or {}).get("email") or "").strip()
        if email:
            return email
        try:
            proc = subprocess.run(["git", "config", "user.email"], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, check=False)
            email = proc.stdout.decode("utf-8", "replace").strip()
        except OSError:
            email = ""
        if not email:
            raise UserError("identity is not set; run: agentscan.py config set --email YOU@example.com")
        return email
