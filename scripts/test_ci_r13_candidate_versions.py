"""Offline tests of version-check logic only; not Windows/runtime proof."""
import json
import tempfile
import unittest
from pathlib import Path

import ci_r13_candidate_versions as v


ROOT = Path(__file__).resolve().parent
OLD = ROOT / "r02-desktop-proven-versions.json"
NEW = ROOT / "r13-candidate-versions.json"


class CandidateVersionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expected = v.expected_versions(OLD, NEW)
        cls.fixture = list(cls.expected.items()) + [("pip", v.BOOTSTRAP_PIP)]

    def test_exact_fixture(self):
        self.assertEqual(v.compare_inventory(self.expected, self.fixture), 187)

    def test_duplicates(self):
        with self.assertRaisesRegex(v.CheckFailed, "DUPLICATE_INSTALLED_PACKAGE"):
            v.compare_inventory(self.expected, self.fixture + [("Google_Auth", "2.49.0")])

    def test_missing_and_extra(self):
        for bad in (self.fixture[1:], self.fixture + [("unlisted-example", "1.0")]):
            with self.assertRaisesRegex(v.CheckFailed, "INSTALLED_PACKAGE_SET_MISMATCH"):
                v.compare_inventory(self.expected, bad)

    def test_changed_version(self):
        bad = [(k, "2.49.0.dev0" if k == "google-auth" else val) for k, val in self.fixture]
        with self.assertRaisesRegex(v.CheckFailed, "INSTALLED_VERSION_MISMATCH"):
            v.compare_inventory(self.expected, bad)

    def test_bootstrap_pip(self):
        for bad in (self.fixture[:-1], self.fixture[:-1] + [("pip", "0.0.0")]):
            with self.assertRaisesRegex(v.CheckFailed, "BOOTSTRAP_PIP_MISMATCH"):
                v.compare_inventory(self.expected, bad)

    def test_graph_modified(self):
        with tempfile.TemporaryDirectory() as td:
            modified = Path(td) / "graph.json"
            modified.write_bytes(NEW.read_bytes() + b"\n")
            with self.assertRaisesRegex(v.CheckFailed, "GRAPH_BYTES_MISMATCH"):
                v.expected_versions(OLD, modified)

    def test_duplicate_json_keys(self):
        with self.assertRaisesRegex(v.CheckFailed, "DUPLICATE_JSON_KEY"):
            json.loads('{"x":1,"x":2}', object_pairs_hook=v.unique_object)


if __name__ == "__main__":
    unittest.main()
