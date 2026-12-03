"""A small synthetic team vault for reader-side tests. No real data; every number is hand-chosen.

`build_team_vault(case, vault_type="path"|"git", team_reader=False) -> dict` builds:

- an org "Example Org" with a roster of four people on two teams:
  ann-lee-example-com (platform), bo-kim-example-com (platform), cy-ng-example-com (web), and
  dee-ortiz-example-com (web), who has published nothing (state `missing`);
- reader Rae (scope `all`), whose data root is `case.data`, so `case.cli(...)` acts as Rae;
- optionally reader Tom (scope `platform`) with his own data root;
- for Ann, Bo and Cy: two months (2026-10, 2026-11) of episodes, coverage and summaries, plus an
  inventory and a status file, each written by that person through `store` and committed.

The returned dict has: `vault_type`, `url`, `settings` ({"type", "url"}), `reader_home`,
`team_reader_home` (None unless team_reader), `homes` ({person: data root}), `people` (the three
publishers), `missing` (Dee's slug) and `outsider_key` (path of an age identity that is not a reader).

The readers are not on the roster, as in a vault whose readers never ran `vault init` or `vault join`.
`readers_join_roster(made)` adds them the way those commands do, which makes each a `reader`: on the
roster, in readers.json, nothing published.

`EXPECTED` holds the hand-counted totals of the vault. `fixed_now()` pins `jsonio.now_iso()` to `NOW`
so `--since` windows are stable: 30d covers exactly November, 20d the last three episodes.
"""

import contextlib
import json
import os
from unittest import mock

from tests import helpers  # noqa: F401  (puts scripts/ on sys.path)
from tests.vault_support import EXAMPLES, as_home, bare_repo, make_identity

import access
import config
import agecrypt
import grants
import jsonio
import schema
import store
from vault import layout, open_vault

NOW = "2026-12-01T12:00:00Z"
ANN, BO, CY, DEE = "ann-lee-example-com", "bo-kim-example-com", "cy-ng-example-com", "dee-ortiz-example-com"
RAE, TOM = "rae-example-com", "tom-example-com"
PEOPLE = [ANN, BO, CY]
ALL_SLUGS = (ANN, BO, CY, DEE)
PERIODS = ["2026-10", "2026-11"]
ROSTER = [
    {"email": "ann.lee@example.com", "name": "Ann Lee", "role": "engineer", "teams": ["platform"]},
    {"email": "bo.kim@example.com", "name": "Bo Kim", "role": "engineer", "teams": ["platform"]},
    {"email": "cy.ng@example.com", "name": "Cy Ng", "role": "designer", "teams": ["web"]},
    {"email": "dee.ortiz@example.com", "name": "Dee Ortiz", "role": "engineer", "teams": ["web"]},
]
EMAILS = {ANN: "ann.lee@example.com", BO: "bo.kim@example.com", CY: "cy.ng@example.com"}

# (person, thread, ordinal, source, started, work_type, activity, active_minutes, tool_calls, tokens)
EPISODES = [
    (ANN, "a1", 1, "claude-code", "2026-10-06T09:00:00Z", "Feature work", "coding", 30, 40, 1000),
    (ANN, "a1", 2, "claude-code", "2026-10-06T10:00:00Z", "Bug fix", "debugging", 20, 20, 500),
    (ANN, "a2", 1, "claude-code", "2026-10-20T09:00:00Z", "Feature work", "coding", 10, 10, 250),
    (ANN, "a3", 1, "claude-code", "2026-11-03T09:00:00Z", "Feature work", "coding", 40, 50, 2000),
    (ANN, "a4", 1, "claude-code", "2026-11-17T09:00:00Z", "Review", "review", 15, 5, 300),
    (BO, "b1", 1, "claude-code", "2026-10-13T09:00:00Z", "Bug fix", "debugging", 25, 30, 800),
    (BO, "b2", 1, "codex", "2026-11-04T09:00:00Z", "Feature work", "coding", 35, 25, 0),
    (BO, "b3", 1, "codex", "2026-11-18T09:00:00Z", "Bug fix", "testing", 5, 15, 0),
    (CY, "c1", 1, "cursor", "2026-10-07T09:00:00Z", "Docs", "writing", 12, 8, 0),
    (CY, "c2", 1, "cursor", "2026-11-05T09:00:00Z", "Feature work", "coding", 45, 60, 0),
    (CY, "c2", 2, "cursor", "2026-11-05T11:00:00Z", "Docs", "writing", 8, 2, 0),
    (CY, "c3", 1, "cursor", "2026-11-24T09:00:00Z", "Feature work", "coding", 20, 35, 0),
]

# {person: {period: [(kind, name, calls, sessions)]}}
AUGMENTATIONS = {
    ANN: {"2026-10": [("skill", "review", 3, 2), ("mcp", "tracker", 4, 1)],
          "2026-11": [("skill", "review", 5, 2), ("agent", "explorer", 2, 1)]},
    BO: {"2026-10": [("skill", "review", 1, 1)], "2026-11": [("mcp", "tracker", 6, 2)]},
    CY: {"2026-10": [], "2026-11": [("skill", "docs-style", 2, 1)]},
}
# {person: {period: (tool_calls_per_prompt, verified_edit_share, test_runs)}}
HABITS = {
    ANN: {"2026-10": (4.0, 0.4, 4), "2026-11": (5.0, 0.5, 6)},
    BO: {"2026-10": (3.0, 0.2, 1), "2026-11": (4.0, 0.25, 2)},
    CY: {"2026-10": (2.0, None, 1), "2026-11": (3.0, None, 0)},
}
# {person: {period: (episodes, sessions, tool_calls)}} held back as sensitive
PRIVATE = {
    ANN: {"2026-10": (0, 0, 0), "2026-11": (1, 1, 3)},
    BO: {"2026-10": (2, 1, 7), "2026-11": (0, 0, 0)},
    CY: {"2026-10": (0, 0, 0), "2026-11": (0, 0, 0)},
}
TOKEN_SOURCES = {"claude-code": True, "codex": False, "cursor": False}
LAST_PUBLISHED = {ANN: "2026-12-01T08:00:00Z", BO: "2026-12-01T09:00:00Z", CY: "2026-11-25T13:00:00Z"}
CY_NOV_COVERED_THROUGH = "2026-11-25T12:00:00Z"


def _m(episodes, sessions, tool_calls, tokens, active_minutes, people):
    return {"episodes": episodes, "sessions": sessions, "tool_calls": tool_calls, "tokens": tokens,
            "active_minutes": active_minutes, "people": people}


# Hand-counted from EPISODES above. Keep in step when a row changes.
EXPECTED = {
    "totals": _m(12, 10, 300, 4850, 265, 3),
    "person": {ANN: _m(5, 4, 125, 4050, 115, 1), BO: _m(3, 3, 70, 800, 65, 1), CY: _m(4, 3, 105, 0, 85, 1)},
    "month": {"2026-10": _m(5, 4, 108, 2550, 97, 3), "2026-11": _m(7, 6, 192, 2300, 168, 3)},
    "week": {"2026-10-05": _m(3, 2, 68, 1500, 62, 2), "2026-10-12": _m(1, 1, 30, 800, 25, 1),
             "2026-10-19": _m(1, 1, 10, 250, 10, 1), "2026-11-02": _m(4, 3, 137, 2000, 128, 3),
             "2026-11-16": _m(2, 2, 20, 300, 20, 2), "2026-11-23": _m(1, 1, 35, 0, 20, 1)},
    "source": {"claude-code": _m(6, 5, 155, 4850, 140, 2), "codex": _m(2, 2, 40, 0, 40, 1),
               "cursor": _m(4, 3, 105, 0, 85, 1)},
    "work_type": {"Bug fix": _m(3, 3, 65, 1300, 50, 2), "Docs": _m(2, 2, 10, 0, 20, 1),
                  "Feature work": _m(6, 6, 220, 3250, 180, 3), "Review": _m(1, 1, 5, 300, 15, 1)},
    "activity": {"coding": _m(6, 6, 220, 3250, 180, 3), "debugging": _m(2, 2, 50, 1300, 45, 2),
                 "review": _m(1, 1, 5, 300, 15, 1), "testing": _m(1, 1, 15, 0, 5, 1),
                 "writing": _m(2, 2, 10, 0, 20, 1)},
    "team": {"platform": _m(8, 7, 195, 4850, 180, 2), "web": _m(4, 3, 105, 0, 85, 1)},
    "since_20d": _m(3, 3, 55, 300, 40, 3),
    # (kind, name) -> (calls, sessions, people)
    "augmentations": {("agent", "explorer"): (2, 1, [ANN]), ("mcp", "tracker"): (10, 3, [ANN, BO]),
                      ("skill", "docs-style"): (2, 1, [CY]), ("skill", "review"): (9, 5, [ANN, BO])},
    "habit_medians_2026-11": {"tool_calls_per_prompt": 4.0, "verified_edit_share": 0.375, "test_runs": 2},
}


def thread_hash(short):
    """`a1` -> `a1a1a1a1a1a1a1a1` (the schema wants 16 hex characters)."""
    return (short * 8)[:16]


def episode(row):
    person, thread, ordinal, source, started, work_type, activity, minutes, calls, tokens = row
    thread = thread_hash(thread)
    return dict(EXAMPLES["episode"], id="%s:%d" % (thread, ordinal), person=person, source=source, thread=thread,
                ordinal=ordinal, objective="Synthetic objective %s %d" % (thread[:2], ordinal),
                summary="Synthetic summary for %s." % work_type.lower(), work_type=work_type, activity=activity,
                started=started, ended=started, active_minutes=minutes, prompts=4, tool_calls=calls,
                tokens=tokens, skills=[], mcp_servers=[], augmentations=[], work_mix={"edit:code": calls})


def episodes_for(person, period):
    return [episode(row) for row in EPISODES if row[0] == person and row[4][:7] == period]


def coverage_for(person, period):
    rows = episodes_for(person, period)
    last_day = {"2026-10": "31", "2026-11": "30"}[period]
    lines = []
    for source in sorted(set(r["source"] for r in rows)):
        end = "%s-%sT23:59:59Z" % (period, last_day)
        if person == CY and period == "2026-11":
            end = CY_NOV_COVERED_THROUGH
        lines.append({"schema_version": 1, "person": person, "source": source,
                      "captured_start": "%s-01T00:00:00Z" % period, "captured_end": end,
                      "sessions": len(set(r["thread"] for r in rows if r["source"] == source)),
                      "automated_sessions": 0, "scanned_at": end})
    return lines


def summary_for(person, period):
    rows = episodes_for(person, period)
    per_prompt, verified, tests = HABITS[person][period]
    private = PRIVATE[person][period]
    sources = []
    for source in sorted(set(r["source"] for r in rows)):
        mine = [r for r in rows if r["source"] == source]
        sources.append({"source": source, "sessions": len(set(r["thread"] for r in mine)), "episodes": len(mine),
                        "tool_calls": sum(r["tool_calls"] for r in mine), "tokens": sum(r["tokens"] for r in mine),
                        "has_token_data": TOKEN_SOURCES[source]})
    doc = dict(EXAMPLES["summary"], person=person, period=period, sources=sources,
               totals={"sessions": len(set(r["thread"] for r in rows)), "episodes": len(rows),
                       "prompts": 4 * len(rows), "tool_calls": sum(r["tool_calls"] for r in rows),
                       "tokens": sum(r["tokens"] for r in rows),
                       "active_minutes": sum(r["active_minutes"] for r in rows),
                       "active_days": len(set(r["started"][:10] for r in rows)), "projects": 0},
               work_types=[], task_types=[],
               augmentations=[{"kind": k, "name": n, "calls": c, "sessions": s}
                              for k, n, c, s in AUGMENTATIONS[person][period]],
               habits=dict(EXAMPLES["summary"]["habits"], tool_calls_per_prompt=per_prompt,
                           verified_edit_share=verified, test_runs=tests),
               private={"episodes": private[0], "sessions": private[1], "tool_calls": private[2]},
               narrative={"workflows": [{"title": "Small steps", "description": "Synthetic workflow.",
                                         "episodes": len(rows)}],
                          "patterns": [], "try_next": []})
    return schema.check(doc, "summary")


def inventory_for(person):
    return dict(EXAMPLES["inventory"], person=person)


def join_home(home, email, name, teams, settings):
    """Give a data root an identity and the vault, and pin the vault's current scope keys."""
    with as_home(home):
        cfg = make_identity(email, name, teams)
        cfg["vault"] = dict(settings)
        vault = open_vault(cfg)
        vault.sync()
        access.pin(vault, cfg)
        config.save(cfg)
    return home


def publish(home, periods=PERIODS, last_published=None):
    """Write the person's synthetic records for these periods through `store` and commit them."""
    with as_home(home):
        cfg = config.load()
        person = config.person(cfg)
        vault = open_vault(cfg)
        vault.sync()
        changed = []
        for period in periods:
            for row in episodes_for(person, period):
                schema.check(row, "episode")
            changed.append(store.write_person_file(vault, cfg, layout.rel_episodes(period),
                                                   jsonio.dumps_jsonl(episodes_for(person, period)).encode("utf-8")))
            changed.append(store.write_person_file(vault, cfg, layout.rel_coverage(period),
                                                   jsonio.dumps_jsonl(coverage_for(person, period)).encode("utf-8")))
            changed.append(store.write_person_file(vault, cfg, layout.rel_summary(period),
                                                   jsonio.dumps_json(summary_for(person, period)).encode("utf-8")))
        changed.append(store.write_person_file(vault, cfg, layout.REL_INVENTORY,
                                               jsonio.dumps_json(inventory_for(person)).encode("utf-8")))
        changed.append(store.write_status(vault, cfg, periods, last_published or LAST_PUBLISHED.get(person)))
        vault.commit("feat: publish %s" % person, changed)
    return changed


def build_team_vault(case, vault_type="path", team_reader=False):
    """Build the synthetic vault described in the module docstring. `case` is a tests.helpers.TempHomeCase."""
    if vault_type == "git":
        settings = {"type": "git", "url": bare_repo(case.tmp, "team-vault.git")}
    else:
        settings = {"type": "path", "url": os.path.join(case.tmp, "team-vault")}
    reader_home = case.data
    team_home = os.path.join(case.tmp, "home-tom") if team_reader else None

    with as_home(reader_home):
        cfg = make_identity("rae@example.com", "Rae Diaz")
        rae_key = agecrypt.keygen()
    if team_reader:
        with as_home(team_home):
            make_identity("tom@example.com", "Tom Ito")
            tom_key = agecrypt.keygen()
    with as_home(reader_home):
        vault = open_vault(cfg, settings)
        vault.sync()
        manifest = schema.check({"schema_version": 1, "org": "Example Org", "created": "2026-10-01T00:00:00Z",
                                 "roster": ROSTER, "policy": {"share_projects": False}}, "manifest")
        vault.write(layout.MANIFEST, jsonio.dumps_json(manifest).encode("utf-8"))
        changed = [layout.MANIFEST] + grants.add(vault, "Rae Diaz", "rae@example.com", rae_key, "all")["changed"]
        if team_reader:
            changed += grants.add(vault, "Tom Ito", "tom@example.com", tom_key, "platform")["changed"]
        vault.commit("chore: initialize vault", changed)
    join_home(reader_home, "rae@example.com", "Rae Diaz", [], settings)
    if team_reader:
        join_home(team_home, "tom@example.com", "Tom Ito", [], settings)

    homes = {}
    for entry in ROSTER[:3]:
        person = entry["email"].replace(".", "-").replace("@", "-")
        homes[person] = join_home(os.path.join(case.tmp, "home-" + person.split("-")[0]), entry["email"],
                                  entry["name"], entry["teams"], settings)
        publish(homes[person])
    outsider = os.path.join(case.tmp, "outsider.key")
    agecrypt.keygen(outsider)
    return {"vault_type": settings["type"], "url": settings["url"], "settings": settings,
            "reader_home": reader_home, "team_reader_home": team_home, "homes": homes, "people": list(PEOPLE),
            "missing": DEE, "outsider_key": outsider}


READER_ROSTER = [{"email": "rae@example.com", "name": "Rae Diaz", "role": "manager", "teams": []},
                 {"email": "tom@example.com", "name": "Tom Ito", "role": "lead", "teams": ["platform"]}]


def readers_join_roster(made, tom=None):
    """Add the vault's readers to the manifest roster, as `vault init` and `vault join` do for whoever
    runs them: Rae, and Tom when the vault was built with team_reader (or `tom` is true). Returns their
    slugs, sorted."""
    entries = READER_ROSTER if (made["team_reader_home"] if tom is None else tom) else READER_ROSTER[:1]
    with as_home(made["reader_home"]):
        vault = open_vault(config.load())
        vault.sync()
        manifest = json.loads(vault.read(layout.MANIFEST).decode("utf-8"))
        manifest["roster"] = manifest["roster"] + [dict(entry) for entry in entries]
        schema.check(manifest, "manifest")
        vault.write(layout.MANIFEST, jsonio.dumps_json(manifest).encode("utf-8"))
        vault.commit("chore: readers join the roster", [layout.MANIFEST])
    return sorted(entry["email"].replace(".", "-").replace("@", "-") for entry in entries)


class ReaderCase(helpers.TempHomeCase):
    """A TempHomeCase with `run_json`; `self.cli` acts as the all-scope reader once a vault is built."""

    def run_json(self, *argv, **kwargs):
        """Run a command with --json, assert success, return the parsed document."""
        code, out, err = self.cli(*(argv + ("--json",)), **kwargs)
        self.assertEqual(code, 0, "%s failed: %s" % (" ".join(argv), err))
        return json.loads(out)


def people_lists(doc, path="$"):
    """Every list in a JSON document that names people, as (path, [person slug]). Used to assert that
    no output orders people by a number."""
    found = []
    if isinstance(doc, dict):
        for key in sorted(doc):
            found += people_lists(doc[key], "%s.%s" % (path, key))
    elif isinstance(doc, list):
        if doc and all(isinstance(item, dict) and "person" in item for item in doc):
            keys = [item["person"] for item in doc]
            if not all("started" in item or "captured_start" in item or "period" in item for item in doc):
                found.append((path, keys))
        elif doc and all(isinstance(item, str) for item in doc) and all(item in ALL_SLUGS for item in doc):
            found.append((path, list(doc)))
        for index, item in enumerate(doc):
            found += people_lists(item, "%s[%d]" % (path, index))
    return found


@contextlib.contextmanager
def fixed_now(now=NOW):
    """Pin jsonio.now_iso() so `--since` windows do not depend on the day the tests run."""
    with mock.patch.object(jsonio, "now_iso", return_value=now):
        yield now
