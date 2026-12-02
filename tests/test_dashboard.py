"""The reader's static dashboard: built from the query/report functions over the synthetic team vault,
self-contained, safely embedded, never ordered by a number."""

import json
import os
import re
import stat
from unittest import mock

from tests import reader_support as rs
from tests.vault_support import needs_age

import dashboard
import jsonio
import paths

E = rs.EXPECTED
PLANTED = '</script><script>alert(1)</script> and <img src=x onerror="alert(2)"> & more'
DATA = re.compile(r'<script type="application/json" id="agentscan-data">(.*?)</script>', re.S)


_plain_episode = rs.episode


def planted_episode(row):
    doc = _plain_episode(row)
    if doc["id"] == rs.thread_hash("a3") + ":1":
        doc["objective"] = PLANTED
        doc["summary"] = "Summary with <b>bold</b> markup."
    return doc


@needs_age
class DashboardCase(rs.ReaderCase):
    team_reader = False

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(rs, "episode", planted_episode)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.made = rs.build_team_vault(self)
        self.run_json("sync")

    def build(self, *argv):
        with rs.fixed_now():
            return self.run_json("dashboard", "build", *argv)

    def page(self, result):
        with open(result["path"], encoding="utf-8") as handle:
            return handle.read()

    def embedded(self, text):
        found = DATA.findall(text)
        self.assertEqual(len(found), 1)
        return json.loads(found[0])


class BuildTest(DashboardCase):
    def test_default_file_is_under_the_reader_cache_and_private(self):
        result = self.build()
        self.assertEqual(result["path"], paths.reader_cache("dashboard.html"))
        self.assertTrue(result["inside_reader_cache"])
        self.assertTrue(os.path.isfile(result["path"]))
        self.assertEqual(stat.S_IMODE(os.stat(result["path"]).st_mode) & 0o077, 0)
        self.assertEqual(result["bytes"], os.path.getsize(result["path"]))
        self.assertIn("as sensitive as the reader cache", result["warning"])

    def test_totals_equal_the_hand_counted_vault(self):
        result = self.build()
        data = self.embedded(self.page(result))
        self.assertEqual(data["totals"], E["totals"])
        self.assertEqual(result["totals"], E["totals"])
        self.assertTrue(data["window"]["all_published"])
        self.assertEqual(data["window"]["start"], "2026-10-01T00:00:00Z")
        for by, key in (("by_week", "week"), ("by_source", "source"), ("by_work_type", "work_type"),
                        ("by_activity", "activity"), ("by_team", "team")):
            got = dict((g["key"], dict((k, v) for k, v in g.items() if k != "key")) for g in data["usage"][by])
            self.assertEqual(got, E[key], by)
        self.assertEqual(len(data["episodes"]), 12)
        self.assertEqual((data["episodes_total"], data["episodes_truncated"]), (12, False))
        items = dict(((a["kind"], a["name"]), (a["calls"], a["sessions"], a["people_list"]))
                     for a in data["augmentations"]["items"])
        self.assertEqual(items, E["augmentations"])
        medians = data["habits"]["2026-11"]["medians"]
        for name, value in E["habit_medians_2026-11"].items():
            self.assertEqual(medians[name], value)
        self.assertEqual(dict((s["source"], s["has_token_data"]) for s in data["token_data"]), rs.TOKEN_SOURCES)
        self.assertRegex(data["synced_at"], r"^\d{4}-\d{2}-\d{2}T")

    def test_coverage_lists_missing_people_as_plain_status(self):
        data = self.embedded(self.page(self.build()))
        self.assertEqual(data["coverage"]["published"], rs.PEOPLE)
        self.assertEqual(data["coverage"]["missing"], [rs.DEE])
        self.assertEqual([p["person"] for p in data["people"]], list(rs.ALL_SLUGS))
        self.assertEqual(dict((p["person"], p["state"]) for p in data["people"])[rs.DEE], "missing")

    def test_readers_who_publish_nothing_are_shown_as_readers_without_gap_language(self):
        self.assertEqual(self.embedded(self.page(self.build()))["coverage"]["readers"], [])
        self.assertEqual(rs.readers_join_roster(self.made), [rs.RAE])
        self.run_json("sync")
        result = self.build()
        text = self.page(result)
        data = self.embedded(text)
        self.assertEqual(result["people"], {"published": rs.PEOPLE, "missing": [rs.DEE], "unreadable": [],
                                            "readers": [rs.RAE]})
        self.assertEqual((data["coverage"]["readers"], data["coverage"]["missing"]), ([rs.RAE], [rs.DEE]))
        self.assertEqual([p["person"] for p in data["people"]], list(rs.ALL_SLUGS) + [rs.RAE])
        states = dict((p["person"], p["state"]) for p in data["people"])
        self.assertEqual((states[rs.RAE], states[rs.DEE]), ("reader", "missing"))
        self.assertEqual([g["person"] for g in data["coverage"]["gaps"] if g["person"] == rs.RAE], [])
        self.assertEqual(data["totals"], E["totals"])
        # The page has a label for the state, and counts publishers without the readers.
        template = DATA.sub("", text)
        self.assertIn('reader: "Reader"', template)
        self.assertIn("PUBLISHERS = D.people.length - READERS", template)
        self.assertNotIn('" of " + D.people.length', template)
        # Nor does the totals tile count readers, and counts of one read as singular.
        self.assertNotIn("D.people.length + \" on the roster", template)
        self.assertIn('"of " + PUBLISHERS + " expected to publish"', template)
        self.assertIn('" more is a reader and publishes nothing."', template)
        self.assertIn('e.prompts === 1 ? " prompt" : " prompts"', template)
        code, out, _ = self.cli("dashboard", "build")
        self.assertEqual(code, 0)
        self.assertIn("nothing published 1, not readable 0, readers who do not publish 1", out)

    def test_period_and_since(self):
        month = self.embedded(self.page(self.build("--period", "2026-11")))
        self.assertEqual(month["totals"], E["month"]["2026-11"])
        self.assertFalse(month["window"]["all_published"])
        recent = self.embedded(self.page(self.build("--since", "20d")))
        self.assertEqual(recent["totals"], E["since_20d"])
        code, _out, err = self.cli("dashboard", "build", "--since", "20d", "--period", "2026-11")
        self.assertEqual(code, 1)
        self.assertIn("not both", err)

    def test_people_are_alphabetical_everywhere(self):
        data = self.embedded(self.page(self.build()))
        lists = rs.people_lists(data)
        self.assertTrue(lists)
        for path, persons in lists:
            self.assertEqual(persons, sorted(persons), path)
        self.assertEqual([p["person"] for p in data["habits"]["2026-11"]["people"]], rs.PEOPLE)

    def test_no_rank_or_score_fields(self):
        text = self.page(self.build())
        data = self.embedded(text)

        def keys(doc):
            if isinstance(doc, dict):
                for key, value in doc.items():
                    yield key
                    for inner in keys(value):
                        yield inner
            elif isinstance(doc, list):
                for item in doc:
                    for inner in keys(item):
                        yield inner
        for key in set(keys(data)):
            self.assertNotRegex(key, r"rank|score|grade|top_|leader")
        template = DATA.sub("", text).lower()
        for word in ("leaderboard", "top performer", "best ", "worst"):
            self.assertNotIn(word, template)
        self.assertNotIn(".sort(function (a, b) { return b", text)

    def test_team_restricts_people(self):
        result = self.build("--team", "web")
        data = self.embedded(self.page(result))
        self.assertEqual([p["person"] for p in data["people"]], [rs.CY, rs.DEE])
        self.assertEqual(data["totals"], E["team"]["web"])
        self.assertEqual(set(e["person"] for e in data["episodes"]), set([rs.CY]))
        self.assertEqual(result["people"], {"published": [rs.CY], "missing": [rs.DEE], "unreadable": [],
                                            "readers": []})
        text = self.page(result)
        for name in ("Ann Lee", "Bo Kim", rs.ANN, rs.BO):
            self.assertNotIn(name, text)

    def test_max_episodes_truncates_the_list_but_not_the_totals(self):
        result = self.build("--max-episodes", "5")
        data = self.embedded(self.page(result))
        self.assertEqual(len(data["episodes"]), 5)
        self.assertTrue(data["episodes_truncated"])
        self.assertEqual(data["totals"], E["totals"])
        self.assertEqual(data["episodes"][0]["started"], "2026-11-24T09:00:00Z")

    def test_needs_a_synced_cache(self):
        import shutil
        shutil.rmtree(paths.reader_cache())
        code, _out, err = self.cli("dashboard", "build")
        self.assertEqual(code, 1)
        self.assertIn("sync", err)


class SelfContainedTest(DashboardCase):
    def test_no_network_of_any_kind(self):
        text = self.page(self.build())
        outside = DATA.sub("", text)
        self.assertNotRegex(outside, r"(?i)https?:")
        self.assertNotRegex(outside, r"(?i)\bsrc\s*=")
        self.assertNotIn("@import", outside)
        self.assertNotRegex(outside, r"(?i)url\(")
        for call in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "import(", "<link",
                     "<iframe", "<img", "<object", "<embed", "<form", "innerHTML", "document.write", "eval("):
            self.assertNotIn(call, outside, call)
        for href in re.findall(r'href\s*=\s*"([^"]*)"', outside):
            self.assertTrue(href.startswith("#"), href)
        self.assertIn("default-src 'none'", outside)
        self.assertEqual(len(re.findall(r"<script\b", text)), 2)

    def test_whole_file_has_no_remote_reference(self):
        text = self.page(self.build())
        self.assertNotRegex(text, r"""(?i)(src|href)\s*=\s*["']?\s*(https?:)?//""")

    def test_planted_markup_appears_only_escaped(self):
        text = self.page(self.build())
        self.assertNotIn("<script>alert(1)", text)
        self.assertNotIn("</script><script>", text)
        self.assertNotIn("<img", text)
        self.assertNotIn("<b>bold", text)
        self.assertEqual(text.count("</script>"), 2)
        self.assertIn("\\u003c/script\\u003e\\u003cscript\\u003ealert(1)", text)
        objectives = [e["objective"] for e in self.embedded(text)["episodes"]]
        self.assertIn(PLANTED, objectives)

    def test_embed_json_escapes_every_dangerous_character(self):
        raw = {"t": "</script> <!-- & \u2028 \u2029 ]]>"}
        text = dashboard.embed_json(raw)
        for char in ("<", ">", "&", "\u2028", "\u2029"):
            self.assertNotIn(char, text)
        self.assertEqual(json.loads(text), raw)

    def test_org_name_is_escaped_in_the_title(self):
        index = jsonio.read_json(paths.reader_cache("index.json"))
        index["org"] = 'Ex</title><script>alert(3)</script> /*AGENTSCAN_DATA*/ "Org"'
        with rs.fixed_now():
            data = dashboard.build_data(index)
        text = dashboard.render(data)
        self.assertNotIn("<script>alert(3)", text)
        self.assertIn("Ex&lt;/title&gt;&lt;script&gt;alert(3)", text)
        self.assertEqual(self.embedded(text)["org"], index["org"])


class OutTest(DashboardCase):
    def test_out_outside_the_cache_is_allowed_and_warns(self):
        target = os.path.join(self.tmp, "elsewhere", "team.html")
        os.makedirs(os.path.dirname(target))
        with rs.fixed_now():
            code, out, err = self.cli("dashboard", "build", "--out", target)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isfile(target))
        self.assertIn("WARNING", out)
        self.assertIn("as sensitive as the reader cache", out)
        self.assertIn("outside the reader cache", out)
        result = self.build("--out", target)
        self.assertFalse(result["inside_reader_cache"])
        self.assertIn("do not commit", result["warning"])

    def test_default_run_prints_the_warning_too(self):
        with rs.fixed_now():
            code, out, _err = self.cli("dashboard", "build")
        self.assertEqual(code, 0)
        self.assertIn("WARNING", out)

    def test_out_inside_the_repository_is_refused(self):
        target = os.path.join(dashboard.REPO, "dashboard-test-output.html")
        code, _out, err = self.cli("dashboard", "build", "--out", target)
        self.assertEqual(code, 1)
        self.assertIn("inside the agentscan repository", err)
        self.assertFalse(os.path.exists(target))

    def test_out_directory_and_missing_parent(self):
        result = self.build("--out", self.tmp)
        self.assertEqual(result["path"], os.path.join(self.tmp, "dashboard.html"))
        code, _out, err = self.cli("dashboard", "build", "--out", os.path.join(self.tmp, "nope", "x.html"))
        self.assertEqual(code, 1)
        self.assertIn("does not exist", err)
