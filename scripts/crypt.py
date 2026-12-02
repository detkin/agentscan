"""Thin wrappers around the `age` and `age-keygen` binaries.

This module is named crypt.py by the spec. It shadows the old standard-library module of the same
name (removed in Python 3.13) because scripts/ is first on sys.path; nothing here needs that module.
"""

import os
import re
import shutil
import subprocess

import paths
from errors import UserError

KEY_PATTERN = r"^age1[0-9a-z]{20,}$"


class CryptError(UserError):
    """age failed: wrong key, corrupt file or missing binary."""


def _binary(name):
    found = shutil.which(name)
    if not found:
        raise CryptError("the `%s` binary is not installed; see https://github.com/FiloSottile/age" % name)
    return found


def _run(argv, data=None):
    proc = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CryptError("%s failed: %s" % (os.path.basename(argv[0]), detail[-1] if detail else "no output"))
    return proc.stdout


def is_public_key(text):
    return bool(re.match(KEY_PATTERN, text or ""))


def public_key(identity_path=None):
    """The age public key (`age1...`) of an identity file. Raises CryptError when the file is absent."""
    identity_path = identity_path or paths.reader_key()
    if not os.path.isfile(identity_path):
        raise CryptError("no reader key at %s; run: agentscan.py readers keygen" % identity_path)
    return _run([_binary("age-keygen"), "-y", identity_path]).decode("ascii").strip()


def keygen(identity_path=None):
    """Create the identity file (mode 0600) when absent and return its public key. Never overwrites."""
    identity_path = identity_path or paths.reader_key()
    if not os.path.isfile(identity_path):
        parent = os.path.dirname(identity_path)
        os.makedirs(parent, exist_ok=True)
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass
        _run([_binary("age-keygen"), "-o", identity_path])
    os.chmod(identity_path, 0o600)
    return public_key(identity_path)


def encrypt(data, recipients):
    """Encrypt bytes to one or more age public keys. Returns binary (non-armored) ciphertext."""
    recipients = [r for r in recipients if r]
    if not recipients:
        raise CryptError("refusing to encrypt to zero recipients")
    for recipient in recipients:
        if not is_public_key(recipient):
            raise CryptError("not an age public key: %s" % recipient)
    argv = [_binary("age")]
    for recipient in sorted(set(recipients)):
        argv += ["-r", recipient]
    argv += ["-o", "-"]
    return _run(argv, data)


def decrypt(data, identity_path=None):
    """Decrypt age ciphertext with an identity file. Raises CryptError when the key does not open it."""
    identity_path = identity_path or paths.reader_key()
    if not os.path.isfile(identity_path):
        raise CryptError("no reader key at %s; run: agentscan.py readers keygen" % identity_path)
    return _run([_binary("age"), "-d", "-i", identity_path], data)
