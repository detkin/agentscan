"""Thin wrappers around the `age` and `age-keygen` binaries.

Named agecrypt, not crypt: a module called crypt.py in scripts/ would shadow the deprecated
standard-library `crypt` module on Python 3.9 to 3.12.
"""

import os
import re
import shutil
import subprocess
import tempfile

import paths
from errors import UserError

KEY_PATTERN = r"^age1[0-9a-z]{20,}$"
# A post-quantum (ML-KEM-768 + X25519) public key. Reader keys must be one: a scope key wrapped to a
# classical X25519 key is only as strong as that key, so one classical reader undoes the vault's
# post-quantum protection for every scope they hold.
PQ_PREFIX = "age1pq1"
SECRET_PREFIX = "AGE-SECRET-KEY-"
# age 1.3 added post-quantum keys (`age1pq1...`), and age 1.4 makes them by default. A vault holds
# whatever keys its readers' age made, so every member needs an age that can open them.
MIN_VERSION = (1, 3, 0)
RELEASES = "https://github.com/FiloSottile/age/releases"
_CHECKED = {}


class CryptError(UserError):
    """age failed: wrong key, corrupt file or missing binary."""


def _binary(name):
    found = shutil.which(name)
    if not found:
        raise CryptError("the `%s` binary is not installed; see https://github.com/FiloSottile/age" % name)
    if name in ("age", "age-keygen"):
        _require_version()
    return found


def parse_version(text):
    """(major, minor, patch) from `age --version` output ("v1.4.0", "1.1.1"); None for a build that
    does not say (a development build)."""
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def version():
    """The installed age's version as a tuple, None when it does not say. Raises CryptError when age
    is not installed."""
    if "version" not in _CHECKED:
        found = shutil.which("age")
        if not found:
            raise CryptError("the `age` binary is not installed; see https://github.com/FiloSottile/age")
        proc = subprocess.run([found, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        _CHECKED["version"] = parse_version(proc.stdout.decode("utf-8", "replace"))
    return _CHECKED["version"]


def too_old(found):
    return found is not None and found < MIN_VERSION


def version_problem():
    """"" when the installed age is new enough, otherwise what to tell the person."""
    found = version()
    if not too_old(found):
        return ""
    return ("age %s is too old: agentscan needs age %s or newer, which opens the post-quantum keys "
            "(age1pq1...) that current age makes. Linux distributions often ship an older age; install a "
            "current release from %s (or: brew install age)"
            % (".".join(str(p) for p in found), ".".join(str(p) for p in MIN_VERSION), RELEASES))


def _require_version():
    problem = version_problem()
    if problem:
        raise CryptError(problem)


def _run(argv, data=None):
    proc = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CryptError("%s failed: %s" % (os.path.basename(argv[0]), detail[-1] if detail else "no output"))
    return proc.stdout


def is_public_key(text):
    return bool(re.match(KEY_PATTERN, text or ""))


def is_pq_public_key(text):
    return is_public_key(text) and text.startswith(PQ_PREFIX)


def require_pq_public_key(key):
    """Raise UserError unless `key` is a post-quantum age public key."""
    if not is_public_key(key):
        raise UserError("not an age public key (expected %s...): %s" % (PQ_PREFIX, key))
    if not is_pq_public_key(key):
        raise UserError("not a post-quantum age key (expected %s..., got %s...): readers need one, or a "
                        "classical key would weaken the vault's encryption. Make one with age %s or newer: "
                        "agentscan.py readers keygen (or: age-keygen -pq)"
                        % (PQ_PREFIX, key[:12], ".".join(str(p) for p in MIN_VERSION)))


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
        _run([_binary("age-keygen"), "-pq", "-o", identity_path])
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


def generate():
    """A fresh age key pair as (public key, secret key), made in memory: nothing is written to disk.
    Scope keys are made this way; the caller wraps the secret to readers and forgets it."""
    text = _run([_binary("age-keygen"), "-pq"]).decode("ascii", "replace")
    secret = next((line.strip() for line in text.splitlines() if line.startswith(SECRET_PREFIX)), "")
    if not secret:
        raise CryptError("age-keygen printed no key")
    return public_of(secret), secret


def public_of(secret):
    """The public key of a secret key given as text."""
    return _run([_binary("age-keygen"), "-y"], (secret.strip() + "\n").encode("ascii")).decode("ascii").strip()


def _identities(texts, folder=None):
    """A 0600 file under the data root's keys folder holding these identities. `age` only takes
    identities from a file; the caller deletes it as soon as the one decryption is done."""
    folder = folder or paths.keys_dir()
    os.makedirs(folder, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    handle, path = tempfile.mkstemp(prefix=".identities-", dir=folder)    # mkstemp creates it 0600
    with os.fdopen(handle, "w", encoding="ascii") as out:
        out.write("".join(text.strip() + "\n" for text in texts if text and text.strip()))
    return path


def decrypt_with(data, secrets, folder=None):
    """Decrypt age ciphertext with secret keys held in memory (unwrapped scope keys). `folder` is the
    keys folder to use for the short-lived identities file (default: this data root's)."""
    secrets = [s for s in secrets if s]
    if not secrets:
        raise CryptError("no key to decrypt with")
    path = _identities(secrets, folder)
    try:
        return _run([_binary("age"), "-d", "-i", path], data)
    finally:
        os.remove(path)


def decrypt(data, identity_path=None, extra=(), folder=None):
    """Decrypt age ciphertext with an identity file. Raises CryptError when the key does not open it.

    `extra` is a list of secret keys held in memory (unwrapped scope keys) to try as well; `folder`
    as in decrypt_with."""
    identity_path = identity_path or paths.reader_key()
    if not os.path.isfile(identity_path):
        raise CryptError("no reader key at %s; run: agentscan.py readers keygen" % identity_path)
    extra = [s for s in extra if s]
    if not extra:
        return _run([_binary("age"), "-d", "-i", identity_path], data)
    path = _identities(extra, folder)
    try:
        return _run([_binary("age"), "-d", "-i", identity_path, "-i", path], data)
    finally:
        os.remove(path)
