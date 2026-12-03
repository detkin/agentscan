"""The README, the guides under docs/, CONTRIBUTING.md and SECURITY.md point at things that exist, the README
stays short and links every guide, and the logo files are plain SVG."""

import os
import re
import unittest
import xml.etree.ElementTree as ET

from tests.helpers import ROOT
from tests.test_plugin import routing_rows

# The guides the README's Documentation table must link. Each is self-contained and ends with a "next" link.
GUIDES = ("docs/admin.md", "docs/privacy.md", "docs/automatic-mode.md", "docs/supported-tools.md", "docs/modes.md",
          "docs/team-guide.md", "docs/status.md", "docs/install.md")
DOCS = ("README.md", "CONTRIBUTING.md", "SECURITY.md") + GUIDES
README_MAX_LINES = 220
# Words the maintainer does not want in user-facing prose.
UNWANTED_WORDS = ("seamless", "robust", "powerful", "leverage", "delve", "unlock", "effortless", "comprehensive")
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


def anchors_of(name):
    """Every anchor a document offers: one per heading, as GitHub slugs them."""
    return set(slug(heading) for heading in HEADING.findall(prose(read(name))))


def resolve(name, target):
    """The repository-relative path a link in document `name` points at, without its anchor."""
    return os.path.normpath(os.path.join(os.path.dirname(name), target.split("#")[0])).replace(os.sep, "/")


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
        self.assertGreaterEqual(seen, 70)

    def test_readme_anchor_links_match_a_heading(self):
        text = read("README.md")
        anchors = anchors_of("README.md")
        links = [target[1:] for target in targets(text) if target.startswith("#")]
        self.assertGreaterEqual(len(links), 3)             # the link row; the Python badge is checked by name below
        for link in links:
            self.assertIn(link, anchors)
        for wanted in ("quickstart", "for-yourself", "how-it-works", "privacy-in-one-minute", "status",
                       "supported-tools", "documentation"):
            self.assertIn(wanted, anchors)

    def test_anchor_links_in_every_document_match_a_heading(self):
        """`#here` must be a heading of the same document, and `other.md#there` a heading of that one."""
        seen = 0
        for name in DOCS:
            for target in targets(read(name)):
                if target.startswith(EXTERNAL) or "#" not in target:
                    continue
                anchor = target.split("#", 1)[1]
                other = name if target.startswith("#") else resolve(name, target)
                if not other.endswith(".md"):
                    continue
                self.assertIn(anchor, anchors_of(other), "%s: %s" % (name, target))
                seen += 1
        self.assertGreaterEqual(seen, 30)

    def test_every_guide_is_linked_from_the_readme(self):
        linked = set(resolve("README.md", target) for target in targets(section(read("README.md"), "Documentation"))
                     if not target.startswith(EXTERNAL))
        for guide in GUIDES:
            self.assertIn(guide, linked, "%s is not in the README's Documentation table" % guide)
        for other in ("CONTRIBUTING.md", "DATA_CONTRACT.md", "SECURITY.md", "docs/SPEC.md", "docs/HOOKS.md",
                      "docs/PLAN.md"):
            self.assertIn(other, linked)

    def test_every_guide_states_its_purpose_and_ends_with_a_next_link_that_resolves(self):
        for guide in GUIDES:
            lines = [line for line in read(guide).splitlines() if line.strip()]
            self.assertRegex(lines[0], r"^# \S", guide)
            self.assertNotRegex(lines[1], r"^[#|`\-*>]", "%s: the line under the title says what the page is for" % guide)
            last = lines[-1]
            self.assertTrue(last.startswith("Next: "), "%s ends with: %s" % (guide, last))
            found = [target for target in targets(last) if not target.startswith(EXTERNAL)]
            self.assertEqual(len(found), 1, "%s: one next link" % guide)
            path = os.path.join(ROOT, resolve(guide, found[0]))
            self.assertTrue(os.path.isfile(path), "%s: next link %s does not exist" % (guide, found[0]))
            self.assertNotEqual(resolve(guide, found[0]), guide, "%s links to itself" % guide)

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

    def test_no_unwanted_vocabulary_and_no_emoji_but_the_star(self):
        for name in ("README.md",) + GUIDES:
            text = read(name)
            for word in UNWANTED_WORDS:
                self.assertNotRegex(text.lower(), r"\b%s" % word, "%s: %s" % (name, word))
            emoji = re.findall("[\u2600-\u27BF\u2B00-\u2BFF\U0001F000-\U0001FAFF]", text)
            self.assertEqual(emoji, ["\u2B50"] if name == "README.md" else [], name)

    def test_the_readme_stays_short(self):
        self.assertLess(len(read("README.md").splitlines()), README_MAX_LINES)

    def test_sections_come_in_the_agreed_order(self):
        headings = re.findall(r"^## (.+)$", prose(read("README.md")), re.M)
        self.assertEqual(headings, ["The 2-minute version", "Why agentscan?", "Quickstart", "Privacy in one minute",
                                    "How it works", "Supported tools", "Status", "Documentation", "Credits",
                                    "License"])
        quickstart = re.findall(r"^### (.+)$", section(read("README.md"), "Quickstart"), re.M)
        self.assertEqual(quickstart, ["For yourself", "Set it up once", "For a team"])
        why = [line for line in section(read("README.md"), "Why agentscan?").splitlines() if line.startswith("- ")]
        self.assertEqual(len(why), 6)

    def test_modes_table_matches_the_router(self):
        """The modes table moved to docs/modes.md, which also has a section for every mode."""
        text = read("docs/modes.md")
        rows = MODE_ROW.findall(section(text, "Reference"))
        router = [mode for mode, _file, _status in routing_rows()]
        self.assertGreaterEqual(len(router), 16)
        self.assertEqual([mode for mode, _who in rows], router)
        described = re.findall(r"^### ([a-z_-]+)$", prose(text), re.M)
        self.assertEqual(sorted(described), sorted(router))
        for mode, who in rows:                                      # each mode is described under its audience
            part = section(text, "For everyone" if who == "everyone" else "For readers")
            self.assertIn("### %s\n" % mode, part, mode)
        self.assertEqual(MODE_ROW.findall(read("README.md")), [])   # one table to keep in sync, not two
        self.assertIn("docs/modes.md", targets(read("README.md")))

    def test_supported_tools_table_has_a_row_per_source(self):
        """The tools table moved to docs/supported-tools.md; the README names the tools in a sentence."""
        from collect import sources
        table = [line for line in section(read("docs/supported-tools.md"), "Tools").splitlines()
                 if line.startswith("| ")]
        self.assertEqual(len(table) - 2, len(sources.SOURCES))      # minus the header and the rule
        for row in table[2:]:
            self.assertEqual(row.count("|"), 5, row)                # tool, sessions read, hook, how verified
        short = section(read("README.md"), "Supported tools")
        self.assertIn("docs/supported-tools.md", targets(short))
        self.assertEqual([line for line in short.splitlines() if line.startswith("| ")], [])
        for tool in ("Claude Code", "Codex", "Gemini CLI", "Cursor", "Copilot", "Kiro", "OpenCode", "Cline", "Kilo",
                     "Qwen Code", "Antigravity", "Amp", "Factory Droid", "Goose"):
            self.assertIn(tool, short)

    def test_the_test_count_is_not_overstated(self):
        suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
        for name in ("README.md", "docs/status.md"):
            match = re.search(r"over (\d+) tests", read(name))
            self.assertTrue(match, name)
            self.assertGreater(suite.countTestCases(), int(match.group(1)), name)
            self.assertGreaterEqual(int(match.group(1)) + 100, suite.countTestCases(), "%s: the count is stale" % name)
        for name in DOCS:
            for before, _count in re.findall(r"(\S+) (\d{3,}) tests\b", read(name)):
                self.assertEqual(before, "over", name)              # an exact count would go stale

    def test_images_are_small_and_named_in_the_readme(self):
        text = read("README.md")
        for name in SVGS[:2] + ("dashboard-summary.png",):
            self.assertIn("docs/images/" + name, text)
        # The README shows a small clipped image; the full page lives in the team guide.
        self.assertNotIn("docs/images/dashboard.png", text)
        with open(os.path.join(ROOT, "docs", "team-guide.md"), encoding="utf-8") as handle:
            self.assertIn("images/dashboard.png", handle.read())
        self.assertLess(os.path.getsize(os.path.join(IMAGES, "dashboard.png")), 400 * 1024)
        self.assertLess(os.path.getsize(os.path.join(IMAGES, "dashboard-summary.png")), 200 * 1024)
        with open(os.path.join(IMAGES, "dashboard-summary.png"), "rb") as handle:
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
