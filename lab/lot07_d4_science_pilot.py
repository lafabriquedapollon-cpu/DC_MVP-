"""D4-SCIENCE-02: synthetic labelled planar schematics, not anatomical radiographs.

No clinical classification, model, clinical authority, human approval or patient input.
Oracle uses triangle side lengths (law of cosines), not the candidate atan2.
"""
import argparse
import copy
import csv
import hashlib
import html
import json
import math
import os
import random
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend/services"))
from cephalo_steiner_geometry_v2 import steiner_angles_triplet_v2
from cephalo_tweed_triplet_v2 import tweed_triplet_v2
TANGENT="LOWER_BORDER_TANGENT_ME_V2"
GO_ME="DC_GO_ME_V1"
PROTOCOLS=("STEINER",TANGENT,GO_ME)
NAMES=("S","N","A","B","Po","Or","Me","TangentPosterior","Go","L1_apex","L1_incisal")
MEASURES={"STEINER":("SNA","SNB","ANB"),TANGENT:("FMA","IMPA","FMIA"),GO_ME:("FMA","IMPA","FMIA")}
# Hand-authored integer coordinates. No angle-to-coordinate generation and
# no reuse of the old forward-ray goldsets. x anterior/right, y down.
BASE={"S":[245,165],"N":[440,145],"A":[425,355],"B":[410,480],
      "Po":[185,250],"Or":[390,266],"Me":[450,565],"TangentPosterior":[245,478],
      "Go":[225,453],"L1_apex":[420,520],"L1_incisal":[452,432]}
def case(name,updates=None,missing=(),blocked=()):
    points=copy.deepcopy(BASE)
    points.update(updates or {})
    for key in missing:del points[key]
    return {"id":name,"points":points,"blocked":list(blocked)}

CASES=[
    case("C01"),
    case("C02",{"A":[439,360],"B":[396,486],"Me":[429,566],"L1_apex":[402,521],"L1_incisal":[438,433]}),
    case("C03",{"A":[397,353],"B":[442,479],"Me":[473,568],"L1_apex":[445,522],"L1_incisal":[465,434]}),
    case("C04",{"S":[245,185],"N":[430,139],"A":[415,345],"B":[415,475],"Po":[185,246],"Or":[390,265],"Me":[450,598],"TangentPosterior":[265,464],"Go":[228,440],"L1_apex":[426,548],"L1_incisal":[458,444]}),
    case("C05",{"S":[250,155],"N":[451,160],"A":[431,347],"B":[435,468],"Po":[190,255],"Or":[400,243],"Me":[459,541],"TangentPosterior":[254,488],"Go":[230,470],"L1_apex":[422,508],"L1_incisal":[475,435]}),
    case("C06",{"S":[236,181],"N":[458,147],"A":[425,370],"B":[413,485],"Po":[183,257],"Or":[395,277],"Me":[466,590],"TangentPosterior":[265,480],"Go":[226,458],"L1_apex":[451,545],"L1_incisal":[463,439]}),
    case("C07",missing=("A",),blocked=("STEINER",)),
    case("C08",missing=("TangentPosterior",),blocked=(TANGENT,)),
    case("C09",{"L1_apex":[452,432],"L1_incisal":[420,520]},blocked=(TANGENT,GO_ME)),
]
TOL=1e-9 # numerical only, NOT clinical acceptance
def vector(p,q):
    return (q[0]-p[0],q[1]-p[1])
def cosine_law(u,v):
    # Normalize by common scale to avoid overflow without replicating atan2.
    scale=max(abs(x) for x in (*u,*v))
    u=[x/scale for x in u];v=[x/scale for x in v]
    a=math.dist(u,(0,0));b=math.dist(v,(0,0));c=math.dist(u,v)
    return math.degrees(math.acos(max(-1,min(1,(a*a+b*b-c*c)/(2*a*b)))))
def oracle(c,protocol):
    if protocol in c["blocked"]:return None
    p=c["points"]
    if protocol=="STEINER":
        sna=cosine_law(vector(p["N"],p["S"]),vector(p["N"],p["A"]))
        snb=cosine_law(vector(p["N"],p["S"]),vector(p["N"],p["B"]))
        return {"SNA":sna,"SNB":snb,"ANB":sna-snb}
    fh=vector(p["Po"],p["Or"]);mp=vector(p["TangentPosterior" if protocol==TANGENT else "Go"],p["Me"])
    inc=vector(p["L1_apex"],p["L1_incisal"])
    return {"FMA":cosine_law(fh,mp),"IMPA":cosine_law(tuple(-x for x in mp),inc),"FMIA":cosine_law(fh,inc)}

def candidate(c,protocol):
    p=c["points"]
    if protocol=="STEINER":
        return steiner_angles_triplet_v2({k:p[k] for k in ("S","N","A","B") if k in p})
    keys=("Po","Or","Me","Go","TangentPosterior","L1_apex","L1_incisal")
    result=tweed_triplet_v2({"orientation":"ANTERIOR_RIGHT_Y_DOWN","source_confirmed":True,
        "tangent_confirmed":True,"plane":protocol,"landmarks":{k:p[k] for k in keys if k in p}})
    if result is None:return None
    assert result["plane"]==protocol
    return {k:v for k,v in result.items() if k!="plane"}

def svg(c):
    p=c["points"]
    parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="140 110 390 520" role="img" aria-label="Schéma de repères imposés; aucune radiographie">','<rect x="140" y="110" width="390" height="520" fill="white"/>']
    # Only reference lines, not fabricated anatomical outlines.
    for a,b,color,dash in [("S","N","#174f86",""),("N","A","#174f86",""),("N","B","#174f86",""),
      ("Po","Or","#4b5563",""),("TangentPosterior","Me","#4b5563",""),("Go","Me","#4b5563",' stroke-dasharray="5 4"'),
      ("L1_apex","L1_incisal","#4b5563","")]:
        if a in p and b in p:
            x,y=p[a];xx,yy=p[b]
            parts.append(f'<line x1="{x}" y1="{y}" x2="{xx}" y2="{yy}" stroke="{color}" stroke-width="1.5"{dash}/>')
    offsets={"S":(-17,-8),"N":(7,-8),"A":(8,-8),"B":(-18,9),"Po":(-22,-8),"Or":(7,-8),"Me":(6,17),
       "Go":(-22,-8),"TangentPosterior":(-62,18),"L1_apex":(-48,13),"L1_incisal":(8,-6)}
    for name,xy in p.items():
        x,y=xy;dx,dy=offsets[name];label="T. post." if name=="TangentPosterior" else name
        parts.append(f'<circle cx="{x}" cy="{y}" r="3.1" fill="white" stroke="#111827" stroke-width="1.5"/>')
        parts.append(f'<text x="{x+dx}" y="{y+dy}" font-size="11" fill="#111827">{html.escape(label)}</text>')
    parts.append("</svg>")
    return "".join(parts)

def write_new(path,text):
    with path.open("x",encoding="utf-8",newline="") as f:f.write(text)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def export(out,seed):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    reviewer=out/"reviewer";custodian=out/"custodian"
    reviewer.mkdir();custodian.mkdir()
    rng=random.Random(seed)
    key=[];seen=set()
    for session in (1,2):
        shuffled=list(CASES);rng.shuffle(shuffled)
        cards=[];rows=[]
        for c in shuffled:
            code=f"T{session}-{rng.getrandbits(48):012X}"
            assert code not in seen;seen.add(code)
            key.append({"session":session,"code":code,"case_id":c["id"],
                        "points":c["points"],"reference":{p:oracle(c,p) for p in PROTOCOLS}})
            cards.append(f'<section><h2>{code}</h2><p>Schéma synthétique — antérieur à droite, y vers le bas.</p>{svg(c)}<p>Tracer/mesurer les trois protocoles séparément. Si non calculable, ne pas inventer de valeur.</p></section>')
            for protocol in PROTOCOLS:
                for m in MEASURES[protocol]:
                    rows.append([code,protocol,m,"","","",""])
        content='<!doctype html><html lang="fr"><meta charset="utf-8"><title>D4 — séance '+str(session)+'</title><style>body{font:15px Arial,sans-serif;color:#172033;max-width:760px;margin:24px auto}section{break-before:page;padding:16px}svg{display:block;height:145mm;width:auto;max-width:100%;margin:auto}h1,h2{color:#174f86}@page{size:A4;margin:12mm}@media print{body{margin:0}section{break-after:page}}</style><h1>D4 — Séance '+str(session)+'</h1><p>LAB NON CLINIQUE. Repères imposés et schémas de lignes, aucune image patient. La sélection anatomique des landmarks n’est pas évaluée. Mesurer avec un outil externe à Digital Crown. Remplir le CSV sans consulter les références. Ne pas utiliser pour diagnostic ni traitement.</p>'+"".join(cards)+"</html>"
        write_new(reviewer/f"session-{session}.html",content)
        with (reviewer/f"session-{session}-answers.csv").open("x",encoding="utf-8",newline="") as f:
            w=csv.writer(f);w.writerow(["code","protocol","measurement","status_AVAILABLE_or_NOT_COMPUTABLE","degrees","reason","comments"]);w.writerows(rows)
    write_new(reviewer/"README.txt","SYNTHETIC NON CLINICAL. Two sessions, 9 cases each. Use independent measuring tool; record tool/version and session date separately. No numeric answers are supplied. Review orientation and protocol conventions. Stop if indeterminate. Do not open custodian key until all forms are frozen. Session 2 after prespecified washout. Only deliver one session at a time. Do not submit patient data or secrets.\n")
    write_new(custodian/"reference.json",json.dumps({"seed":seed,"warning":"Custodian only; not clinical authority. Procedural blinding, not cryptographic concealment.","records":key},indent=2,allow_nan=False)+"\n")
    write_new(custodian/"manifest.json",json.dumps({"reviewer_files":{f.name:sha(f) for f in sorted(reviewer.iterdir())},"reference_sha256":sha(custodian/"reference.json")},indent=2)+"\n")
    return reviewer,custodian

class Gate(unittest.TestCase):
    def compare(self,c):
        for protocol in PROTOCOLS:
            with self.subTest(case=c["id"],protocol=protocol):
                ref=oracle(c,protocol);got=candidate(c,protocol)
                if ref is None:self.assertIsNone(got);continue
                self.assertEqual(set(got),set(ref))
                for key in ref:self.assertLessEqual(abs(got[key]-ref[key]),TOL)
    def test_c01(self):self.compare(CASES[0])
    def test_c02(self):self.compare(CASES[1])
    def test_c03(self):self.compare(CASES[2])
    def test_c04(self):self.compare(CASES[3])
    def test_c05(self):self.compare(CASES[4])
    def test_c06(self):self.compare(CASES[5])
    def test_missing_a(self):self.compare(CASES[6])
    def test_missing_tangent(self):self.compare(CASES[7])
    def test_reversed_inciser(self):self.compare(CASES[8])
    def test_orientation_and_variation(self):
        positive=CASES[:6]
        for c in positive:
            p=c["points"]
            self.assertLess(p["S"][0],p["N"][0])
            self.assertLess(p["N"][1],p["A"][1]);self.assertLess(p["A"][1],p["B"][1])
            self.assertLess(p["Po"][0],p["Or"][0])
            self.assertLess(p["Go"][0],p["Me"][0]);self.assertLess(p["TangentPosterior"][0],p["Me"][0])
            self.assertLess(p["L1_incisal"][1],p["L1_apex"][1])
            self.assertTrue(all(140<x<530 and 110<y<630 for x,y in p.values()))
            self.assertNotAlmostEqual(oracle(c,TANGENT)["FMA"],oracle(c,GO_ME)["FMA"])
        anbs=[oracle(c,"STEINER")["ANB"] for c in positive]
        self.assertLess(min(anbs),0);self.assertGreater(max(anbs),0)
    def test_blind_separation_and_repeatability(self):
        with tempfile.TemporaryDirectory() as temp:
            r,k=export(Path(temp)/"a",93256)
            r2,k2=export(Path(temp)/"b",93256)
            self.assertEqual(sha(k/"reference.json"),sha(k2/"reference.json"))
            self.assertEqual({f.name:sha(f) for f in r.iterdir()},{f.name:sha(f) for f in r2.iterdir()})
            key=json.loads((k/"reference.json").read_text())["records"]
            self.assertEqual(len(key),18);self.assertEqual(len({x["code"] for x in key}),18)
            for session in (1,2):
                records=[x for x in key if x["session"]==session]
                self.assertEqual({x["case_id"] for x in records},{c["id"] for c in CASES})
                page=(r/f"session-{session}.html").read_text()
                self.assertEqual(page.count("<svg "),9)
                self.assertNotIn("reference.json",page)
                self.assertFalse(any(c["id"] in page for c in CASES))
                with (r/f"session-{session}-answers.csv").open(newline="") as f:
                    rows=list(csv.DictReader(f))
                self.assertEqual(len(rows),81)
                self.assertEqual({x["code"] for x in rows},{x["code"] for x in records})
                self.assertTrue(all(not row["degrees"] and not row["status_AVAILABLE_or_NOT_COMPUTABLE"] for row in rows))
            manifest=json.loads((k/"manifest.json").read_text())
            self.assertEqual(manifest["reviewer_files"],{f.name:sha(f) for f in r.iterdir()})
            self.assertEqual(manifest["reference_sha256"],sha(k/"reference.json"))
            self.assertEqual(set(f.name for f in r.iterdir()),{"README.txt","session-1.html","session-2.html","session-1-answers.csv","session-2-answers.csv"})

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--export",type=Path)
    args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
    if not result.wasSuccessful():sys.exit(1)
    total=sum(oracle(c,p) is not None for c in CASES for p in PROTOCOLS)
    print("SCIENCE02_SYNTHETIC_NUMERICAL_ONLY_PASS",total,"protocols,",total*3,"angles;",27-total,"expected refusals")
    if args.export:
        assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
        assert args.export.absolute().parent.resolve()==Path(os.environ["RUNNER_TEMP"]).resolve()
        export(args.export,secrets.randbits(128))
        print("SCIENCE02_BLIND_KIT_GENERATED_NOT_HUMAN_VALIDATED")
