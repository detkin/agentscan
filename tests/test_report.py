import json
import os
import unittest

from tests import reader_support as rs
from tests.vault_support import as_home, needs_age, needs_git, remote_files

import audit
import config
import agecrypt
import grants
import jsonio
import paths
import schema
import store
from vault import layout, open_vault

E = rs.EXPECTED
REPORT_ID = "2026-11-30-november-team-report"


def report_doc(**over):
    doc = {"schema_version": 1, "title": "November team report", "focus": "",
           "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-30T23:59:59Z",
           "people": list(rs.PEOPLE), "coverage": {"published": list(rs.PEOPLE), "missing": [rs.DEE],
                                                   "unreadable": []},
           "totals": dict(E["month"]["2026-11"]), "sections": {"covered": "Three of four people published."}}
    doc.update(over)
    return doc


REPORT_MD = "# November team report\n\nAnn Lee ran tests in most sessions.\n"
TEAM_MD = "# November team report\n\nThree of four people published. Two of three use a review skill.\n"


class ReportCase(rs.ReaderCase):
    def write_dir(self, doc=None, markdown=REPORT_MD, team=None, name="draft"):
        folder = os.path.join(self.tmp, name)
        os.makedirs(folder, exist_ok=True)
        jsonio.write_json(os.path.join(folder, "report.json"), report_doc() if doc is None else doc)
        if markdown is not None:
            with open(os.path.join(folder, "report.md"), "w", encoding="utf-8") as handle:
                handle.write(markdown)
        if team is not None:
            with open(os.path.join(folder, "team.md"), "w", encoding="utf-8") as handle:
                handle.write(team)
        return folder

    def vault(self):
        with as_home(self.data):
            return open_vault(config.load())


@needs_age
class ReportInputsTest(ReportCase):
    def setUp(self):
        ReportCase.setUp(self)
        self.made = rs.build_team_vault(self, team_reader=True)
        self.run_json("sync")

    def test_totals_equal_query_totals(self):
        doc = self.run_json("report", "inputs", "--period", "2026-11")
        self.assertEqual(doc["totals"], E["month"]["2026-11"])
        self.assertEqual(doc["totals"], self.run_json("query", "usage", "--period", "2026-11")["totals"])
        self.assertEqual(doc["period"], {"start": "2026-11-01T00:00:00Z", "end": "2026-11-30T23:59:59Z",
                                         "months": ["2026-11"], "since_days": None, "period": "2026-11"})
        for by in ("week", "source", "work_type", "activity", "team"):
            self.assertEqual(doc["usage"]["by_" + by],
                             self.run_json("query", "usage", "--period", "2026-11", "--by", by)["groups"], by)
        self.assertEqual([g["key"] for g in doc["usage"]["by_week"]], ["2026-11-02", "2026-11-16", "2026-11-23"])
        self.assertEqual(sum(p["totals"]["tool_calls"] for p in doc["people"]), doc["totals"]["tool_calls"])
        self.assertEqual(doc["augmentations"]["items"],
                         self.run_json("query", "augmentations", "--period", "2026-11")["augmentations"])
        self.assertEqual(doc["augmentations"]["people_total"], 3)
        self.assertEqual(doc["habits"]["2026-11"]["medians"]["test_runs"], 2)
        self.assertEqual(sorted(doc["habits"]), ["2026-11"])

        with rs.fixed_now():
            since = self.run_json("report", "inputs", "--since", "30d")
            self.assertEqual(since["totals"], self.run_json("query", "usage", "--since", "30d")["totals"])
        self.assertEqual(since["totals"], E["month"]["2026-11"])
        self.assertEqual(since["period"]["months"], ["2026-11", "2026-12"])
        whole = self.run_json("report", "inputs", "--since", "100000d")
        self.assertEqual(whole["totals"], E["totals"])

    def test_coverage_lists_and_gaps(self):
        doc = self.run_json("report", "inputs", "--period", "2026-11")
        cov = doc["coverage"]
        self.assertEqual((cov["published"], cov["missing"], cov["unreadable"], cov["readers"]),
                         (rs.PEOPLE, [rs.DEE], [], []))
        by_person = dict((p["person"], p) for p in cov["people"])
        self.assertEqual(sorted(by_person), [rs.ANN, rs.BO, rs.CY, rs.DEE])
        self.assertEqual(by_person[rs.BO]["sources"], ["codex"])
        self.assertEqual(by_person[rs.BO]["periods_in_window"], ["2026-11"])
        self.assertEqual(by_person[rs.BO]["periods_published"], rs.PERIODS)
        self.assertEqual(by_person[rs.CY]["windows"], [{"source": "cursor", "covered_from": "2026-11-01T00:00:00Z",
                                                        "covered_through": rs.CY_NOV_COVERED_THROUGH, "scans": 1}])
        self.assertEqual(by_person[rs.DEE]["state"], "missing")
        self.assertEqual(cov["gaps"], [
            {"person": rs.CY, "kind": "coverage_ends_before_period_end", "detail": "cursor through 2026-11-25"},
            {"person": rs.DEE, "kind": "missing", "detail": ""}])
        september = self.run_json("report", "inputs", "--period", "2026-09")
        kinds = sorted(set((g["person"], g["kind"]) for g in september["coverage"]["gaps"]))
        self.assertIn((rs.ANN, "months_not_published"), kinds)
        self.assertIn((rs.ANN, "no_coverage_in_window"), kinds)
        self.assertEqual(september["totals"]["episodes"], 0)

    def test_readers_who_publish_nothing_are_listed_and_are_not_gaps(self):
        before = self.run_json("report", "inputs", "--period", "2026-11")
        self.assertEqual(rs.readers_join_roster(self.made), [rs.RAE, rs.TOM])
        self.run_json("sync")
        doc = self.run_json("report", "inputs", "--period", "2026-11")
        cov = doc["coverage"]
        self.assertEqual((cov["published"], cov["missing"], cov["unreadable"], cov["readers"]),
                         (rs.PEOPLE, [rs.DEE], [], [rs.RAE, rs.TOM]))
        self.assertEqual(cov["gaps"], before["coverage"]["gaps"])
        self.assertEqual(sorted(set(g["person"] for g in cov["gaps"])), [rs.CY, rs.DEE])
        rows = dict((p["person"], p) for p in cov["people"])
        self.assertEqual(sorted(rows), [rs.ANN, rs.BO, rs.CY, rs.DEE, rs.RAE, rs.TOM])
        self.assertEqual((rows[rs.RAE]["state"], rows[rs.RAE]["sources"], rows[rs.RAE]["windows"]),
                         ("reader", [], []))
        for key in ("totals", "usage", "people", "augmentations", "habits", "token_data", "private"):
            self.assertEqual(doc[key], before[key], key)
        team = self.run_json("report", "inputs", "--period", "2026-11", "--team", "platform")
        self.assertEqual((team["coverage"]["readers"], team["coverage"]["missing"]), ([rs.TOM], []))
        code, out, _ = self.cli("report", "inputs", "--period", "2026-11")
        self.assertEqual(code, 0)
        self.assertIn("Published 3, missing 1, unreadable 0, readers who do not publish 2; 2 gaps", out)
        # The team-scoped reader gets the same list.
        tom = self.made["team_reader_home"]
        self.run_json("sync", home=tom)
        theirs = self.run_json("report", "inputs", "--period", "2026-11", home=tom)["coverage"]
        self.assertEqual((theirs["readers"], theirs["missing"], theirs["unreadable"]),
                         ([rs.RAE, rs.TOM], [rs.DEE], [rs.CY]))

    def test_a_scanned_month_with_nothing_published_is_not_a_gap(self):
        # Ann published October and November. Her November scan ran into the first days of December
        # and found nothing to share there: December is not "not published". Bo's scans stop in
        # November, so for him December is a gap.
        import report  # noqa: PLC0415
        index = {"people": [{"person": p, "name": "", "state": "published", "periods": list(rs.PERIODS),
                             "last_published": "2026-12-02T08:00:00Z"} for p in (rs.ANN, rs.BO)]}
        sc = {"published": [rs.ANN, rs.BO], "missing": [], "unreadable": [], "readers": []}

        def scan(person, end):
            return {"person": person, "source": "claude-code", "captured_start": "2026-11-02T08:00:00Z",
                    "captured_end": end}

        cov = report._coverage(index, sc, [scan(rs.ANN, "2026-12-02T08:00:00Z"), scan(rs.BO, "2026-11-30T08:00:00Z")],
                               [], ["2026-11", "2026-12"], "2026-12-02T09:00:00Z")
        self.assertEqual(cov["gaps"], [
            {"person": rs.BO, "kind": "months_not_published", "detail": "2026-12"},
            {"person": rs.BO, "kind": "coverage_ends_before_period_end", "detail": "claude-code through 2026-11-30"}])
        self.assertEqual([p["periods_in_window"] for p in cov["people"]], [["2026-11"], ["2026-11"]])

    def test_team_filter_restricts_people(self):
        doc = self.run_json("report", "inputs", "--period", "2026-11", "--team", "platform")
        self.assertEqual(doc["coverage"]["published"], [rs.ANN, rs.BO])
        self.assertEqual(doc["coverage"]["missing"], [])
        self.assertEqual([p["person"] for p in doc["people"]], [rs.ANN, rs.BO])
        self.assertEqual(doc["totals"], {"episodes": 4, "sessions": 4, "tool_calls": 95, "tokens": 2300,
                                         "active_minutes": 95, "people": 2})
        self.assertEqual([g["key"] for g in doc["usage"]["by_team"]], ["platform"])
        self.assertNotIn(rs.CY, json.dumps(doc))
        one = self.run_json("report", "inputs", "--period", "2026-11", "--person", rs.CY)
        self.assertEqual([p["person"] for p in one["people"]], [rs.CY])
        self.assertEqual(one["totals"]["tool_calls"], 97)

    def test_person_sections_token_data_and_private_counts(self):
        doc = self.run_json("report", "inputs", "--period", "2026-11", "--recent", "1")
        ann, bo, cy = doc["people"]
        self.assertEqual(ann["totals"], {"episodes": 2, "sessions": 2, "tool_calls": 55, "tokens": 2300,
                                         "active_minutes": 55})
        self.assertEqual((ann["name"], ann["teams"]), ("Ann Lee", ["platform"]))
        self.assertEqual([(w["key"], w["episodes"]) for w in ann["work_types"]], [("Feature work", 1), ("Review", 1)])
        self.assertEqual(ann["top_augmentations"], [{"kind": "skill", "name": "review", "calls": 5, "sessions": 2},
                                                    {"kind": "agent", "name": "explorer", "calls": 2, "sessions": 1}])
        self.assertEqual(ann["habits"]["2026-11"]["test_runs"], 6)
        self.assertEqual(ann["narrative"]["2026-11"]["workflows"][0]["title"], "Small steps")
        self.assertEqual(ann["recent_episodes"], [
            {"id": "a4a4a4a4a4a4a4a4:1", "started": "2026-11-17T09:00:00Z", "source": "claude-code",
             "work_type": "Review", "activity": "review", "objective": "Synthetic objective a4 1",
             "summary": "Synthetic summary for review."}])
        self.assertEqual(len(cy["recent_episodes"]), 1)
        self.assertEqual(ann["private"], {"episodes": 1, "sessions": 1, "tool_calls": 3})
        self.assertEqual(doc["private"], [{"person": rs.ANN, "episodes": 1, "sessions": 1, "tool_calls": 3},
                                          {"person": rs.BO, "episodes": 0, "sessions": 0, "tool_calls": 0},
                                          {"person": rs.CY, "episodes": 0, "sessions": 0, "tool_calls": 0}])
        self.assertEqual([(t["source"], t["has_token_data"]) for t in doc["token_data"]],
                         [("claude-code", True), ("codex", False), ("cursor", False)])
        both = self.run_json("report", "inputs", "--since", "100000d")
        self.assertEqual(both["private"][1], {"person": rs.BO, "episodes": 2, "sessions": 1, "tool_calls": 7})
        self.assertEqual(sorted(both["people"][0]["habits"]), rs.PERIODS)

    def test_people_are_listed_by_slug_never_by_a_number(self):
        seen = 0
        for argv in (["--period", "2026-11"], ["--period", "2026-10"], ["--since", "100000d"]):
            doc = self.run_json("report", "inputs", *argv)
            for path, keys in rs.people_lists(doc):
                seen += 1
                self.assertEqual(keys, sorted(keys), path)
            self.assertEqual([p["person"] for p in doc["people"]], rs.PEOPLE)
        self.assertGreater(seen, 15)

    def test_team_scoped_reader_sees_the_other_team_as_unreadable(self):
        tom = self.made["team_reader_home"]
        self.run_json("sync", home=tom)
        doc = self.run_json("report", "inputs", "--period", "2026-11", home=tom)
        self.assertEqual(doc["coverage"]["unreadable"], [rs.CY])
        self.assertEqual(doc["coverage"]["published"], [rs.ANN, rs.BO])
        self.assertIn({"person": rs.CY, "kind": "unreadable", "detail": ""}, doc["coverage"]["gaps"])
        self.assertEqual(doc["totals"]["tool_calls"], 95)

    def test_inputs_needs_a_window(self):
        code, _, err = self.cli("report", "inputs", "--json")
        self.assertEqual(code, 1)
        self.assertIn("--since", err)
        code, out, _ = self.cli("report", "inputs", "--period", "2026-11")
        self.assertEqual(code, 0)
        self.assertIn("Published 3, missing 1, unreadable 0", out)


@needs_age
class ReportSaveTest(ReportCase):
    def setUp(self):
        ReportCase.setUp(self)
        self.made = rs.build_team_vault(self, team_reader=True)
        self.run_json("sync")

    def test_save_round_trip(self):
        self.assertEqual(self.run_json("report", "list")["reports"], [])
        saved = self.run_json("report", "save", "--dir", self.write_dir())
        self.assertEqual(saved["id"], REPORT_ID)
        self.assertEqual(saved["generated_by"], "rae-example-com")
        self.assertEqual(saved["written"], ["reports/%s/report.json.age" % REPORT_ID,
                                            "reports/%s/report.md.age" % REPORT_ID,
                                            "reports/%s/report.html.age" % REPORT_ID])
        self.assertEqual((saved["replaced"], saved["team_md"], saved["recipients"]), (False, False, 1))

        vault = self.vault()
        self.assertEqual(vault.list(layout.report_dir(REPORT_ID)),
                         ["report.html.age", "report.json.age", "report.md.age"])
        for rel in saved["written"]:
            raw = vault.read(rel)
            self.assertNotIn(b"November", raw)
            self.assertNotIn(b"Ann Lee", raw)
            with self.assertRaises(agecrypt.CryptError):
                store.read_decrypted(vault, rel, self.made["outsider_key"])
        with as_home(self.made["team_reader_home"]):
            with self.assertRaises(agecrypt.CryptError):
                store.read_decrypted(vault, saved["written"][0])
        with as_home(self.data):
            stored = json.loads(store.read_decrypted(vault, saved["written"][0]).decode("utf-8"))
            self.assertEqual(store.read_decrypted(vault, saved["written"][1]).decode("utf-8"), REPORT_MD)
        schema.check(stored, "report")
        self.assertEqual(stored["id"], REPORT_ID)
        self.assertRegex(stored["generated_at"], r"^\d{4}-\d{2}-\d{2}T")

        self.assertEqual(self.run_json("report", "list")["reports"], [])
        self.run_json("sync")
        listed = self.run_json("report", "list")["reports"]
        self.assertEqual([(r["id"], r["title"], r["people"], r["team_md"]) for r in listed],
                         [(REPORT_ID, "November team report", 3, False)])
        shown = self.run_json("report", "show", REPORT_ID)
        self.assertEqual((shown["report"], shown["markdown"], shown["team_markdown"]), (stored, REPORT_MD, None))
        code, out, _ = self.cli("report", "show", REPORT_ID)
        self.assertEqual(out, REPORT_MD)

        events = audit.read(vault, jsonio.now_iso()[:7])
        self.assertEqual([(e["event"], e["target"], e["actor"], e["data"]) for e in events],
                         [("report.save", REPORT_ID, "rae@example.com", {"people": 3, "team_md": False})])

        # The team-scoped reader sees that a report exists but cannot open it.
        tom = self.made["team_reader_home"]
        self.assertEqual(self.run_json("sync", home=tom)["shared"]["reports_unreadable"], [REPORT_ID])
        tom_list = self.run_json("report", "list", home=tom)
        self.assertEqual((tom_list["reports"], tom_list["unreadable"]), ([], [REPORT_ID]))
        code, _, _ = self.cli("report", "show", REPORT_ID, home=tom)
        self.assertEqual(code, 1)

    def test_coverage_may_list_readers_and_older_reports_without_the_list_stay_valid(self):
        schema.check(dict(report_doc(), id="x", generated_at="2026-12-01T00:00:00Z", generated_by="rae"), "report")
        with_readers = report_doc()
        with_readers["coverage"]["readers"] = [rs.RAE, rs.TOM]
        saved = self.run_json("report", "save", "--dir", self.write_dir(with_readers))
        self.run_json("sync")
        shown = self.run_json("report", "show", saved["id"])
        self.assertEqual(shown["report"]["coverage"]["readers"], [rs.RAE, rs.TOM])
        for bad in (["Rae Diaz"], "rae-example-com", [1]):
            broken = report_doc()
            broken["coverage"]["readers"] = bad
            code, _, err = self.cli("report", "save", "--dir", self.write_dir(broken, name="bad"))
            self.assertEqual(code, 2, bad)
            self.assertIn("readers", err)

    def test_given_fields_are_kept_and_a_second_save_replaces(self):
        doc = report_doc(id="2026-11-custom", generated_at="2026-12-01T00:00:00Z", generated_by="someone-else")
        saved = self.run_json("report", "save", "--dir", self.write_dir(doc))
        self.assertEqual((saved["id"], saved["generated_at"], saved["generated_by"], saved["replaced"]),
                         ("2026-11-custom", "2026-12-01T00:00:00Z", "someone-else", False))
        again = self.run_json("report", "save", "--dir", self.write_dir(doc, markdown="# Second\n"))
        self.assertTrue(again["replaced"])
        self.run_json("sync")
        self.assertEqual(self.run_json("report", "show", "2026-11-custom")["markdown"], "# Second\n")

    def test_team_md_naming_a_person_is_blocked(self):
        for text in ("# Report\n\nAnn Lee leads on tests.\n", "# Report\n\nAsk Cy about the docs skill.\n",
                     "# Report\n\nContact bo.kim@example.com.\n", "# Report\n\nSee %s.\n" % rs.DEE,
                     "# Report\n\nann lee again.\n"):
            code, out, err = self.cli("report", "save", "--dir", self.write_dir(team=text), "--team-md",
                                      "--allow-small-team", "--json")
            self.assertEqual((code, out), (2, ""), text)
            self.assertIn("line 3", err)
        self.assertEqual(self.vault().list(layout.REPORTS_DIR), [])
        self.assertEqual(audit.read(self.vault(), jsonio.now_iso()[:7]), [])

    def test_team_md_for_a_small_team_is_blocked_unless_accepted(self):
        """Fewer than four people published: an unencrypted version cannot hide who is who."""
        folder = self.write_dir(team=TEAM_MD)
        code, out, err = self.cli("report", "save", "--dir", folder, "--team-md", "--json")
        self.assertEqual((code, out), (2, ""))
        for phrase in ("blocked", "unencrypted", "only 3 people", "fewer than 4", "--allow-small-team"):
            self.assertIn(phrase, err)
        self.assertEqual(self.vault().list(layout.REPORTS_DIR), [])           # nothing was written,
        self.assertEqual(audit.read(self.vault(), jsonio.now_iso()[:7]), [])  # not even the encrypted report
        # The encrypted report alone is not affected.
        self.assertFalse(self.run_json("report", "save", "--dir", folder)["small_team_accepted"])
        # Four people published in the period: no flag needed.
        doc = report_doc()
        doc["coverage"] = dict(doc["coverage"], published=list(rs.PEOPLE) + [rs.DEE], missing=[])
        saved = self.run_json("report", "save", "--dir", self.write_dir(doc, team=TEAM_MD, name="four"), "--team-md")
        self.assertEqual((saved["team_md"], saved["small_team_accepted"]), (True, False))
        # Accepting it is recorded in the audit log.
        self.run_json("report", "save", "--dir", folder, "--team-md", "--allow-small-team")
        events = audit.read(self.vault(), jsonio.now_iso()[:7])
        self.assertEqual([e["data"] for e in events],
                         [{"people": 3, "team_md": False}, {"people": 3, "team_md": True},
                          {"people": 3, "team_md": True, "small_team_accepted": True}])

    def test_clean_team_md_is_stored_in_clear(self):
        saved = self.run_json("report", "save", "--dir", self.write_dir(team=TEAM_MD), "--team-md",
                              "--allow-small-team")
        self.assertTrue(saved["team_md"])
        self.assertTrue(saved["small_team_accepted"])
        self.assertEqual(saved["written"][-1], "reports/%s/team.md" % REPORT_ID)
        vault = self.vault()
        self.assertEqual(vault.read(layout.report_team_md(REPORT_ID)).decode("utf-8"), TEAM_MD)
        self.run_json("sync")
        self.assertEqual(self.run_json("report", "show", REPORT_ID)["team_markdown"], TEAM_MD)
        self.assertTrue(self.run_json("report", "list")["reports"][0]["team_md"])
        # Someone who cannot open the encrypted report still gets the team version, which is in clear.
        tom = self.made["team_reader_home"]
        self.assertEqual(self.run_json("sync", home=tom)["shared"]["reports_unreadable"], [REPORT_ID])
        tom_list = self.run_json("report", "list", home=tom)
        self.assertEqual((tom_list["reports"], tom_list["team_md_only"]), ([], [REPORT_ID]))
        tom_view = self.run_json("report", "show", REPORT_ID, home=tom)
        self.assertEqual((tom_view["report"], tom_view["markdown"], tom_view["team_markdown"]), (None, "", TEAM_MD))
        self.assertEqual(self.run_json("report", "list")["team_md_only"], [])
        # Saving again without --team-md withdraws the clear copy.
        self.run_json("report", "save", "--dir", self.write_dir())
        self.assertFalse(vault.exists(layout.report_team_md(REPORT_ID)))
        code, _, err = self.cli("report", "save", "--dir", self.write_dir(name="noteam"), "--team-md")
        self.assertEqual(code, 1)
        self.assertIn("team.md", err)

    def test_invalid_reports_are_refused(self):
        bad = report_doc(coverage={"published": ["Not A Slug"], "missing": [], "unreadable": []})
        code, out, err = self.cli("report", "save", "--dir", self.write_dir(bad), "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("coverage.published", err)
        extra = report_doc(ranking=[rs.ANN, rs.BO])
        self.assertEqual(self.cli("report", "save", "--dir", self.write_dir(extra))[0], 2)
        no_end = report_doc()
        del no_end["period_end"]
        self.assertEqual(self.cli("report", "save", "--dir", self.write_dir(no_end))[0], 2)
        self.assertEqual(self.cli("report", "save", "--dir", self.write_dir(markdown=None, name="nomd"))[0], 1)
        self.assertEqual(self.cli("report", "save", "--dir", os.path.join(self.tmp, "absent"))[0], 1)
        self.assertEqual(self.vault().list(layout.REPORTS_DIR), [])

    def test_an_added_reader_opens_an_old_report_and_blocks_no_save(self):
        saved = self.run_json("report", "save", "--dir", self.write_dir())
        with as_home(self.data):
            other_path = os.path.join(self.tmp, "other.key")
            other = agecrypt.keygen(other_path)
            vault = open_vault(config.load())
            rel = layout.report_json(saved["id"])
            before = vault.read(rel)
            with self.assertRaises(agecrypt.CryptError):
                store.read_decrypted(vault, rel, other_path)
        self.run_json("readers", "add", "--name", "Sam Roe", "--email", "sam@example.com", "--key", other,
                      "--scope", "all")
        with as_home(self.data):
            self.assertEqual(vault.read(rel), before)                        # nothing was re-encrypted
            self.assertEqual(json.loads(store.read_decrypted(vault, rel, other_path).decode("utf-8"))["id"],
                             saved["id"])
        again = self.run_json("report", "save", "--dir", self.write_dir())
        self.assertEqual(again["recipients"], 1)                             # the `all` scope key, as before

    def test_a_key_recovered_without_the_old_one_blocks_the_save_until_confirmed(self):
        with as_home(self.data):
            os.rename(paths.reader_key(), paths.reader_key() + ".lost")
            grants.recover(open_vault(config.load()), "all", "Rae Diaz", "rae@example.com", agecrypt.keygen())
        code, _, err = self.cli("report", "save", "--dir", self.write_dir())
        self.assertEqual(code, 2)
        self.assertIn("generation 2 was started with `readers recover`", err)
        with as_home(self.data):
            self.assertFalse(open_vault(config.load()).exists(layout.report_json(REPORT_ID)))   # nothing written
        self.run_json("readers", "confirm")
        self.assertEqual(self.run_json("report", "save", "--dir", self.write_dir())["recipients"], 1)

@needs_git
@needs_age
class ReportSaveGitTest(ReportCase):
    def test_save_is_one_commit_in_the_remote(self):
        made = rs.build_team_vault(self, vault_type="git")
        self.run_json("sync")
        before = remote_files(made["url"])
        self.run_json("report", "save", "--dir", self.write_dir(team=TEAM_MD), "--team-md", "--allow-small-team")
        added = sorted(set(remote_files(made["url"])) - set(before))
        self.assertEqual(added, [".agentscan/audit/%s.jsonl" % jsonio.now_iso()[:7],
                                 "reports/%s/report.html.age" % REPORT_ID, "reports/%s/report.json.age" % REPORT_ID,
                                 "reports/%s/report.md.age" % REPORT_ID, "reports/%s/team.md" % REPORT_ID])
        self.run_json("sync")
        self.assertEqual([r["id"] for r in self.run_json("report", "list")["reports"]], [REPORT_ID])


if __name__ == "__main__":
    unittest.main()
