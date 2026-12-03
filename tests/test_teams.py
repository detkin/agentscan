"""Team names: one spelling wherever they are stored or compared."""

import unittest

from tests import helpers  # noqa: F401  (puts scripts/ on sys.path)

import readers
import scopekeys
import teams
from errors import UserError


class TeamNameTest(unittest.TestCase):
    def test_normalize_strips_lowercases_and_hyphenates(self):
        for typed, stored in (("Platform", "platform"), ("  platform ", "platform"), ("Data  Platform", "data-platform"),
                              ("data\tplatform", "data-platform"), ("ml_infra", "ml_infra"), ("web-2", "web-2")):
            self.assertEqual(teams.normalize(typed), stored)
            self.assertEqual(teams.stored(typed), stored)

    def test_names_that_cannot_be_a_team_are_refused(self):
        for bad in ("", "   ", "all", " ALL ", "plat/form", "a.b", "team!", "\u65e5\u672c"):
            with self.assertRaises(UserError, msg=bad):
                teams.normalize(bad)

    def test_loaders_never_refuse_and_drop_nothing_but_empty_names(self):
        self.assertEqual(teams.stored_list(["Web", "web", " ", "Data Platform", None]), ["data-platform", "web"])
        self.assertEqual(teams.stored("a.b"), "a.b")             # kept as it is, for a file that already holds it

    def test_scopes_are_parsed_in_the_same_spelling(self):
        self.assertEqual(readers.parse_scopes("Platform, Web Team"), ["platform", "web-team"])
        self.assertEqual(readers.parse_scopes("ALL"), ["all"])
        self.assertEqual(readers.parse_scopes("platform, All"), ["all"])
        self.assertEqual(readers.scope_renames("Platform, web"), [("Platform", "platform")])
        self.assertEqual(readers.scope_renames("platform,web"), [])
        with self.assertRaises(UserError):
            readers.parse_scopes("plat/form")

    def test_a_person_who_typed_capitals_encrypts_to_the_lowercase_scope(self):
        doc = {"schema_version": 1, "scopes": [
            {"scope": "all", "generation": 1, "public_key": "age1" + "q" * 58, "created": "2026-11-01T00:00:00Z",
             "created_by": "rae"},
            {"scope": "platform", "generation": 1, "public_key": "age1" + "p" * 58,
             "created": "2026-11-01T00:00:00Z", "created_by": "rae"}]}
        self.assertEqual([e["scope"] for e in scopekeys.encrypt_set(doc, ["Platform"])], ["all", "platform"])

    def test_edit_distance_up_to_two(self):
        self.assertEqual(teams.distance("platform", "platform"), 0)
        self.assertEqual(teams.distance("platfrom", "platform"), 2)       # a transposition is two edits
        self.assertEqual(teams.distance("platforms", "platform"), 1)
        self.assertEqual(teams.distance("web", "platform"), 3)             # anything further is "more than two"
        self.assertEqual(teams.distance("data", "date"), 1)
