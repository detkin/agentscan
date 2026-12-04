import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import make_identity, needs_age

import access
import agecrypt
import agentscan
import config
import jsonio
import paths
import readers
import scopekeys

K1 = "age1" + "q" * 58
K2 = "age1" + "p" * 58
K3 = "age1" + "z" * 58


def three_readers():
    doc = readers.upsert(readers.empty(), "Rae", "rae@example.com", K1, ["all"])
    doc = readers.upsert(doc, "Tom", "tom@example.com", K2, ["web", "platform"])
    return readers.upsert(doc, "Uma", "uma@example.com", K3, ["data"])


def key(scope, generation, public):
    return {"scope": scope, "generation": generation, "public_key": public}


class ReadersTest(TempHomeCase):
    def test_upsert_replace_remove(self):
        doc = three_readers()
        self.assertEqual([r["email"] for r in doc["readers"]],
                         ["rae@example.com", "tom@example.com", "uma@example.com"])
        self.assertEqual(doc["readers"][1]["scopes"], ["platform", "web"])
        doc = readers.upsert(doc, "Tom", "TOM@example.com", K2, ["all"])
        self.assertEqual(len(doc["readers"]), 3)
        self.assertEqual(doc["readers"][1]["scopes"], ["all"])
        self.assertEqual(readers.find(doc, "Tom@Example.com")["name"], "Tom")
        doc = readers.remove(doc, "tom@example.com")
        self.assertEqual(len(doc["readers"]), 2)
        self.assertIsNone(readers.find(doc, "tom@example.com"))
        with self.assertRaises(agentscan.UserError):
            readers.remove(doc, "nobody@example.com")

    def test_upsert_rejects_bad_input(self):
        with self.assertRaises(agentscan.UserError):
            readers.upsert(readers.empty(), "X", "x@example.com", "AGE-SECRET-KEY-1ABC", ["all"])
        with self.assertRaises(agentscan.UserError):
            readers.upsert(readers.empty(), "X", "x@example.com", K1, [])
        with self.assertRaises(agentscan.UserError):
            readers.upsert(readers.empty(), "X", "", K1, ["all"])

    def test_parse_scopes(self):
        self.assertEqual(readers.parse_scopes("all"), ["all"])
        self.assertEqual(readers.parse_scopes(" web, platform ,web"), ["platform", "web"])
        self.assertEqual(readers.parse_scopes("platform,ALL"), ["all"])
        with self.assertRaises(agentscan.UserError):
            readers.parse_scopes(" , ")

    def test_the_earlier_scope_format_is_read_as_scopes(self):
        doc, legacy = readers._from_legacy({"schema_version": 1, "readers": [
            {"name": "Rae", "email": "rae@example.com", "key": K1, "scope": "all"},
            {"name": "Tom", "email": "tom@example.com", "key": K2, "scope": ["web", "platform"]}]})
        self.assertTrue(legacy)
        self.assertEqual([r["scopes"] for r in doc["readers"]], [["all"], ["platform", "web"]])
        self.assertEqual(readers._from_legacy(three_readers()), (three_readers(), False))


class ScopeSetTest(unittest.TestCase):
    def doc(self):
        return {"schema_version": 1, "scopes": [
            dict(key("all", 1, K1), created="2026-11-01T00:00:00Z", created_by="rae", retired="2026-11-02T00:00:00Z"),
            dict(key("all", 2, K2), created="2026-11-02T00:00:00Z", created_by="rae"),
            dict(key("platform", 1, K3), created="2026-11-02T00:00:00Z", created_by="rae"),
            dict(key("old team", 1, K1), created="2026-11-02T00:00:00Z", created_by="rae",
                 retired="2026-11-03T00:00:00Z")]}

    def test_people_encrypt_to_all_and_to_their_teams_current_keys(self):
        doc = self.doc()
        self.assertEqual(scopekeys.encrypt_set(doc, []), [key("all", 2, K2)])
        self.assertEqual(scopekeys.encrypt_set(doc, ["platform", "web"]), [key("all", 2, K2), key("platform", 1, K3)])
        # A retired scope has no current key, and a team without a key adds nothing.
        self.assertEqual(scopekeys.encrypt_set(doc, ["old team", "design"]), [key("all", 2, K2)])
        self.assertIsNone(scopekeys.current(doc, "old team"))
        self.assertEqual(scopekeys.current(doc, "all")["generation"], 2)
        self.assertEqual(scopekeys.names(doc), ["all", "old team", "platform"])
        self.assertEqual(scopekeys.encrypt_set(scopekeys.empty(), ["platform"]), [])

    def test_fingerprint_changes_with_any_key(self):
        base = scopekeys.fingerprint([key("all", 2, K2), key("platform", 1, K3)])
        self.assertEqual(len(base), 64)
        self.assertEqual(base, scopekeys.fingerprint([key("platform", 1, K3), key("all", 2, K2)]))
        self.assertNotEqual(base, scopekeys.fingerprint([key("all", 3, K1), key("platform", 1, K3)]))
        self.assertNotEqual(base, scopekeys.fingerprint([key("all", 2, K2)]))
        self.assertNotEqual(base, scopekeys.fingerprint([]))

    def test_scope_folder_names(self):
        self.assertEqual(scopekeys.slug("all"), "all")
        self.assertEqual(scopekeys.slug("Data Platform"), "data-platform")
        self.assertRegex(scopekeys.slug("日本"), "^scope-[0-9a-f]{12}$")

    def test_diff_tells_a_rotation_from_a_replaced_key(self):
        pinned = [key("all", 1, K1), key("platform", 1, K3)]
        self.assertEqual(access.diff(pinned, pinned), [])
        kinds = lambda enc: [(c["kind"], c["scope"]) for c in access.diff(pinned, enc)]  # noqa: E731
        self.assertEqual(kinds([key("all", 2, K2), key("platform", 1, K3)]), [("rotated", "all")])
        self.assertEqual(kinds([key("all", 1, K1)]), [("retired", "platform")])
        self.assertEqual(kinds(pinned + [key("web", 1, K2)]), [("created", "web")])
        # Same generation with another key, an older generation, or a new generation with the old key:
        # none of these is something a rotation produces.
        self.assertEqual(kinds([key("all", 1, K2), key("platform", 1, K3)]), [("replaced", "all")])
        self.assertEqual(kinds([key("all", 1, K1), key("platform", 0, K2)]), [("replaced", "platform")])
        self.assertEqual(kinds([key("all", 2, K1), key("platform", 1, K3)]), [("replaced", "all")])
        self.assertEqual(kinds([]), [("retired", "all"), ("retired", "platform")])
        self.assertEqual([c["kind"] for c in access.diff(None, pinned)], ["created", "created"])

    def test_classify_reads_what_the_generations_in_between_say_about_themselves(self):
        def entry(scope, generation, public, **marks):
            return dict(key(scope, generation, public), created="2026-11-01T00:00:00Z", created_by="rae", **marks)

        def kinds(pinned, enc, sdoc):
            return [(c["kind"], c["scope"], bool(c.get("after_retired")))
                    for c in access.classify(access.diff(pinned, enc), {"schema_version": 1, "scopes": sdoc})]

        pinned = [key("all", 1, K1)]
        # An ordinary rotation, and a team's first key that happens to be a later generation, stay as they are.
        plain = [entry("all", 1, K1, retired="2026-11-02T00:00:00Z"), entry("all", 2, K2),
                 entry("platform", 1, K1, retired="2026-11-02T00:00:00Z"), entry("platform", 2, K3)]
        self.assertEqual(kinds(pinned, [key("all", 2, K2), key("platform", 2, K3)], plain),
                         [("rotated", "all", False), ("created", "platform", False)])
        # A key made after the scope had been retired opens nothing published before: a rotation, and it says so.
        gap = [entry("all", 1, K1, retired="2026-11-02T00:00:00Z"), entry("all", 2, K2, follows_retired=True)]
        self.assertEqual(kinds(pinned, [key("all", 2, K2)], gap), [("rotated", "all", True)])
        self.assertEqual(kinds([], [key("all", 2, K2)], gap), [("rotated", "all", True)])
        # A recovered generation is `recovered` however many ordinary rotations came after it.
        lost = [entry("all", 1, K1, retired="2026-11-02T00:00:00Z", lost=True), entry("all", 2, K2, recovered=True,
                                                                                    retired="2026-11-03T00:00:00Z"),
                entry("all", 3, K3)]
        self.assertEqual(kinds(pinned, [key("all", 3, K3)], lost), [("recovered", "all", False)])
        self.assertEqual(kinds([key("all", 2, K2)], [key("all", 3, K3)], lost), [("rotated", "all", False)])
        text = access.event_text(dict(kind="recovered", scope="all", from_generation=1, generation=2))
        self.assertIn("REPLACED WITHOUT THE OLD KEY", text)
        self.assertIn("readers recover", text)


@needs_age
class SealTest(TempHomeCase):
    def setUp(self):
        TempHomeCase.setUp(self)
        import os  # noqa: PLC0415
        from vault import open_vault  # noqa: PLC0415
        self.cfg = make_identity("rae@example.com", "Rae")
        self.vault = open_vault(self.cfg, {"type": "path", "url": os.path.join(self.tmp, "vault")})
        self.vault.sync()

    def test_only_the_scope_key_seals_a_holder_list(self):
        _public, secret = agecrypt.generate()
        _other_public, other = agecrypt.generate()
        holders = [{"reader": "tom-example-com", "key": K2}, {"reader": "rae-example-com", "key": K1}]
        rel = scopekeys.write_holders(self.vault, "all", 1, secret, holders)
        self.assertEqual([h["reader"] for h in scopekeys.verified_holders(self.vault, "all", 1, secret)],
                         ["rae-example-com", "tom-example-com"])
        with self.assertRaises(agentscan.UserError) as caught:
            scopekeys.verified_holders(self.vault, "all", 1, other)
        self.assertIn("does not verify", str(caught.exception))
        # Someone without the key adds themselves to the list: the seal no longer fits.
        self.vault.write(rel, self.vault.read(rel).replace(b"tom-example-com", b"mal-example-com"))
        with self.assertRaises(agentscan.UserError):
            scopekeys.verified_holders(self.vault, "all", 1, secret)
        with self.assertRaises(agentscan.UserError) as caught:
            scopekeys.verified_holders(self.vault, "all", 2, secret)
        self.assertIn("missing", str(caught.exception))

    def test_a_generated_key_pair_is_never_written_to_disk(self):
        import os  # noqa: PLC0415
        public, secret = agecrypt.generate()
        self.assertTrue(agecrypt.is_public_key(public))
        self.assertTrue(secret.startswith("AGE-SECRET-KEY-"))
        self.assertEqual(agecrypt.public_of(secret), public)
        sealed = agecrypt.encrypt(b"data", [public])
        self.assertEqual(agecrypt.decrypt_with(sealed, [secret]), b"data")
        agecrypt.keygen()
        self.assertEqual(agecrypt.decrypt(sealed, extra=[secret]), b"data")
        with self.assertRaises(agecrypt.CryptError):
            agecrypt.decrypt(sealed)
        # The identities file handed to age is gone again.
        import paths  # noqa: PLC0415
        self.assertEqual(sorted(os.listdir(paths.keys_dir())), ["reader.key"])


class ConfigTest(TempHomeCase):
    def test_salt_is_generated_once(self):
        first = config.load()["salt"]
        self.assertRegex(first, "^[0-9a-f]{32}$")
        self.assertEqual(config.load()["salt"], first)

    def test_nothing_is_pinned_at_first(self):
        cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        self.assertIsNone(cfg["pinned_scopes"])

    def test_the_old_readers_changes_setting_is_dropped(self):
        cfg = make_identity("ann.lee@example.com", "Ann Lee", ["platform"])
        cfg["readers_changes"] = "confirm"
        config.save(cfg)
        self.assertNotIn("readers_changes", config.load())
        self.assertNotIn("readers_changes", jsonio.read_json(paths.config_file()))   # written back without it

    def test_person_needs_an_identity(self):
        with self.assertRaises(agentscan.UserError) as caught:
            config.person()
        self.assertIn("config set", str(caught.exception))
        make_identity("Ann.Lee@Example.com", "Ann Lee")
        self.assertEqual(config.person(), "ann-lee-example-com")


if __name__ == "__main__":
    unittest.main()
