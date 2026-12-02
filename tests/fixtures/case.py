"""Test base for anything that needs collected threads: a fake HOME full of synthetic stores."""

import glob
import json
import os

from tests.helpers import TempHomeCase
from tests.fixtures.make_fixtures import build

from collect import run as collector  # noqa: E402  (tests.helpers puts scripts/ on the path)

import paths  # noqa: E402


class FixtureHomeCase(TempHomeCase):
    """HOME holds the synthetic stores; AGENTSCAN_HOME is empty until a test collects."""

    def setUp(self):
        super().setUp()
        build(self.fake_home)

    def collect(self, days=30, sources=None):
        return collector.collect(days, sources)

    def thread_files(self):
        return sorted(glob.glob(os.path.join(paths.threads_dir(), "*", "*.json")))

    def threads(self):
        out = []
        for path in self.thread_files():
            with open(path, encoding="utf-8") as f:
                out.append(json.load(f))
        return out

    def thread(self, source, native_id):
        found = [t for t in self.threads() if t["source"] == source and t["id"] == native_id]
        self.assertEqual(len(found), 1, "expected exactly one %s thread with id %s" % (source, native_id))
        return found[0]

    def data_tree_text(self):
        """Every file under the data root, as (path, text) pairs."""
        out = []
        for dirpath, _dirs, files in os.walk(self.data):
            for name in files:
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8", errors="replace") as f:
                    out.append((path, f.read()))
        return out

    def assert_absent_from_data(self, needle):
        for path, text in self.data_tree_text():
            self.assertNotIn(needle, text, "%r found in %s" % (needle, os.path.relpath(path, self.data)))

    def coverage(self):
        with open(paths.coverage_file(), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
