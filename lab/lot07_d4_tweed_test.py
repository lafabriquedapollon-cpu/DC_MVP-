import importlib.util,json,math,unittest,copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FIX=json.loads((ROOT/"lab/lot07_d4_tweed_goldset.json").read_text())
def load(name):
    s=importlib.util.spec_from_file_location(name,ROOT/"backend/services"/(name+".py"))
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
V2=load("cephalo_tweed_triplet_v2")
V1=load("cephalo_tweed_merrifield_geometry")
class Gate(unittest.TestCase):
    def test_legacy_go_me(self):
        p=FIX["cases"][0]["input"]["landmarks"]
        self.assertAlmostEqual(V1.tweed_fma_deg_v1(p["Go"],p["Me"],p["Po"],p["Or"]),35,places=9)
        self.assertAlmostEqual(V2.tweed_triplet_v2(FIX["cases"][0]["input"])["FMA"],25,places=9)
    def test_nonfinite(self):
        for x in (math.nan,math.inf,-math.inf,10**400):
            d=copy.deepcopy(FIX["cases"][0]["input"]);d["landmarks"]["Me"]=[x,1]
            self.assertIsNone(V2.tweed_triplet_v2(d))
    def test_complete(self):
        self.assertEqual(len(FIX["cases"]),38)
        self.assertEqual(len({r["id"] for r in FIX["cases"]}),38)
def case(row):
    def run(self):
        r=V2.tweed_triplet_v2(row["input"]);e=row["expected"]
        if e is None:self.assertIsNone(r)
        else:
            self.assertIsNotNone(r);self.assertEqual(set(r),set(e));self.assertEqual(r["plane"],e["plane"])
            for k in ("FMA","IMPA","FMIA"):self.assertLessEqual(abs(r[k]-e[k]),1e-9)
            self.assertLessEqual(abs(sum(r[k] for k in ("FMA","IMPA","FMIA"))-180),1e-9)
    return run
for row in FIX["cases"]:setattr(Gate,"test_gold_"+row["id"].replace("-","_"),case(row))
if __name__=="__main__":unittest.main(verbosity=2)
