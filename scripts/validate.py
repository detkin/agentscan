"""The privacy gate: schema and content checks over everything under local/shared/.

Nothing is published unless `check()` returns no findings. A finding is
`{"file", "line", "rule", "excerpt"}`; the excerpt never shows more than the first four characters
of the offending text.
"""

import json
import re

import config as config_mod
import jsonio
import paths
import schema
import share
from collect.core import REDACTION_RULES

MASK = "…"
VAULT_KINDS = ("episode", "coverage", "summary", "inventory", "status")

# Rules. The secret rules are named `secret:<collector rule>`.
SCHEMA = "schema"
UNEXPECTED_FILE = "unexpected-file"
SENSITIVE_EPISODE = "sensitive-episode"
SENSITIVITY = "sensitivity"
LOCAL_ONLY_KEY = "local-only-key"
EMAIL = "email"
URL_CREDENTIALS = "url-credentials"
ABSOLUTE_PATH = "absolute-path"
PROJECT = "project"
TICKET = "ticket"

# The collector's token patterns have no left boundary, which is right for stripping prompt text but
# would flag ordinary hyphenated names here (`task-breakdown-and-review` contains `sk-breakdown-...`).
# In the gate a token only counts when it does not continue a longer word.
_NEEDS_BOUNDARY = ("sk-key", "github-token", "aws-access-key-id", "slack-token", "google-api-key", "jwt")
# Not after a word character, so `docs/home/index.md` and `https://example.com/home/` are not absolute paths.
_PATHS = re.compile(r"(?<![A-Za-z0-9._~-])(?:/Users/|/home/)[^\s\"']*|(?<![A-Za-z0-9])[A-Za-z]:\\[^\s\"']*")
_EPISODE_ID = re.compile(r"^[0-9a-f]{16}:[1-9][0-9]*$")


def mask(text):
    """At most the first four characters, then an ellipsis."""
    return str(text)[:4] + MASK


def _text_rules():
    rules = []
    for name, rx, _ in REDACTION_RULES:
        if name == "email":
            rules.append((EMAIL, rx, False))
        elif name == "url-credentials":
            rules.append((URL_CREDENTIALS, rx, False))
        else:
            rules.append(("secret:" + name, rx, name in _NEEDS_BOUNDARY))
    rules.append((ABSOLUTE_PATH, _PATHS, False))
    return rules


TEXT_RULES = _text_rules()


def scan_text(text):
    """[(rule, matched text)] for every secret, email, credential URL and absolute path in a string.

    Rules run in the collector's order and each match is blanked before the next rule runs, so one
    span is reported once (a credential URL is not also reported as an email).
    """
    hits = []
    for rule, rx, boundary in TEXT_RULES:
        spans = []
        for match in rx.finditer(text):
            if boundary and match.start() > 0 and text[match.start() - 1].isalnum():
                continue
            hits.append((rule, match.group(0)))
            spans.append(match.span())
        for start, end in reversed(spans):
            text = text[:start] + " " + text[end:]
    return hits


def _strings(node):
    """Every string in a JSON value: dictionary keys and string leaves, at any depth."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key in sorted(node):
            yield key
            for item in _strings(node[key]):
                yield item
    elif isinstance(node, list):
        for value in node:
            for item in _strings(value):
                yield item


def _keys(node):
    if isinstance(node, dict):
        for key in sorted(node):
            yield key
            for item in _keys(node[key]):
                yield item
    elif isinstance(node, list):
        for value in node:
            for item in _keys(value):
                yield item


def _known_names():
    """Every property name any vault schema defines; these are safe to print in a finding."""
    names = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in (node.get("properties") or {}).items():
                names.add(key)
                walk(value)
            for key in ("items", "additionalProperties"):
                walk(node.get(key))

    for kind in VAULT_KINDS:
        walk(schema.load(kind))
    return names


def _safe_keys(node, known):
    """A copy with every key the schemas do not define replaced by its masked form, so a schema error
    message (which names keys, never values) cannot carry content."""
    if isinstance(node, dict):
        out = {}
        for key in sorted(node):
            name = key if key in known else mask(key)
            while name in out:
                name += "'"
            out[name] = _safe_keys(node[key], known)
        return out
    if isinstance(node, list):
        return [_safe_keys(value, known) for value in node]
    return node


def _sensitive_ids():
    """Ids of local episodes that are anything other than `ok`."""
    ids = set()
    try:
        rows = jsonio.read_jsonl(paths.episodes_file())
    except ValueError:
        return None
    for row in rows:
        if isinstance(row, dict) and row.get("sensitivity") != share.OK:
            ids.add(str(row.get("id")))
            ids.add("%s:%s" % (row.get("thread"), row.get("ordinal")))
    return ids


def _check_record(record, kind, sharing_on, sensitive, known):
    """[(rule, excerpt, needle)] for one parsed record. `needle` helps find the line in a .json file."""
    found = []
    for error in schema.validate(_safe_keys(record, known), schema.load(kind)):
        found.append((SCHEMA, error, None))
    for key in _keys(record):
        if key in share.LOCAL_ONLY_KEYS:
            found.append((LOCAL_ONLY_KEY, key, json.dumps(key, ensure_ascii=False)))
    if kind == "episode" and isinstance(record, dict):
        ident = str(record.get("id"))
        if sensitive is None or ident in sensitive or "%s:%s" % (record.get("thread"),
                                                                  record.get("ordinal")) in sensitive:
            found.append((SENSITIVE_EPISODE, ident if _EPISODE_ID.match(ident) else mask(ident), None))
        if record.get("sensitivity") != share.OK:
            found.append((SENSITIVITY, mask(record.get("sensitivity")), None))
    if isinstance(record, dict) and not sharing_on:
        for rule in (PROJECT, TICKET):
            if record.get(rule) not in (None, ""):
                found.append((rule, mask(record.get(rule)), None))
    for text in _strings(record):
        for rule, matched in scan_text(text):
            found.append((rule, mask(matched), json.dumps(matched, ensure_ascii=False)[1:-1]))
    return found


def _line_of(lines, needle):
    if needle:
        for number, line in enumerate(lines, 1):
            if needle in line:
                return number
    return 1


def check_file(rel, sharing_on, sensitive, known=None):
    """Findings for one file under local/shared/."""
    known = known if known is not None else _known_names()
    kind = share.kind_of(rel)
    findings = []

    def add(line, rule, excerpt):
        findings.append({"file": rel, "line": line, "rule": rule, "excerpt": excerpt})

    if kind is None:
        add(1, UNEXPECTED_FILE, "no record kind is stored at this path")
        return findings
    try:
        text = share.read_shared(rel).decode("utf-8")
    except UnicodeDecodeError:
        add(1, SCHEMA, "not UTF-8 text")
        return findings
    lines = text.split("\n")  # not splitlines(): see jsonio.loads_jsonl
    if rel.endswith(".jsonl"):
        records = []
        for number, line in enumerate(lines, 1):
            if line.strip():
                records.append((number, line))
    else:
        records = [(None, text)]
    for number, raw in records:
        try:
            record = json.loads(raw)
        except ValueError:
            add(number or 1, SCHEMA, "not valid JSON")
            for rule, matched in scan_text(raw):
                add(number or _line_of(lines, matched), rule, mask(matched))
            continue
        for rule, excerpt, needle in _check_record(record, kind, sharing_on, sensitive, known):
            add(number or _line_of(lines, needle), rule, excerpt)
    return findings


def check():
    """Run the gate. Returns (findings, files checked)."""
    cfg = config_mod.load()
    sharing_on = share.projects_shared(cfg)
    sensitive = _sensitive_ids()
    known = _known_names()
    files = share.shared_files()
    findings = []
    for rel in files:
        findings += check_file(rel, sharing_on, sensitive, known)
    return findings, files


def run():
    """Every finding over local/shared/; an empty list means the gate passes."""
    return check()[0]


def describe(finding):
    return "%s:%d  %s  %s" % (finding["file"], finding["line"], finding["rule"], finding["excerpt"])
