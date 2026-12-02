"""The privacy gate. Each test plants exactly one violation in otherwise clean shared output."""

import json
import unittest

from tests import test_share as support

import jsonio
import paths
import share
import validate

# Assembled from pieces so no secret-shaped literal sits in the repository.
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
GITHUB_TOKEN = "gh" + "p_" + "a1B2c3D4e5" * 3
API_KEY_ASSIGNMENT = "API_" + "KEY=" + "abc123def456"
URL_WITH_PASSWORD = "https://" + "deploy" + ":" + "hunter2x" + "@" + "git.example.com/repo.git"
EPISODES = "episodes/2026-11.jsonl"
SUMMARY = "summaries/2026-11.json"


class GateCase(support.ShareCase):
    def setUp(self):
        support.ShareCase.setUp(self)
        self.set_identity(None, support.EMAIL, "Ann Lee", "platform")
        support.write_local()
        share.build()

    def edit_episode(self, index=0, rel=EPISODES, **changes):
        rows = support.shared(rel)
        rows[index].update(changes)
        jsonio.write_jsonl(share.shared_path(rel), rows)

    def edit_json(self, rel, change):
        doc = support.shared(rel)
        change(doc)
        jsonio.write_json(share.shared_path(rel), doc)

    def rules(self):
        return sorted(set(f["rule"] for f in validate.run()))

    def only(self, rule, file=None, line=None):
        """Assert exactly one finding, with this rule, and return it."""
        findings = validate.run()
        self.assertEqual([f["rule"] for f in findings], [rule], findings)
        self.assertEqual(sorted(findings[0]), ["excerpt", "file", "line", "rule"])
        if file:
            self.assertEqual(findings[0]["file"], file)
        if line:
            self.assertEqual(findings[0]["line"], line)
        return findings[0]

    def assert_masked(self, finding, secret):
        self.assertEqual(finding["excerpt"], secret[:4] + "\u2026")
        self.assertNotIn(secret, json.dumps(finding, ensure_ascii=False))


class CleanOutputTest(GateCase):
    def test_clean_build_passes(self):
        findings, files = validate.check()
        self.assertEqual(findings, [])
        self.assertEqual(len(files), 8)

    def test_timestamps_hashes_dates_and_ordinary_names_do_not_fire(self):
        self.edit_episode(
            objective="Rotate tokens for the 2026-11-28 release at 10:00:00Z",
            summary="Compared sha 9f86d081884c7d659a2feac0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 and "
                    "commit 0123456789abcdef0123456789abcdef01234567; see docs/home/index.md and the "
                    "api key rotation runbook. Ratio 3:1, ISO date 2026-11-28T10:00:00.123Z, v1.2.3.",
            skills=["task-breakdown-and-review", "risk-assessment-checklist", "desk-research-long-form"],
            models=["model-a-2026-11-01"], mcp_servers=["issue-tracker"],
            work_mix={"edit:code": 3, "sub:bash:test": 1})
        self.edit_json(SUMMARY, lambda d: d["narrative"]["patterns"].append(
            {"name": "Token budget", "evidence": "Keeps tokens low: 12000 tokens per episode; password resets "
                                                 "handled in the auth module."}))
        self.assertEqual(validate.run(), [])

    def test_project_names_pass_when_both_switches_are_on(self):
        self.run_json("config", "set", "--share-projects", "on")
        self.path_vault(policy_share_projects=True)
        share.build()
        self.assertEqual(support.shared(EPISODES)[0]["project"], "billing-api")
        self.assertEqual(validate.run(), [])


class RuleTest(GateCase):
    def test_schema_failure(self):
        self.edit_episode(index=1, tool_calls="many")
        finding = self.only("schema", EPISODES, 2)
        self.assertIn("tool_calls", finding["excerpt"])
        self.assertNotIn("many", finding["excerpt"])

    def test_schema_failure_in_a_json_document_and_unknown_keys_are_masked(self):
        self.edit_json(SUMMARY, lambda d: d.update({"customer-acme-notes": 1}))
        finding = self.only("schema", SUMMARY)
        self.assertIn("cust\u2026", finding["excerpt"])
        self.assertNotIn("acme", finding["excerpt"])

    def test_broken_json_and_stray_files(self):
        with open(share.shared_path(EPISODES), "a") as handle:
            handle.write("{not json\n")
        self.only("schema", EPISODES, 3)
        share.build()
        with open(paths.shared_dir("notes.txt"), "w") as handle:
            handle.write("hello\n")
        self.only("unexpected-file", "notes.txt")

    def test_sensitive_by_local_cross_check(self):
        # The shared copy still says ok; the local record has since been marked sensitive.
        rows = [dict(r, sensitivity="sensitive") if r["id"] == support.T3 + ":1" else r
                for r in support.DEFAULT_EPISODES]
        jsonio.write_jsonl(paths.episodes_file(), rows)
        self.assertEqual(support.shared(EPISODES)[1]["sensitivity"], "ok")
        finding = self.only("sensitive-episode", EPISODES, 2)
        self.assertEqual(finding["excerpt"], support.T3 + ":1")

    def test_unreadable_local_episodes_treats_every_shared_episode_as_sensitive(self):
        with open(paths.episodes_file(), "w") as handle:
            handle.write("{broken\n")
        self.assertEqual(self.rules(), ["sensitive-episode"])
        self.assertEqual(len(validate.run()), 3)

    def test_sensitivity_value_not_ok(self):
        self.edit_episode(sensitivity="sensitive")
        self.only("sensitivity", EPISODES, 1)
        self.edit_episode(sensitivity="maybe")
        self.assertEqual(self.rules(), ["schema", "sensitivity"])

    def test_a_line_separator_inside_a_string_is_not_a_line_boundary(self):
        # U+2028, U+2029 and U+0085 are written raw; they must neither break the record nor shift
        # the line number of a finding in a later record.
        self.edit_episode(0, objective="one\u2028two\u2029three\x85four\x0cfive")
        self.assertEqual(validate.run(), [])
        self.edit_episode(1, sensitivity="sensitive")
        self.only("sensitivity", EPISODES, 2)

    def test_each_local_only_key(self):
        for key, value in (("session_id", "native-1"), ("first_prompt", 1), ("last_prompt", 4),
                           ("text", "please fix it")):
            share.build()
            self.edit_episode(**{key: value})
            found = [f for f in validate.run() if f["rule"] == "local-only-key"]
            self.assertEqual([(f["file"], f["line"], f["excerpt"]) for f in found], [(EPISODES, 1, key)], key)
            self.assertNotIn("please fix it", json.dumps(validate.run()))

    def test_local_only_key_nested_in_a_summary(self):
        self.edit_json(SUMMARY, lambda d: d["narrative"]["workflows"][0].update({"text": "raw prompt"}))
        self.assertEqual(self.rules(), ["local-only-key", "schema"])

    def test_aws_style_key(self):
        self.edit_episode(summary="Used %s to list buckets." % AWS_KEY)
        self.assert_masked(self.only("secret:aws-access-key-id", EPISODES, 1), AWS_KEY)

    def test_github_style_token(self):
        self.edit_json(SUMMARY, lambda d: d["narrative"]["patterns"][0].update(
            {"evidence": "Pushed with %s." % GITHUB_TOKEN}))
        finding = self.only("secret:github-token", SUMMARY)
        self.assert_masked(finding, GITHUB_TOKEN)
        with open(share.shared_path(SUMMARY)) as handle:
            self.assertIn(GITHUB_TOKEN, handle.read().splitlines()[finding["line"] - 1])

    def test_generic_api_key_assignment(self):
        self.edit_episode(objective="Set %s in the env file" % API_KEY_ASSIGNMENT)
        finding = self.only("secret:secret-assignment-env", EPISODES, 1)
        self.assertEqual(finding["excerpt"], "API_\u2026")
        self.assertNotIn("abc123", json.dumps(finding))

    def test_foreign_email(self):
        self.edit_episode(summary="Asked bo.kim@example.com to review.")
        self.assert_masked(self.only("email", EPISODES, 1), "bo.kim@example.com")

    def test_own_email(self):
        self.edit_json("inventory.json", lambda d: d["agents"].append(support.EMAIL))
        self.assert_masked(self.only("email", "inventory.json"), support.EMAIL)

    def test_users_path(self):
        self.edit_episode(summary="Edited /Users/ann/work/app/main.py.")
        self.assert_masked(self.only("absolute-path", EPISODES, 1), "/Users/ann/work/app/main.py.")

    def test_home_path(self):
        self.edit_episode(rel="episodes/2026-10.jsonl", objective="Clean up /home/ann/tmp")
        self.assert_masked(self.only("absolute-path", "episodes/2026-10.jsonl", 1), "/home/ann/tmp")

    def test_windows_path(self):
        self.edit_episode(summary="Opened C:\\work\\app\\main.py in the editor.")
        self.assert_masked(self.only("absolute-path", EPISODES, 1), "C:\\work\\app\\main.py")

    def test_url_with_credentials(self):
        self.edit_episode(summary="Cloned %s for the fix." % URL_WITH_PASSWORD)
        finding = self.only("url-credentials", EPISODES, 1)
        self.assertEqual(finding["excerpt"], "http\u2026")
        self.assertNotIn("hunter2x", json.dumps(finding))

    def test_project_with_sharing_off(self):
        self.edit_episode(project="billing-api")
        self.assert_masked(self.only("project", EPISODES, 1), "billing-api")

    def test_ticket_with_sharing_off(self):
        self.edit_episode(index=1, ticket="ENG-1234")
        self.assert_masked(self.only("ticket", EPISODES, 2), "ENG-1234")

    def test_project_blocked_when_only_one_switch_is_on(self):
        self.run_json("config", "set", "--share-projects", "on")
        self.path_vault()
        self.edit_episode(project="billing-api")
        self.only("project", EPISODES, 1)

    def test_secret_in_a_coverage_line_and_as_a_dictionary_key(self):
        self.edit_episode(rel="coverage/2026-11.jsonl", source="tool " + AWS_KEY)
        self.only("secret:aws-access-key-id", "coverage/2026-11.jsonl", 1)
        share.build()
        self.edit_json("inventory.json", lambda d: d["skills"].update({"bo.kim@example.com": []}))
        self.only("email", "inventory.json")


class ValidateCliTest(GateCase):
    def test_exit_0_with_a_file_count(self):
        code, out, err = self.cli("validate", "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"ok": True, "files_checked": 8, "findings": []})
        code, out, _ = self.cli("validate")
        self.assertEqual(code, 0)
        self.assertIn("8 file(s) checked", out)

    def test_exit_2_with_masked_findings(self):
        self.edit_episode(summary="Used %s here." % AWS_KEY, project="billing-api")
        code, out, _ = self.cli("validate", "--json")
        self.assertEqual(code, 2)
        doc = json.loads(out)
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["files_checked"], 8)
        self.assertEqual(sorted((f["file"], f["line"], f["rule"], f["excerpt"]) for f in doc["findings"]),
                         [(EPISODES, 1, "project", "bill\u2026"),
                          (EPISODES, 1, "secret:aws-access-key-id", "AKIA\u2026")])
        code, plain, _ = self.cli("validate")
        self.assertEqual(code, 2)
        for text in (out, plain):
            self.assertNotIn(AWS_KEY, text)
            self.assertNotIn("billing-api", text)
        self.assertIn("episodes/2026-11.jsonl:1  project  bill\u2026", plain)

    def test_exit_1_when_nothing_was_built(self):
        for rel in share.shared_files():
            share._remove(rel)
        code, out, err = self.cli("validate", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("share build", err)


if __name__ == "__main__":
    unittest.main()
