import os
import stat
import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import needs_age_only as needs_age

import agentscan
import agecrypt
import paths


@needs_age
class CryptTest(TempHomeCase):
    def test_keygen_writes_a_private_file_and_returns_the_public_key(self):
        public = agecrypt.keygen()
        self.assertTrue(public.startswith("age1pq1"))
        self.assertTrue(agecrypt.is_pq_public_key(public))
        self.assertTrue(os.path.isfile(paths.reader_key()))
        self.assertEqual(stat.S_IMODE(os.stat(paths.reader_key()).st_mode), 0o600)
        self.assertEqual(agecrypt.public_key(), public)

    def test_generated_scope_keys_are_post_quantum(self):
        public, secret = agecrypt.generate()
        self.assertTrue(agecrypt.is_pq_public_key(public))
        self.assertEqual(agecrypt.public_of(secret), public)

    def test_only_post_quantum_keys_pass_the_reader_key_check(self):
        public = agecrypt.keygen()
        agecrypt.require_pq_public_key(public)
        classical = "age1" + "q" * 58
        self.assertTrue(agecrypt.is_public_key(classical))
        self.assertFalse(agecrypt.is_pq_public_key(classical))
        with self.assertRaisesRegex(agecrypt.UserError, "not a post-quantum age key"):
            agecrypt.require_pq_public_key(classical)
        with self.assertRaisesRegex(agecrypt.UserError, "not an age public key"):
            agecrypt.require_pq_public_key("AGE-SECRET-KEY-1QQQQ")

    def test_keygen_never_overwrites(self):
        first = agecrypt.keygen()
        with open(paths.reader_key(), "rb") as handle:
            before = handle.read()
        os.chmod(paths.reader_key(), 0o644)
        self.assertEqual(agecrypt.keygen(), first)
        with open(paths.reader_key(), "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(stat.S_IMODE(os.stat(paths.reader_key()).st_mode), 0o600)

    def test_round_trip(self):
        public = agecrypt.keygen()
        plaintext = b'{"objective": "Build the CSV export"}\n' + bytes(range(256))
        sealed = agecrypt.encrypt(plaintext, [public])
        self.assertNotIn(b"CSV export", sealed)
        self.assertTrue(sealed.startswith(b"age-encryption.org/v1"))
        self.assertEqual(agecrypt.decrypt(sealed), plaintext)

    def test_every_recipient_can_decrypt_and_an_outsider_cannot(self):
        key_a = os.path.join(self.tmp, "a.key")
        key_b = os.path.join(self.tmp, "b.key")
        key_c = os.path.join(self.tmp, "c.key")
        sealed = agecrypt.encrypt(b"secret summary", [agecrypt.keygen(key_a), agecrypt.keygen(key_b)])
        agecrypt.keygen(key_c)
        self.assertEqual(agecrypt.decrypt(sealed, key_a), b"secret summary")
        self.assertEqual(agecrypt.decrypt(sealed, key_b), b"secret summary")
        with self.assertRaises(agecrypt.CryptError):
            agecrypt.decrypt(sealed, key_c)

    def test_failures_are_user_errors(self):
        self.assertTrue(issubclass(agecrypt.CryptError, agentscan.UserError))
        with self.assertRaises(agentscan.UserError):
            agecrypt.encrypt(b"x", [])
        with self.assertRaises(agentscan.UserError):
            agecrypt.encrypt(b"x", ["not-a-key"])
        with self.assertRaises(agentscan.UserError):
            agecrypt.decrypt(b"x", os.path.join(self.tmp, "missing.key"))
        agecrypt.keygen()
        with self.assertRaises(agentscan.UserError):
            agecrypt.decrypt(b"this is not age ciphertext")


if __name__ == "__main__":
    unittest.main()
