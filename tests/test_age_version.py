import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from tests import helpers  # noqa: F401  (puts scripts/ on the path)

import agecrypt
import install
from tests.helpers import TempHomeCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fake_age(folder, version):
    """An `age` and `age-keygen` on PATH that only answer --version."""
    for name in ("age", "age-keygen"):
        path = os.path.join(folder, name)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\necho '%s'\n" % version)
        os.chmod(path, 0o755)


class VersionTest(unittest.TestCase):
    def setUp(self):
        agecrypt._CHECKED.clear()
        self.addCleanup(agecrypt._CHECKED.clear)

    def test_versions_are_read_with_or_without_a_v(self):
        self.assertEqual(agecrypt.parse_version("v1.4.0"), (1, 4, 0))
        self.assertEqual(agecrypt.parse_version("1.1.1"), (1, 1, 1))
        self.assertIsNone(agecrypt.parse_version("(devel)"))
        self.assertTrue(agecrypt.too_old((1, 2, 9)))
        self.assertFalse(agecrypt.too_old((1, 3, 0)))
        self.assertFalse(agecrypt.too_old(None))       # a build that does not say is given the benefit

    def test_an_old_age_is_refused_before_it_runs_with_a_way_out(self):
        with mock.patch.object(agecrypt, "version", return_value=(1, 1, 1)):
            with self.assertRaises(agecrypt.CryptError) as caught:
                agecrypt.encrypt(b"x", ["age1" + "q" * 58])
        self.assertIn("age 1.1.1 is too old", str(caught.exception))
        self.assertIn(agecrypt.RELEASES, str(caught.exception))
        with mock.patch.object(agecrypt, "version", return_value=(1, 1, 1)):
            row = [r for r in install.optional_binaries() if r["binary"] == "age"][0]
        if row["found"]:
            self.assertIn("too old", row["problem"])

    def test_the_installer_says_when_age_is_too_old(self):
        with open(os.path.join(ROOT, "install.sh")) as handle:
            body = handle.read()
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "lib.sh")
            with open(lib, "w") as handle:
                handle.write(body[:body.rindex("\nmain ")])       # the functions, without running main
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            for version, said in (("1.1.1", "OLD"), ("v1.2.1", "OLD"), ("v1.3.0", "FINE"), ("v1.4.0", "FINE")):
                fake_age(tmp, version)
                out = subprocess.run(["sh", "-c", ". '%s'; age_too_old && echo OLD || echo FINE" % lib],
                                     env=env, capture_output=True, text=True).stdout.strip()
                self.assertEqual(out, said, version)


class DoctorTest(TempHomeCase):
    def test_doctor_fails_an_age_that_is_too_old(self):
        agecrypt._CHECKED.clear()
        self.addCleanup(agecrypt._CHECKED.clear)
        with mock.patch.object(agecrypt, "version", return_value=(1, 1, 1)):
            code, out, _ = self.cli("doctor", "--json")
        checks = dict((c["check"], c) for c in json.loads(out)["checks"])
        if "age-version" in checks:            # only when age is installed here
            self.assertEqual(checks["age-version"]["status"], "fail")
            self.assertIn("too old", checks["age-version"]["detail"])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
