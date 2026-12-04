"""End to end: the whole pipeline through the real commands, phase by phase, as different users.

Every step a script can do is done through the CLI (`tests.helpers.run_cli`), acting as one
simulated user at a time by switching AGENTSCAN_HOME (the data root) and HOME (where that user's
coding agents keep their logs). Two things a script cannot do are stood in for by the fixture
generators:

- the user's session logs: `tests.fixtures.make_fixtures.build`;
- the agent's judgment in the analyze mode: `tests.fixtures.analysis.write_analysis` and
  `write_narrative`.

Scenario A is one person on a folder vault with no readers. Scenario B is a team on a git vault
(a local bare repository as the remote): a manager who reads everything, three engineers on two
teams who publish, a fourth roster member who never publishes and, later, a team-scoped reader.

Files are read directly only to assert on what the commands left behind. The fixture sessions are
dated relative to today, so the periods (months) are taken from command output, never assumed.
"""

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests import helpers
from tests.fixtures import analysis
from tests.fixtures.make_fixtures import (AUTOMATED_PROMPT, DUPLICATE_MARKERS, OLD_MARKERS, PLANTED_EMAIL,
                                          PLANTED_SECRETS, SKIPPED_MARKERS, build)
from tests.vault_support import bare_repo, needs_age, needs_git, remote_git

import agecrypt  # noqa: E402  (tests.helpers puts scripts/ on the path)
import schema  # noqa: E402
from errors import UserError  # noqa: E402

ENV_KEYS = ("AGENTSCAN_HOME", "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPDATA", "CODEX_HOME")
LOCAL_ONLY_KEYS = ("session_id", "first_prompt", "last_prompt", "text")
SENSITIVE_OBJECTIVE = "Personal finance question"
SENSITIVE_WORDS = ("mortgage", "refinance", SENSITIVE_OBJECTIVE, "Personal", analysis.SENSITIVE_SESSION)
PROJECT_NAMES = ("billing-api", "deploy-tools", "inference-bench", "BILL-412", "INFRA-88")
BYS = ("week", "month", "person", "source", "work_type", "activity", "team")
METRICS = ("episodes", "sessions", "tool_calls", "tokens", "active_minutes")


class User(object):
    """One simulated person: a data root and a home directory of their own."""

    def __init__(self, root, slug, email, name, role="engineer", teams=()):
        self.slug, self.email, self.name, self.role, self.teams = slug, email, name, role, list(teams)
        self.person = email.replace("@", "-").replace(".", "-")
        self.data = os.path.join(root, slug, "agentscan")
        self.home = os.path.join(root, slug, "home")
        os.makedirs(self.home)

    def path(self, *parts):
        return os.path.join(self.data, *parts)


@contextlib.contextmanager
def acting_as(user):
    """Point AGENTSCAN_HOME and HOME at this user for the duration of the block, then restore."""
    saved = dict((key, os.environ.get(key)) for key in ENV_KEYS)
    os.environ["AGENTSCAN_HOME"], os.environ["HOME"] = user.data, user.home
    for key in ENV_KEYS[2:]:
        os.environ.pop(key, None)
    try:
        yield user
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def cli(user, *argv):
    """Run one command as `user`. Returns (exit code, stdout, stderr)."""
    with acting_as(user):
        return helpers.run_cli(*argv)


def run(user, *argv):
    """Run one command as `user` with --json, insist on exit 0, return the parsed document."""
    code, out, err = cli(user, *(argv + ("--json",)))
    if code != 0:
        raise AssertionError("%s: `%s` exited %s: %s" % (user.slug, " ".join(argv), code, err.strip()))
    return json.loads(out)


def ring_of(user):
    """The scope keys `user`'s reader key unwraps from the vault as it is now."""
    import config  # noqa: PLC0415
    import scopekeys  # noqa: PLC0415
    from vault import open_vault  # noqa: PLC0415
    with acting_as(user):
        vault = open_vault(config.load())
        vault.sync()
        return scopekeys.Keyring(vault)


def read_jsonl(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def tree(root):
    """{relative path: bytes} for every file under a folder, skipping any .git directory."""
    found = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, root).replace(os.sep, "/")] = handle.read()
    return found


def keys_of(node):
    """Every dictionary key at any depth of a JSON value."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            for inner in keys_of(value):
                yield inner
    elif isinstance(node, list):
        for value in node:
            for inner in keys_of(value):
                yield inner


def prompt_texts(user):
    """Every collected prompt long enough to be recognizable, from the user's local threads."""
    texts = set()
    for path, raw in tree(user.path("local", "threads")).items():
        for prompt in json.loads(raw.decode("utf-8")).get("prompts") or []:
            text = (prompt.get("text") or "").strip()
            if len(text) >= 16:
                texts.add(text)
    return texts


def never_shared(user):
    """Strings that must not appear in anything this user shares: planted secrets, the fixture's
    markers, every recognizable prompt, the sensitive session, and project and ticket names."""
    needles = set(PLANTED_SECRETS.values()) | set([PLANTED_EMAIL, AUTOMATED_PROMPT])
    needles |= set(DUPLICATE_MARKERS) | set(OLD_MARKERS) | set(SKIPPED_MARKERS)
    needles |= set(SENSITIVE_WORDS) | set(PROJECT_NAMES) | prompt_texts(user)
    needles |= set(["/Users/dev", "[REDACTED]"])
    return needles


def assert_absent(case, needles, files, what):
    for rel, data in sorted(files.items()):
        for needle in sorted(needles):
            case.assertNotIn(needle.encode("utf-8"), data, "%r found in %s (%s)" % (needle[:12], rel, what))


def local_pipeline(user, narrative=True):
    """collect -> batches -> (analysis) -> episodes build -> (narrative) -> summary build -> stats ->
    share build -> validate, all as `user`. Returns what the commands reported."""
    collected = run(user, "collect", "--days", "30")
    batches = run(user, "batches", "--since", "30d")
    before = run(user, "episodes", "build", "--since", "30d")
    analysis.write_analysis(user.data)
    built = run(user, "episodes", "build", "--since", "30d")
    summaries, stats = {}, {}
    for period in built["periods"]:
        if narrative:
            analysis.write_narrative(user.data, period)
        summaries[period] = run(user, "summary", "build", "--period", period)
        stats[period] = run(user, "stats", "--period", period)
    shared = run(user, "share", "build")
    gate = run(user, "validate")
    return {"collect": collected, "batches": batches, "before": before, "episodes": built, "summaries": summaries,
            "stats": stats, "share": shared, "validate": gate}


def local_episodes(user):
    return read_jsonl(user.path("local", "episodes.jsonl"))


def shared_episodes(user):
    folder = user.path("local", "shared", "episodes")
    return [row for name in sorted(os.listdir(folder)) for row in read_jsonl(os.path.join(folder, name))]


class TempRootCase(unittest.TestCase):
    """A scratch folder for users, vaults and keys; the environment is restored after every test."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agentscan-e2e-")
        self._env = dict((key, os.environ.get(key)) for key in ENV_KEYS)

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.root, ignore_errors=True)


# ---------------------------------------------------------------- scenario A

class SoloPathVaultTest(TempRootCase):
    """One person, a folder vault, no readers: the files land in the clear and hold only what may be shared."""

    def setUp(self):
        TempRootCase.setUp(self)
        self.sam = User(self.root, "sam", "sam.roe@example.com", "Sam Roe", teams=["platform"])
        self.vault = os.path.join(self.root, "vault")
        build(self.sam.home)

    def set_up_sam(self):
        run(self.sam, "config", "set", "--email", self.sam.email, "--name", self.sam.name, "--role", "engineer",
            "--team", "platform")
        return run(self.sam, "vault", "init", "--type", "path", "--url", self.vault, "--org", "Example Org")

    def test_collect_to_publish(self):
        sam = self.sam
        init = self.set_up_sam()
        self.assertTrue(init["created"])
        self.assertEqual((init["readers"], init["pin_matches"]), ([], True))

        done = local_pipeline(sam)
        collected, built = done["collect"], done["episodes"]
        self.assertEqual(collected["person"], sam.person)
        self.assertGreater(collected["secrets_redacted"], 0)
        self.assertEqual(done["batches"]["sessions"], collected["human_sessions"])
        # Before the analysis exists every human session is reported as waiting for it.
        self.assertEqual(len(done["before"]["unanalyzed"]), collected["human_sessions"])
        self.assertEqual((built["unanalyzed"], built["partial"], built["problems"]), ([], [], []))
        self.assertEqual(built["threads"], collected["human_sessions"])
        self.assertEqual(built["sensitive"], 1)
        self.assertEqual(built["ok"] + built["sensitive"], built["episodes"])
        self.assertTrue(built["periods"])

        # summary build and stats agree with each other and with episodes build.
        for period in built["periods"]:
            self.assertTrue(done["summaries"][period]["has_narrative"])
            self.assertEqual(done["stats"][period]["summary"]["totals"], done["summaries"][period]["totals"])
        self.assertEqual(sum(s["totals"]["episodes"] for s in done["summaries"].values()), built["ok"])
        self.assertEqual(sum(s["private"]["episodes"] for s in done["summaries"].values()), 1)

        shared = done["share"]
        self.assertEqual((shared["episodes"], shared["sensitive_held_back"]), (built["ok"], 1))
        self.assertEqual(shared["periods"], built["periods"])
        self.assertFalse(shared["projects_shared"])
        self.assertEqual(done["validate"], {"ok": True, "files_checked": len(shared["files"]), "findings": []})

        # share show prints what would be shared, in plain text and as JSON, and warns about clear storage.
        code, text, err = cli(sam, "share", "show")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Build a CSV export for a billing report", text)
        self.assertIn("stored unencrypted", text)
        self.assertIn("1 episode held back as sensitive", text)
        # A screen a person reads, not a dump: two lines per episode, and twenty tools' scan windows in one.
        self.assertLess(len(text.splitlines()), 2 * shared["episodes"] + 75)
        self.assertEqual(len([line for line in text.splitlines() if "latest found" in line]), 1)
        for word in ("mortgage", SENSITIVE_OBJECTIVE):
            self.assertNotIn(word, text)
        shown = run(sam, "share", "show")
        self.assertEqual(len(shown["episodes"]), built["ok"])
        self.assertEqual((shown["readers"], shown["vault"]),
                         ([], {"configured": True, "type": "path", "encrypted": False}))

        # Publishing needs the explicit yes.
        code, out, err = cli(sam, "share", "publish", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertFalse(os.path.exists(os.path.join(self.vault, "people")))
        published = run(sam, "share", "publish", "--yes")
        self.assertTrue(published["committed"])
        self.assertFalse(published["encrypted"])
        self.assertEqual(published["files_written"], len(shared["files"]) - 1)        # all but status.json
        self.assertEqual(published["periods"], built["periods"])

        # The vault holds clear files only, each valid against its schema.
        files = tree(self.vault)
        self.assertEqual([rel for rel in files if rel.endswith(".age")], [])
        base = "people/%s/" % sam.person
        mine = dict((rel[len(base):], data) for rel, data in files.items() if rel.startswith(base))
        self.assertEqual(sorted(mine), sorted(shared["files"]))
        kinds = {"episodes": "episode", "coverage": "coverage", "summaries": "summary"}
        for rel, data in sorted(mine.items()):
            kind = kinds.get(rel.split("/")[0]) or rel[:-len(".json")]
            rows = ([json.loads(line) for line in data.decode("utf-8").splitlines()] if rel.endswith(".jsonl")
                    else [json.loads(data.decode("utf-8"))])
            self.assertTrue(rows, rel)
            for row in rows:
                schema.check(row, kind)
                self.assertEqual(row["person"], sam.person, rel)
                self.assertEqual(sorted(set(keys_of(row)) & set(LOCAL_ONLY_KEYS)), [], rel)
        schema.check(json.loads(files["agentscan.json"].decode("utf-8")), "manifest")
        schema.check(json.loads(files["readers.json"].decode("utf-8")), "readers")
        audit_files = [rel for rel in files if rel.startswith(".agentscan/audit/")]
        events = [json.loads(line) for rel in sorted(audit_files) for line in files[rel].decode("utf-8").splitlines()]
        for event in events:
            schema.check(event, "audit")
        self.assertEqual([e["event"] for e in events], ["vault.init", "share.publish"])
        self.assertEqual(sorted(set(files) - set(audit_files) - set(base + rel for rel in mine)),
                         ["agentscan.json", "readers.json"])

        # Nothing that must stay local is in the vault: secrets, prompt text, the sensitive session,
        # project and ticket names.
        self.assertGreater(len(prompt_texts(sam)), 40)
        assert_absent(self, never_shared(sam), files, "the vault")
        vault_episodes = [json.loads(line) for rel, data in mine.items() if rel.startswith("episodes/")
                          for line in data.decode("utf-8").splitlines()]
        sensitive = [e for e in local_episodes(sam) if e["sensitivity"] != "ok"]
        self.assertEqual([e["session_id"] for e in sensitive], [analysis.SENSITIVE_SESSION])
        self.assertEqual(len(vault_episodes), built["ok"])
        self.assertNotIn(sensitive[0]["id"], [e["id"] for e in vault_episodes])
        self.assertNotIn(sensitive[0]["thread"].encode("ascii"), b"".join(files.values()))
        self.assertEqual(set(e["sensitivity"] for e in vault_episodes), set(["ok"]))
        self.assertEqual(set((e["project"], e["ticket"]) for e in vault_episodes), set([("", "")]))
        status = json.loads(mine["status.json"].decode("utf-8"))
        self.assertEqual(status, {"schema_version": 1, "person": sam.person, "periods": built["periods"],
                                  "last_published": published["last_published"]})

        # The person can read their own folder vault back without a key, and a second publish is a no-op.
        synced = run(sam, "sync")
        self.assertFalse(synced["reader_key"])
        self.assertEqual([(p["person"], p["state"], p["periods"]) for p in synced["people"]],
                         [(sam.person, "published", built["periods"])])
        usage = run(sam, "query", "usage")
        self.assertEqual(usage["totals"]["episodes"], built["ok"])
        self.assertEqual(usage["totals"]["tool_calls"], sum(e["tool_calls"] for e in vault_episodes))
        again = run(sam, "share", "publish", "--yes")
        self.assertEqual((again["committed"], again["written"], again["removed"]), (False, [], []))
        self.assertEqual(tree(self.vault), files)
        status_view = run(sam, "vault", "status")
        self.assertEqual([p["person"] for p in status_view["published"]], [sam.person])
        self.assertEqual(status_view["not_published"], [])
        doctor = run(sam, "doctor")
        self.assertTrue(doctor["ok"], doctor)

    def test_collecting_before_the_identity_is_set_still_publishes_under_the_person(self):
        # The collect mode allows collecting first: coverage and inventory then carry an empty
        # `person`, which must be filled in by the time anything is shared.
        sam = self.sam
        collected = run(sam, "collect", "--days", "30")
        self.assertEqual(collected["person"], "")
        self.assertEqual(set(row["person"] for row in read_jsonl(sam.path("local", "coverage.jsonl"))), set([""]))
        code, _, err = cli(sam, "episodes", "build", "--json")
        self.assertEqual(code, 1)
        self.assertIn("identity is not set", err)

        self.set_up_sam()
        run(sam, "batches")
        analysis.write_analysis(sam.data)
        built = run(sam, "episodes", "build")
        for period in built["periods"]:
            run(sam, "summary", "build", "--period", period)
            stats = run(sam, "stats", "--period", period)
            self.assertEqual(stats["person"], sam.person)
        run(sam, "share", "build")
        self.assertEqual(run(sam, "validate")["findings"], [])
        self.assertTrue(run(sam, "share", "publish", "--yes")["committed"])
        base = os.path.join(self.vault, "people", sam.person)
        with open(os.path.join(base, "inventory.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["person"], sam.person)
        rows = [row for name in os.listdir(os.path.join(base, "coverage"))
                for row in read_jsonl(os.path.join(base, "coverage", name))]
        self.assertTrue(rows)
        self.assertEqual(set(row["person"] for row in rows), set([sam.person]))
        run(sam, "sync")
        coverage = run(sam, "query", "coverage")
        self.assertEqual(set(row["person"] for row in coverage["coverage"]), set([sam.person]))


# ---------------------------------------------------------------- scenario B

def _remove(home, *parts):
    shutil.rmtree(os.path.join(home, *parts))


def _vary_ann(home):
    """Ann uses everything the fixtures hold."""


def _vary_bo(home):
    """Bo has no Codex, Gemini or Cursor, and never ran the long benchmark session."""
    for parts in ((".codex",), (".gemini",), (".cursor",), (".config", "Cursor"),
                  (".claude", "projects", "-Users-dev-src-inference-bench")):
        _remove(home, *parts)


def _vary_cy(home):
    """Cy works in Claude Code and Codex only."""
    for name in sorted(os.listdir(home)):
        if name not in (".claude", ".claude.json", ".codex"):
            _remove(home, name)


@needs_git
@needs_age
class TeamGitVaultTest(unittest.TestCase):
    """A team on a git vault. The story up to the manager's first sync runs once for the class; each
    test then asserts on it or carries it one step further in a way that leaves the others valid."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="agentscan-e2e-team-")
        cls._env = dict((key, os.environ.get(key)) for key in ENV_KEYS)
        try:
            cls._story()
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for key, value in cls._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(cls.root, ignore_errors=True)

    @classmethod
    def _story(cls):
        cls.remote = bare_repo(cls.root, "team-vault.git")
        cls.git = ("--type", "git", "--url", cls.remote)
        cls.rae = User(cls.root, "rae", "rae.diaz@example.com", "Rae Diaz", role="manager")
        cls.ann = User(cls.root, "ann", "ann.lee@example.com", "Ann Lee", teams=["platform"])
        cls.bo = User(cls.root, "bo", "bo.kim@example.com", "Bo Kim", teams=["platform"])
        cls.cy = User(cls.root, "cy", "cy.ng@example.com", "Cy Ng", role="designer", teams=["web"])
        cls.dee = User(cls.root, "dee", "dee.ortiz@example.com", "Dee Ortiz", teams=["web"])
        cls.tom = User(cls.root, "tom", "tom.ito@example.com", "Tom Ito", role="lead")
        cls.engineers = [cls.ann, cls.bo, cls.cy]

        # The manager creates a key and the vault, and becomes its first reader.
        rae = cls.rae
        run(rae, "config", "set", "--email", rae.email, "--name", rae.name, "--role", rae.role)
        cls.rae_key = run(rae, "readers", "keygen")
        cls.init = run(rae, "vault", "init", "--org", "Example Org", *cls.git)
        cls.added = run(rae, "readers", "add", "--name", rae.name, "--email", rae.email,
                        "--key", cls.rae_key["public_key"], "--scope", "all")
        cls.confirmed = run(rae, "readers", "confirm")

        # Each engineer has their own mix of tools, joins, analyzes locally and publishes.
        cls.joined, cls.local, cls.published = {}, {}, {}
        for user, vary in ((cls.ann, _vary_ann), (cls.bo, _vary_bo), (cls.cy, _vary_cy)):
            build(user.home)
            vary(user.home)
            run(user, "config", "set", "--email", user.email, "--name", user.name, "--role", user.role,
                "--team", *user.teams)
            cls.joined[user.slug] = run(user, "vault", "join", *cls.git)
            cls.local[user.slug] = local_pipeline(user, narrative=user is not cls.cy)
            cls.published[user.slug] = run(user, "share", "publish", "--yes")
        # Dee joins the roster and never publishes.
        run(cls.dee, "config", "set", "--email", cls.dee.email, "--name", cls.dee.name, "--team", "web")
        run(cls.dee, "vault", "join", *cls.git)

        cls.synced = run(rae, "sync")

    # --- helpers ---

    def head(self):
        return remote_git(self.remote, "rev-parse", "main").strip()

    def remote_tree(self):
        names = remote_git(self.remote, "ls-tree", "-r", "--name-only", "main").split()
        return dict((name, subprocess.run(["git", "--git-dir", self.remote, "show", "main:" + name],
                                          stdout=subprocess.PIPE, check=True).stdout) for name in names)

    def clone_of(self, user):
        names = [n for n in os.listdir(user.path("cache")) if n.startswith("vault-") and not n.endswith(".lock")]
        self.assertEqual(len(names), 1)
        return user.path("cache", names[0])

    def ok_count(self, user):
        return self.local[user.slug]["episodes"]["ok"]

    def by_person(self, reader=None, *filters):
        doc = run(reader or self.rae, "query", "usage", "--by", "person", *filters)
        return dict((g["key"], g) for g in doc["groups"]), doc

    def assert_missing(self, persons):
        """Dee is on the roster, is not a reader and publishes nothing: she is the one missing person.
        Tom is too once his test has run and he is no longer a reader. The manager is never missing."""
        self.assertEqual(sorted(set(persons) - set([self.tom.person])), [self.dee.person])
        self.assertEqual(persons, sorted(persons))

    def assert_readers(self, persons):
        """The manager reads and publishes nothing: a reader, in a list of her own."""
        self.assertEqual(persons, [self.rae.person])

    def republish_everyone(self):
        """Bring every engineer back to a published state after a rotation. A rotation signed by the
        previous key needs nobody's confirmation; the confirm here only clears the notice."""
        for user in self.engineers:
            run(user, "share", "publish", "--yes")
            run(user, "readers", "confirm")

    # --- the story so far ---

    def test_setup_join_and_local_pipeline_outputs(self):
        self.assertTrue(self.rae_key["created"])
        self.assertTrue(self.init["created"])
        self.assertIn(".github/CODEOWNERS", self.init["written"])
        self.assertEqual([r["email"] for r in self.added["readers"]], [self.rae.email])
        self.assertTrue(self.confirmed["pin_matches"])
        sessions = {}
        for user in self.engineers:
            joined, done = self.joined[user.slug], self.local[user.slug]
            self.assertEqual(joined["readers_who_can_read_you"], [self.rae.email])
            self.assertTrue(joined["pin_matches"])
            self.assertEqual(done["collect"]["person"], user.person)
            self.assertEqual(done["episodes"]["sensitive"], 1)
            self.assertEqual((done["episodes"]["unanalyzed"], done["episodes"]["problems"]), ([], []))
            self.assertEqual(done["share"]["sensitive_held_back"], 1)
            self.assertEqual(done["share"]["episodes"], done["episodes"]["ok"])
            self.assertEqual(done["validate"]["findings"], [])
            published = self.published[user.slug]
            self.assertTrue(published["committed"] and published["encrypted"])
            self.assertEqual(published["readers"],
                             [{"name": self.rae.name, "email": self.rae.email, "scopes": ["all"]}])
            self.assertTrue(all(rel.startswith("people/%s/" % user.person) and rel.endswith(".age")
                                for rel in published["written"]), published["written"])
            sessions[user.slug] = done["collect"]["human_sessions"]
        # The three engineers really do have different mixes of tools.
        self.assertGreater(sessions["ann"], sessions["bo"])
        self.assertGreater(sessions["bo"], sessions["cy"])
        self.assertEqual(len(set(tuple(sorted(d["collect"]["sources"])) for d in self.local.values())), 3)
        # Every machine in the story passes its own health check, reader or not.
        for user in [self.rae, self.dee] + self.engineers:
            doctor = run(user, "doctor")
            self.assertTrue(doctor["ok"], (user.slug, doctor))
        status = run(self.rae, "vault", "status")
        self.assertEqual([p["person"] for p in status["published"]], sorted(u.person for u in self.engineers))
        # `vault status` lists who has published, whatever their part: the manager has not either.
        self.assertEqual(sorted(set(status["not_published"]) - set([self.tom.person])),
                         sorted([self.dee.person, self.rae.person]))
        self.assertEqual(sorted(r["email"] for r in status["roster"] if r["email"] != self.tom.email),
                         sorted(u.email for u in self.engineers + [self.dee, self.rae]))

    def test_the_reader_sees_every_engineers_episodes_and_the_same_totals(self):
        synced = run(self.rae, "sync")
        states = dict((p["person"], p["state"]) for p in synced["people"])
        for user in self.engineers:
            self.assertEqual(states[user.person], "published")
        self.assertEqual(synced["counts"]["published"], 3)
        self.assertEqual(synced["counts"]["unreadable"], 0)
        # The manager is on the roster, reads and never publishes: a reader, not a missing publisher.
        self.assertEqual((states[self.rae.person], states[self.dee.person]), ("reader", "missing"))
        self.assertEqual(synced["counts"]["readers"], 1)
        self.assert_missing([p["person"] for p in synced["people"] if p["state"] == "missing"])
        self.assertEqual(synced["counts"]["missing"], len([s for s in states.values() if s == "missing"]))

        groups, doc = self.by_person()
        self.assertEqual(sorted(groups), sorted(u.person for u in self.engineers))
        totals = dict((m, 0) for m in METRICS)
        for user in self.engineers:
            mine = shared_episodes(user)
            self.assertEqual(len(mine), self.ok_count(user))
            self.assertEqual(groups[user.person]["episodes"], self.ok_count(user), user.slug)
            self.assertEqual(groups[user.person]["sessions"], len(set(e["thread"] for e in mine)), user.slug)
            for metric in ("tool_calls", "tokens"):
                self.assertEqual(groups[user.person][metric], sum(e[metric] for e in mine), (user.slug, metric))
            self.assertAlmostEqual(groups[user.person]["active_minutes"], sum(e["active_minutes"] for e in mine),
                                   places=6)
            totals["episodes"] += len(mine)
            totals["sessions"] += len(set(e["thread"] for e in mine))
            for metric in ("tool_calls", "tokens", "active_minutes"):
                totals[metric] += sum(e[metric] for e in mine)
        for metric in ("episodes", "sessions", "tool_calls", "tokens"):
            self.assertEqual(doc["totals"][metric], totals[metric], metric)
        self.assertAlmostEqual(doc["totals"]["active_minutes"], totals["active_minutes"], places=6)
        self.assertEqual(doc["totals"]["people"], 3)
        self.assertGreater(doc["totals"]["tokens"], 0)

        # The reader's copy of each engineer's episodes is the engineer's shared copy, row for row.
        listed = run(self.rae, "query", "episodes", "--limit", "1000")
        self.assertEqual((listed["total"], listed["truncated"]), (totals["episodes"], False))
        for user in self.engineers:
            theirs = sorted((e for e in listed["episodes"] if e["person"] == user.person), key=lambda e: e["id"])
            self.assertEqual(theirs, sorted(shared_episodes(user), key=lambda e: e["id"]))

    def test_every_query_runs_and_agrees_with_the_totals(self):
        run(self.rae, "sync")      # the cache may date from another test, when the readers list was different
        _, by_person = self.by_person()
        totals = by_person["totals"]
        published = sorted(u.person for u in self.engineers)
        self.assertEqual((by_person["scope"]["published"], by_person["scope"]["unreadable"]), (published, []))
        self.assert_missing(by_person["scope"]["missing"])
        self.assert_readers(by_person["scope"]["readers"])

        people = run(self.rae, "query", "people")
        self.assertEqual((people["counts"]["published"], people["counts"]["unreadable"]), (3, 0))
        self.assertEqual(people["counts"]["missing"], len(by_person["scope"]["missing"]))
        self.assertEqual(people["counts"]["readers"], 1)
        states = dict((p["person"], p["state"]) for p in people["people"])
        self.assertEqual((states[self.rae.person], states[self.dee.person]), ("reader", "missing"))
        self.assertEqual([p["person"] for p in people["people"]], sorted(p["person"] for p in people["people"]))
        web = run(self.rae, "query", "people", "--team", "web")
        self.assertEqual([(p["person"], p["state"]) for p in web["people"]],
                         [(self.cy.person, "published"), (self.dee.person, "missing")])

        for by in BYS:
            doc = run(self.rae, "query", "usage", "--by", by)
            self.assertEqual(doc["totals"], totals, by)
            self.assertTrue(doc["groups"], by)
            self.assertEqual([g["key"] for g in doc["groups"]], sorted(g["key"] for g in doc["groups"]), by)
            if by != "team":            # nobody here is on two teams, but keep the rule visible
                self.assertEqual(sum(g["episodes"] for g in doc["groups"]), totals["episodes"], by)
                self.assertEqual(sum(g["tool_calls"] for g in doc["groups"]), totals["tool_calls"], by)
            code, text, _ = cli(self.rae, "query", "usage", "--by", by)
            self.assertEqual(code, 0)
            self.assertIn("total", text)
        teams = dict((g["key"], g) for g in run(self.rae, "query", "usage", "--by", "team")["groups"])
        self.assertEqual(sorted(teams), ["platform", "web"])
        self.assertEqual(teams["platform"]["episodes"], self.ok_count(self.ann) + self.ok_count(self.bo))
        self.assertEqual(teams["web"]["episodes"], self.ok_count(self.cy))
        since = run(self.rae, "query", "usage", "--since", "30d")
        self.assertEqual(since["totals"], totals)
        one = run(self.rae, "query", "usage", "--person", self.bo.email, "--source", "claude-code")
        self.assertEqual(one["totals"]["episodes"],
                         len([e for e in shared_episodes(self.bo) if e["source"] == "claude-code"]))

        coverage = run(self.rae, "query", "coverage")
        for user in self.engineers:
            sources = set(row["source"] for row in coverage["coverage"] if row["person"] == user.person)
            self.assertEqual(sources, set(self.local[user.slug]["collect"]["sources"]), user.slug)
        self.assertEqual(sum(row["automated_sessions"] for row in coverage["coverage"]
                             if row["person"] == self.ann.person), self.local["ann"]["collect"]["automated_sessions"])

        summaries = run(self.rae, "query", "summaries")
        periods = {}
        for user in self.engineers:
            mine = [d for d in summaries["summaries"] if d["person"] == user.person]
            self.assertEqual([d["period"] for d in mine], self.local[user.slug]["episodes"]["periods"])
            self.assertEqual(sum(d["totals"]["episodes"] for d in mine), self.ok_count(user))
            self.assertEqual(sum(d["private"]["episodes"] for d in mine), 1)
            has_narrative = any(d["narrative"]["workflows"] for d in mine)
            self.assertEqual(has_narrative, user is not self.cy)
            for d in mine:
                periods.setdefault(d["period"], []).append(user.person)
        self.assertEqual(sum(d["totals"]["tool_calls"] for d in summaries["summaries"]), totals["tool_calls"])
        self.assertEqual(sum(d["totals"]["tokens"] for d in summaries["summaries"]), totals["tokens"])

        augmentations = run(self.rae, "query", "augmentations")
        self.assertEqual(augmentations["people_total"], 3)
        names = dict(((a["kind"], a["name"]), a) for a in augmentations["augmentations"])
        self.assertEqual(names[("skill", "export-patterns")]["people_list"], published)
        self.assertEqual(names[("agent", "code-reviewer")]["people"], 3)
        self.assertIn(("mcp", "datadog"), names)

        latest = sorted(periods)[-1]
        habits = run(self.rae, "query", "habits")
        self.assertEqual(habits["period"], latest)
        self.assertEqual([p["person"] for p in habits["people"]], sorted(periods[latest]))
        self.assertIn("verified_edit_share", habits["habits"])
        self.assertEqual(habits["counted"]["test_runs"], len(periods[latest]))
        self.assertEqual(run(self.rae, "query", "habits", "--period", latest)["medians"], habits["medians"])
        for what in ("people", "coverage", "episodes", "summaries", "augmentations", "habits"):
            code, text, err = cli(self.rae, "query", what)
            self.assertEqual((code, err), (0, ""), what)
            self.assertTrue(text.strip(), what)

    def test_the_sensitive_session_never_reaches_the_reader(self):
        run(self.rae, "sync")
        cache = tree(self.rae.path("cache", "reader"))
        self.assertTrue([rel for rel in cache if rel.startswith("people/%s/episodes/" % self.ann.person)])
        needles = set()
        for user in self.engineers:
            needles |= never_shared(user)
            sensitive = [e for e in local_episodes(user) if e["sensitivity"] != "ok"]
            self.assertEqual([e["session_id"] for e in sensitive], [analysis.SENSITIVE_SESSION])
            needles |= set([sensitive[0]["id"], sensitive[0]["thread"]])
        assert_absent(self, needles, cache, "the reader cache")
        for rel, data in cache.items():
            if rel.endswith(".jsonl") or rel.endswith(".json"):
                rows = ([json.loads(line) for line in data.decode("utf-8").splitlines()] if rel.endswith(".jsonl")
                        else [json.loads(data.decode("utf-8"))])
                for row in rows:
                    self.assertEqual(sorted(set(keys_of(row)) & set(LOCAL_ONLY_KEYS)), [], rel)
                    self.assertNotEqual(row.get("sensitivity"), "sensitive", rel)
        # What does arrive is the count, and nothing else.
        inputs = run(self.rae, "report", "inputs", "--since", "30d")
        self.assertEqual(sorted((p["person"], p["episodes"]) for p in inputs["private"]),
                         sorted((u.person, 1) for u in self.engineers))
        # Not in the readable-by-everyone parts of the vault either.
        assert_absent(self, needles, self.remote_tree(), "the vault")

    def test_someone_who_never_published_is_missing(self):
        people = dict((p["person"], p) for p in run(self.rae, "query", "people")["people"])
        self.assertEqual(people[self.dee.person]["state"], "missing")
        self.assertEqual((people[self.dee.person]["periods"], people[self.dee.person]["last_published"]), ([], None))
        self.assertEqual(people[self.dee.person]["teams"], ["web"])
        inputs = run(self.rae, "report", "inputs", "--since", "30d", "--team", "web")
        self.assertEqual(inputs["coverage"]["missing"], [self.dee.person])
        self.assertEqual(inputs["coverage"]["published"], [self.cy.person])
        self.assertIn({"person": self.dee.person, "kind": "missing", "detail": ""}, inputs["coverage"]["gaps"])
        # The manager is not on a team, and is a reader: in no missing list and no gap, with or without a team.
        whole = run(self.rae, "report", "inputs", "--since", "30d")["coverage"]
        self.assert_missing(whole["missing"])
        self.assert_readers(whole["readers"])
        self.assertEqual(people[self.rae.person]["state"], "reader")
        self.assertEqual([g for g in whole["gaps"] if g["person"] == self.rae.person], [])
        self.assertEqual(dict((p["person"], p["state"]) for p in whole["people"])[self.rae.person], "reader")
        self.assertEqual([p["person"] for p in inputs["people"]], [self.cy.person])
        self.assertNotIn("people/%s/status.json" % self.dee.person, self.remote_tree())

    def test_an_engineer_cannot_read_a_colleague(self):
        ann, bo = self.ann, self.bo
        run(ann, "vault", "status")                               # brings Ann's clone up to date
        clone = tree(self.clone_of(ann))
        theirs = dict((rel, data) for rel, data in clone.items() if rel.startswith("people/%s/" % bo.person))
        encrypted = sorted(rel for rel in theirs if rel.endswith(".age"))
        self.assertEqual(sorted(theirs), sorted(encrypted + ["people/%s/status.json" % bo.person]))
        self.assertTrue([rel for rel in encrypted if "/episodes/" in rel])
        strings = set()
        for episode in shared_episodes(bo):
            strings |= set([episode["objective"], episode["summary"], episode["work_type"], episode["id"]])
        self.assertGreater(len(strings), 10)
        assert_absent(self, strings, clone, "Ann's clone of the vault")

        outsider = os.path.join(self.root, "outsider-%s.key" % self.id().rsplit(".", 1)[-1])
        subprocess.run(["age-keygen", "-o", outsider], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        # The files are encrypted to the vault's scope keys. No personal key opens them directly, the
        # manager's included; the manager's key unwraps the scope key, and that opens them.
        ring = ring_of(self.rae)
        for rel in encrypted:
            for key in (outsider, self.rae.path("keys", "reader.key")):
                proc = subprocess.run(["age", "-d", "-i", key], input=theirs[rel], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, check=False)
                self.assertNotEqual(proc.returncode, 0, (rel, key))
                self.assertEqual(proc.stdout, b"")
            self.assertTrue(ring.decrypt(theirs[rel]))
        # The wrapped scope keys are in Ann's clone too, and are no use to her or to the outsider.
        wrapped = sorted(rel for rel in clone if rel.startswith("keys/") and rel.endswith(".age"))
        self.assertTrue(wrapped)
        for rel in wrapped:
            proc = subprocess.run(["age", "-d", "-i", outsider], input=clone[rel], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, check=False)
            self.assertNotEqual(proc.returncode, 0, rel)
        assert_absent(self, ["AGE-SECRET-KEY"], clone, "Ann's clone of the vault")

        # Through the tool it is the same: Ann has no reader key, so a sync opens nobody's records.
        self.assertFalse(os.path.exists(ann.path("keys", "reader.key")))
        synced = run(ann, "sync")
        self.assertFalse(synced["reader_key"])
        self.assertIn("note", synced)
        states = dict((p["person"], p["state"]) for p in synced["people"])
        self.assertEqual([states[u.person] for u in self.engineers], ["unreadable"] * 3)
        cache = tree(ann.path("cache", "reader"))
        self.assertEqual(sorted(rel for rel in cache if not rel.endswith("status.json")), ["index.json"])
        assert_absent(self, strings, cache, "Ann's reader cache")
        self.assertEqual(run(ann, "query", "usage")["totals"]["episodes"], 0)

    def test_each_publish_commit_touches_only_that_persons_folder_and_the_audit_log(self):
        log = remote_git(self.remote, "log", "--format=%x01%s%x02%ae", "--name-only", "main")
        commits = []
        for chunk in log.split("\x01")[1:]:
            head, _, names = chunk.partition("\n")
            subject, email = head.split("\x02")
            commits.append((subject, email.strip(), sorted(n for n in names.split("\n") if n.strip())))
        for user in self.engineers:
            mine = [c for c in commits if c[0] == "chore: share.publish %s" % user.person]
            self.assertTrue(mine, user.slug)
            for subject, email, names in mine:
                self.assertEqual(email, user.email)
                self.assertTrue(names)
                for name in names:
                    self.assertTrue(name.startswith("people/%s/" % user.person)
                                    or name.startswith(".agentscan/audit/"), (subject, name))
                self.assertEqual(len([n for n in names if n.startswith(".agentscan/audit/")]), 1)
            # The first publish wrote everything the person shares, in one commit.
            first = mine[-1][2]
            self.assertEqual(sorted(n for n in first if n.endswith(".age")),
                             sorted(self.published[user.slug]["written"]))
            self.assertIn("people/%s/status.json" % user.person, first)
        # Nobody but the person themself ever committed under their folder.
        for subject, email, names in commits:
            for name in names:
                if name.startswith("people/"):
                    owner = [u for u in self.engineers if name.startswith("people/%s/" % u.person)]
                    self.assertEqual([u.email for u in owner], [email], (subject, name))
        events = [json.loads(line) for name, data in sorted(self.remote_tree().items())
                  if name.startswith(".agentscan/audit/") for line in data.decode("utf-8").splitlines()]
        for event in events:
            schema.check(event, "audit")
        self.assertEqual([e["event"] for e in events][:3], ["vault.init", "readers.add", "vault.join"])
        publishes = [e for e in events if e["event"] == "share.publish"]
        self.assertEqual([e["target"] for e in publishes][:3], [u.person for u in self.engineers])
        self.assertEqual([e["actor"] for e in publishes][:3], [u.email for u in self.engineers])

    # --- the story continues ---

    def test_report_inputs_save_list_show(self):
        rae = self.rae
        run(rae, "sync")
        inputs = run(rae, "report", "inputs", "--since", "30d")
        _, by_person = self.by_person()
        published = sorted(u.person for u in self.engineers)
        self.assertEqual(inputs["totals"], by_person["totals"])
        self.assertEqual(inputs["coverage"]["published"], published)
        self.assert_missing(inputs["coverage"]["missing"])
        self.assert_readers(inputs["coverage"]["readers"])
        self.assertEqual(inputs["coverage"]["unreadable"], [])
        # Everyone who published scanned up to today: no month in the window counts as not published.
        self.assertEqual([g for g in inputs["coverage"]["gaps"] if g["kind"] == "months_not_published"], [])
        self.assertEqual([p["person"] for p in inputs["people"]], published)
        for section, user in zip(inputs["people"], self.engineers):
            self.assertEqual(section["totals"]["episodes"], self.ok_count(user))
            self.assertEqual(section["private"]["episodes"], 1)
            self.assertTrue(section["recent_episodes"])
            self.assertEqual(sorted(section["habits"]), self.local[user.slug]["episodes"]["periods"])
        self.assertEqual(sorted(inputs["usage"]), ["by_activity", "by_source", "by_team", "by_week", "by_work_type"])
        tokens = dict((row["source"], row["has_token_data"]) for row in inputs["token_data"])
        self.assertTrue(tokens["claude-code"] and tokens["codex"])
        self.assertFalse(tokens["cursor"])
        self.assertEqual(inputs["augmentations"]["people_total"], 3)

        # A minimal hand-written report, the way the report mode is told to write one.
        draft = rae.path("local", "reports", "drafts", "e2e")
        os.makedirs(draft)
        report = {"schema_version": 1, "title": "E2E team report", "focus": "",
                  "period_start": inputs["period"]["start"], "period_end": inputs["period"]["end"],
                  "people": inputs["coverage"]["published"],
                  "coverage": dict((k, inputs["coverage"][k]) for k in ("published", "missing", "unreadable",
                                                                        "readers")),
                  "totals": inputs["totals"],
                  "sections": {"coverage": "Three people on the roster have published.",
                               "people": dict((p, "Synthetic description.") for p in published),
                               "recommendations": ["Share the export skill."]}}
        with open(os.path.join(draft, "report.json"), "w", encoding="utf-8") as handle:
            json.dump(report, handle)
        with open(os.path.join(draft, "report.md"), "w", encoding="utf-8") as handle:
            handle.write("# E2E team report\n\n## Coverage\n\nThree people have published.\n")
        head = self.head()
        saved = run(rae, "report", "save", "--dir", draft)
        report_id = "%s-e2e-team-report" % inputs["period"]["end"][:10]
        self.assertEqual((saved["id"], saved["replaced"], saved["team_md"]), (report_id, False, False))
        self.assertEqual(saved["written"], ["reports/%s/report.json.age" % report_id,
                                            "reports/%s/report.md.age" % report_id,
                                            "reports/%s/report.html.age" % report_id])
        self.assertEqual(saved["generated_by"], rae.person)
        self.assertNotEqual(self.head(), head)
        remote = self.remote_tree()
        for rel in saved["written"]:
            self.assertNotIn(b"E2E team report", remote[rel])

        # Not in the cache until the next sync.
        self.assertNotIn(report_id, [r["id"] for r in run(rae, "report", "list")["reports"]])
        synced = run(rae, "sync")
        self.assertIn(report_id, synced["shared"]["reports"])
        listed = [r for r in run(rae, "report", "list")["reports"] if r["id"] == report_id]
        self.assertEqual([(r["title"], r["people"], r["generated_by"], r["team_md"]) for r in listed],
                         [("E2E team report", 3, rae.person, False)])
        shown = run(rae, "report", "show", report_id)
        self.assertEqual(shown["report"], dict(report, id=report_id, generated_at=saved["generated_at"],
                                               generated_by=rae.person))
        schema.check(shown["report"], "report")
        self.assertTrue(shown["markdown"].startswith("# E2E team report"))
        self.assertIsNone(shown["team_markdown"])
        code, text, _ = cli(rae, "report", "show", report_id)
        self.assertEqual(code, 0)
        self.assertIn("## Coverage", text)

        # Saving it again replaces it; a team.md that names someone is refused and changes nothing.
        self.assertTrue(run(rae, "report", "save", "--dir", draft)["replaced"])
        with open(os.path.join(draft, "team.md"), "w", encoding="utf-8") as handle:
            handle.write("# Team report\n\nAnn Lee uses the export skill.\n")
        head = self.head()
        code, out, err = cli(rae, "report", "save", "--dir", draft, "--team-md", "--allow-small-team", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("team.md names people", err)
        self.assertEqual(self.head(), head)
        with open(os.path.join(draft, "team.md"), "w", encoding="utf-8") as handle:
            handle.write("# Team report\n\n3 of 3 people use the export skill.\n")
        # Three people published: too few for an unencrypted version to hide who is who, unless accepted.
        code, out, err = cli(rae, "report", "save", "--dir", draft, "--team-md", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("fewer than 4", err)
        self.assertEqual(self.head(), head)
        with_team = run(rae, "report", "save", "--dir", draft, "--team-md", "--allow-small-team")
        self.assertIn("reports/%s/team.md" % report_id, with_team["written"])
        self.assertIn(b"3 of 3 people", self.remote_tree()["reports/%s/team.md" % report_id])
        run(rae, "sync")
        self.assertIn("3 of 3 people", run(rae, "report", "show", report_id)["team_markdown"])
        # An engineer sees that a report exists and cannot open it, and gets only the clear team version.
        synced = run(self.cy, "sync")
        self.assertEqual((synced["shared"]["reports"], synced["shared"]["reports_unreadable"]), ([], [report_id]))
        self.assertEqual(run(self.cy, "report", "list")["team_md_only"], [report_id])
        team_only = run(self.cy, "report", "show", report_id)
        self.assertEqual((team_only["report"], team_only["markdown"]), (None, ""))
        self.assertIn("3 of 3 people", team_only["team_markdown"])
        code, _, err = cli(self.cy, "report", "show", "2026-01-31-no-such-report")
        self.assertEqual(code, 1)
        self.assertIn("no report", err)

    def test_memory_add_list_forget(self):
        rae = self.rae
        before = [f["id"] for f in run(rae, "memory", "list")["facts"]]
        team = run(rae, "memory", "add", "--subject-type", "team", "--subject", "platform",
                   "--fact", "Ships on Thursdays.", "--source", "chat")["fact"]
        person = run(rae, "memory", "add", "--subject-type", "person", "--subject", self.ann.email,
                     "--fact", "Leads the export work.")["fact"]
        org = run(rae, "memory", "add", "--subject-type", "org", "--fact", "Planning runs in six-week cycles.")["fact"]
        for fact in (team, person, org):
            schema.check(fact, "fact")
            self.assertEqual((fact["created_by"], fact["deleted"]), (rae.person, False))
        self.assertEqual((person["subject"], org["subject"]), (self.ann.person, ""))
        listed = run(rae, "memory", "list")["facts"]
        self.assertEqual([f["id"] for f in listed], before + [team["id"], person["id"], org["id"]])
        self.assertEqual(run(rae, "memory", "list", "--subject-type", "person", "--subject", self.ann.email)["facts"],
                         [person])
        forgotten = run(rae, "memory", "forget", team["id"])
        self.assertTrue(forgotten["fact"]["deleted"])
        self.assertEqual([f["id"] for f in run(rae, "memory", "list")["facts"]], before + [person["id"], org["id"]])
        everything = run(rae, "memory", "list", "--all")["facts"]
        self.assertEqual([f["deleted"] for f in everything if f["id"] == team["id"]], [True])
        code, _, err = cli(rae, "memory", "forget", team["id"])
        self.assertEqual(code, 1)
        self.assertIn("no fact", err)
        self.assertNotIn(b"Thursdays", self.remote_tree()["memory/facts.jsonl.age"])
        self.assertEqual(run(rae, "sync")["shared"]["facts"], "ok")
        # An engineer has no reader key: the command says so and shows nothing.
        code, out, err = cli(self.bo, "memory", "list", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("reader key", err)

    def test_trends_add_list_set_status(self):
        rae = self.rae
        before = [t["id"] for t in run(rae, "trends", "list")["trends"]]
        first = run(rae, "trends", "add", "--title", "More test runs", "--description", "Median test runs rose.",
                    "--category", "habits", "--confidence", "0.6", "--period-start", "2026-10-01",
                    "--period-end", "2026-11-30", "--data", '{"median_test_runs": {"2026-10": 1, "2026-11": 2}}')["trend"]
        second = run(rae, "trends", "add", "--title", "A skill spreads", "--description", "Two more people use it.",
                     "--category", "adoption", "--confidence", "0.4", "--period-start", "2026-10-01",
                     "--period-end", "2026-11-30")["trend"]
        schema.check(first, "trend")
        self.assertEqual((first["status"], second["supporting_data"]), ("detected", {}))
        self.assertEqual([t["id"] for t in run(rae, "trends", "list")["trends"]], before + [first["id"], second["id"]])
        self.assertEqual([t["id"] for t in run(rae, "trends", "list", "--min-confidence", "0.5")["trends"]
                          if t["id"] not in before], [first["id"]])
        changed = run(rae, "trends", "set-status", first["id"], "notified")
        self.assertEqual(changed["trend"], dict(first, status="notified"))
        self.assertEqual([t["id"] for t in run(rae, "trends", "list", "--status", "notified")["trends"]
                          if t["id"] not in before], [first["id"]])
        self.assertEqual([t["status"] for t in run(rae, "trends", "list")["trends"] if t["id"] not in before],
                         ["notified", "detected"])
        code, _, err = cli(rae, "trends", "set-status", "t-nope", "dismissed")
        self.assertEqual(code, 1)
        self.assertIn("no trend", err)
        month = first["created"][:7]
        self.assertIn(month, run(rae, "sync")["shared"]["trends"])
        remote = self.remote_tree()
        self.assertNotIn(b"More test runs", remote["trends/%s.jsonl.age" % month])
        events = [json.loads(line) for name, data in sorted(remote.items()) if name.startswith(".agentscan/audit/")
                  for line in data.decode("utf-8").splitlines()]
        mine = [(e["event"], e["data"]) for e in events if e["target"] == first["id"]]
        self.assertEqual(mine, [("trend.add", {"category": "habits", "confidence": 0.6}),
                                ("trend.status", {"category": "habits", "status": "notified"})])

    def test_a_team_scoped_second_reader_gets_exactly_their_team(self):
        rae, tom, ann, bo, cy = self.rae, self.tom, self.ann, self.bo, self.cy
        run(rae, "memory", "add", "--subject-type", "org", "--fact", "A fact for readers of everything.")
        run(tom, "config", "set", "--email", tom.email, "--name", tom.name, "--role", tom.role)
        key = run(tom, "readers", "keygen")["public_key"]
        try:
            added = run(rae, "readers", "add", "--name", tom.name, "--email", tom.email, "--key", key,
                        "--scope", "platform")
            self.assertEqual([(r["email"], r["scopes"]) for r in added["readers"]],
                             [(rae.email, ["all"]), (tom.email, ["platform"])])
            self.assertEqual(added["created"], [{"scope": "platform", "generation": 1}])
            self.assertTrue(added["pin_matches"])

            # Nobody is stopped and nobody confirms anything. The platform team got its first key, so
            # Ann's next publish re-encrypts her whole history to it and tells her why.
            again = run(ann, "share", "publish", "--yes")
            self.assertTrue(again["committed"] and again["reencrypted_all"])
            self.assertEqual(again["written"], self.published["ann"]["written"])
            self.assertEqual([r["email"] for r in again["readers"]], [rae.email, tom.email])
            self.assertEqual([(e["kind"], e.get("scope") or e.get("email")) for e in again["reader_changes"]],
                             [("created", "platform"), ("added", tom.email)])
            # Cy is on another team: nothing changes for her.
            hers = run(cy, "share", "publish", "--yes")
            self.assertEqual((hers["committed"], hers["reader_changes"]), (False, []))
            self.assertEqual([r["email"] for r in hers["readers"]], [rae.email])

            # Tom joins. A team's first reader sees a person from that person's next publish: only Ann so far.
            joined = run(tom, "vault", "join", *self.git)
            self.assertTrue(joined["pin_matches"])
            states = dict((p["person"], p["state"]) for p in run(tom, "sync")["people"])
            self.assertEqual([states[u.person] for u in (ann, bo, cy, self.dee)],
                             ["published", "unreadable", "unreadable", "missing"])
            # Tom and the manager are readers who publish nothing, in Tom's view and in the manager's.
            self.assertEqual((states[tom.person], states[rae.person]), ("reader", "reader"))
            hers = run(rae, "sync")
            self.assertEqual(dict((p["person"], p["state"]) for p in hers["people"])[tom.person], "reader")
            self.assertEqual((hers["counts"]["readers"], hers["counts"]["missing"]), (2, 1))
            scope = run(rae, "query", "usage")["scope"]
            self.assertEqual((scope["readers"], scope["missing"]), (sorted([rae.person, tom.person]), [self.dee.person]))
            coverage = run(rae, "report", "inputs", "--since", "30d")["coverage"]
            self.assertEqual(coverage["readers"], sorted([rae.person, tom.person]))
            self.assertEqual([g for g in coverage["gaps"] if g["person"] in (rae.person, tom.person)], [])

            # Bo publishes. Cy is on another team: still closed to Tom.
            result = run(bo, "share", "publish", "--yes")
            self.assertTrue(result["reencrypted_all"])
            self.assertEqual([r["email"] for r in result["readers"]], [rae.email, tom.email])
            synced = run(tom, "sync")
            states = dict((p["person"], p["state"]) for p in synced["people"])
            self.assertEqual([states[u.person] for u in (ann, bo, cy, self.dee)],
                             ["published", "published", "unreadable", "missing"])
            self.assertEqual(synced["scope_keys"], [{"scope": "platform", "generation": 1}])
            self.assertEqual(synced["shared"]["facts"], "unreadable")       # facts are for scope `all` only
            groups, doc = self.by_person(tom)
            self.assertEqual(sorted(groups), [ann.person, bo.person])
            for user in (ann, bo):
                self.assertEqual(groups[user.person]["episodes"], self.ok_count(user))
                self.assertEqual(groups[user.person]["tool_calls"], sum(e["tool_calls"] for e in shared_episodes(user)))
            self.assertEqual(doc["scope"]["unreadable"], [cy.person])
            cache = tree(tom.path("cache", "reader"))
            # Of Cy, Tom's cache holds the clear status file and nothing else.
            self.assertEqual(sorted(rel for rel in cache if rel.startswith("people/%s/" % cy.person)),
                             ["people/%s/status.json" % cy.person])
            strings = set(e["objective"] for e in shared_episodes(cy)) - set(
                e["objective"] for user in (ann, bo) for e in shared_episodes(user))
            assert_absent(self, strings | set(e["id"] for e in shared_episodes(cy)), cache, "Tom's cache")
            ring = ring_of(tom)
            for rel, data in self.remote_tree().items():
                if rel.startswith("people/") and rel.endswith(".age"):
                    try:
                        ring.decrypt(data)
                        opened = True
                    except UserError:
                        opened = False
                    self.assertEqual(opened, not rel.startswith("people/%s/" % cy.person), rel)
            code, _, err = cli(tom, "memory", "list")
            self.assertEqual(code, 1)
            self.assertIn("cannot open", err)
            # Tom holds `platform` and nothing else: he cannot give anyone, himself included, `all`.
            code, _, err = cli(tom, "readers", "add", "--name", tom.name, "--email", tom.email, "--key", key,
                               "--scope", "all")
            self.assertEqual(code, 1)
            self.assertIn("only a current reader of `all` can grant it", err)

            # The manager still reads everyone, and nothing was lost on the way.
            groups, _ = self.by_person()
            self.assertEqual(dict((p, g["episodes"]) for p, g in groups.items()),
                             dict((u.person, self.ok_count(u)) for u in self.engineers))
        finally:
            # Leave the vault as the other tests expect it: one reader, everyone published to the current keys.
            run(rae, "readers", "remove", "--email", tom.email)
            self.republish_everyone()
        states = dict((p["person"], p["state"]) for p in run(tom, "sync")["people"])
        self.assertEqual([states[u.person] for u in self.engineers], ["unreadable"] * 3)
        # No longer a reader, still on the roster, nothing published: Tom is now missing. The manager is not.
        self.assertEqual((states[tom.person], states[rae.person], states[self.dee.person]),
                         ("missing", "reader", "missing"))

    def test_publish_and_sync_are_idempotent(self):
        heads = [self.head()]
        for user in self.engineers:
            result = run(user, "share", "publish", "--yes")
            self.assertEqual((result["committed"], result["written"], result["removed"], result["files_written"]),
                             (False, [], [], 0), user.slug)
            heads.append(self.head())
        self.assertEqual(len(set(heads)), 1)
        # Rebuilding everything downstream of the collected threads from unchanged data changes nothing either.
        before = tree(self.ann.path("local", "shared"))
        built = run(self.ann, "episodes", "build", "--since", "30d")
        self.assertEqual(built["episodes"], self.local["ann"]["episodes"]["episodes"])
        for period in built["periods"]:
            run(self.ann, "summary", "build", "--period", period)
        run(self.ann, "share", "build")
        self.assertEqual(run(self.ann, "validate")["findings"], [])
        self.assertEqual(tree(self.ann.path("local", "shared")), before)
        self.assertFalse(run(self.ann, "share", "publish", "--yes")["committed"])
        self.assertEqual(self.head(), heads[0])

        def cache():
            index = run(self.rae, "sync")
            files = tree(self.rae.path("cache", "reader"))
            stored = json.loads(files.pop("index.json").decode("utf-8"))
            self.assertEqual(stored["synced_at"], index["synced_at"])
            stored.pop("synced_at")
            return files, stored

        first, second = cache(), cache()
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])
        self.assertTrue([rel for rel in first[0] if "/episodes/" in rel])
        self.assertEqual(self.head(), heads[0])



@needs_git
@needs_age
class SecondManagerTest(unittest.TestCase):
    """The same team, some weeks in: the engineers have published more than once and the manager has
    saved a report, a fact and a trend. Then a second manager is added."""

    setUpClass = classmethod(lambda cls: TeamGitVaultTest.setUpClass.__func__(cls))
    tearDownClass = classmethod(lambda cls: TeamGitVaultTest.tearDownClass.__func__(cls))
    _story = classmethod(lambda cls: TeamGitVaultTest._story.__func__(cls))
    head = TeamGitVaultTest.head
    remote_tree = TeamGitVaultTest.remote_tree

    def people_files(self, commit="main"):
        names = remote_git(self.remote, "ls-tree", "-r", "--name-only", commit).split()
        return dict((name, subprocess.run(["git", "--git-dir", self.remote, "show", "%s:%s" % (commit, name)],
                                          stdout=subprocess.PIPE, check=True).stdout)
                    for name in names if name.startswith("people/") and name.endswith(".age"))

    def test_a_second_manager_syncs_at_once_with_the_full_history(self):
        rae, ann, bo, cy = self.rae, self.ann, self.bo, self.cy
        first_round = self.head()

        # Time passes. The vault's owner allows project names and Ann turns hers on: a second publish
        # that changes her files. Rae saves a report from what she has read, and a fact and a trend.
        run(rae, "vault", "policy", "--share-projects", "on")
        run(ann, "config", "set", "--share-projects", "on")
        run(ann, "share", "build")
        self.assertTrue(run(ann, "share", "publish", "--yes")["committed"])
        run(rae, "sync")
        inputs = run(rae, "report", "inputs", "--since", "30d")
        draft = rae.path("local", "reports", "draft")
        os.makedirs(draft)
        report = {"schema_version": 1, "title": "Team report", "focus": "", "period_start": inputs["period"]["start"],
                  "period_end": inputs["period"]["end"], "people": inputs["coverage"]["published"],
                  "coverage": dict((k, inputs["coverage"][k]) for k in ("published", "missing", "unreadable",
                                                                        "readers")),
                  "totals": inputs["totals"], "sections": {"covered": "Three of four people published."}}
        with open(os.path.join(draft, "report.json"), "w", encoding="utf-8") as handle:
            json.dump(report, handle)
        with open(os.path.join(draft, "report.md"), "w", encoding="utf-8") as handle:
            handle.write("# Team report\n\nWritten before the second manager arrived.\n")
        saved = run(rae, "report", "save", "--dir", draft)
        run(rae, "memory", "add", "--subject-type", "team", "--subject", "platform", "--fact", "Ships on Thursdays.")
        run(rae, "trends", "add", "--title", "More test runs", "--description", "Up month over month.",
            "--category", "habits", "--confidence", "0.6", "--period-start", "2026-10-01T00:00:00Z",
            "--period-end", "2026-11-30T23:59:59Z")
        hers = run(rae, "sync")
        theirs = run(rae, "query", "usage", "--by", "person")

        # Mia, the second manager, makes a key and joins. Rae adds her: one command, one commit.
        mia = User(self.root, "mia", "mia.wu@example.com", "Mia Wu", role="manager")
        run(mia, "config", "set", "--email", mia.email, "--name", mia.name, "--role", mia.role)
        key = run(mia, "readers", "keygen")["public_key"]
        run(mia, "vault", "join", *self.git)
        self.assertEqual(run(mia, "sync")["counts"]["unreadable"], 3)
        before_files, before = self.people_files(), self.head()
        added = run(rae, "readers", "add", "--name", mia.name, "--email", mia.email, "--key", key, "--scope", "all")
        self.assertEqual((added["granted"], added["created"]), (["all"], []))
        self.assertEqual(remote_git(self.remote, "rev-list", "--count", "%s..main" % before).strip(), "1")
        changed = sorted(remote_git(self.remote, "show", "--name-only", "--format=", "main").split())
        self.assertEqual([name for name in changed if not name.startswith(".agentscan/audit/")],
                         ["keys/all/1/holders.json", "keys/all/1/%s.age" % mia.person, "readers.json"])
        self.assertEqual(self.people_files(), before_files)             # no engineer's file was touched

        # She syncs immediately. No engineer has run anything since she was added.
        synced = run(mia, "sync")
        self.assertEqual((synced["counts"]["published"], synced["counts"]["unreadable"]), (3, 0))
        self.assertEqual(synced["shared"], hers["shared"])
        self.assertEqual(synced["shared"]["reports"], [saved["id"]])
        mine = run(mia, "query", "usage", "--by", "person")
        self.assertEqual(mine["groups"], theirs["groups"])
        self.assertEqual(mine["totals"], theirs["totals"])
        self.assertEqual(mine["scope"]["published"], [u.person for u in (ann, bo, cy)])
        self.assertIn("Written before the second manager arrived.", run(mia, "report", "show", saved["id"])["markdown"])
        self.assertEqual([f["fact"] for f in run(mia, "memory", "list")["facts"]], ["Ships on Thursdays."])
        self.assertEqual([t["title"] for t in run(mia, "trends", "list")["trends"]], ["More test runs"])
        # The full history: every version of every file anyone ever published opens with what she holds.
        ring = ring_of(mia)
        versions = 0
        for commit in (first_round, before, "main"):
            for name, data in self.people_files(commit).items():
                self.assertTrue(ring.decrypt(data), (commit, name))
                versions += 1
        self.assertGreater(versions, 30)
        self.assertNotEqual(self.people_files(first_round), self.people_files())     # Ann's files did change

        # The engineers find out at their next publish or session, and are stopped by nothing.
        for user in (ann, bo, cy):
            result = run(user, "share", "publish", "--yes")
            self.assertEqual((result["committed"], result["reencrypted_all"]), (False, False), user.slug)
            self.assertEqual([(e["kind"], e["email"]) for e in result["reader_changes"]], [("added", mia.email)])
            self.assertEqual([r["email"] for r in result["readers"]], [mia.email, rae.email])
            code, out, _err = cli(user, "auto", "notice")
            self.assertIn("%s <%s> was added as a reader (all)" % (mia.name, mia.email), out)
            self.assertEqual(cli(user, "auto", "notice"), (0, "", ""))
        # She can add the next reader herself, and write where Rae writes.
        run(mia, "memory", "add", "--subject-type", "org", "--fact", "Second manager was here.")
        self.assertEqual(len(run(rae, "memory", "list")["facts"]), 2)

        # Later she moves on. Rae removes her: the key rotates, people keep publishing and are told.
        # Nothing already there is re-encrypted; it stays on generation 1, which Rae still holds.
        kept = ring_of(mia)                                             # what Mia could keep: generation 1
        self.assertEqual(kept.held(), [{"scope": "all", "generation": 1}])
        removed = run(rae, "readers", "remove", "--email", mia.email)
        self.assertEqual([(r["scope"], r["generation"]) for r in removed["rotated"]], [("all", 2)])
        for user in (ann, bo, cy):
            result = run(user, "share", "publish", "--yes")
            self.assertEqual((result["committed"], result["reencrypted_all"]), (False, False), user.slug)
            self.assertEqual([e["kind"] for e in result["reader_changes"]], ["rotated", "removed"])
            self.assertEqual(result["reader_changes"][0]["signature"], "verified")
            told = cli(user, "auto", "notice")[1]
            self.assertIn("rotated from generation 1 to 2 by %s <%s>" % (rae.name, rae.email), told)
            self.assertIn("verified: signed by the previous key", told)
        # The vault says which key signed which: generation 2 carries a signature made with generation 1.
        listed = json.loads(remote_git(self.remote, "show", "main:keys/scopes.json"))["scopes"]
        self.assertEqual([(e["generation"], (e["endorsement"] or {}).get("generation")) for e in listed],
                         [(1, None), (2, 1)])
        self.assertEqual(run(mia, "sync")["counts"]["unreadable"], 3)
        # What Ann publishes next goes to generation 2: the key Mia kept does not open it, Rae's does.
        run(ann, "config", "set", "--share-projects", "off")
        run(ann, "share", "build")
        result = run(ann, "share", "publish", "--yes")
        self.assertEqual((result["committed"], result["reencrypted_all"]), (True, False))
        self.assertTrue(result["written"])
        files, raes = self.people_files(), ring_of(rae)
        for name in result["written"]:
            with self.assertRaises(agecrypt.CryptError):
                kept.decrypt(files[name])
            self.assertTrue(raes.decrypt(files[name]), name)
        after = run(rae, "sync")
        self.assertEqual((after["counts"]["published"], after["counts"]["unreadable"]), (3, 0))
        self.assertEqual(after["shared"]["reports"], [saved["id"]])     # written under generation 1, still hers
        self.assertTrue(run(rae, "doctor")["ok"])


if __name__ == "__main__":
    unittest.main()
