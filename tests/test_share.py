"""share build, share show and share publish on a path vault. Inputs are written by hand: the
phase that produces local/episodes.jsonl and the summaries is not imported here."""

import copy
import json
import os
import unittest

from tests.helpers import TempHomeCase
from tests.vault_support import EXAMPLES, needs_age

import config
import agecrypt
import grants
import jsonio
import paths
import schema
import scopekeys
import share
import store
import validate as gate
from vault import layout, open_vault

EMAIL = "ann.lee@example.com"
PERSON = "ann-lee-example-com"
T1, T2, T3 = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb", "cccccccccccccccc"


def episode(thread, ordinal, started, **over):
    """A local episode: the shareable shape plus the local-only keys."""
    row = copy.deepcopy(EXAMPLES["episode"])
    row.update({"id": "%s:%d" % (thread, ordinal), "thread": thread, "ordinal": ordinal, "person": PERSON,
                "started": started, "ended": started, "project": "billing-api", "ticket": "ENG-12",
                "session_id": "native-session-%s" % thread, "first_prompt": 1, "last_prompt": 4})
    row.update(over)
    return row


def coverage(end, **over):
    row = dict(EXAMPLES["coverage"], person="", captured_start="2026-10-01T00:00:00Z", captured_end=end,
               scanned_at=end)
    row.update(over)
    return row


def summary(period, **over):
    doc = copy.deepcopy(EXAMPLES["summary"])
    doc.update({"period": period, "person": PERSON})
    doc.update(over)
    return doc


DEFAULT_EPISODES = [
    episode(T1, 1, "2026-10-31T23:59:59Z", objective="Fix the flaky login test"),
    episode(T1, 2, "2026-11-01T00:00:00Z", objective="Build the CSV export"),
    episode(T2, 1, "2026-11-10T09:00:00Z", objective="Private matter", summary="Not for sharing.",
            sensitivity="sensitive"),
    episode(T3, 1, "2026-11-12T09:00:00Z", objective="Review the retry change", activity="review"),
]
DEFAULT_COVERAGE = [coverage("2026-10-31T12:00:00Z"), coverage("2026-11-28T10:00:00Z"),
                    coverage("2026-11-28T10:00:00Z", source="codex")]


def write_local(episodes=None, coverage_lines=None, summaries=("2026-10", "2026-11"), inventory=True):
    """Write the phase 3 outputs into the current data root."""
    jsonio.write_jsonl(paths.episodes_file(), DEFAULT_EPISODES if episodes is None else episodes)
    jsonio.write_jsonl(paths.coverage_file(), DEFAULT_COVERAGE if coverage_lines is None else coverage_lines)
    for period in summaries:
        jsonio.write_json(paths.summary_file(period), summary(period))
    if inventory:
        jsonio.write_json(paths.inventory_file(), dict(EXAMPLES["inventory"], person=""))


def shared(rel):
    """Parsed content of one file under local/shared/."""
    text = share.read_shared(rel).decode("utf-8")
    return jsonio.loads_jsonl(text) if rel.endswith(".jsonl") else json.loads(text)


def tree(root):
    """{relative path: bytes} of a directory, skipping .git."""
    found = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names:
            full = os.path.join(folder, name)
            with open(full, "rb") as handle:
                found[os.path.relpath(full, root).replace(os.sep, "/")] = handle.read()
    return found


SEPARATORS = "a\u2028b\u2029c\x0cd\x85e\x1cf\x1dg\x1eh\x0bi\rj\nk"


class JsonlSeparatorsTest(TempHomeCase):
    """A JSONL record is one "\\n"-terminated line, whatever other separators its strings hold."""

    ROWS = [{"id": 1, "text": SEPARATORS, SEPARATORS: ["\u2028", "\u2029", "\x0c", "\x85"]},
            {"id": 2, "text": "plain"}]

    def test_dumps_and_loads_round_trip(self):
        text = jsonio.dumps_jsonl(self.ROWS)
        # The premise: these three are written raw, and splitlines() would cut the record at each.
        for raw in ("\u2028", "\u2029", "\x85"):
            self.assertIn(raw, text)
        for escaped in ("\x0c", "\r", "\x1c"):
            self.assertNotIn(escaped, text)
        self.assertEqual(text.count("\n"), 2)
        self.assertGreater(len(text.splitlines()), 2)
        self.assertEqual(jsonio.loads_jsonl(text), self.ROWS)
        self.assertEqual(jsonio.loads_jsonl(text.replace("\n", "\r\n") + "\n  \n"), self.ROWS)
        self.assertEqual(jsonio.loads_jsonl(""), [])

    def test_write_read_and_append_round_trip(self):
        path = os.path.join(self.tmp, "nested", "rows.jsonl")
        jsonio.write_jsonl(path, self.ROWS)
        self.assertEqual(jsonio.read_jsonl(path), self.ROWS)
        extra = {"id": 3, "text": "x\u2028y\u2029z\x0c\x85"}
        jsonio.append_jsonl(path, extra)
        self.assertEqual(jsonio.read_jsonl(path), self.ROWS + [extra])
        with open(path, "rb") as handle:
            self.assertEqual(handle.read().count(b"\n"), 3)
        fresh = os.path.join(self.tmp, "fresh", "rows.jsonl")
        jsonio.append_jsonl(fresh, extra)
        self.assertEqual(jsonio.read_jsonl(fresh), [extra])


class ShareCase(TempHomeCase):
    def run_json(self, *argv, **kwargs):
        code, out, err = self.cli(*(argv + ("--json",)), **kwargs)
        self.assertEqual(code, 0, "%s failed: %s" % (" ".join(argv), err))
        return json.loads(out)

    def set_identity(self, home, email, name, *teams):
        argv = ["config", "set", "--email", email, "--name", name, "--role", "engineer"]
        if teams:
            argv += ["--team"] + list(teams)
        return self.run_json(*argv, home=home)

    def path_vault(self, policy_share_projects=False):
        self.vault_dir = os.path.join(self.tmp, "vault")
        self.run_json("vault", "init", "--type", "path", "--url", self.vault_dir, "--org", "Example Org")
        if policy_share_projects:
            manifest_path = os.path.join(self.vault_dir, "agentscan.json")
            manifest = jsonio.read_json(manifest_path)
            manifest["policy"]["share_projects"] = True
            jsonio.write_json(manifest_path, manifest)
        return self.vault_dir

    def person_files(self, person=PERSON):
        root = os.path.join(self.vault_dir, "people", person)
        return sorted(tree(root)) if os.path.isdir(root) else []


class ShareBuildTest(ShareCase):
    def setUp(self):
        ShareCase.setUp(self)
        self.set_identity(None, EMAIL, "Ann Lee", "platform")
        write_local()

    def test_layout_counts_and_schemas(self):
        result = self.run_json("share", "build")
        self.assertEqual(result["files"], {"coverage/2026-10.jsonl": 1, "coverage/2026-11.jsonl": 2,
                                           "episodes/2026-10.jsonl": 1, "episodes/2026-11.jsonl": 2,
                                           "inventory.json": 1, "status.json": 1,
                                           "summaries/2026-10.json": 1, "summaries/2026-11.json": 1})
        self.assertEqual(share.shared_files(), sorted(result["files"]))
        self.assertEqual(result["episodes"], 3)
        self.assertEqual(result["sensitive_held_back"], 1)
        self.assertEqual(result["periods"], ["2026-10", "2026-11"])
        self.assertFalse(result["projects_shared"])
        for rel in share.shared_files():
            kind = share.kind_of(rel)
            rows = shared(rel) if rel.endswith(".jsonl") else [shared(rel)]
            for row in rows:
                schema.check(row, kind)
        self.assertEqual(shared("status.json")["periods"], ["2026-10", "2026-11"])
        self.assertEqual(shared("inventory.json")["person"], PERSON)

    def test_output_never_carries_content(self):
        code, out, _ = self.cli("share", "build", "--json")
        code2, out2, _ = self.cli("share", "build")
        self.assertEqual((code, code2), (0, 0))
        for text in (out, out2):
            for needle in ("CSV export", "flaky login", "Private matter", "billing-api", "native-session"):
                self.assertNotIn(needle, text)

    def test_sensitive_episodes_and_local_only_keys_are_dropped(self):
        share.build()
        rows = shared("episodes/2026-10.jsonl") + shared("episodes/2026-11.jsonl")
        self.assertEqual([r["id"] for r in rows], [T1 + ":1", T1 + ":2", T3 + ":1"])
        raw = b"".join(share.read_shared(rel) for rel in share.shared_files())
        for needle in (b"Private matter", b"Not for sharing", b"session_id", b"first_prompt", b"last_prompt",
                       b"native-session", T2.encode()):
            self.assertNotIn(needle, raw)
        self.assertTrue(all(r["sensitivity"] == "ok" for r in rows))

    def test_months_split_at_the_boundary(self):
        share.build()
        self.assertEqual([r["started"] for r in shared("episodes/2026-10.jsonl")], ["2026-10-31T23:59:59Z"])
        self.assertEqual([r["started"] for r in shared("episodes/2026-11.jsonl")],
                         ["2026-11-01T00:00:00Z", "2026-11-12T09:00:00Z"])

    def test_project_and_ticket_need_both_switches(self):
        def projects():
            share.build()
            return set((r["project"], r["ticket"]) for r in shared("episodes/2026-11.jsonl"))

        self.assertEqual(projects(), {("", "")})                       # no vault, switch off
        self.run_json("config", "set", "--share-projects", "on")
        self.assertEqual(projects(), {("", "")})                       # person on, no vault
        self.path_vault()
        self.assertEqual(projects(), {("", "")})                       # person on, policy off
        self.path_vault(policy_share_projects=True)
        self.assertEqual(projects(), {("billing-api", "ENG-12")})      # both on
        self.assertTrue(share.build()["projects_shared"])
        self.run_json("config", "set", "--share-projects", "off")
        self.assertEqual(projects(), {("", "")})                       # policy on, person off

    def test_coverage_person_filled_and_identical_windows_merged(self):
        lines = DEFAULT_COVERAGE + [coverage("2026-11-28T10:00:00Z", sessions=9, scanned_at="2026-11-29T08:00:00Z"),
                                    coverage("2026-11-28T10:00:00Z", person=PERSON, source="cursor")]
        write_local(coverage_lines=lines)
        share.build()
        november = shared("coverage/2026-11.jsonl")
        self.assertEqual(sorted(r["source"] for r in november), ["claude-code", "codex", "cursor"])
        self.assertEqual(set(r["person"] for r in november + shared("coverage/2026-10.jsonl")), {PERSON})
        # 9 sessions were scanned; the one that is sensitive throughout (T2) is not counted (see below).
        self.assertEqual([r["sessions"] for r in november if r["source"] == "claude-code"], [8])

    def test_several_collects_on_one_day_keep_the_widest_window(self):
        end = "2026-11-28T10:00:00Z"
        lines = [coverage(end, sessions=5, captured_start="2026-10-29T10:00:00Z", scanned_at="2026-11-28T10:00:00Z"),
                 coverage("2026-11-28T10:05:00Z", sessions=18, captured_start="2026-08-30T10:05:00Z",
                          scanned_at="2026-11-28T10:05:00Z"),
                 coverage("2026-11-28T10:09:00Z", sessions=18, captured_start="2026-08-30T10:09:00Z",
                          scanned_at="2026-11-28T10:09:00Z")]
        write_local(coverage_lines=lines)
        share.build()
        rows = [r for r in shared("coverage/2026-11.jsonl") if r["source"] == "claude-code"]
        self.assertEqual([(r["captured_start"], r["scanned_at"]) for r in rows],
                         [("2026-08-30T10:05:00Z", "2026-11-28T10:05:00Z")])

    def test_coverage_leaves_out_sessions_that_are_sensitive_throughout(self):
        """A per-tool session count that included a held-back session would say which tool it was in."""
        nov = "2026-11-28T10:00:00Z"
        write_local(coverage_lines=[coverage(nov, sessions=4, automated_sessions=1),
                                    coverage(nov, source="codex", sessions=4, automated_sessions=1),
                                    coverage("2026-10-31T12:00:00Z", sessions=2, automated_sessions=0)])
        share.build()
        rows = dict((r["source"], r) for r in shared("coverage/2026-11.jsonl"))
        self.assertEqual(rows["claude-code"]["sessions"], 3)          # T2 (claude-code, sensitive) is gone
        self.assertEqual(rows["claude-code"]["automated_sessions"], 1)
        self.assertEqual(rows["codex"]["sessions"], 4)                # another tool is untouched
        self.assertEqual(shared("coverage/2026-10.jsonl")[0]["sessions"], 2)   # a window T2 does not reach
        # What is visible never exceeds what the coverage claims, and the local file keeps the real count.
        visible = len(set(e["thread"] for e in shared("episodes/2026-11.jsonl") if e["source"] == "claude-code"))
        self.assertLessEqual(visible, rows["claude-code"]["sessions"] - rows["claude-code"]["automated_sessions"])
        self.assertEqual(sorted(r["sessions"] for r in jsonio.read_jsonl(paths.coverage_file())), [2, 4, 4])
        self.assertEqual(gate.check()[0], [])
        # A session with one ok episode and one sensitive episode is visible, so it stays counted.
        mixed = DEFAULT_EPISODES + [episode(T2, 2, "2026-11-10T10:00:00Z", objective="Tidy the build script")]
        write_local(episodes=mixed, coverage_lines=[coverage(nov, sessions=4, automated_sessions=1)])
        share.build()
        self.assertEqual(shared("coverage/2026-11.jsonl")[0]["sessions"], 4)
        # The count never goes below the automated sessions, whatever the episodes say.
        write_local(coverage_lines=[coverage(nov, sessions=1, automated_sessions=1)])
        share.build()
        self.assertEqual(shared("coverage/2026-11.jsonl")[0]["sessions"], 1)

    def test_rebuild_removes_months_that_no_longer_have_data(self):
        share.build()
        self.assertIn("episodes/2026-10.jsonl", share.shared_files())
        write_local(episodes=DEFAULT_EPISODES[1:], coverage_lines=DEFAULT_COVERAGE[1:], summaries=())
        os.remove(paths.summary_file("2026-10"))
        result = share.build()
        self.assertEqual(result["removed"], ["coverage/2026-10.jsonl", "episodes/2026-10.jsonl",
                                             "summaries/2026-10.json"])
        self.assertEqual(share.shared_files(), ["coverage/2026-11.jsonl", "episodes/2026-11.jsonl",
                                                "inventory.json", "status.json", "summaries/2026-11.json"])
        self.assertEqual(shared("status.json")["periods"], ["2026-11"])

    def test_status_lists_a_month_that_has_episodes_and_no_summary_yet(self):
        # November has shared episodes; only October has a summary. Both months are published.
        os.remove(paths.summary_file("2026-11"))
        result = share.build()
        self.assertIn("episodes/2026-11.jsonl", share.shared_files())
        self.assertNotIn("summaries/2026-11.json", share.shared_files())
        self.assertEqual((result["periods"], result["summary_periods"]), (["2026-10", "2026-11"], ["2026-10"]))
        self.assertEqual(shared("status.json")["periods"], ["2026-10", "2026-11"])
        self.assertEqual(self.cli("validate")[0], 0)
        self.path_vault()
        published = self.run_json("share", "publish", "--yes")
        self.assertEqual(published["periods"], ["2026-10", "2026-11"])
        with open(os.path.join(self.vault_dir, "people", PERSON, "status.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["periods"], ["2026-10", "2026-11"])

    def test_a_month_left_with_only_sensitive_episodes_is_removed(self):
        share.build()
        rows = [dict(r, sensitivity="sensitive") if r["started"].startswith("2026-11") else r
                for r in DEFAULT_EPISODES]
        write_local(episodes=rows)
        result = share.build()
        self.assertIn("episodes/2026-11.jsonl", result["removed"])
        self.assertEqual(result["sensitive_held_back"], 3)

    def test_period_rebuilds_one_month_only(self):
        share.build()
        october = share.read_shared("episodes/2026-10.jsonl")
        rows = [dict(r, objective="Changed " + r["objective"]) for r in DEFAULT_EPISODES]
        write_local(episodes=rows)
        result = self.run_json("share", "build", "--period", "2026-11")
        self.assertEqual(result["period"], "2026-11")
        self.assertEqual(result["sensitive_held_back"], 1)
        self.assertEqual(share.read_shared("episodes/2026-10.jsonl"), october)
        self.assertTrue(shared("episodes/2026-11.jsonl")[0]["objective"].startswith("Changed "))
        code, _, err = self.cli("share", "build", "--period", "November")
        self.assertEqual(code, 1)
        self.assertIn("YYYY-MM", err)

    def test_build_is_repeatable(self):
        share.build()
        first = tree(paths.shared_dir())
        share.build()
        self.assertEqual(tree(paths.shared_dir()), first)

    def test_handled_failures(self):
        jsonio.write_json(paths.summary_file("2026-11"), dict(summary("2026-11"), project="billing-api"))
        code, out, err = self.cli("share", "build")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("summary schema", err)
        self.assertNotIn("billing-api", err)
        with open(paths.config_file(), "w") as handle:
            handle.write("{}")
        code, _, err = self.cli("share", "build")
        self.assertEqual(code, 1)
        self.assertIn("identity is not set", err)


class ShareShowTest(ShareCase):
    def setUp(self):
        ShareCase.setUp(self)
        self.set_identity(None, EMAIL, "Ann Lee", "platform")
        write_local()

    def test_show_needs_a_build(self):
        code, _, err = self.cli("share", "show")
        self.assertEqual(code, 1)
        self.assertIn("share build", err)

    def test_show_prints_what_would_be_shared(self):
        self.path_vault()
        share.build()
        code, out, _ = self.cli("share", "show")
        self.assertEqual(code, 0)
        for needle in ("Fix the flaky login test", "Build the CSV export", "Added an export endpoint and tests.",
                       "Feature work", "review", "31 tool calls", "Summary for November 2026", "5 episodes",
                       "Test first", "1 episode held back as sensitive", "stored unencrypted"):
            self.assertIn(needle, out)
        for needle in ("Private matter", "Not for sharing", "native-session", "billing-api"):
            self.assertNotIn(needle, out)
        doc = self.run_json("share", "show", "--period", "2026-10")
        self.assertEqual([e["objective"] for e in doc["episodes"]], ["Fix the flaky login test"])
        self.assertEqual([s["period"] for s in doc["summaries"]], ["2026-10"])
        self.assertEqual(doc["sensitive_held_back"], 0)
        self.assertEqual(doc["readers"], [])
        self.assertEqual(doc["vault"], {"configured": True, "type": "path", "encrypted": False})
        self.assertTrue(doc["pin_matches"])

    @needs_age
    def test_show_lists_only_readers_whose_scope_covers_the_person(self):
        self.path_vault()
        # The first key is this machine's own: whoever adds team readers has to read `all`.
        keys = [agecrypt.keygen()] + [agecrypt.keygen(os.path.join(self.tmp, "k%d.key" % n)) for n in range(2)]
        for name, key, scope in (("Rae Diaz", keys[0], "all"), ("Tom Ito", keys[1], "platform,web"),
                                 ("Uma Roy", keys[2], "data")):
            self.run_json("readers", "add", "--name", name, "--email", name.split()[0].lower() + "@example.com",
                          "--key", key, "--scope", scope)
        share.build()
        doc = self.run_json("share", "show")
        # Who can read this person: whoever holds a key their files are encrypted to. Tom also reads
        # team web, which this person is not on, so only `platform` is named.
        self.assertEqual(doc["readers"], [{"name": "Rae Diaz", "email": "rae@example.com", "scopes": ["all"]},
                                          {"name": "Tom Ito", "email": "tom@example.com", "scopes": ["platform"]}])
        self.assertEqual([s["scope"] for s in doc["scopes"]], ["all", "platform"])
        self.assertTrue(doc["pin_matches"])                      # the person made these changes themselves
        code, out, _ = self.cli("share", "show")
        self.assertIn("Rae Diaz <rae@example.com>, who reads everyone in the vault", out)
        self.assertIn("Tom Ito <tom@example.com>, who reads team platform", out)
        self.assertNotIn("uma@example.com", out)
        self.assertIn("can add a reader without asking you", out)
        self.assertNotIn("not the ones you confirmed", out)

    @needs_age
    def test_show_names_a_reader_added_since_the_person_last_looked_once(self):
        self.path_vault()
        rae = agecrypt.keygen()                                  # this machine's key: the adder holds `all`
        self.run_json("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com", "--key", rae,
                      "--scope", "all")
        share.build()
        self.assertEqual(self.run_json("share", "show")["reader_changes"], [])
        # Someone else adds Sam. (The same data root runs the command; forget that it was "us".)
        sam = agecrypt.keygen(os.path.join(self.tmp, "sam.key"))
        grants.add(open_vault(config.load()), "Sam Roe", "sam@example.com", sam, "all")
        code, out, _ = self.cli("share", "show")
        self.assertIn("Since you last looked:", out)
        self.assertIn("Sam Roe <sam@example.com> was added as a reader (all) and can open what you publish, "
                      "including what is already in the vault", out)
        doc = self.run_json("share", "show")
        self.assertEqual(doc["reader_changes"], [])              # shown once
        self.assertEqual([r["email"] for r in doc["readers"]], ["rae@example.com", "sam@example.com"])

    @needs_age
    def test_show_says_when_a_publish_would_wait_for_a_confirmation(self):
        self.path_vault()
        rae = agecrypt.keygen()
        self.run_json("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com", "--key", rae,
                      "--scope", "all")
        self.run_json("readers", "rotate", "--scope", "all")     # a signed rotation: no block
        share.build()
        self.assertEqual(self.run_json("share", "show")["pin"], "match")
        os.rename(paths.reader_key(), paths.reader_key() + ".lost")
        grants.recover(open_vault(config.load()), "all", "Rae Diaz", "rae@example.com", agecrypt.keygen())
        doc = self.run_json("share", "show")
        self.assertEqual((doc["pin"], doc["pin_matches"]), ("blocked", False))
        self.assertNotIn("readers_changes_policy", doc)
        code, out, _ = self.cli("share", "show")
        self.assertIn("not the ones you confirmed", out)
        self.assertIn("generation 3 was started with `readers recover`", out)

    def test_show_is_a_screen_a_person_can_read(self):
        self.path_vault()
        many = DEFAULT_COVERAGE + [coverage("2026-11-%02dT10:00:00Z" % day, sessions=day) for day in range(1, 21)]
        write_local(episodes=DEFAULT_EPISODES + [episode(T3, 2, "2026-11-12T10:00:00Z", objective="Write the notes",
                                                         prompts=1, tool_calls=1, tokens=45210,
                                                         active_minutes=0.5, work_type="Docs")],
                    coverage_lines=many)
        share.build()
        code, out, _ = self.cli("share", "show")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertLess(len(lines), 70, out)
        # The order a person needs: who reads it and what stays private come before any detail.
        order = [out.index(text) for text in ("Who can read it", "What stays on this machine", "Totals",
                                              "Episodes", "Summary for October 2026", "Scan windows", "Installed")]
        self.assertEqual(order, sorted(order))
        # Grouped by month, then by work type; an episode is its objective with numbers, then its summary.
        self.assertIn("November 2026 (3 episodes)", lines)
        self.assertIn("October 2026 (1 episode)", lines)
        self.assertIn("  Docs (1)", lines)
        self.assertIn("  Feature work (2)", lines)
        at = lines.index("    Write the notes  (Nov 12, coding, claude-code; 1 prompt, 1 tool call, 0.5 min, "
                         "45.2k tokens)")
        self.assertEqual(lines[at + 1], "        Added an export endpoint and tests.")
        # No raw keys, no second-precision timestamps, no "1 prompts".
        for raw in ("has_token_data", "=False", "=True", "1 prompts", "1 episodes", "T10:00:00Z", "edit:code=",
                    "tokens=", "scope="):
            self.assertNotIn(raw, out)
        # Twenty-three scan windows of two tools are two lines, each with a range of dates.
        scans = lines[lines.index("Scan windows (which tools were looked at, and when)") + 1:]
        scans = scans[:scans.index("")]
        self.assertEqual(len(scans), 2)
        self.assertRegex(scans[0], r"^  claude-code: 22 scans, Oct 1, 2026 to Nov 28, 2026; latest found \d+ sessions")
        # What is held back, and which switch keeps names out.
        self.assertIn("1 episode held back as sensitive", out)
        self.assertIn("Project and ticket names are left out: your own setting is off (config set "
                      "--share-projects on) and the vault's policy is off", out)
        self.run_json("config", "set", "--share-projects", "on")
        self.assertIn("left out: the vault's policy is off (vault policy --share-projects on",
                      self.cli("share", "show")[1])
        self.assertNotIn("your own setting is off", self.cli("share", "show")[1])
        # --json is a superset of what it was.
        doc = self.run_json("share", "show")
        for key in ("person", "period", "episodes", "coverage", "summaries", "inventory", "sensitive_held_back",
                    "projects_shared", "readers", "pin_matches", "vault", "files"):
            self.assertIn(key, doc)
        self.assertEqual(doc["projects"], {"shared": False, "your_setting": True, "vault_policy": False})
        self.assertEqual((doc["totals"]["episodes"], doc["totals"]["sessions"], doc["totals"]["months"]),
                         (4, 2, ["2026-10", "2026-11"]))
        self.assertEqual(len(doc["coverage"]), 23)                  # the JSON keeps every window

    def test_show_since_last_publish(self):
        self.path_vault()
        share.build()
        first = self.run_json("share", "show", "--since-last-publish")["changes"]
        self.assertTrue(first["never_published"])
        self.assertEqual(len(first["episodes"]["new"]), 3)
        self.run_json("share", "publish", "--yes")
        doc = self.run_json("share", "show", "--since-last-publish")
        self.assertTrue(doc["changes"]["nothing"])
        self.assertEqual(len(doc["episodes"]), 3)                   # the full lists are still there
        self.assertIn("Nothing has changed since the last publish", self.cli("share", "show",
                                                                             "--since-last-publish")[1])
        changed = [dict(e, summary="Rewrote the export.") if e["objective"] == "Build the CSV export" else e
                   for e in DEFAULT_EPISODES if e["objective"] != "Fix the flaky login test"]
        write_local(episodes=changed + [episode(T3, 2, "2026-11-13T09:00:00Z", objective="Draft the release notes")])
        share.build()
        changes = self.run_json("share", "show", "--since-last-publish")["changes"]
        self.assertEqual([e["objective"] for e in changes["episodes"]["new"]], ["Draft the release notes"])
        self.assertEqual([e["objective"] for e in changes["episodes"]["changed"]], ["Build the CSV export"])
        self.assertEqual(changes["episodes"]["removed"], [T1 + ":1"])
        self.assertEqual(changes["files"]["removed"], ["episodes/2026-10.jsonl"])
        self.assertFalse(changes["nothing"])
        code, out, _ = self.cli("share", "show", "--since-last-publish")
        self.assertEqual(code, 0)
        self.assertIn("New episodes (1)", out)
        self.assertIn("Draft the release notes", out)
        self.assertIn("Episodes that changed (1)", out)
        self.assertIn("1 episode withdrawn", out)
        self.assertNotIn("Review the retry change", out)            # unchanged, so not listed
        self.assertNotIn("Private matter", out)
        self.assertIn("Who can read it", out)


class SharePublishPathTest(ShareCase):
    def setUp(self):
        ShareCase.setUp(self)
        self.set_identity(None, EMAIL, "Ann Lee", "platform")
        write_local()
        self.path_vault()

    def test_refused_without_yes(self):
        share.build()
        before = tree(self.vault_dir)
        code, out, err = self.cli("share", "publish", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("share show", err)
        self.assertIn("--yes", err)
        self.assertEqual(tree(self.vault_dir), before)

    def test_nothing_built_is_a_handled_failure(self):
        code, _, err = self.cli("share", "publish", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("share build", err)
        self.assertEqual(self.person_files(), [])

    def test_no_readers_writes_clear_files(self):
        share.build()
        result = self.run_json("share", "publish", "--yes")
        expected = ["coverage/2026-10.jsonl", "coverage/2026-11.jsonl", "episodes/2026-10.jsonl",
                    "episodes/2026-11.jsonl", "inventory.json", "summaries/2026-10.json", "summaries/2026-11.json"]
        self.assertEqual(result["written"], ["people/%s/%s" % (PERSON, rel) for rel in expected])
        self.assertEqual(self.person_files(), sorted(expected + ["status.json"]))
        self.assertFalse(any(name.endswith(".age") for name in self.person_files()))
        self.assertEqual((result["files_written"], result["files_removed"]), (7, 0))
        self.assertEqual(result["readers"], [])
        self.assertFalse(result["encrypted"])
        self.assertFalse(result["reencrypted_all"])
        self.assertTrue(result["committed"])
        vault_tree = tree(os.path.join(self.vault_dir, "people", PERSON))
        for rel in expected:
            self.assertEqual(vault_tree[rel], share.read_shared(rel))
        status = json.loads(vault_tree["status.json"].decode("utf-8"))
        schema.check(status, "status")
        self.assertEqual(status["periods"], ["2026-10", "2026-11"])
        self.assertEqual(status["last_published"], result["last_published"])
        self.assertEqual(shared("status.json"), status)
        self.assertNotIn(b"Private matter", b"".join(tree(self.vault_dir).values()))

    def test_second_publish_writes_nothing_then_only_what_changed(self):
        share.build()
        self.run_json("share", "publish", "--yes")
        before = tree(self.vault_dir)
        again = self.run_json("share", "publish", "--yes")
        self.assertEqual((again["written"], again["removed"], again["committed"]), ([], [], False))
        self.assertEqual(tree(self.vault_dir), before)
        share.build()
        self.assertFalse(self.run_json("share", "publish", "--yes")["committed"])

        rows = [dict(r, summary="Reworded.") if r["id"] == T3 + ":1" else r for r in DEFAULT_EPISODES[1:]]
        write_local(episodes=rows, coverage_lines=DEFAULT_COVERAGE[1:], summaries=("2026-11",))
        os.remove(paths.summary_file("2026-10"))
        share.build()
        result = self.run_json("share", "publish", "--yes")
        self.assertEqual(result["written"], ["people/%s/episodes/2026-11.jsonl" % PERSON])
        self.assertEqual(result["removed"], ["people/%s/%s" % (PERSON, rel) for rel in
                                             ("coverage/2026-10.jsonl", "episodes/2026-10.jsonl",
                                              "summaries/2026-10.json")])
        self.assertEqual(self.person_files(), ["coverage/2026-11.jsonl", "episodes/2026-11.jsonl", "inventory.json",
                                               "status.json", "summaries/2026-11.json"])
        self.assertEqual(result["periods"], ["2026-11"])

    def test_a_validation_finding_blocks_and_leaves_the_vault_unchanged(self):
        share.build()
        self.run_json("share", "publish", "--yes")
        rows = [dict(r, summary="Wrote to bo.kim@example.com about it.") if r["id"] == T3 + ":1" else r
                for r in DEFAULT_EPISODES]
        write_local(episodes=rows)
        share.build()
        before = tree(self.vault_dir)
        state = jsonio.read_json(share.state_file())
        code, out, err = self.cli("share", "publish", "--yes", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("privacy gate", err)
        self.assertIn("episodes/2026-11.jsonl:2  email  bo.k…", err)
        self.assertNotIn("bo.kim@example.com", err)
        self.assertEqual(tree(self.vault_dir), before)
        self.assertEqual(jsonio.read_json(share.state_file()), state)

    def test_audit_line_has_counts_only(self):
        share.build()
        result = self.run_json("share", "publish", "--yes")
        month = result["last_published"][:7]
        with open(os.path.join(self.vault_dir, ".agentscan", "audit", month + ".jsonl")) as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual([e["event"] for e in events], ["vault.init", "share.publish"])
        event = events[-1]
        self.assertEqual(event, {"ts": result["last_published"], "actor": EMAIL, "event": "share.publish",
                                 "target": PERSON, "data": {"files": 7, "periods": ["2026-10", "2026-11"],
                                                            "consent": "interactive"}})
        schema.check(event, "audit")
        self.run_json("share", "publish", "--yes")
        with open(os.path.join(self.vault_dir, ".agentscan", "audit", month + ".jsonl")) as handle:
            self.assertEqual(len([line for line in handle if line.strip()]), 2)

    @needs_age
    def test_with_a_reader_files_are_encrypted_to_that_reader_only(self):
        reader_key = os.path.join(self.tmp, "reader.key")
        other_key = os.path.join(self.tmp, "other.key")
        public = agecrypt.keygen(reader_key)
        agecrypt.keygen(other_key)
        share.build()
        self.run_json("share", "publish", "--yes")                      # clear files, no readers yet
        self.run_json("readers", "add", "--name", "Rae Diaz", "--email", "rae@example.com", "--key", public,
                      "--scope", "all")
        # The vault got its first key, so everything is published again, encrypted. The person added
        # the reader themselves, so nothing asks them to confirm it.
        result = self.run_json("share", "publish", "--yes")
        self.assertTrue(result["reencrypted_all"])
        self.assertTrue(result["encrypted"])
        self.assertEqual(result["readers"], [{"name": "Rae Diaz", "email": "rae@example.com", "scopes": ["all"]}])
        self.assertEqual(result["reader_changes"], [])
        self.assertEqual(result["files_written"], 7)
        names = self.person_files()
        self.assertEqual([n for n in names if not n.endswith(".age")], ["status.json"])
        self.assertEqual(len(names), 8)
        vault_tree = tree(os.path.join(self.vault_dir, "people", PERSON))
        for name in names:
            if name == "status.json":
                continue
            plain = share.read_shared(layout.clear(name))
            self.assertNotEqual(vault_tree[name], plain)
            self.assertNotIn(b"CSV export", vault_tree[name])
            vault = open_vault(config.load())
            self.assertEqual(store.unpack(scopekeys.Keyring(vault, reader_key).decrypt(vault_tree[name])), plain)
            with self.assertRaises(agecrypt.CryptError):
                scopekeys.Keyring(vault, other_key).decrypt(vault_tree[name])
            with self.assertRaises(agecrypt.CryptError):          # encrypted to the scope key, not to Rae's own
                agecrypt.decrypt(vault_tree[name], reader_key)
        self.assertFalse(self.run_json("share", "publish", "--yes")["committed"])

    def test_project_names_reach_the_vault_only_when_both_switches_are_on(self):
        # Through the commands only: the vault's policy (`vault policy`) and the person's own switch
        # (`config set`). Each combination is built, checked by the gate, published and read from the vault.
        def published_projects():
            self.run_json("share", "build")
            self.assertEqual(self.run_json("validate")["findings"], [])
            self.run_json("share", "publish", "--yes")
            names = set()
            folder = os.path.join(self.vault_dir, "people", PERSON, "episodes")
            for name in sorted(os.listdir(folder)):
                names |= set((row["project"], row["ticket"]) for row in jsonio.read_jsonl(os.path.join(folder, name)))
            raw = b"".join(tree(os.path.join(self.vault_dir, "people")).values())
            self.assertEqual(b"billing-api" in raw, names != {("", "")})
            self.assertEqual(b"ENG-12" in raw, names != {("", "")})
            return names

        self.assertEqual(published_projects(), {("", "")})                          # both off
        self.run_json("vault", "policy", "--share-projects", "on")
        self.assertFalse(self.run_json("share", "build")["projects_shared"])
        self.assertEqual(published_projects(), {("", "")})                          # policy on, person off
        self.run_json("vault", "policy", "--share-projects", "off")
        self.run_json("config", "set", "--share-projects", "on")
        self.assertEqual(published_projects(), {("", "")})                          # person on, policy off
        self.run_json("vault", "policy", "--share-projects", "on")
        self.assertTrue(self.run_json("share", "build")["projects_shared"])
        self.assertEqual(published_projects(), {("billing-api", "ENG-12")})         # both on
        # Turning either one off takes the names out of the vault again at the next publish.
        self.run_json("vault", "policy", "--share-projects", "off")
        self.assertEqual(published_projects(), {("", "")})
        self.run_json("vault", "policy", "--share-projects", "on")
        self.assertEqual(published_projects(), {("billing-api", "ENG-12")})
        self.run_json("config", "set", "--share-projects", "off")
        self.assertEqual(published_projects(), {("", "")})

    @needs_age
    def test_line_separators_inside_a_string_survive_publish_sync_and_query(self):
        # U+2028, U+2029 and U+0085 are written raw by json.dumps(ensure_ascii=False) and are line
        # boundaries to str.splitlines(); form feed is escaped on the way out. None may split a record.
        objective = "Line\u2028separator, paragraph\u2029separator, form\x0cfeed, next\x85line"
        episodes = [episode(T1, 1, "2026-11-01T00:00:00Z", objective=objective, summary=SEPARATORS),
                    episode(T3, 1, "2026-11-12T09:00:00Z", objective="Review the retry change")]
        write_local(episodes=episodes, summaries=("2026-11",))
        public = self.run_json("readers", "keygen")["public_key"]
        self.run_json("readers", "add", "--name", "Ann Lee", "--email", EMAIL, "--key", public, "--scope", "all")
        self.run_json("readers", "confirm")
        built = self.run_json("share", "build")
        self.assertEqual(built["episodes"], 2)
        self.assertEqual([r["objective"] for r in shared("episodes/2026-11.jsonl")],
                         [objective, "Review the retry change"])
        self.assertEqual(self.run_json("validate")["findings"], [])
        shown = self.run_json("share", "show")
        self.assertEqual([e["objective"] for e in shown["episodes"]], [objective, "Review the retry change"])
        published = self.run_json("share", "publish", "--yes")
        self.assertTrue(published["committed"] and published["encrypted"])
        synced = self.run_json("sync")
        self.assertEqual([(p["person"], p["state"]) for p in synced["people"]], [(PERSON, "published")])
        listed = self.run_json("query", "episodes")
        self.assertEqual(listed["total"], 2)
        found = dict((e["id"], e) for e in listed["episodes"])
        self.assertEqual((found[T1 + ":1"]["objective"], found[T1 + ":1"]["summary"]), (objective, SEPARATORS))
        self.assertEqual(self.run_json("query", "usage")["totals"]["episodes"], 2)

    @needs_age
    def test_readers_exist_but_none_covers_the_person(self):
        public = agecrypt.keygen(os.path.join(self.tmp, "reader.key"))
        self.run_json("readers", "add", "--name", "Uma Roy", "--email", "uma@example.com", "--key", public,
                      "--scope", "data")
        self.run_json("readers", "confirm")
        share.build()
        before = tree(self.vault_dir)
        code, _, err = self.cli("share", "publish", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("no reader", err)
        self.assertEqual(tree(self.vault_dir), before)


if __name__ == "__main__":
    unittest.main()
