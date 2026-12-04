"""Every vault-relative path. Nothing else builds a path inside a vault.

Paths use forward slashes and are relative to the vault root. A person's files are named twice:
`rel_*` gives the name under `people/{person}/` without the `.age` suffix (the same name the file
has under `local/shared/`), and the function without the prefix gives the full vault path.
"""

import re

AGE = ".age"

MANIFEST = "agentscan.json"
READERS = "readers.json"
KEYS_DIR = "keys"
SCOPES = KEYS_DIR + "/scopes.json"
HOLDERS_NAME = "holders.json"
# A team scope's private key is also wrapped to the `all` scope key, under this name. An underscore
# cannot appear in a reader slug, so the name never collides with a reader's wrapped copy.
ALL_HOLDER = "_all"
PEOPLE_DIR = "people"
REPORTS_DIR = "reports"
FACTS = "memory/facts.jsonl" + AGE
TRENDS_DIR = "trends"
AUDIT_DIR = ".agentscan/audit"
CODEOWNERS = ".github/CODEOWNERS"
GITATTRIBUTES = ".gitattributes"
GITATTRIBUTES_LINE = AUDIT_DIR + "/*.jsonl merge=union"

REL_STATUS = "status.json"
REL_INVENTORY = "inventory.json"
REL_COVERAGE_DIR = "coverage"
REL_EPISODES_DIR = "episodes"
REL_SUMMARIES_DIR = "summaries"

_MONTH = re.compile(r"^\d{4}-\d{2}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _month(value):
    if not _MONTH.match(value or ""):
        raise ValueError("not a YYYY-MM month: %r" % (value,))
    return value


def _name(value, what):
    if not _NAME.match(value or "") or ".." in value:
        raise ValueError("bad %s: %r" % (what, value))
    return value


def join(*parts):
    """Join vault-relative path pieces. Other modules use this, never their own "/" arithmetic."""
    return "/".join(part.strip("/") for part in parts if part and part.strip("/"))


def child_of(rel_dir, rel):
    """The name directly inside `rel_dir` that leads to `rel`, or "" when `rel` is not under it."""
    prefix = rel_dir.strip("/") + "/"
    return rel[len(prefix):].split("/")[0] if rel.startswith(prefix) else ""


def month_of(timestamp):
    """`2026-11-28T10:00:00Z` -> `2026-11`."""
    return _month((timestamp or "")[:7])


def encrypted(rel):
    """The encrypted name of a path (adds `.age` once)."""
    return rel if rel.endswith(AGE) else rel + AGE


def clear(rel):
    """The plaintext name of a path (drops a trailing `.age`)."""
    return rel[:-len(AGE)] if rel.endswith(AGE) else rel


# --- names under people/{person}/ and under local/shared/ (no .age suffix) ---

def rel_coverage(month):
    return "%s/%s.jsonl" % (REL_COVERAGE_DIR, _month(month))


def rel_episodes(month):
    return "%s/%s.jsonl" % (REL_EPISODES_DIR, _month(month))


def rel_summary(period):
    return "%s/%s.json" % (REL_SUMMARIES_DIR, _month(period))


# --- full vault paths ---

def person_dir(person):
    return "%s/%s" % (PEOPLE_DIR, _name(person, "person"))


def person_file(person, rel_under_person, encrypt=True):
    """Vault path of one of a person's files. `status.json` is always clear."""
    rel = clear(rel_under_person).strip("/")
    if not rel or any(part in ("", ".", "..") for part in rel.split("/")):
        raise ValueError("bad path under a person folder: %r" % (rel_under_person,))
    path = "%s/%s" % (person_dir(person), rel)
    return encrypted(path) if encrypt and rel != REL_STATUS else path


def status(person):
    return person_file(person, REL_STATUS, encrypt=False)


def coverage(person, month, encrypt=True):
    return person_file(person, rel_coverage(month), encrypt)


def episodes(person, month, encrypt=True):
    return person_file(person, rel_episodes(month), encrypt)


def summary(person, period, encrypt=True):
    return person_file(person, rel_summary(period), encrypt)


def inventory(person, encrypt=True):
    return person_file(person, REL_INVENTORY, encrypt)


def report_dir(report_id):
    return "%s/%s" % (REPORTS_DIR, _name(report_id, "report id"))


def report_json(report_id):
    return report_dir(report_id) + "/report.json" + AGE


def report_md(report_id):
    return report_dir(report_id) + "/report.md" + AGE


def report_html(report_id):
    """The rendered page (templates/report.html), encrypted like the report it shows."""
    return report_dir(report_id) + "/report.html" + AGE


def report_page_href(report_id):
    """The link from the reports index (`reports/index.html`) to one report's page."""
    return "%s/report.html" % _name(report_id, "report id")


def report_team_md(report_id):
    """The optional clear version without per-person sections."""
    return report_dir(report_id) + "/team.md"


def facts():
    return FACTS


def trends(month):
    return "%s/%s.jsonl%s" % (TRENDS_DIR, _month(month), AGE)


def scope_dir(scope_slug):
    return "%s/%s" % (KEYS_DIR, _name(scope_slug, "scope"))


def scope_generation_dir(scope_slug, generation):
    return "%s/%d" % (scope_dir(scope_slug), int(generation))


def scope_key(scope_slug, generation, reader_slug):
    """The scope's private key for one generation, wrapped to one reader's personal key."""
    return "%s/%s%s" % (scope_generation_dir(scope_slug, generation), _name(reader_slug, "reader"), AGE)


def scope_all_key(scope_slug, generation):
    """A team scope's private key wrapped to the `all` scope key."""
    return "%s/%s%s" % (scope_generation_dir(scope_slug, generation), ALL_HOLDER, AGE)


def scope_holders(scope_slug, generation):
    """The sealed list of readers who hold one generation of a scope key."""
    return "%s/%s" % (scope_generation_dir(scope_slug, generation), HOLDERS_NAME)


def audit(month):
    return "%s/%s.jsonl" % (AUDIT_DIR, _month(month))
