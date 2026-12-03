import json
import os
import stat
import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import EXAMPLES, as_home, bare_repo, needs_age, needs_git, remote_files, remote_git

import agentscan
import audit
import config
import agecrypt
import jsonio
import readers
import schema
import store
from vault import layout, open_vault

EPISODES = (jsonio.canonical_json(EXAMPLES["episode"]) + "\n").encode("utf-8")


class CliCase(TempHomeCase):
    def run_json(self, *argv, **kwargs):
        """Run a command with --json, assert success, return the parsed document."""
        code, out, err = self.cli(*(argv + ("--json",)), **kwargs)
        self.assertEqual(code, 0, "%s failed: %s" % (" ".join(argv), err))
        return json.loads(out)

    def set_identity(self, home, email, name, *teams):
        argv = ["config", "set", "--email", email, "--name", name, "--role", "engineer"]
        if teams:
            argv += ["--team"] + list(teams)
        return self.run_json(*argv, home=home)


class ConfigCliTest(CliCase):
    def test_show_and_set(self):
        shown = self.run_json("config", "show")
        self.assertEqual(shown["identity"]["email"], "")
        self.assertEqual(shown["person"], "")
        # The salt stays in the file and is not printed: output gets pasted into issues and chats.
        self.assertNotIn("salt", shown)
        salt = jsonio.read_json(os.path.join(self.data, "config.json"))["salt"]
        self.assertRegex(salt, "^[0-9a-f]{32}$")
        doc = self.set_identity(None, "Ann.Lee@example.com", "Ann Lee", "platform", "web")
        self.assertEqual(doc["identity"], {"email": "ann.lee@example.com", "name": "Ann Lee", "role": "engineer",
                                           "teams": ["platform", "web"]})
        self.assertEqual(doc["person"], "ann-lee-example-com")
        self.assertNotIn("salt", doc)
        self.assertEqual(jsonio.read_json(os.path.join(self.data, "config.json"))["salt"], salt)
        self.assertTrue(self.run_json("config", "set", "--share-projects", "on")["share"]["projects"])
        again = self.run_json("config", "show")
        self.assertEqual(again["identity"]["teams"], ["platform", "web"])
        self.assertEqual(sorted(k for k in again if k not in ("person", "path", "team_renames")),
                         ["auto", "identity", "pinned_scopes", "readers_changes", "seen_scopes", "share", "vault",
                          "version"])
        code, out, _ = self.cli("config", "show", "--json")
        self.assertNotIn(salt, out)
        self.assertEqual(again["auto"]["enabled"], False)       # automatic mode is opt-in
        code, out, _ = self.cli("config", "show")
        self.assertEqual(code, 0)
        self.assertIn("ann.lee@example.com", out)

    def test_handled_failures_exit_1_with_one_line(self):
        for argv in (["config", "set"], ["config", "set", "--email", "not-an-email"], ["vault", "status"],
                     ["readers", "list"], ["readers", "confirm"],
                     ["vault", "init", "--type", "path", "--url", os.path.join(self.tmp, "v"), "--org", "Example"],
                     ["readers", "add", "--name", "R", "--email", "r@example.com", "--key", "age1" + "q" * 58,
                      "--scope", "all"]):
            code, out, err = self.cli(*argv)
            self.assertEqual(code, 1, argv)
            self.assertEqual(out, "")
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertTrue(err.startswith("agentscan: "))

    def test_a_usage_error_exits_1_never_2(self):
        # 2 is reserved for a privacy or validation block; a mistyped command must not look like one.
        for argv in (["stats"], ["no-such-command"], ["config", "set", "--no-such-flag"],
                     ["vault", "init", "--type", "hosted", "--url", "x"], ["query", "nothing"]):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""), argv)
            self.assertIn("usage:", err)
            self.assertIn("error:", err)
        self.assertEqual(self.cli("--version"), (0, agentscan.VERSION + "\n", ""))
        self.assertEqual(self.cli("--help")[0], 0)

    def test_errors_module_is_the_one_home_of_the_exceptions(self):
        import errors  # noqa: PLC0415
        import sys  # noqa: PLC0415
        self.assertIs(agentscan.UserError, errors.UserError)
        self.assertIs(agentscan.Blocked, errors.Blocked)
        self.assertEqual(agentscan.VERSION, errors.VERSION)
        self.assertEqual((errors.UserError.__module__, errors.Blocked.__module__), ("errors", "errors"))
        self.assertIs(sys.modules["agentscan"], agentscan)

    def test_run_as_a_script_the_cli_catches_what_command_modules_raise(self):
        # As a script agentscan.py is `__main__`. A command module that does `import agentscan` must
        # get that running module, and a UserError or Blocked raised anywhere must reach main().
        import subprocess  # noqa: PLC0415
        import sys  # noqa: PLC0415
        script = os.path.join(os.path.dirname(os.path.abspath(agentscan.__file__)), "agentscan.py")
        proc = subprocess.run([sys.executable, script, "config", "set"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)
        self.assertEqual((proc.returncode, proc.stdout), (1, b""))
        self.assertEqual(proc.stderr.decode("utf-8").strip().splitlines()[-1][:27], "agentscan: nothing to set; ")
        self.assertNotIn(b"Traceback", proc.stderr)
        check = ("import sys; sys.path.insert(0, %r); import runpy\n"
                 "try:\n    runpy.run_path(%r, run_name='__main__')\nexcept SystemExit:\n    pass\n"
                 "import agentscan, errors\n"
                 "assert agentscan.UserError is errors.UserError and agentscan.Blocked is errors.Blocked\n"
                 % (os.path.dirname(script), script))
        proc = subprocess.run([sys.executable, "-c", check, "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8"))

    def test_doctor_on_a_fresh_data_root(self):
        report = self.run_json("doctor")
        by_name = dict((c["check"], c) for c in report["checks"])
        self.assertEqual(by_name["identity"]["status"], "warn")
        self.assertEqual(by_name["vault"]["status"], "warn")
        self.assertEqual(by_name["layers"]["status"], "ok")
        self.assertEqual(by_name["python"]["status"], "ok")
        self.assertIn("binary:age", by_name)
        self.assertIn("binary:git", by_name)


class PathVaultCliTest(CliCase):
    def test_single_person_path_vault(self):
        url = os.path.join(self.tmp, "vault")
        self.set_identity(None, "ann.lee@example.com", "Ann Lee", "platform")
        code, _, err = self.cli("vault", "init", "--type", "path", "--url", url)
        self.assertEqual(code, 1)
        self.assertIn("--org", err)
        made = self.run_json("vault", "init", "--type", "path", "--url", url, "--org", "Example Org")
        self.assertTrue(made["created"])
        self.assertEqual(made["written"], ["agentscan.json", "readers.json", layout.audit(jsonio.now_iso()[:7])])
        self.assertFalse(os.path.exists(os.path.join(url, ".github")))
        self.assertFalse(os.path.exists(os.path.join(url, ".gitattributes")))
        for name, kind in (("agentscan.json", "manifest"), ("readers.json", "readers")):
            schema.check(jsonio.read_json(os.path.join(url, name)), kind)
        again = self.run_json("vault", "init", "--type", "path", "--url", url, "--org", "Example Org")
        self.assertFalse(again["created"])
        self.assertEqual(again["written"], [])

        status = self.run_json("vault", "status")
        self.assertEqual(status["org"], "Example Org")
        self.assertEqual([r["email"] for r in status["roster"]], ["ann.lee@example.com"])
        self.assertTrue(status["pin_matches"])
        self.assertEqual(status["published"], [])
        self.assertEqual(status["not_published"], ["ann-lee-example-com"])

        cfg = config.load()
        vault = open_vault(cfg)
        store.write_person_file(vault, cfg, layout.rel_episodes("2026-11"), EPISODES)
        store.write_status(vault, cfg, ["2026-11"])
        status = self.run_json("vault", "status")
        self.assertEqual([p["person"] for p in status["published"]], ["ann-lee-example-com"])
        self.assertEqual(status["published"][0]["periods"], ["2026-11"])
        self.assertEqual(status["not_published"], [])
        self.assertTrue(self.run_json("doctor")["ok"])

    def test_policy_show_and_set(self):
        url = os.path.join(self.tmp, "vault")
        self.set_identity(None, "ann.lee@example.com", "Ann Lee", "platform")
        code, _, err = self.cli("vault", "policy")
        self.assertEqual(code, 1)                                   # no vault configured yet
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.run_json("vault", "init", "--type", "path", "--url", url, "--org", "Example Org")
        manifest_path = os.path.join(url, "agentscan.json")
        before = jsonio.read_json(manifest_path)
        month = jsonio.now_iso()[:7]

        shown = self.run_json("vault", "policy")
        self.assertEqual(shown, {"org": "Example Org", "policy": {"share_projects": False}, "changed": False,
                                 "readers_changes": "notify",        # the default; the manifest does not say
                                 "written": [], "your_share_projects": False, "projects_shared": False})
        self.assertEqual(jsonio.read_json(manifest_path), before)
        self.assertEqual(self.run_json("vault", "policy", "--share-projects", "off")["changed"], False)
        self.assertEqual([e["event"] for e in audit.read(open_vault(config.load()), month)], ["vault.init"])

        turned_on = self.run_json("vault", "policy", "--share-projects", "on")
        self.assertEqual((turned_on["policy"], turned_on["changed"], turned_on["projects_shared"]),
                         ({"share_projects": True}, True, False))
        self.assertEqual(turned_on["written"], ["agentscan.json", layout.audit(month)])
        after = schema.check(jsonio.read_json(manifest_path), "manifest")
        self.assertEqual(after, dict(before, policy={"share_projects": True}))      # nothing else changed
        events = audit.read(open_vault(config.load()), month)
        for event in events:
            schema.check(event, "audit")
        self.assertEqual([(e["event"], e["target"], e["actor"], e["data"]) for e in events[1:]],
                         [("vault.policy", "Example Org", "ann.lee@example.com", {"share_projects": True})])
        self.assertEqual(self.run_json("vault", "status")["policy"], {"share_projects": True})

        # Setting it to what it already is writes nothing and adds no audit line.
        again = self.run_json("vault", "policy", "--share-projects", "ON")
        self.assertEqual((again["changed"], again["written"]), (False, []))
        self.assertEqual(len(audit.read(open_vault(config.load()), month)), 2)

        # The person's own switch is the other half.
        self.run_json("config", "set", "--share-projects", "on")
        both = self.run_json("vault", "policy")
        self.assertEqual((both["your_share_projects"], both["projects_shared"]), (True, True))
        code, out, _ = self.cli("vault", "policy")
        self.assertEqual(code, 0)
        self.assertIn("share project and ticket names: on", out)
        self.assertIn("both must be on", out)
        turned_off = self.run_json("vault", "policy", "--share-projects", "off")
        self.assertEqual((turned_off["policy"], turned_off["changed"], turned_off["projects_shared"]),
                         ({"share_projects": False}, True, False))
        self.assertEqual([e["data"] for e in audit.read(open_vault(config.load()), month)[1:]],
                         [{"share_projects": True}, {"share_projects": False}])

        code, out, err = self.cli("vault", "policy", "--share-projects", "maybe", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("on or off", err)
        self.assertEqual(jsonio.read_json(manifest_path)["policy"], {"share_projects": False})

    def test_readers_changes_policy_show_and_set(self):
        url = os.path.join(self.tmp, "vault")
        self.set_identity(None, "ann.lee@example.com", "Ann Lee", "platform")
        self.run_json("vault", "init", "--type", "path", "--url", url, "--org", "Example Org")
        manifest_path = os.path.join(url, "agentscan.json")
        self.assertEqual(self.run_json("vault", "status")["readers_changes"], "notify")
        self.assertFalse(self.run_json("vault", "policy", "--readers-changes", "notify")["changed"])   # the default
        self.assertNotIn("readers_changes", jsonio.read_json(manifest_path)["policy"])

        done = self.run_json("vault", "policy", "--readers-changes", "Confirm")
        self.assertEqual((done["readers_changes"], done["changed"]), ("confirm", True))
        self.assertEqual(jsonio.read_json(manifest_path)["policy"],
                         {"share_projects": False, "readers_changes": "confirm"})
        schema.check(jsonio.read_json(manifest_path), "manifest")
        self.assertEqual(config.load()["readers_changes"], "confirm")
        events = audit.read(open_vault(config.load()), jsonio.now_iso()[:7])
        self.assertEqual((events[-1]["event"], events[-1]["data"]), ("vault.policy", {"readers_changes": "confirm"}))
        code, out, _ = self.cli("vault", "policy")
        self.assertIn("confirm: each person's next publish waits", out)
        self.assertEqual(self.run_json("vault", "status")["readers_changes"], "confirm")

        # Both switches in one command are one audit line; the project switch is untouched otherwise.
        both = self.run_json("vault", "policy", "--readers-changes", "notify", "--share-projects", "on")
        self.assertEqual(both["policy"], {"share_projects": True, "readers_changes": "notify"})
        self.assertEqual(audit.read(open_vault(config.load()), jsonio.now_iso()[:7])[-1]["data"],
                         {"readers_changes": "notify", "share_projects": True})
        code, out, err = self.cli("vault", "policy", "--readers-changes", "ask")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("notify or confirm", err)

    def test_work_types_show_set_and_clear(self):
        """The vault can fix the work-type labels everyone uses, so a reader's groups line up."""
        self.set_identity(None, "ann.lee@example.com", "Ann Lee")
        vault = os.path.join(self.tmp, "vault")
        self.run_json("vault", "init", "--type", "path", "--url", vault, "--org", "Example Org")
        shown = self.run_json("vault", "work-types")
        self.assertEqual((shown["work_types"], shown["changed"], shown["other"]), ([], False, "Other"))
        self.assertEqual(self.run_json("vault", "status")["work_types"], [])
        self.assertEqual(self.run_json("batches")["work_types"], [])
        self.assertEqual(self.run_json("batches")["work_types_from"], "starter-list")

        done = self.run_json("vault", "work-types", "--set", "Feature work, Bug fixing ,Docs,  Other")
        self.assertEqual(done["work_types"], ["Feature work", "Bug fixing", "Docs"])   # "Other" is implied
        self.assertTrue(done["changed"])
        self.assertEqual(self.run_json("vault", "status")["work_types"], ["Feature work", "Bug fixing", "Docs"])
        batches = self.run_json("batches")
        self.assertEqual((batches["work_types"], batches["work_types_from"]),
                         (["Feature work", "Bug fixing", "Docs"], "vault"))
        with open(os.path.join(vault, "agentscan.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["policy"], {"share_projects": False,
                                              "work_types": ["Feature work", "Bug fixing", "Docs"]})
        schema.check(manifest, "manifest")
        month = os.listdir(os.path.join(vault, ".agentscan", "audit"))[0]
        with open(os.path.join(vault, ".agentscan", "audit", month), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual([(e["event"], e["data"]) for e in events][-1], ("vault.work_types", {"work_types": 3}))
        # Setting the same list again writes nothing; the policy switch is untouched by it.
        self.assertFalse(self.run_json("vault", "work-types", "--set", "Feature work,Bug fixing,Docs")["changed"])
        self.run_json("vault", "policy", "--share-projects", "on")
        self.assertEqual(self.run_json("vault", "work-types")["work_types"], ["Feature work", "Bug fixing", "Docs"])
        code, out, _ = self.cli("vault", "work-types")
        self.assertIn('plus "Other"', out)
        # Bad lists are handled failures that change nothing.
        for bad in ("A,a", "x" * 61, ",".join("t%d" % n for n in range(21))):
            code, _out, err = self.cli("vault", "work-types", "--set", bad)
            self.assertEqual(code, 1, bad)
        self.assertEqual(self.run_json("vault", "work-types")["work_types"], ["Feature work", "Bug fixing", "Docs"])
        # An empty list clears it; a manifest without the key is what every older vault has.
        cleared = self.run_json("vault", "work-types", "--set", "")
        self.assertEqual((cleared["work_types"], cleared["changed"]), ([], True))
        with open(os.path.join(vault, "agentscan.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["policy"], {"share_projects": True})

    def test_join_needs_an_initialized_vault(self):
        self.set_identity(None, "ann.lee@example.com", "Ann Lee")
        code, _, err = self.cli("vault", "join", "--type", "path", "--url", os.path.join(self.tmp, "empty"))
        self.assertEqual(code, 1)
        self.assertIn("vault init", err)
        self.assertEqual(config.load()["vault"], {})

    def test_doctor_flags_a_vault_inside_the_data_root(self):
        self.set_identity(None, "ann.lee@example.com", "Ann Lee")
        self.run_json("vault", "init", "--type", "path", "--url", os.path.join(self.data, "local", "vault"),
                      "--org", "Example Org")
        code, out, _ = self.cli("doctor", "--json")
        self.assertEqual(code, 1)
        by_name = dict((c["check"], c) for c in json.loads(out)["checks"])
        self.assertEqual(by_name["layers"]["status"], "fail")


@needs_git
@needs_age
class GitVaultCliTest(CliCase):
    def setUp(self):
        CliCase.setUp(self)
        self.remote = bare_repo(self.tmp)
        self.home_r = self.data
        self.home_b = os.path.join(self.tmp, "data-b")

    def git_args(self):
        return ["--type", "git", "--url", self.remote]

    def setup_reader_and_vault(self):
        self.set_identity(self.home_r, "rae@example.com", "Rae Diaz")
        key = self.run_json("readers", "keygen", home=self.home_r)
        self.run_json("vault", "init", "--org", "Example Org", *self.git_args(), home=self.home_r)
        self.run_json("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com",
                      "--key", key["public_key"], "--scope", "all", home=self.home_r)
        return key

    def test_end_to_end(self):
        # 1. The reader makes a key.
        self.set_identity(self.home_r, "rae@example.com", "Rae Diaz")
        key = self.run_json("readers", "keygen", home=self.home_r)
        self.assertTrue(key["created"])
        self.assertTrue(key["public_key"].startswith("age1"))
        self.assertEqual(key["path"], os.path.join(self.home_r, "keys", "reader.key"))
        self.assertEqual(stat.S_IMODE(os.stat(key["path"]).st_mode), 0o600)
        again = self.run_json("readers", "keygen", home=self.home_r)
        self.assertFalse(again["created"])
        self.assertEqual(again["public_key"], key["public_key"])
        code, out, _ = self.cli("readers", "keygen", home=self.home_r)
        self.assertEqual(out.strip(), key["public_key"])

        # 2. vault init on the empty remote.
        made = self.run_json("vault", "init", "--org", "Example Org", *self.git_args(), home=self.home_r)
        self.assertTrue(made["created"])
        self.assertEqual(remote_files(self.remote),
                         sorted([".agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7], ".gitattributes",
                                 ".github/CODEOWNERS", "agentscan.json", "readers.json"]))
        self.assertEqual(remote_git(self.remote, "show", "main:.gitattributes").strip(),
                         ".agentscan/audit/*.jsonl merge=union")
        owners = remote_git(self.remote, "show", "main:.github/CODEOWNERS")
        self.assertTrue(all(line.startswith("#") for line in owners.splitlines() if line.strip()))
        self.assertIn("/readers.json", owners)
        self.assertIn("/keys/", owners)
        self.assertIn("push ruleset", owners)
        self.assertNotIn("rae@example.com", owners)
        code, out, _ = self.cli("vault", "init", "--org", "Example Org", *self.git_args(), home=self.home_r)
        self.assertIn("Protect readers.json and keys/", out)

        # 3. readers add creates the `all` scope key. It is Rae's own change, so nothing asks her to confirm it.
        added = self.run_json("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com",
                              "--key", key["public_key"], "--scope", "all", home=self.home_r)
        self.assertEqual((added["granted"], added["created"]), (["all"], [{"scope": "all", "generation": 1}]))
        self.assertTrue(added["pin_matches"])
        self.assertEqual([(s["scope"], s["generation"], s["holders"]) for s in added["scopes"]],
                         [("all", 1, ["rae@example.com"])])
        self.assertEqual(sorted(f for f in remote_files(self.remote) if f.startswith("keys/")),
                         ["keys/all/1/holders.json", "keys/all/1/rae-example-com.age", "keys/scopes.json"])
        self.assertTrue(self.run_json("vault", "status", home=self.home_r)["pin_matches"])
        confirmed = self.run_json("readers", "confirm", home=self.home_r)
        self.assertTrue(confirmed["pin_matches"])
        self.assertFalse(confirmed["changed"])
        self.assertEqual(confirmed["pinned_scopes"], added["encrypt_to"])
        self.assertEqual([(e["scope"], e["generation"]) for e in confirmed["pinned_scopes"]], [("all", 1)])
        listed = self.run_json("readers", "list", home=self.home_r)
        self.assertEqual([(r["email"], r["scopes"]) for r in listed["readers"]], [("rae@example.com", ["all"])])
        self.assertTrue(listed["pin_matches"])
        self.assertEqual(listed["policy"], "notify")

        # 4. A second user joins.
        self.set_identity(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")
        joined = self.run_json("vault", "join", *self.git_args(), home=self.home_b)
        self.assertEqual(joined["org"], "Example Org")
        self.assertEqual(joined["readers_who_can_read_you"], ["rae@example.com"])
        self.assertEqual(joined["pinned_scopes"], confirmed["pinned_scopes"])
        self.assertEqual(joined["readers_changes"], "notify")
        manifest = json.loads(remote_git(self.remote, "show", "main:agentscan.json"))
        self.assertEqual([r["email"] for r in manifest["roster"]], ["bo.kim@example.com", "rae@example.com"])
        schema.check(manifest, "manifest")

        # 5. The second user writes an encrypted person file through the store and publishes it.
        with as_home(self.home_b):
            cfg_b = config.load()
            vault_b = open_vault(cfg_b)
            vault_b.sync()
            rel = store.write_person_file(vault_b, cfg_b, layout.rel_episodes("2026-11"), EPISODES)
            status_rel = store.write_status(vault_b, cfg_b, ["2026-11"])
            vault_b.commit("feat: publish 2026-11", [rel, status_rel])
        self.assertEqual(rel, "people/bo-kim-example-com/episodes/2026-11.jsonl.age")
        self.assertNotIn(b"CSV export", remote_git(self.remote, "show", "main:" + rel).encode("utf-8", "replace"))

        # 6. The reader pulls and decrypts it; a third key cannot.
        status = self.run_json("vault", "status", home=self.home_r)
        self.assertEqual([p["person"] for p in status["published"]], ["bo-kim-example-com"])
        self.assertEqual(status["not_published"], ["rae-example-com"])
        with as_home(self.home_r):
            vault_r = open_vault(config.load())
            vault_r.sync()
            self.assertEqual(store.read_decrypted(vault_r, rel), EPISODES)
            outsider = os.path.join(self.tmp, "outsider.key")
            agecrypt.keygen(outsider)
            with self.assertRaises(agecrypt.CryptError):
                store.read_decrypted(vault_r, rel, outsider)

        # The audit log names every change and nothing else.
        events = [json.loads(line) for line in remote_git(
            self.remote, "show", "main:.agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7]).splitlines()]
        self.assertEqual([(e["event"], e["actor"]) for e in events],
                         [("vault.init", "rae@example.com"), ("readers.add", "rae@example.com"),
                          ("vault.join", "bo.kim@example.com")])
        for home in (self.home_r, self.home_b):
            self.assertTrue(self.run_json("doctor", home=home)["ok"])

    def test_a_new_team_reader_does_not_stop_the_next_write_and_is_announced(self):
        self.setup_reader_and_vault()
        self.set_identity(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")
        self.run_json("vault", "join", *self.git_args(), home=self.home_b)

        other = agecrypt.keygen(os.path.join(self.tmp, "other.key"))
        added = self.run_json("readers", "add", "--name", "Sam Roe", "--email", "sam@example.com", "--key", other,
                              "--scope", "platform", home=self.home_r)
        self.assertEqual(added["created"], [{"scope": "platform", "generation": 1}])

        # Bo's team got its first key. The vault's policy is `notify`: nothing is blocked, and he is told.
        status = self.run_json("vault", "status", home=self.home_b)
        self.assertEqual((status["pin"], status["readers_changes"]), ("accepted", "notify"))
        self.assertEqual([(c["kind"], c["scope"]) for c in status["pin_changes"]], [("created", "platform")])
        doctor = self.run_json("doctor", home=self.home_b)
        self.assertEqual(dict((c["check"], c["status"]) for c in doctor["checks"])["readers-pin"], "warn")
        with as_home(self.home_b):
            cfg_b = config.load()
            vault_b = open_vault(cfg_b)
            vault_b.sync()
            rel = store.write_person_file(vault_b, cfg_b, layout.rel_episodes("2026-11"), EPISODES)
            self.assertEqual(store.read_decrypted(vault_b, rel, os.path.join(self.tmp, "other.key")), EPISODES)
        status = self.run_json("vault", "status", home=self.home_b)
        self.assertEqual(status["pin"], "match")
        self.assertEqual([(e["kind"], e.get("scope") or e.get("email")) for e in status["reader_changes"]],
                         [("created", "platform"), ("added", "sam@example.com")])
        self.assertIn("Rae Diaz <rae@example.com>", status["reader_changes"][0]["by"])
        self.assertEqual(status["reader_changes"][0]["by_source"], "git author")

        removed = self.run_json("readers", "remove", "--email", "sam@example.com", home=self.home_r)
        self.assertEqual([r["email"] for r in removed["readers"]], ["rae@example.com"])
        self.assertEqual([(r["scope"], r["from_generation"], r["generation"]) for r in removed["rotated"]],
                         [("platform", 1, 2)])
        code, _, err = self.cli("readers", "remove", "--email", "sam@example.com", home=self.home_r)
        self.assertEqual(code, 1)
        self.assertIn("no reader", err)
        subjects = remote_git(self.remote, "log", "--format=%s", "main").splitlines()
        self.assertEqual(subjects[0], "chore: readers.remove sam@example.com")

    def test_bad_reader_input_changes_nothing(self):
        self.setup_reader_and_vault()
        before = remote_git(self.remote, "rev-parse", "main")
        for key, scope in (("AGE-SECRET-KEY-1QQQQ", "all"), ("age1" + "q" * 58, " , ")):
            code, _, err = self.cli("readers", "add", "--name", "X", "--email", "x@example.com", "--key", key,
                                    "--scope", scope, home=self.home_r)
            self.assertEqual(code, 1, err)
        self.assertEqual(remote_git(self.remote, "rev-parse", "main"), before)
        self.assertEqual(len(self.run_json("readers", "list", home=self.home_r)["readers"]), 1)

    def test_readers_add_from_a_stale_clone_retries_after_a_conflict(self):
        key = self.setup_reader_and_vault()
        self.set_identity(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")
        self.run_json("vault", "join", *self.git_args(), home=self.home_b)
        bo_key = self.run_json("readers", "keygen", home=self.home_b)["public_key"]
        self.run_json("readers", "add", "--name", "Bo Kim", "--email", "bo.kim@example.com", "--key", bo_key,
                      "--scope", "all", home=self.home_r)
        self.run_json("vault", "status", home=self.home_r)               # Rae's clone is current here
        self.run_json("readers", "add", "--name", "Tom Ito", "--email", "tom@example.com",
                      "--key", key["public_key"], "--scope", "platform", home=self.home_b)

        # Rae's clone has not seen Bo's change. Make her first sync a no-op so the push is rejected
        # and the rebase conflicts on readers.json; the command must sync and apply the edit again.
        from vault.git import GitVault
        real_sync, skipped, synced = GitVault.sync, [], []

        def stale_once(vault):
            synced.append(True)
            if not skipped:
                skipped.append(True)
                return None
            return real_sync(vault)

        GitVault.sync = stale_once
        try:
            added = self.run_json("readers", "add", "--name", "Sam Roe", "--email", "sam@example.com",
                                  "--key", key["public_key"], "--scope", "all", home=self.home_r)
        finally:
            GitVault.sync = real_sync
        self.assertEqual(skipped, [True])
        self.assertEqual(len(synced), 2, "expected one skipped sync and one real sync after the conflict")
        self.assertEqual([r["email"] for r in added["readers"]],
                         ["bo.kim@example.com", "rae@example.com", "sam@example.com", "tom@example.com"])
        final = json.loads(remote_git(self.remote, "show", "main:readers.json"))
        self.assertEqual(final["readers"], added["readers"])
        events = [json.loads(line)["event"] for line in remote_git(
            self.remote, "show", "main:.agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7]).splitlines()]
        self.assertEqual(events.count("readers.add"), 4)
        # Both changes survived the retry: Sam holds `all`, and Tom's team key is still there.
        self.assertEqual(dict((row["scope"], row["holders"]) for row in added["scopes"]),
                         {"all": ["bo.kim@example.com", "rae@example.com", "sam@example.com"],
                          "platform": ["tom@example.com"]})

    def test_two_people_join_one_after_the_other(self):
        self.setup_reader_and_vault()
        home_c = os.path.join(self.tmp, "data-c")
        self.set_identity(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")
        self.set_identity(home_c, "cy.ng@example.com", "Cy Ng", "web")
        self.run_json("vault", "join", *self.git_args(), home=self.home_b)
        self.run_json("vault", "join", *self.git_args(), home=home_c)
        roster = self.run_json("vault", "status", home=self.home_r)["roster"]
        self.assertEqual([r["email"] for r in roster],
                         ["bo.kim@example.com", "cy.ng@example.com", "rae@example.com"])

    def test_policy_change_is_one_commit_that_a_colleague_then_sees(self):
        self.setup_reader_and_vault()
        self.set_identity(self.home_b, "bo.kim@example.com", "Bo Kim", "platform")
        self.run_json("vault", "join", *self.git_args(), home=self.home_b)
        self.assertEqual(self.run_json("vault", "policy", home=self.home_b)["policy"], {"share_projects": False})
        head = remote_git(self.remote, "rev-parse", "main").strip()
        self.run_json("vault", "policy", home=self.home_r)                      # showing it commits nothing
        self.assertEqual(remote_git(self.remote, "rev-parse", "main").strip(), head)

        # Bo's clone is one commit behind when the owner changes the policy; his next read sees it.
        changed = self.run_json("vault", "policy", "--share-projects", "on", home=self.home_r)
        self.assertTrue(changed["changed"])
        self.assertEqual(remote_git(self.remote, "rev-parse", "main~1").strip(), head)
        names = remote_git(self.remote, "show", "--format=%s", "--name-only", "main").split()
        self.assertEqual(remote_git(self.remote, "log", "-1", "--format=%s", "main").strip(),
                         "chore: vault policy share_projects on")
        self.assertEqual(sorted(n for n in names if "/" in n or n.endswith(".json")),
                         [".agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7], "agentscan.json"])
        manifest = json.loads(remote_git(self.remote, "show", "main:agentscan.json"))
        self.assertEqual(manifest["policy"], {"share_projects": True})
        self.assertEqual(len(manifest["roster"]), 2)
        seen = self.run_json("vault", "policy", home=self.home_b)
        self.assertEqual((seen["policy"], seen["projects_shared"]), ({"share_projects": True}, False))
        self.run_json("config", "set", "--share-projects", "on", home=self.home_b)
        self.assertTrue(self.run_json("vault", "policy", home=self.home_b)["projects_shared"])


if __name__ == "__main__":
    unittest.main()
