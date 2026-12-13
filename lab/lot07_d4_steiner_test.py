"""Standard-library synthetic gate. No app bootstrap or patient data."""
import importlib.util
import json
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "lab/lot07_d4_steiner_goldset.json").read_text())
def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "backend/services" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

V2 = load("cephalo_steiner_geometry_v2")
V1 = load("cephalo_steiner_geometry")

def case_test(row):
    def run(self):
        actual = V2.steiner_angles_triplet_v2(row["input"])
        if row["expected"] is None:
            self.assertIsNone(actual)
        else:
            self.assertIsNotNone(actual)
            self.assertEqual(set(actual), {"SNA", "SNB", "ANB"})
            for k, expected in row["expected"].items():
                self.assertLessEqual(abs(actual[k] - expected), FIXTURE["tolerance_deg"])
    return run

class SteinerGate(unittest.TestCase):
    def test_v1_rounding_remains_distinct(self):
        p = next(row["input"] for row in FIXTURE["cases"] if row["id"] == "round-only-at-display")
        self.assertAlmostEqual(V1.steiner_anb_deg_v1(p["S"], p["N"], p["A"], p["B"]), 2.0, places=9)
        actual = V2.steiner_angles_triplet_v2(p)
        self.assertAlmostEqual(actual["ANB"], 2.08, places=9)
        self.assertEqual(round(actual["ANB"], 1), 2.1)

    def test_nonfinite_and_oversized_int(self):
        base = FIXTURE["cases"][0]["input"]
        for x in (math.nan, math.inf, -math.inf, 10**400):
            with self.subTest(x=str(x)[:30]):
                self.assertIsNone(V2.steiner_angles_triplet_v2({**base, "A": [x, 1]}))

    def test_corpus_unique_and_complete(self):
        self.assertEqual(len(FIXTURE["cases"]), 29)
        self.assertEqual(len({r["id"] for r in FIXTURE["cases"]}), 29)

for row in FIXTURE["cases"]:
    setattr(SteinerGate, "test_gold_" + row["id"].replace("-", "_"), case_test(row))

if __name__ == "__main__":
    unittest.main(verbosity=2)
