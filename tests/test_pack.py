"""Records are gzipped inside their encryption: ciphertext does not compress and git cannot delta it."""

import unittest

from tests.helpers import TempHomeCase  # noqa: F401  (puts scripts/ on the path)

import store  # noqa: E402


class PackTest(unittest.TestCase):

    def test_round_trip_and_smaller(self):
        plain = b'{"objective":"Build the CSV export","summary":"Added an export path."}\n' * 50
        packed = store.pack(plain)
        self.assertEqual(packed[:2], store.GZIP_MAGIC)
        self.assertLess(len(packed), len(plain) // 5)
        self.assertEqual(store.unpack(packed), plain)

    def test_same_plaintext_packs_to_the_same_bytes(self):
        self.assertEqual(store.pack(b"same"), store.pack(b"same"))

    def test_records_written_before_packing_read_as_they_are(self):
        for old in (b'{"a":1}\n', b"# A report\n", b""):
            self.assertEqual(store.unpack(old), old)
