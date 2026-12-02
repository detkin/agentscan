import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import make_identity

import agentscan
import config
import readers

K1 = "age1" + "q" * 58
K2 = "age1" + "p" * 58
K3 = "age1" + "z" * 58


def three_readers():
    doc = readers.add(readers.empty(), "Rae", "rae@example.com", K1, "all")
    doc = readers.add(doc, "Tom", "tom@example.com", K2, "platform,web")
    return readers.add(doc, "Uma", "uma@example.com", K3, "data")


class ReadersTest(TempHomeCase):
    def test_add_replace_remove(self):
        doc = three_readers()
        self.assertEqual([r["email"] for r in doc["readers"]],
                         ["rae@example.com", "tom@example.com", "uma@example.com"])
        self.assertEqual(doc["readers"][1]["scope"], ["platform", "web"])
        doc = readers.add(doc, "Tom", "TOM@example.com", K2, "all")
        self.assertEqual(len(doc["readers"]), 3)
        self.assertEqual(doc["readers"][1]["scope"], "all")
        doc = readers.remove(doc, "tom@example.com")
        self.assertEqual(len(doc["readers"]), 2)
        with self.assertRaises(agentscan.UserError):
            readers.remove(doc, "nobody@example.com")

    def test_add_rejects_bad_input(self):
        with self.assertRaises(agentscan.UserError):
            readers.add(readers.empty(), "X", "x@example.com", "AGE-SECRET-KEY-1ABC", "all")
        with self.assertRaises(agentscan.UserError):
            readers.add(readers.empty(), "X", "x@example.com", K1, "")
        with self.assertRaises(agentscan.UserError):
            readers.add(readers.empty(), "X", "", K1, "all")

    def test_fingerprint_changes_with_the_list(self):
        doc = three_readers()
        base = readers.fingerprint(doc)
        self.assertEqual(len(base), 64)
        self.assertEqual(base, readers.fingerprint(three_readers()))
        self.assertNotEqual(base, readers.fingerprint(readers.remove(doc, "uma@example.com")))
        self.assertNotEqual(base, readers.fingerprint(readers.add(doc, "Uma", "uma@example.com", K3, "all")))
        self.assertNotEqual(base, readers.fingerprint(readers.add(doc, "Uma", "uma@example.com", K1, "data")))
        self.assertNotEqual(base, readers.fingerprint(readers.empty()))

    def test_scope_selects_recipients(self):
        doc = three_readers()
        self.assertEqual(readers.recipients_for(doc, ["platform"]), sorted([K1, K2]))
        self.assertEqual(readers.recipients_for(doc, ["web", "data"]), sorted([K1, K2, K3]))
        self.assertEqual(readers.recipients_for(doc, ["design"]), [K1])
        self.assertEqual(readers.recipients_for(doc, []), [K1])
        self.assertEqual(readers.recipients_all(doc), [K1])
        self.assertEqual(readers.recipients_for(readers.remove(doc, "rae@example.com"), ["design"]), [])
        self.assertEqual([r["email"] for r in readers.readers_for(doc, ["data"])],
                         ["rae@example.com", "uma@example.com"])

    def test_empty_pin_with_no_readers_is_fine(self):
        cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        self.assertEqual(cfg["pinned_readers"], "")
        readers.check_pin(readers.empty(), cfg)
        self.assertTrue(readers.pin_matches(readers.empty(), cfg))

    def test_unconfirmed_readers_block(self):
        cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        with self.assertRaises(agentscan.Blocked) as caught:
            readers.check_pin(three_readers(), cfg)
        self.assertIn("rae@example.com", str(caught.exception))

    def test_pin_mismatch_blocks_and_lists_old_and_new(self):
        cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        doc = readers.add(readers.empty(), "Rae", "rae@example.com", K1, "all")
        pinned = readers.pin(doc, cfg)
        config.save(cfg)
        self.assertEqual(config.load()["pinned_readers"], pinned)
        readers.check_pin(doc, config.load())

        changed = readers.add(doc, "Mallory", "mallory@example.com", K2, "all")
        with self.assertRaises(agentscan.Blocked) as caught:
            readers.check_pin(changed, config.load())
        message = str(caught.exception)
        old, new = message.split("Current readers")
        self.assertIn("rae@example.com", old)
        self.assertNotIn("mallory@example.com", old)
        self.assertIn("rae@example.com", new)
        self.assertIn("mallory@example.com", new)
        self.assertIn("readers confirm", new)

        cfg = config.load()
        readers.pin(changed, cfg)
        readers.check_pin(changed, cfg)
        with self.assertRaises(agentscan.Blocked):
            readers.check_pin(doc, cfg)
        with self.assertRaises(agentscan.Blocked):
            readers.check_pin(readers.empty(), cfg)


class ConfigTest(TempHomeCase):
    def test_salt_is_generated_once(self):
        first = config.load()["salt"]
        self.assertRegex(first, "^[0-9a-f]{32}$")
        self.assertEqual(config.load()["salt"], first)

    def test_person_needs_an_identity(self):
        with self.assertRaises(agentscan.UserError) as caught:
            config.person()
        self.assertIn("config set", str(caught.exception))
        make_identity("Ann.Lee@Example.com", "Ann Lee")
        self.assertEqual(config.person(), "ann-lee-example-com")


if __name__ == "__main__":
    unittest.main()
