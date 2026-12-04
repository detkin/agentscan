"""The HTML report: the counted document behind it (scripts/reportdoc.py), the page a saved report stores,
the reader's paginated index, and a person's private page."""

import json
import os
import re

from tests import reader_support as rs
from tests.fixtures.analysis import write_analysis, write_narrative
from tests.fixtures.case import FixtureHomeCase
from tests.test_report import ReportCase, report_doc
from tests.vault_support import needs_age

import jsonio  # noqa: E402
import paths  # noqa: E402
import reportdoc  # noqa: E402
import reporthtml  # noqa: E402
from vault import layout  # noqa: E402

DATA = re.compile(r'<script type="application/json" id="(?:report|index)-data">.*?</script>', re.S)
SVG_NS = "http://www.w3.org/2000/svg"


def row(person, thread, ordinal, work_type, calls, tokens, uses=(), started="2026-11-03T09:00:00Z", project=""):
    return {"id": "%s:%d" % (thread, ordinal), "person": person, "thread": thread, "source": "claude-code",
            "objective": "Objective %s %d" % (thread[:2], ordinal), "summary": "", "work_type": work_type,
            "activity": "coding", "project": project, "started": started, "tool_calls": calls, "tokens": tokens,
            "active_minutes": 10, "work_mix": {"edit:code": calls},
            "augmentations": [{"kind": k, "name": n, "calls": c} for k, n, c in uses]}


A1, A2, B1 = "a" * 16, "b" * 16, "c" * 16
ROWS = [row("ann", A1, 1, "Feature work", 30, 3000, [("skill", "review", 2)], project="api"),
        row("ann", A2, 1, "Bug fixing", 10, 1000, [("mcp", "tracker", 4)]),
        row("bo", B1, 1, "Feature work", 60, 6000, [("skill", "review", 1)])]
SUMMARIES = [{"person": "ann", "period": "2026-11", "private": {"episodes": 1, "sessions": 1, "tool_calls": 5},
              "narrative": {"workflows": [{"title": "Spec then build", "description": "d", "episodes": 2,
                                           "episode_ids": [A1 + ":1", A2 + ":1"]}], "patterns": [], "try_next": []}},
             {"person": "bo", "period": "2026-11", "private": {}, "narrative": {"workflows": [
                 {"title": "Spec then build", "description": "d", "episodes": 1, "episode_ids": [B1 + ":1"]}],
                 "patterns": [], "try_next": []}}]
PEOPLE = [{"person": "ann", "name": "Ann", "role": "engineer", "teams": ["web"]},
          {"person": "bo", "name": "Bo", "role": "pm", "teams": ["web", "data"]}]
META = {"title": "T", "kind": "team", "period_start": "2026-11-01T00:00:00Z", "period_end": "2026-11-30T23:59:59Z",
        "generated_at": "2026-12-01T00:00:00Z"}


class DocTest(ReportCase):

    def build(self, authored=None):
        cov = [{"source": "claude-code", "captured_start": "2026-10-01T00:00:00Z", "captured_end": "2026-11-10T00:00:00Z"},
               {"source": "claude-code", "captured_start": "2026-11-05T00:00:00Z", "captured_end": "2026-11-20T00:00:00Z"}]
        return reportdoc.report(META, PEOPLE, ROWS, SUMMARIES, cov, authored)

    def test_totals_and_cards_are_counted(self):
        doc = self.build()
        self.assertEqual(doc["totals"], {"episodes": 3, "sessions": 3, "tokens": 10000, "tool_calls": 100,
                                         "projects": 1, "wall_time_seconds": 1800})
        (wf,) = doc["workflows"]
        self.assertEqual((wf["title"], wf["episodes"], wf["tool_calls"], wf["tokens"]), ("Spec then build", 3, 100, 10000))
        self.assertEqual(wf["people"], [{"name": "Bo", "tokens": 6000}, {"name": "Ann", "tokens": 4000}])
        self.assertEqual([(t["label"], t["tool_calls"]) for t in doc["work_types"]], [("Feature work", 90), ("Bug fixing", 10)])
        review = [a for a in doc["augmentations"] if a["name"] == "review"][0]
        self.assertEqual((review["calls"], review["sessions"], review["people"]),
                         (3, 2, [{"name": "Ann", "calls": 2}, {"name": "Bo", "calls": 1}]))
        self.assertEqual(doc["private"], {"sessions": 1, "episodes": 1, "tokens": 0, "tool_calls": 5})

    def test_people_teams_and_roles_get_their_own_documents(self):
        doc = self.build({"roles": {"ann": "Engineering", "bo": "Product"}})
        self.assertEqual([p["doc"]["totals"]["tool_calls"] for p in doc["people"]], [40, 60])
        self.assertEqual([(s["name"], s["people"], s["doc"]["totals"]["tool_calls"]) for s in doc["team_sections"]],
                         [("data", ["Bo"], 60), ("web", ["Ann", "Bo"], 100)])
        self.assertEqual([(s["category"], s["people"]) for s in doc["role_sections"]],
                         [("Engineering", ["Ann"]), ("Product", ["Bo"])])
        self.assertEqual(doc["people"][0]["role_category"], "Engineering")

    def test_coverage_spans_are_clipped_and_merged(self):
        self.assertEqual(self.build()["coverage"]["sources"], [{"source": "claude-code", "covered": [
            {"start": "2026-11-01T00:00:00Z", "end": "2026-11-20T00:00:00Z"}]}])

    def test_authored_sections_use_display_names(self):
        doc = self.build({"comparison": {"summary": "s", "assessments": [
            {"name": "ann", "pattern": "Spec first", "assessment": "a", "strengths": ["tests"], "growth_areas": ["g"]}]},
            "recommendations": [{"title": "Use review", "person": "bo", "adopters": [{"name": "ann", "reason": "r"}]},
                                "A plain line from an older report"]})
        self.assertEqual(doc["comparison"]["assessments"][0]["name"], "Ann")
        self.assertEqual(doc["recommendations"]["items"][0]["person"], "Bo")
        self.assertEqual(doc["recommendations"]["items"][0]["adopters"][0]["name"], "Ann")
        self.assertEqual(doc["recommendations"]["items"][1]["title"], "A plain line from an older report")

    def test_page_is_self_contained_and_escapes_text(self):
        rows = [dict(ROWS[0], objective="</script><script>alert(1)</script>")]
        doc = reportdoc.report(dict(META, title='<b>"x"</b>'), PEOPLE[:1], rows, [], [])
        page = reporthtml.render_report(doc)
        outside = DATA.sub("", page).replace(SVG_NS, "")
        self.assertNotIn("</script><script>alert", page)
        self.assertIn("&lt;b&gt;&quot;x&quot;&lt;/b&gt;", page)
        self.assertNotRegex(outside, r"(?i)https?:")
        self.assertNotRegex(outside, r"(?i)\bsrc\s*=")
        for call in ("fetch(", "XMLHttpRequest", "innerHTML", "document.write", "eval(", "<link", "<img"):
            self.assertNotIn(call, outside, call)
        self.assertIn("default-src 'none'", outside)
        embedded = json.loads(DATA.search(page).group(0).split(">", 1)[1].rsplit("<", 1)[0])
        self.assertEqual(embedded["totals"]["episodes"], 1)


@needs_age
class SavedPageTest(ReportCase):

    def setUp(self):
        ReportCase.setUp(self)
        self.made = rs.build_team_vault(self)
        self.run_json("sync")

    def test_save_stores_a_page_and_html_writes_the_index(self):
        sections = {"covered": "Three published.", "roles": {rs.ANN: "Engineering"},
                    "comparison": {"summary": "How the team works.", "assessments": [
                        {"name": rs.BO, "pattern": "Test first", "assessment": "a", "strengths": [], "growth_areas": []}]}}
        self.run_json("report", "save", "--dir", self.write_dir(report_doc(sections=sections)))
        self.run_json("sync")
        rid = "2026-11-30-november-team-report"
        page_path = paths.reader_cache(layout.clear(layout.report_html(rid)))
        self.assertTrue(os.path.isfile(page_path))
        with open(page_path, encoding="utf-8") as handle:
            embedded = json.loads(DATA.search(handle.read()).group(0).split(">", 1)[1].rsplit("<", 1)[0])
        self.assertEqual([p["person"] for p in embedded["people"]], rs.PEOPLE)
        self.assertEqual(embedded["people"][0]["role_category"], "Engineering")
        self.assertEqual(embedded["comparison"]["assessments"][0]["name"], "Bo Kim")
        self.assertEqual(embedded["totals"]["tool_calls"], rs.EXPECTED["month"]["2026-11"]["tool_calls"])
        result = self.run_json("report", "html")
        self.assertEqual(result["reports"], 1)
        self.assertEqual(result["rendered"], [])  # the vault's page was used, not re-rendered
        with open(result["index"], encoding="utf-8") as handle:
            index = json.loads(DATA.search(handle.read()).group(0).split(">", 1)[1].rsplit("<", 1)[0])
        self.assertEqual([(r["href"], r["kind"], len(r["people"])) for r in index["reports"]],
                         [(rid + "/report.html", "team", 3)])


class PrivatePageTest(FixtureHomeCase):

    def test_report_me_writes_a_page_over_the_person_own_episodes(self):
        self.assertEqual(self.cli("config", "set", "--email", "dev@example.com", "--name", "Dev")[0], 0)
        self.collect(30)
        write_analysis(self.data)
        self.assertEqual(self.cli("episodes", "build", "--json")[0], 0)
        period = jsonio.now_iso()[:7]
        write_narrative(self.data, period)
        self.cli("summary", "build", "--period", period, "--json")
        code, out, err = self.cli("report", "me", "--since", "30d", "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        with open(result["path"], encoding="utf-8") as handle:
            page = handle.read()
        embedded = json.loads(DATA.search(page).group(0).split(">", 1)[1].rsplit("<", 1)[0])
        self.assertEqual(embedded["meta"]["kind"], "individual")
        self.assertEqual([p["name"] for p in embedded["people"]], ["Dev"])
        self.assertGreater(embedded["totals"]["episodes"], 0)
        self.assertNotIn("mortgage", page)  # the sensitive fixture episode stays out
        self.assertTrue(os.path.isfile(result["index"]))
        self.assertTrue(result["path"].startswith(paths.report_pages_dir()))
