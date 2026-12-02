"""The README, CONTRIBUTING.md and SECURITY.md point at things that exist, and the logo files are plain SVG."""

import os
import re
import unittest
import xml.etree.ElementTree as ET

from tests.helpers import ROOT
from tests.test_plugin import routing_rows

DOCS = ("README.md", "CONTRIBUTING.md", "SECURITY.md")
IMAGES = os.path.join(ROOT, "docs", "images")
SVGS = ("logo.svg", "logo-dark.svg", "icon.svg")
MD_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HTML_REF = re.compile(r"\b(?:src|srcset|href)=\"([^\"]+)\"")
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.M)
MODE_ROW = re.compile(r"^\|\s*`([a-z_-]+)`\s*\|\s*(everyone|readers)\s*\|\s*\S[^|]*\|\s*$", re.M)
EXTERNAL = ("http://", "https://", "mailto:")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def prose(text):
    """The document without its fenced code blocks, where brackets and parentheses are not links."""
    return FENCE.sub("", text)


def targets(text):
    """Every link and image target in a document, Markdown and inline HTML alike."""
    found = MD_LINK.findall(prose(text))
    for value in HTML_REF.findall(prose(text)):
        found.extend(part.split()[0] for part in value.split(",") if part.strip())     # srcset may list several
    return found


def slug(heading):
    """The anchor GitHub gives a heading: lowercase, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"`|\*|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or "", heading).strip().lower()
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", text))


def section(text, title):
    match = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(title), text, re.S | re.M)
    return match.group(1) if match else ""


class LinksTest(unittest.TestCase):
    def test_the_documents_exist(self):
        for name in DOCS:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, name)), name)

    def test_relative_links_and_images_resolve(self):
        seen = 0
        for name in DOCS:
            for target in targets(read(name)):
                if target.startswith(EXTERNAL) or target.startswith("#"):
                    continue
                path = os.path.normpath(os.path.join(ROOT, os.path.dirname(name), target.split("#")[0]))
                self.assertTrue(path.startswith(ROOT + os.sep), "%s: %s leaves the repository" % (name, target))
                self.assertTrue(os.path.exists(path), "%s: %s does not exist" % (name, target))
                seen += 1
        self.assertGreaterEqual(seen, 20)

    def test_readme_anchor_links_match_a_heading(self):
        text = read("README.md")
        anchors = set(slug(heading) for heading in HEADING.findall(prose(text)))
        links = [target[1:] for target in targets(text) if target.startswith("#")]
        self.assertGreaterEqual(len(links), 5)
        for link in links:
            self.assertIn(link, anchors)
        for wanted in ("quickstart", "how-it-works", "privacy", "status", "supported-tools"):
            self.assertIn(wanted, anchors)

    def test_external_links_are_https_and_name_this_repository(self):
        for name in DOCS:
            for target in targets(read(name)):
                if target.startswith("http://"):
                    self.fail("%s: %s is not https" % (name, target))
                match = re.match(r"https://(?:github\.com|img\.shields\.io/github/[a-z]+)/([\w.-]+/[\w.-]+)", target)
                if match and "agentscan" in target and "agentscan-vault" not in target:
                    self.assertEqual(match.group(1), "detkin/agentscan", target)

    def test_badges_are_the_ones_that_are_true_today(self):
        text = read("README.md")
        self.assertIn("https://img.shields.io/github/stars/detkin/agentscan?style=flat", text)
        self.assertIn("https://star-history.com/#detkin/agentscan&Date", text)
        workflow = os.path.join(ROOT, ".github", "workflows", "test.yml")
        self.assertTrue(os.path.isfile(workflow))
        self.assertIn("https://github.com/detkin/agentscan/actions/workflows/test.yml/badge.svg", text)
        self.assertNotIn("/downloads/", text)                       # there are no releases to count
        self.assertNotIn("releases/latest", text)


class ReadmeContentTest(unittest.TestCase):
    def test_no_dashes_that_are_not_hyphens(self):
        for name in DOCS:
            self.assertNotRegex(read(name), "[–—―]", name)

    def test_sections_come_in_the_agreed_order(self):
        headings = re.findall(r"^## (.+)$", prose(read("README.md")), re.M)
        self.assertEqual(headings, ["The 2-minute version", "Why agentscan?", "Quickstart", "What you get", "Privacy",
                                    "How it works", "Modes", "Supported tools", "Status", "Roadmap", "Development",
                                    "Credits", "License"])

    def test_modes_table_matches_the_router(self):
        rows = MODE_ROW.findall(section(read("README.md"), "Modes"))
        router = [mode for mode, _file, _status in routing_rows()]
        self.assertGreaterEqual(len(router), 16)
        self.assertEqual([mode for mode, _who in rows], router)

    def test_supported_tools_table_has_a_row_per_source(self):
        from collect import sources
        table = [line for line in section(read("README.md"), "Supported tools").splitlines() if line.startswith("| ")]
        self.assertEqual(len(table) - 2, len(sources.SOURCES))      # minus the header and the rule

    def test_the_test_count_is_not_overstated(self):
        match = re.search(r"over (\d+) tests", read("README.md"))
        self.assertTrue(match)
        suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
        self.assertGreater(suite.countTestCases(), int(match.group(1)))
        for before, _count in re.findall(r"(\S+) (\d{3,}) tests\b", read("README.md")):
            self.assertEqual(before, "over")                        # an exact count would go stale

    def test_images_are_small_and_named_in_the_readme(self):
        text = read("README.md")
        for name in SVGS[:2] + ("dashboard.png",):
            self.assertIn("docs/images/" + name, text)
        self.assertLess(os.path.getsize(os.path.join(IMAGES, "dashboard.png")), 400 * 1024)
        with open(os.path.join(IMAGES, "dashboard.png"), "rb") as handle:
            self.assertEqual(handle.read(8), b"\x89PNG\r\n\x1a\n")


class LogoTest(unittest.TestCase):
    def test_svgs_parse_and_have_a_viewbox(self):
        for name in SVGS:
            root = ET.parse(os.path.join(IMAGES, name)).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg", name)
            self.assertRegex(root.get("viewBox", ""), r"^0 0 \d+ \d+$", name)
            self.assertLess(os.path.getsize(os.path.join(IMAGES, name)), 8 * 1024, name)

    def test_icon_is_square(self):
        box = ET.parse(os.path.join(IMAGES, "icon.svg")).getroot().get("viewBox").split()
        self.assertEqual(box[2], box[3])

    def test_svgs_reference_nothing_outside_themselves(self):
        for name in SVGS:
            path = os.path.join(IMAGES, name)
            with open(path, encoding="utf-8") as handle:
                raw = handle.read()
            self.assertNotIn("@import", raw, name)
            self.assertNotIn("url(", raw.replace("url(#", ""), name)
            for node in ET.parse(path).getroot().iter():
                tag = node.tag.split("}")[-1]
                self.assertNotIn(tag, ("image", "script", "foreignObject", "style", "font", "text", "use"), name)
                for key, value in node.attrib.items():
                    if key.split("}")[-1] in ("href", "src"):
                        self.fail("%s: <%s> has %s=%s" % (name, tag, key, value))
                    self.assertNotRegex(value, r"https?://", "%s: <%s %s>" % (name, tag, key))


if __name__ == "__main__":
    unittest.main()
