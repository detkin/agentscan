"""update check / apply against throwaway repositories. AGENTSCAN_REPO points the command at them,
so the real checkout is never fetched, pulled or modified."""

import json
import os
import subprocess
from unittest import mock

from tests.helpers import TempHomeCase
from tests.vault_support import needs_git

from commands import update

GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.com", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_SYSTEM": os.devnull}


@needs_git
class UpdateCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self._git_env = {k: os.environ.get(k) for k in list(GIT_ENV) + ["AGENTSCAN_REPO"]}
        os.environ.update(GIT_ENV)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.upstream = os.path.join(self.tmp, "upstream-work")
        self.repo = os.path.join(self.tmp, "tool")
        self.git(self.tmp, "init", "--quiet", "--bare", "--initial-branch=main", self.origin)
        self.git(self.tmp, "init", "--quiet", "--initial-branch=main", self.upstream)
        self.git(self.upstream, "remote", "add", "origin", self.origin)
        self.commit(self.upstream, "README.md", "one\n", "chore: first")
        self.git(self.upstream, "push", "--quiet", "origin", "main")
        self.git(self.tmp, "clone", "--quiet", self.origin, self.repo)
        os.environ["AGENTSCAN_REPO"] = self.repo
        self.real_head = self.real("rev-parse", "HEAD")

    def tearDown(self):
        self.assertEqual(self.real("rev-parse", "HEAD"), self.real_head, "the real checkout moved")
        for k, v in self._git_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def real(self, *args):
        done = subprocess.run(["git", "-C", update.HERE_REPO] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True)
        return done.stdout.strip()

    def git(self, cwd, *args):
        done = subprocess.run(["git", "-C", cwd] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def commit(self, cwd, name, text, message):
        with open(os.path.join(cwd, name), "w", encoding="utf-8") as handle:
            handle.write(text)
        self.git(cwd, "add", name)
        self.git(cwd, "commit", "--quiet", "-m", message)
        return self.git(cwd, "rev-parse", "HEAD")

    def publish(self, message="feat: second", name="NEW.md"):
        head = self.commit(self.upstream, name, message + "\n", message)
        self.git(self.upstream, "push", "--quiet", "origin", "main")
        return head

    def check(self):
        code, out, err = self.cli("update", "check", "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)


class CheckTest(UpdateCase):
    def test_up_to_date(self):
        import agentscan
        doc = self.check()
        self.assertEqual(doc["state"], "up_to_date")
        self.assertEqual(doc["version"], agentscan.VERSION)
        self.assertEqual(doc["repo"], self.repo)
        self.assertEqual(doc["branch"], "main")
        self.assertEqual(doc["commit"], self.git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(doc["commit_short"], doc["commit"][:7])
        self.assertTrue(doc["clean"])
        self.assertTrue(doc["fetched"])
        self.assertEqual((doc["behind"], doc["ahead"], doc["incoming"]), (0, 0, []))
        self.assertFalse(doc["can_apply"])

    def test_behind_by_one_commit(self):
        head = self.publish("feat: add the thing")
        doc = self.check()
        self.assertEqual((doc["state"], doc["behind"], doc["ahead"]), ("behind", 1, 0))
        self.assertEqual([c["subject"] for c in doc["incoming"]], ["feat: add the thing"])
        self.assertEqual(doc["incoming"][0]["commit"], head[:len(doc["incoming"][0]["commit"])])
        self.assertTrue(doc["can_apply"])
        self.assertNotEqual(self.git(self.repo, "rev-parse", "HEAD"), head, "check must not move the checkout")
        code, out, _err = self.cli("update", "check")
        self.assertEqual(code, 0)
        self.assertIn("feat: add the thing", out)

    def test_dirty_tree(self):
        with open(os.path.join(self.repo, "README.md"), "a", encoding="utf-8") as handle:
            handle.write("local edit\n")
        doc = self.check()
        self.assertFalse(doc["clean"])
        self.assertEqual(doc["changed_files"], ["README.md"])
        self.assertEqual(doc["state"], "up_to_date")
        self.publish()
        doc = self.check()
        self.assertEqual(doc["state"], "behind")
        self.assertFalse(doc["can_apply"])
        self.assertIn("uncommitted", doc["explain"])

    def test_untracked_files_do_not_make_the_tree_dirty(self):
        with open(os.path.join(self.repo, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        doc = self.check()
        self.assertTrue(doc["clean"])
        self.assertEqual(doc["untracked"], 1)

    def test_no_remote(self):
        self.git(self.repo, "remote", "remove", "origin")
        doc = self.check()
        self.assertEqual(doc["state"], "no_remote")
        self.assertIsNone(doc["remote"])
        self.assertFalse(doc["can_apply"])
        code, _out, err = self.cli("update", "apply")
        self.assertEqual(code, 1)
        self.assertIn("no `origin` remote", err)

    def test_offline_is_a_state_not_a_stack_trace(self):
        self.publish()
        self.git(self.repo, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        code, out, err = self.cli("update", "check", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("Traceback", err)
        doc = json.loads(out)
        self.assertEqual(doc["state"], "offline")
        self.assertFalse(doc["fetched"])
        self.assertTrue(doc["fetch_error"])
        self.assertFalse(doc["can_apply"])
        code, _out, err = self.cli("update", "apply")
        self.assertEqual(code, 1)
        self.assertIn("could not reach origin", err)

    def test_ahead_and_diverged(self):
        self.commit(self.repo, "LOCAL.md", "mine\n", "feat: local")
        self.assertEqual(self.check()["state"], "ahead")
        self.publish()
        doc = self.check()
        self.assertEqual((doc["state"], doc["ahead"], doc["behind"]), ("diverged", 1, 1))
        code, _out, err = self.cli("update", "apply")
        self.assertEqual(code, 1)
        self.assertIn("fast-forward is not possible", err)

    def test_not_a_git_checkout(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        os.environ["AGENTSCAN_REPO"] = plain
        doc = self.check()
        self.assertEqual(doc["state"], "not_a_git_checkout")
        self.assertIsNone(doc["commit"])


class ApplyTest(UpdateCase):
    def apply(self, doctor=None):
        doctor = doctor or {"ran": True, "ok": True, "checks": [{"check": "python", "status": "ok", "detail": "3"}]}
        with mock.patch.object(update, "run_doctor", return_value=doctor) as ran:
            code, out, err = self.cli("update", "apply", "--json")
        return code, (json.loads(out) if out.strip() else None), err, ran

    def test_fast_forwards_when_clean_then_runs_doctor(self):
        head = self.publish("feat: second")
        code, doc, err, ran = self.apply()
        self.assertEqual(code, 0, err)
        self.assertTrue(doc["updated"])
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(doc["to"], head[:7])
        self.assertNotEqual(doc["from"], doc["to"])
        self.assertEqual([c["subject"] for c in doc["commits"]], ["feat: second"])
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "NEW.md")))
        ran.assert_called_once_with(self.repo)
        self.assertTrue(doc["doctor"]["ok"])
        self.assertEqual(self.check()["state"], "up_to_date")

    def test_refuses_when_dirty(self):
        self.publish()
        before = self.git(self.repo, "rev-parse", "HEAD")
        with open(os.path.join(self.repo, "README.md"), "a", encoding="utf-8") as handle:
            handle.write("local edit\n")
        code, doc, err, ran = self.apply()
        self.assertEqual(code, 1)
        self.assertIsNone(doc)
        self.assertIn("uncommitted changes", err)
        self.assertIn("README.md", err)
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        with open(os.path.join(self.repo, "README.md"), encoding="utf-8") as handle:
            self.assertIn("local edit", handle.read())
        ran.assert_not_called()

    def test_up_to_date_pulls_nothing_and_still_runs_doctor(self):
        code, doc, _err, ran = self.apply()
        self.assertEqual(code, 0)
        self.assertFalse(doc["updated"])
        self.assertEqual(doc["from"], doc["to"])
        ran.assert_called_once_with(self.repo)

    def test_failed_doctor_gives_exit_1_with_full_json(self):
        self.publish()
        code, doc, _err, _ran = self.apply({"ran": True, "ok": False,
                                            "checks": [{"check": "vault", "status": "fail", "detail": "x"}]})
        self.assertEqual(code, 1)
        self.assertTrue(doc["updated"])
        self.assertFalse(doc["doctor"]["ok"])

    def test_doctor_note_when_the_checkout_has_no_cli(self):
        self.publish()
        code, out, err = self.cli("update", "apply", "--json")
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertFalse(doc["doctor"]["ran"])
        self.assertIn("scripts/agentscan.py", doc["doctor"]["detail"])

    def test_never_touches_the_data_root(self):
        self.publish()
        self.apply()
        self.check()
        self.assertFalse(os.path.exists(self.data))
