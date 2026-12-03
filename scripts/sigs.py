"""Thin wrappers around OpenSSH's `ssh-keygen`: ed25519 signing keys, `-Y sign` and `-Y verify`.

The only module that runs ssh-keygen. A scope generation's signing key pair is made here, and the
next generation is endorsed with it (scripts/rotations.py). `-Y sign` and `-Y verify` need OpenSSH
8.1 or newer.

ssh-keygen only takes keys from files. A private signing key is written to a 0600 file in a 0700
folder made for the one call under the data root's keys folder, and the folder is deleted straight
after. Outside those calls a private signing key exists only in memory and, wrapped with age, in
the vault (scripts/scopekeys.py).
"""

import base64
import binascii
import os
import re
import shutil
import struct
import subprocess
import tempfile

import paths
from errors import UserError

BINARY = "ssh-keygen"            # tests point this at a name that does not exist
NAMESPACE = "agentscan-scope-rotation"
IDENTITY = "agentscan-scope"
KEY_TYPE = "ssh-ed25519"
KEY_PATTERN = r"^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}$"
PRIVATE_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
PRIVATE_END = "-----END OPENSSH PRIVATE KEY-----"
SIGNATURE_BEGIN = "-----BEGIN SSH SIGNATURE-----"
SIGNATURE_END = "-----END SSH SIGNATURE-----"
INSTALL = ("install OpenSSH 8.1 or newer (the `openssh-client` package on Debian and Ubuntu, `openssh` on "
           "Homebrew; macOS 11 and later and Windows 10 and later ship it)")
_OLD = re.compile(r"(unknown|illegal|invalid) option|unsupported operation", re.I)


class SigError(UserError):
    """ssh-keygen failed for a reason other than a signature that does not verify."""


class Unavailable(SigError):
    """ssh-keygen is not installed, or is too old to sign and verify."""


def binary():
    """The path of ssh-keygen. Raises Unavailable when it is not installed."""
    found = shutil.which(BINARY)
    if not found:
        raise Unavailable("the `ssh-keygen` binary is not installed; agentscan needs it to sign and to check "
                          "changes of the vault's keys: %s" % INSTALL)
    return found


def is_public_key(text):
    return bool(re.match(KEY_PATTERN, text or ""))


def _run(argv, data=None):
    proc = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def _too_old(text):
    return bool(_OLD.search(text or ""))


def _fail(what, err):
    if _too_old(err):
        raise Unavailable("the installed `ssh-keygen` is too old: it has no `-Y sign` and `-Y verify`; %s" % INSTALL)
    detail = (err or "").strip().splitlines()
    raise SigError("ssh-keygen %s failed: %s" % (what, detail[-1] if detail else "no output"))


class _Scratch(object):
    """A 0700 folder under the data root's keys folder for the files of one ssh-keygen call."""

    def __init__(self, folder=None):
        self.parent = folder or paths.keys_dir()

    def __enter__(self):
        os.makedirs(self.parent, exist_ok=True)
        try:
            os.chmod(self.parent, 0o700)
        except OSError:
            pass
        self.path = tempfile.mkdtemp(prefix=".signing-", dir=self.parent)      # mkdtemp creates it 0700
        return self

    def put(self, name, data):
        """Write one file (0600) and return its path."""
        handle, path = tempfile.mkstemp(prefix=name + "-", dir=self.path)      # mkstemp creates it 0600
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        return path

    def __exit__(self, *_exc):
        shutil.rmtree(self.path, ignore_errors=True)
        return False


def _read(path):
    with open(path, encoding="ascii", errors="replace") as handle:
        return handle.read()


def generate(folder=None):
    """A fresh ed25519 key pair as (public key line, private key text). The private key file exists
    for the length of this call only; the caller wraps the text and forgets it."""
    tool = binary()
    with _Scratch(folder) as scratch:
        path = scratch.put("key", b"")
        os.remove(path)                                  # ssh-keygen wants to create the file itself
        code, _out, err = _run([tool, "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", path])
        if code != 0:
            _fail("key generation", err)
        private = _read(path)
        public = " ".join(_read(path + ".pub").split()[:2])
    if not is_public_key(public) or PRIVATE_BEGIN not in private:
        raise SigError("ssh-keygen did not write an ed25519 key pair")
    return public, private


def _string(blob, offset):
    (length,) = struct.unpack(">I", blob[offset:offset + 4])
    end = offset + 4 + length
    if end > len(blob):
        raise ValueError("truncated")
    return blob[offset + 4:end], end


def public_of(private):
    """The public key line of a private key given as text, read from the key file's own header (no
    binary needed). "" when the text is not an unencrypted OpenSSH private key."""
    text = private or ""
    if PRIVATE_BEGIN not in text or PRIVATE_END not in text:
        return ""
    body = text.split(PRIVATE_BEGIN, 1)[1].split(PRIVATE_END, 1)[0]
    try:
        blob = base64.b64decode("".join(body.split()), validate=True)
        magic = b"openssh-key-v1\0"
        if not blob.startswith(magic):
            return ""
        offset = len(magic)
        for _ in range(3):                               # cipher name, kdf name, kdf options
            _skipped, offset = _string(blob, offset)
        offset += 4                                      # number of keys
        public, _ = _string(blob, offset)
        kind, _ = _string(public, 0)
    except (ValueError, struct.error, binascii.Error):
        return ""
    found = "%s %s" % (kind.decode("ascii", "replace"), base64.b64encode(public).decode("ascii"))
    return found if is_public_key(found) else ""


def sign(private, message, namespace=NAMESPACE, folder=None):
    """The armored SSH signature of `message` (bytes) made with a private key given as text."""
    tool = binary()
    if PRIVATE_BEGIN not in (private or ""):
        raise SigError("no signing key to sign with")
    with _Scratch(folder) as scratch:
        key = scratch.put("key", (private.strip() + "\n").encode("ascii"))
        target = scratch.put("message", message)
        code, _out, err = _run([tool, "-Y", "sign", "-f", key, "-n", namespace, target])
        if code != 0:
            _fail("-Y sign", err)
        try:
            signature = _read(target + ".sig")
        except OSError:
            raise SigError("ssh-keygen -Y sign wrote no signature")
    if SIGNATURE_BEGIN not in signature:
        raise SigError("ssh-keygen -Y sign wrote no signature")
    return signature.strip() + "\n"


def verify(public, message, signature, namespace=NAMESPACE, folder=None):
    """True when `signature` is a signature of `message` (bytes), in this namespace, by the holder of
    `public`. False for anything else that ssh-keygen rejects. Raises Unavailable when ssh-keygen is
    missing or too old: the caller must not take that for a yes or a no."""
    tool = binary()
    text = signature if isinstance(signature, str) else ""
    if not is_public_key(public) or SIGNATURE_BEGIN not in text or SIGNATURE_END not in text:
        return False
    with _Scratch(folder) as scratch:
        allowed = scratch.put("allowed", ('%s namespaces="%s" %s\n' % (IDENTITY, namespace, public)).encode("ascii"))
        sig = scratch.put("signature", (text.strip() + "\n").encode("ascii", "replace"))
        code, _out, err = _run([tool, "-Y", "verify", "-f", allowed, "-I", IDENTITY, "-n", namespace, "-s", sig],
                               message)
    if code != 0 and _too_old(err):
        _fail("-Y verify", err)
    return code == 0


def check(folder=None):
    """(True, version text) when ssh-keygen is installed and signs and verifies; (False, why) otherwise.
    Makes a key pair, signs a line with it and verifies the signature: what a rotation needs."""
    try:
        tool = binary()
        public, private = generate(folder)
        message = b"agentscan doctor\n"
        signature = sign(private, message, folder=folder)
        if not verify(public, message, signature, folder=folder) or verify(public, message + b"x", signature,
                                                                          folder=folder):
            return False, "%s signs, and its own signature does not verify: %s" % (tool, INSTALL)
    except (SigError, OSError) as exc:
        return False, str(exc)
    return True, "%s (signs and verifies with -Y)" % tool
