import copy
import unittest

from tests import helpers  # noqa: F401
from tests.vault_support import EXAMPLES

import schema

KINDS = ("coverage", "episode", "summary", "inventory", "status", "manifest", "readers", "report", "fact",
         "trend", "audit", "scopes", "holders")


class ValidatorTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(schema.validate(1, {"type": "integer"}), [])
        self.assertEqual(schema.validate(1.5, {"type": "number"}), [])
        self.assertEqual(schema.validate(2, {"type": "number"}), [])
        self.assertEqual(schema.validate(None, {"type": ["number", "null"]}), [])
        self.assertTrue(schema.validate(True, {"type": "integer"}))
        self.assertTrue(schema.validate(1.5, {"type": "integer"}))
        self.assertTrue(schema.validate("x", {"type": ["number", "null"]}))
        self.assertTrue(schema.validate([], {"type": "object"}))

    def test_string_and_number_keywords(self):
        self.assertTrue(schema.validate("b", {"enum": ["a"]}))
        self.assertTrue(schema.validate("abc", {"type": "string", "pattern": "^[0-9]+$"}))
        self.assertTrue(schema.validate("", {"type": "string", "minLength": 1}))
        self.assertTrue(schema.validate("abc", {"type": "string", "maxLength": 2}))
        self.assertTrue(schema.validate(-1, {"type": "integer", "minimum": 0}))
        self.assertTrue(schema.validate(2, {"type": "number", "maximum": 1}))
        self.assertEqual(schema.validate("12", {"type": "string", "pattern": "^[0-9]+$", "minLength": 1}), [])

    def test_nested_errors_name_the_path(self):
        spec = {"type": "object", "required": ["rows"], "additionalProperties": False,
                "properties": {"rows": {"type": "array", "items": {"type": "object", "required": ["n"],
                                                                    "properties": {"n": {"type": "integer"}}}}}}
        errors = schema.validate({"rows": [{"n": 1}, {"n": "two"}, {}], "more": 1}, spec)
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("rows[1].n" in e for e in errors))
        self.assertTrue(any("rows[2]" in e and "'n'" in e for e in errors))
        self.assertTrue(any("'more'" in e for e in errors))

    def test_additional_properties_schema(self):
        spec = {"type": "object", "additionalProperties": {"type": "integer"}}
        self.assertEqual(schema.validate({"a": 1}, spec), [])
        self.assertTrue(schema.validate({"a": "1"}, spec))

    def test_load_and_check(self):
        with self.assertRaises(ValueError):
            schema.load("no-such-record")
        with self.assertRaises(ValueError):
            schema.load("../AGENTS")
        with self.assertRaises(ValueError):
            schema.check({}, "status")
        self.assertEqual(schema.check(EXAMPLES["status"], "status"), EXAMPLES["status"])


class RecordSchemaTest(unittest.TestCase):
    def test_every_record_kind_has_a_schema_and_an_example(self):
        self.assertEqual(sorted(KINDS), schema.names())
        self.assertEqual(sorted(KINDS), sorted(EXAMPLES))

    def test_valid_examples_pass(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(schema.validate(EXAMPLES[kind], schema.load(kind)), [])

    def test_every_schema_is_strict(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertIs(schema.load(kind).get("additionalProperties"), False)

    def test_missing_required_field_fails(self):
        for kind in KINDS:
            for key in EXAMPLES[kind]:
                with self.subTest(kind=kind, key=key):
                    record = copy.deepcopy(EXAMPLES[kind])
                    del record[key]
                    errors = schema.validate(record, schema.load(kind))
                    self.assertTrue(any("missing required property %r" % key in e for e in errors), errors)

    def test_wrong_type_fails(self):
        for kind in KINDS:
            for key, value in EXAMPLES[kind].items():
                with self.subTest(kind=kind, key=key):
                    record = copy.deepcopy(EXAMPLES[kind])
                    record[key] = 7 if isinstance(value, (str, list, dict, bool)) else "seven"
                    errors = schema.validate(record, schema.load(kind))
                    self.assertTrue(any(("$.%s:" % key) in e for e in errors), errors)

    def test_extra_property_fails(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                record = copy.deepcopy(EXAMPLES[kind])
                record["text"] = "should not be here"
                errors = schema.validate(record, schema.load(kind))
                self.assertTrue(any("unexpected property 'text'" in e for e in errors), errors)

    def test_nested_objects_are_strict(self):
        record = copy.deepcopy(EXAMPLES["summary"])
        record["habits"]["rank"] = 1
        self.assertTrue(schema.validate(record, schema.load("summary")))
        record = copy.deepcopy(EXAMPLES["manifest"])
        record["roster"][0]["notes"] = "x"
        self.assertTrue(schema.validate(record, schema.load("manifest")))

    def test_enums_and_ranges(self):
        cases = [("episode", "sensitivity", "private"), ("episode", "activity", "napping"),
                 ("episode", "started", "2026-11-28 10:00"), ("episode", "ordinal", 0),
                 ("trend", "confidence", 1.5), ("trend", "status", "open"), ("fact", "subject_type", "planet"),
                 ("audit", "event", "vault.destroy"), ("summary", "period", "2026-W48"),
                 ("status", "periods", ["November"]), ("coverage", "schema_version", 2)]
        for kind, key, value in cases:
            with self.subTest(kind=kind, key=key):
                record = copy.deepcopy(EXAMPLES[kind])
                record[key] = value
                self.assertTrue(schema.validate(record, schema.load(kind)))

    def test_reader_scopes_is_a_list_of_names(self):
        for scopes, ok in ((["all"], True), (["platform", "web"], True), ("all", False), ([1], False),
                           ([""], False), (None, False)):
            with self.subTest(scopes=scopes):
                record = copy.deepcopy(EXAMPLES["readers"])
                record["readers"][0]["scopes"] = scopes
                self.assertEqual(schema.validate(record, schema.load("readers")) == [], ok)
        # The earlier `scope` key is not part of the format any more (readers.load converts it).
        record = copy.deepcopy(EXAMPLES["readers"])
        record["readers"][0]["scope"] = "all"
        self.assertTrue(schema.validate(record, schema.load("readers")))

    def test_scope_keys_and_holder_lists(self):
        for kind, path, value in (("scopes", ("scopes", 0, "generation"), 0),
                                  ("scopes", ("scopes", 0, "public_key"), "AGE-SECRET-KEY-1ABC"),
                                  ("scopes", ("scopes", 1, "retired"), "yesterday"),
                                  ("holders", ("holders", 0, "reader"), "Rae@Example.com"),
                                  ("holders", ("mac",), "abc"), ("holders", ("generation",), "2")):
            with self.subTest(kind=kind, path=path):
                record = copy.deepcopy(EXAMPLES[kind])
                self.assertEqual(schema.validate(record, schema.load(kind)), [])
                node = record
                for step in path[:-1]:
                    node = node[step]
                node[path[-1]] = value
                self.assertTrue(schema.validate(record, schema.load(kind)))
        # `readers_changes` is a legacy field: a manifest that still carries it stays valid, and it is ignored.
        manifest = copy.deepcopy(EXAMPLES["manifest"])
        for value, ok in (("notify", True), ("confirm", True), ("ask", False)):
            manifest["policy"]["readers_changes"] = value
            self.assertEqual(schema.validate(manifest, schema.load("manifest")) == [], ok)

    def test_verified_edit_share_may_be_null_or_a_share(self):
        record = copy.deepcopy(EXAMPLES["summary"])
        record["habits"]["verified_edit_share"] = 0.4
        self.assertEqual(schema.validate(record, schema.load("summary")), [])
        record["habits"]["verified_edit_share"] = 1.4
        self.assertTrue(schema.validate(record, schema.load("summary")))


if __name__ == "__main__":
    unittest.main()
