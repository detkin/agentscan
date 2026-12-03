"""The data contract, as tests: the three layers (system, local, vault) never overlap.

- Nothing the code writes under the data root can land inside this repository.
- `scripts/paths.py` is the only module that builds a path under the data root.
- `scripts/apppaths.py` is the only module that builds a path of the installed app, and the two
  modules know nothing of each other.
- `scripts/vault/layout.py` is the only module that builds a vault-relative path.
- Every schema is strict at every object level, apart from the few fields the spec leaves free-form.

The source checks read the scripts as syntax trees, so a comment or a docstring cannot trip them and
a new module is covered without being listed here.
"""

import ast
import inspect
import json
import os
import re
import tempfile
import unittest

from tests.helpers import ROOT, SCRIPTS, TempHomeCase

import paths  # noqa: E402  (tests.helpers puts scripts/ on the path)
import schema  # noqa: E402
from errors import UserError  # noqa: E402
from vault import layout, open_vault  # noqa: E402

PATHS_MODULE = "paths.py"
APP_MODULE = "apppaths.py"
LAYOUT_MODULE = "vault/layout.py"

# What lives at the top of each layer (DATA_CONTRACT.md).
LOCAL_TOP = ("config.json", "keys", "local", "cache")
VAULT_TOP = (layout.MANIFEST, layout.READERS, layout.KEYS_DIR, layout.PEOPLE_DIR, layout.REPORTS_DIR, "memory",
             layout.TRENDS_DIR, ".agentscan")

# Object levels a schema may leave open, as (schema name, path). docs/SPEC.md names each one.
FREE_FORM = {("report", "$.sections"), ("report", "$.totals"), ("trend", "$.supporting_data"), ("audit", "$.data")}
# Maps from a free key (a work kind, a signal name, a tool name) to a typed value. Not free-form:
# every value is checked, and the privacy gate scans the keys.
TYPED_MAPS = {("episode", "$.work_mix"), ("episode", "$.signals"), ("summary", "$.work_mix"),
              ("inventory", "$.skills"), ("inventory", "$.commands"), ("inventory", "$.mcp_servers")}

_DATA_ROOT_NAME = re.compile(r"(^|[/\\])\.agentscan([/\\]|$)")
# Names that only an app-install path is built from: the record, the environment variables that move the app,
# the data and bin folders in the home folder, the shared skills folder, a shell profile.
_APP_NAME = re.compile(r"install\.json|AGENTSCAN_APP|XDG_DATA_HOME|(^|[/\\])\.local([/\\]|$)|(^|[/\\])\.agents$"
                       r"|^\.(zshrc|bashrc|bash_profile|profile)$|config\.fish")
_VAULT_PATH = re.compile(r"(^|/)(people|reports|memory|trends)/")
_SLASH_FORMAT = re.compile(r"(%s|%d|\{[^}]*\})/|/(%s|%d|\{[^}]*\})")


def script_files():
    found = []
    for folder, dirs, names in os.walk(SCRIPTS):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                found.append((os.path.relpath(path, SCRIPTS).replace(os.sep, "/"), path))
    return found


def parse(path):
    with open(path, encoding="utf-8") as handle:
        return ast.parse(handle.read(), filename=path)


def dotted(node):
    """`os.path.join` for the matching Attribute chain, else ""."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def strings(tree):
    """(line, text) of every string constant that is not a docstring."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value


def calls(tree, names):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and dotted(node.func) in names:
            yield node


def mentions(node, text):
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and text in n.value for n in ast.walk(node))


def is_paths_call(node):
    """A call to a paths.py function that returns a path."""
    name = dotted(node.func) if isinstance(node, ast.Call) else ""
    return name.startswith("paths.") and name not in ("paths.person_slug", "paths.inside")


def is_apppaths_call(node):
    """A call to an apppaths.py function that returns a path."""
    name = dotted(node.func) if isinstance(node, ast.Call) else ""
    return name.startswith("apppaths.") and name not in ("apppaths.plugin_cache", "apppaths.unstable_reason",
                                                        "apppaths.shell_name", "apppaths.agents", "apppaths.profile")


def imported_modules(tree):
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= set(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def imports_layout(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "vault" and any(a.name == "layout" for a in node.names):
            return True
        if isinstance(node, ast.Import) and any(a.name == "vault.layout" for a in node.names):
            return True
    return False


# ---------------------------------------------------------------- the data root and the repository

class DataRootTest(TempHomeCase):
    def sample_paths(self):
        """Every path `paths.py` can produce, called with stand-in arguments."""
        samples = {"period": "2026-11", "source": "claude-code", "thread": "0123456789abcdef", "number": 7}
        found = {}
        for name, fn in sorted(inspect.getmembers(paths, inspect.isfunction)):
            if name.startswith("_") or name in ("home", "inside", "person_slug") or fn.__module__ != "paths":
                continue
            spec = inspect.getfullargspec(fn)
            args = [samples[arg] for arg in spec.args]
            found[name] = fn(*args)
            if spec.varargs:
                found[name + "(*parts)"] = fn(*(args + ["a", "b.json"]))
        return found

    def test_every_local_path_is_inside_the_data_root_and_outside_the_repository(self):
        found = self.sample_paths()
        self.assertGreater(len(found), 20)
        for name, path in found.items():
            self.assertTrue(os.path.isabs(path), name)
            self.assertTrue(paths.inside(path, self.data), "%s -> %s" % (name, path))
            self.assertFalse(paths.inside(path, ROOT), "%s -> %s" % (name, path))
        self.assertEqual(paths.home(), self.data)
        # The four top-level names of the local layer, and nothing else.
        tops = set(os.path.relpath(path, self.data).split(os.sep)[0] for path in found.values())
        self.assertEqual(tops, set(LOCAL_TOP))

    def test_the_default_app_directory_and_the_data_root_never_contain_each_other(self):
        import apppaths  # noqa: PLC0415
        del os.environ["AGENTSCAN_HOME"]
        data, app = paths.home(), apppaths.default_app()
        for path in (app, apppaths.default_state_file(), apppaths.launcher(), apppaths.shared_skills_dir()):
            self.assertTrue(paths.inside(path, self.fake_home), path)
            self.assertFalse(paths.inside(path, data), path)
        self.assertFalse(paths.inside(data, app))
        self.assertFalse(paths.inside(apppaths.default_state_file(), app))      # beside the app, not in it
        for row in apppaths.agents():
            for folder in row["detect"] + ([row["own"]] if row["own"] else []):
                self.assertFalse(paths.inside(folder, data), folder)
                self.assertFalse(paths.inside(folder, app), folder)

    def test_the_default_data_root_is_under_the_users_home(self):
        del os.environ["AGENTSCAN_HOME"]
        self.assertEqual(paths.home(), os.path.join(self.fake_home, ".agentscan"))
        os.environ["AGENTSCAN_HOME"] = "~/elsewhere"
        self.assertEqual(paths.home(), os.path.join(self.fake_home, "elsewhere"))

    def test_a_data_root_inside_the_repository_is_refused_before_anything_is_written(self):
        inside = os.path.join(ROOT, "tests", "never-created-data-root")
        relative = os.path.relpath(inside, os.getcwd())
        link = os.path.join(self.tmp, "link-into-repo")
        os.symlink(os.path.join(ROOT, "tests"), link)
        for value in (inside, relative, ROOT, os.path.join(link, "never-created-data-root")):
            os.environ["AGENTSCAN_HOME"] = value
            with self.assertRaises(UserError):
                paths.home()
            with self.assertRaises(UserError):
                paths.config_file()
            for argv in (["config", "show"], ["config", "set", "--email", "ann.lee@example.com", "--name", "Ann"],
                         ["collect", "--days", "1"], ["batches"], ["doctor"]):
                code, out, err = self.cli(*argv)
                self.assertIn("inside the agentscan repository", err + out, argv)
                self.assertEqual(code, 1, argv)
        self.assertFalse(os.path.exists(inside))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "config.json")))

    def test_the_repository_holds_nothing_named_like_the_local_or_vault_layer(self):
        tops = set(os.listdir(ROOT))
        self.assertEqual(sorted(tops & set(LOCAL_TOP)), [])
        self.assertEqual(sorted(tops & set(VAULT_TOP)), [])
        # The first path segment of every vault path layout.py can build is on the VAULT_TOP list.
        built = [layout.status("p"), layout.coverage("p", "2026-11"), layout.episodes("p", "2026-11"),
                 layout.summary("p", "2026-11"), layout.inventory("p"), layout.report_json("r"), layout.report_md("r"),
                 layout.report_team_md("r"), layout.facts(), layout.trends("2026-11"), layout.audit("2026-11"),
                 layout.MANIFEST, layout.READERS, layout.SCOPES, layout.scope_key("all", 1, "p"),
                 layout.scope_all_key("platform", 1), layout.scope_holders("all", 1)]
        self.assertEqual(sorted(set(rel.split("/")[0] for rel in built)), sorted(VAULT_TOP))

    def test_a_path_vault_inside_the_repository_is_refused(self):
        self.cli("config", "set", "--email", "ann.lee@example.com", "--name", "Ann Lee")
        inside = os.path.join(ROOT, "tests", "never-created-vault")
        with self.assertRaises(UserError):
            open_vault({}, {"type": "path", "url": inside})
        for sub in ("init", "join"):
            code, out, err = self.cli("vault", sub, "--type", "path", "--url", inside, "--org", "Example Org"
                                      ) if sub == "init" else self.cli("vault", sub, "--type", "path", "--url", inside)
            self.assertEqual((code, out), (1, ""), sub)
            self.assertIn("inside the agentscan repository", err)
        self.assertFalse(os.path.exists(inside))
        self.assertEqual(json.loads(self.cli("config", "show", "--json")[1])["vault"], {})

    def test_a_git_vault_clone_and_the_reader_cache_live_under_the_cache_folder(self):
        vault = open_vault({}, {"type": "git", "url": "https://example.com/team/vault.git"})
        self.assertTrue(paths.inside(vault.root, paths.cache()))
        self.assertTrue(paths.inside(vault.lock_path, paths.cache()))
        for path in (paths.reader_cache(), paths.reader_cache_building(), paths.reader_index_file(),
                     paths.seen_readers_file()):
            self.assertTrue(paths.inside(path, paths.cache()), path)
        self.assertTrue(paths.inside(paths.shared_dir(), paths.local()))
        self.assertTrue(paths.inside(paths.publish_state_file(), paths.local()))


# ---------------------------------------------------------------- who may build which path

class SourceLayerTest(unittest.TestCase):
    """Static checks over scripts/. Each lists every offending line so a failure says what to move."""

    @classmethod
    def setUpClass(cls):
        cls.trees = dict((rel, parse(path)) for rel, path in script_files())

    def offenders(self, check, skip=()):
        found = []
        for rel, tree in sorted(self.trees.items()):
            if rel not in skip:
                found += ["scripts/%s:%d: %s" % (rel, line, what) for line, what in check(tree)]
        return found

    def test_the_scan_sees_the_scripts(self):
        self.assertIn(PATHS_MODULE, self.trees)
        self.assertIn(LAYOUT_MODULE, self.trees)
        self.assertGreater(len(self.trees), 40)

    def test_only_paths_py_names_the_data_root(self):
        def check(tree):
            for line, text in strings(tree):
                if _DATA_ROOT_NAME.search(text):
                    yield line, "names the data root folder: %r" % text
            for call in calls(tree, ("os.path.join", "os.path.expanduser", "os.path.abspath", "os.path.realpath")):
                if mentions(call, "AGENTSCAN_HOME") or any(
                        dotted(n.func if isinstance(n, ast.Call) else n) in ("paths.home", "paths._p")
                        for n in ast.walk(call) if isinstance(n, (ast.Call, ast.Attribute))):
                    yield call.lineno, "builds a path from the data root; add a function to paths.py"

        # layout.py names `.agentscan/audit`, a folder inside a vault and nothing to do with the data root.
        self.assertEqual(self.offenders(check, skip=(PATHS_MODULE, LAYOUT_MODULE)), [])
        audit = [text for _line, text in strings(self.trees[LAYOUT_MODULE]) if _DATA_ROOT_NAME.search(text)]
        self.assertEqual(audit, [layout.AUDIT_DIR])

    def test_only_paths_py_joins_onto_a_data_root_path(self):
        def check(tree):
            for call in calls(tree, ("os.path.join", "os.path.dirname")):
                if any(is_paths_call(arg) for arg in call.args):
                    yield call.lineno, "%s(paths.…): add a function to paths.py" % dotted(call.func)
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (
                        is_paths_call(node.left) or is_paths_call(node.right)):
                    yield node.lineno, "appends to a paths.… result: add a function to paths.py"

        self.assertEqual(self.offenders(check, skip=(PATHS_MODULE,)), [])

    def test_only_apppaths_py_builds_an_app_install_path(self):
        def check(tree):
            for line, text in strings(tree):
                if _APP_NAME.search(text):
                    yield line, "names a part of an app-install path: %r; add a function to apppaths.py" % text
            for call in calls(tree, ("os.path.join", "os.path.dirname")):
                if any(is_apppaths_call(arg) for arg in call.args):
                    yield call.lineno, "%s(apppaths.…): add a function to apppaths.py" % dotted(call.func)
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (
                        is_apppaths_call(node.left) or is_apppaths_call(node.right)):
                    yield node.lineno, "appends to an apppaths.… result: add a function to apppaths.py"

        self.assertIn(APP_MODULE, self.trees)
        # The collector reads other tools' session stores, which live under some of the same folders.
        collector = tuple(rel for rel in self.trees if rel.startswith("collect/"))
        self.assertEqual(self.offenders(check, skip=(APP_MODULE,) + collector), [])
        # The check sees what it should: apppaths.py itself is full of such names.
        self.assertGreater(len(list(check(self.trees[APP_MODULE]))), 5)

    def test_the_app_and_the_data_root_are_built_by_modules_that_do_not_know_each_other(self):
        self.assertNotIn("apppaths", imported_modules(self.trees[PATHS_MODULE]))
        self.assertNotIn("paths", imported_modules(self.trees[APP_MODULE]))
        self.assertEqual([text for _line, text in strings(self.trees[APP_MODULE]) if _DATA_ROOT_NAME.search(text)], [])
        self.assertEqual([text for _line, text in strings(self.trees[PATHS_MODULE]) if _APP_NAME.search(text)], [])

    def test_paths_py_itself_reads_the_environment_in_one_place(self):
        tree = self.trees[PATHS_MODULE]
        readers = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                   and mentions(node, "AGENTSCAN_HOME")]
        self.assertEqual(readers, ["home"])

    def test_only_layout_py_spells_a_vault_path(self):
        def check(tree):
            for line, text in strings(tree):
                if _VAULT_PATH.search(text):
                    yield line, "spells a vault path: %r" % text

        self.assertEqual(self.offenders(check, skip=(LAYOUT_MODULE,)), [])

    def test_modules_that_use_the_layout_do_no_path_arithmetic_of_their_own(self):
        def check(tree):
            if not imports_layout(tree):
                return
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                    for side in (node.left, node.right):
                        if isinstance(side, ast.Constant) and side.value == "/":
                            yield node.lineno, 'joins with "/": use layout.join or a layout function'
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join" \
                        and isinstance(node.func.value, ast.Constant) and node.func.value.value == "/":
                    yield node.lineno, '"/".join: use layout.join or a layout function'
            for line, text in strings(tree):
                if _SLASH_FORMAT.search(text) and not text.startswith("http"):
                    yield line, "formats a path: %r; use layout.join or a layout function" % text

        self.assertEqual(self.offenders(check, skip=(LAYOUT_MODULE,)), [])

    def test_the_directory_names_are_defined_once(self):
        # The four shared folders of a vault are named in layout.py; a second definition elsewhere
        # (a module-level constant with the same value) would be a second source of truth.
        def check(tree):
            for node in tree.body:
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value in (
                        layout.PEOPLE_DIR, layout.REPORTS_DIR, layout.TRENDS_DIR, "memory", layout.AUDIT_DIR):
                    yield node.lineno, "redefines a vault folder name: %r" % node.value.value

        self.assertEqual(self.offenders(check, skip=(LAYOUT_MODULE,)), [])


# ---------------------------------------------------------------- schemas

def object_levels(node, path="$"):
    """(path, schema node) for every object level of a schema, at any depth."""
    if not isinstance(node, dict):
        return
    types = node.get("type")
    types = types if isinstance(types, list) else [types]
    if "object" in types or "properties" in node:
        yield path, node
    for key, child in sorted((node.get("properties") or {}).items()):
        for found in object_levels(child, "%s.%s" % (path, key)):
            yield found
    if isinstance(node.get("items"), dict):
        for found in object_levels(node["items"], path + "[]"):
            yield found
    if isinstance(node.get("additionalProperties"), dict):
        for found in object_levels(node["additionalProperties"], path + ".*"):
            yield found


class SchemaStrictnessTest(unittest.TestCase):
    def levels(self):
        for name in schema.names():
            for path, node in object_levels(schema.load(name)):
                yield name, path, node

    def test_every_object_level_is_strict_typed_or_on_the_free_form_list(self):
        self.assertEqual(schema.names(), ["audit", "coverage", "episode", "fact", "holders", "inventory", "manifest",
                                          "readers", "report", "scopes", "status", "summary", "trend"])
        free, typed, strict = set(), set(), 0
        for name, path, node in self.levels():
            extra = node.get("additionalProperties", True)
            if extra is False:
                self.assertIn("properties", node, "%s %s is closed and declares no properties" % (name, path))
                strict += 1
            elif isinstance(extra, dict):
                self.assertNotIn("properties", node, "%s %s mixes named and free keys" % (name, path))
                self.assertIn(extra.get("type"), ("integer", "number", "string", "boolean", "array"), (name, path))
                if extra.get("type") == "array":
                    self.assertIn(extra["items"].get("type"), ("integer", "number", "string"), (name, path))
                typed.add((name, path))
            else:
                free.add((name, path))
        self.assertEqual(free, FREE_FORM)
        self.assertEqual(typed, TYPED_MAPS)
        self.assertGreater(strict, 25)

    def test_the_top_level_of_every_schema_is_closed_and_lists_what_it_requires(self):
        for name in schema.names():
            top = schema.load(name)
            self.assertIs(top.get("additionalProperties"), False, name)
            self.assertEqual(top.get("type"), "object", name)
            # Every declared property is required: a record cannot quietly lack a field.
            self.assertEqual(sorted(top.get("required") or []), sorted(top["properties"]), name)

    def test_a_stray_key_is_rejected_at_every_closed_level(self):
        from tests.vault_support import EXAMPLES  # noqa: PLC0415
        for name in schema.names():
            self.assertEqual(schema.validate(EXAMPLES[name], schema.load(name)), [], name)

            def poke(value, node, path="$"):
                """Yield a copy of `value` with one stray key added, once per closed object level."""
                if isinstance(value, dict) and node.get("additionalProperties") is False:
                    yield path, dict(value, stray_key=1)
                if isinstance(value, dict):
                    for key, child in (node.get("properties") or {}).items():
                        if key in value:
                            for where, changed in poke(value[key], child, "%s.%s" % (path, key)):
                                yield where, dict(value, **{key: changed})
                if isinstance(value, list) and value and isinstance(node.get("items"), dict):
                    for where, changed in poke(value[0], node["items"], path + "[0]"):
                        yield where, [changed] + value[1:]

            poked = list(poke(EXAMPLES[name], schema.load(name)))
            self.assertTrue(poked, name)
            for where, record in poked:
                errors = schema.validate(record, schema.load(name))
                self.assertTrue(any("stray_key" in e for e in errors), "%s accepts a stray key at %s" % (name, where))

    def test_the_free_form_fields_really_are_open_and_everything_else_is_not(self):
        from tests.vault_support import EXAMPLES  # noqa: PLC0415
        for name, path in sorted(FREE_FORM):
            key = path[2:]
            record = dict(EXAMPLES[name], **{key: {"anything": {"nested": [1, "two"]}}})
            self.assertEqual(schema.validate(record, schema.load(name)), [], (name, path))
        # report.coverage is not free-form: three required lists of people, the optional `readers`
        # list, and nothing else.
        report = dict(EXAMPLES["report"], coverage=dict(EXAMPLES["report"]["coverage"], gaps=[]))
        self.assertTrue(schema.validate(report, schema.load("report")))
        report = dict(EXAMPLES["report"], coverage=dict(EXAMPLES["report"]["coverage"], readers=["rae-example-com"]))
        self.assertEqual(schema.validate(report, schema.load("report")), [])
        self.assertNotIn("readers", EXAMPLES["report"]["coverage"])      # absent stays valid (older reports)
        self.assertEqual(schema.validate(EXAMPLES["report"], schema.load("report")), [])


class TempDirSanityTest(unittest.TestCase):
    def test_the_test_scratch_space_is_outside_the_repository(self):
        # Every test builds its data roots and vaults under the system temp folder. If that folder
        # were inside the checkout, the suite itself would write user-shaped data into the repo.
        self.assertFalse(paths.inside(tempfile.gettempdir(), ROOT))


if __name__ == "__main__":
    unittest.main()
