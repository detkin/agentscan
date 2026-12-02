import os
import stat
import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import needs_age

import agentscan
import crypt
import paths


@needs_age
class CryptTest(TempHomeCase):
    def test_keygen_writes_a_private_file_and_returns_the_public_key(self):
        public = crypt.keygen()
        self.assertTrue(public.startswith("age1"))
        self.assertTrue(crypt.is_public_key(public))
        self.assertTrue(os.path.isfile(paths.reader_key()))
        self.assertEqual(stat.S_IMODE(os.stat(paths.reader_key()).st_mode), 0o600)
        self.assertEqual(crypt.public_key(), public)

    def test_keygen_never_overwrites(self):
        first = crypt.keygen()
        with open(paths.reader_key(), "rb") as handle:
            before = handle.read()
        os.chmod(paths.reader_key(), 0o644)
        self.assertEqual(crypt.keygen(), first)
        with open(paths.reader_key(), "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(stat.S_IMODE(os.stat(paths.reader_key()).st_mode), 0o600)

    def test_round_trip(self):
        public = crypt.keygen()
        plaintext = b'{"objective": "Build the CSV export"}\n' + bytes(range(256))
        sealed = crypt.encrypt(plaintext, [public])
        self.assertNotIn(b"CSV export", sealed)
        self.assertTrue(sealed.startswith(b"age-encryption.org/v1"))
        self.assertEqual(crypt.decrypt(sealed), plaintext)

    def test_every_recipient_can_decrypt_and_an_outsider_cannot(self):
        key_a = os.path.join(self.tmp, "a.key")
        key_b = os.path.join(self.tmp, "b.key")
        key_c = os.path.join(self.tmp, "c.key")
        sealed = crypt.encrypt(b"secret summary", [crypt.keygen(key_a), crypt.keygen(key_b)])
        crypt.keygen(key_c)
        self.assertEqual(crypt.decrypt(sealed, key_a), b"secret summary")
        self.assertEqual(crypt.decrypt(sealed, key_b), b"secret summary")
        with self.assertRaises(crypt.CryptError):
            crypt.decrypt(sealed, key_c)

    def test_failures_are_user_errors(self):
        self.assertTrue(issubclass(crypt.CryptError, agentscan.UserError))
        with self.assertRaises(agentscan.UserError):
            crypt.encrypt(b"x", [])
        with self.assertRaises(agentscan.UserError):
            crypt.encrypt(b"x", ["not-a-key"])
        with self.assertRaises(agentscan.UserError):
            crypt.decrypt(b"x", os.path.join(self.tmp, "missing.key"))
        crypt.keygen()
        with self.assertRaises(agentscan.UserError):
            crypt.decrypt(b"this is not age ciphertext")


if __name__ == "__main__":
    unittest.main()
