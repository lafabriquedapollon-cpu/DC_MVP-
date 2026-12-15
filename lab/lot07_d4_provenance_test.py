"""All authority inputs are synthetic; no actual identity, media or DB."""
import copy
import hashlib
import json
import math
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend/services"))
from cephalo_provenance_v2_lab import project_lab,digest,VERSION,DEFAULT,ALTERNATE
NOW=datetime(2026,1,2,tzinfo=timezone.utc)
BYTES=b"synthetic opaque source bytes only; not a decoded radiograph"
SCOPE={"tenant":"LAB-A","patient":"P1","study":"ST1","case":"C1","revision":3}
PRINCIPAL={"tenant":"LAB-A","actor":"D1","role":"DENTISTE","active":True,"cephalo_allowed":True,"patient_allowed":True}
def fixture(method="STEINER",plane=None):
    corpus=json.loads((ROOT/("lab/lot07_d4_steiner_goldset.json" if method=="STEINER" else "lab/lot07_d4_tweed_goldset.json")).read_text())
    points=corpus["cases"][0]["input"]
    if method=="TWEED": points=points["landmarks"]
    sha=hashlib.sha256(BYTES).hexdigest()
    s={"scope":copy.deepcopy(SCOPE),"source":{"asset_id":"AS1","source_ref":"SRC1","scope":copy.deepcopy(SCOPE),"sha256":sha,"byte_size":len(BYTES),"width":1000,"height":1000,"frame":"ORIGINAL_PIXELS","isotropy":"VERIFIED_ISOTROPIC"},
       "orientation":{"ref":"ORI1","source_ref":"SRC1","source_sha256":sha,"scope":copy.deepcopy(SCOPE),"axes":"ANTERIOR_RIGHT_Y_DOWN","mirrored":False,"origin":"MANUAL_VERIFIED"},
       "landmarks":[{"ref":"REF:"+k,"id":k,"source_ref":"SRC1","source_sha256":sha,"scope":copy.deepcopy(SCOPE),"xy":[p[0]+200,p[1]+200],"origin":"MANUAL"} for k,p in points.items()]}
    s["current_refs"]=[r["ref"] for r in s["landmarks"]]
    q={"scope":copy.deepcopy(SCOPE),"method":method,"plane":plane,"receipt_id":"R1"}
    bind(q,s)
    return q,s,copy.deepcopy(PRINCIPAL)
def bind(q,s):
    # Simulated authoritative receipt fixture; no signature/presence assertion.
    d=digest({"version":VERSION,"scope":s["scope"],"source":s["source"],"orientation":s["orientation"],"active":sorted([r for r in s["landmarks"] if r["ref"] in s["current_refs"]],key=lambda r:r["id"]),"method":q["method"],"plane":q["plane"]})
    s["receipt"]={"id":"R1","actor":"D1","scope":copy.deepcopy(SCOPE),"action":"VALIDATE_LAB_GEOMETRY","binding_sha256":d,"before_sha256":"0"*64,"after_sha256":d,"validated_at":"2026-01-01T00:00:00Z","state":"ACTIVE"}
def run(q,s,p,b=BYTES,now=NOW):return project_lab(q,s,b,p,now)
class Gate(unittest.TestCase):
    def assertBlocked(self,r,reason):
        self.assertEqual(r,{"status":"BLOCKED","clinical_authority":False,"reason":reason,"measurements":[]})
    def assertValues(self,r,expected):
        self.assertEqual(r["status"],"LAB_ONLY");self.assertIs(r["clinical_authority"],False)
        self.assertEqual(len(r["measurements"]),3)
        for row in r["measurements"]:
            self.assertAlmostEqual(row["value"],expected[row["method_id"].split("_")[-2]],places=8)
            self.assertEqual(row["unit"],"deg");self.assertEqual(row["version"],VERSION)
            self.assertTrue(row["landmark_refs"])
    def test_steiner(self):
        q,s,p=fixture();before=copy.deepcopy((q,s,p));r=run(q,s,p)
        self.assertValues(r,{"SNA":82,"SNB":80,"ANB":2})
        self.assertEqual((q,s,p),before);self.assertEqual(run(q,s,p),r)
        self.assertEqual(r["binding_sha256"],s["receipt"]["binding_sha256"])
    def test_tweed_tangent(self):
        q,s,p=fixture("TWEED",DEFAULT);self.assertValues(run(q,s,p),{"FMA":25,"IMPA":90,"FMIA":65})
    def test_tweed_go_me(self):
        q,s,p=fixture("TWEED",ALTERNATE);self.assertValues(run(q,s,p),{"FMA":35,"IMPA":80,"FMIA":65})
    def test_order_invariant(self):
        q,s,p=fixture();r=run(q,s,p);s["landmarks"].reverse();s["current_refs"].reverse();self.assertEqual(run(q,s,p),r)
    def test_wrong_bytes_same_size(self):
        q,s,p=fixture();self.assertBlocked(run(q,s,p,b=b"x"*len(BYTES)),"SOURCE_BYTES")
    def test_naive_now(self):
        q,s,p=fixture();self.assertBlocked(run(q,s,p,now=datetime(2026,1,2)),"RECEIPT_TIME")
    def test_no_fallback(self):
        q,s,p=fixture("TWEED",DEFAULT);s["current_refs"].remove("REF:TangentPosterior");bind(q,s)
        self.assertBlocked(run(q,s,p),"LANDMARK_MISSING")
    def test_bad_geometry_after_valid_fixture_receipt(self):
        q,s,p=fixture();s["landmarks"][2]["xy"]=s["landmarks"][1]["xy"].copy();bind(q,s)
        self.assertBlocked(run(q,s,p),"GEOMETRY_UNAVAILABLE")
    def test_tangent_degenerate(self):
        q,s,p=fixture("TWEED",DEFAULT);by={r["id"]:r for r in s["landmarks"]};by["TangentPosterior"]["xy"]=by["Me"]["xy"].copy();bind(q,s)
        self.assertBlocked(run(q,s,p),"TANGENT_DEGENERATE")
    def test_inactive_history_ignored(self):
        q,s,p=fixture();r=run(q,s,p);old=copy.deepcopy(s["landmarks"][0]);old["ref"]="HIST";old["scope"]["revision"]=2;s["landmarks"].append(old)
        self.assertEqual(run(q,s,p),r)

def change(target,path,value):
    for k in path[:-1]:target=target[k]
    target[path[-1]]=value
NEG=[
("tenant","q",["scope","tenant"],"LAB-B","STALE_OR_FOREIGN_SCOPE"),
("patient","q",["scope","patient"],"P2","STALE_OR_FOREIGN_SCOPE"),
("study","q",["scope","study"],"ST2","STALE_OR_FOREIGN_SCOPE"),
("case","q",["scope","case"],"C2","STALE_OR_FOREIGN_SCOPE"),
("revision","q",["scope","revision"],2,"STALE_OR_FOREIGN_SCOPE"),
("bool_revision","q",["scope","revision"],True,"SCOPE_SCHEMA"),
("client_values","q",["values"],{"ANB":99},"REQUEST_SCHEMA"),
("client_actor","q",["actor"],"D1","REQUEST_SCHEMA"),
("client_coordinates","q",["landmarks"],[],"REQUEST_SCHEMA"),
("client_confirm","q",["source_confirmed"],True,"REQUEST_SCHEMA"),
("unknown_method","q",["method"],"OTHER","METHOD_UNKNOWN"),
("unknown_plane","q",["plane"],"AUTO","PLANE_UNKNOWN"),
("foreign_principal","p",["tenant"],"LAB-B","ACTOR_DENIED"),
("wrong_role","p",["role"],"ADMIN","ACTOR_DENIED"),
("inactive","p",["active"],False,"ACTOR_DENIED"),
("no_permission","p",["cephalo_allowed"],False,"ACTOR_DENIED"),
("no_patient_access","p",["patient_allowed"],False,"ACTOR_DENIED"),
("receipt_other_actor","p",["actor"],"D2","RECEIPT_DENIED"),
("source_scope","s",["source","scope","patient"],"P2","SOURCE_SCOPE"),
("source_digest","s",["source","sha256"],"1"*64,"SOURCE_BYTES"),
("source_size","s",["source","byte_size"],1,"SOURCE_BYTES"),
("source_anisotropic","s",["source","isotropy"],"UNKNOWN","SOURCE_FRAME"),
("source_frame","s",["source","frame"],"SCREEN_PIXELS","SOURCE_FRAME"),
("orientation_mirror","s",["orientation","mirrored"],True,"ORIENTATION_UNVERIFIED"),
("orientation_source","s",["orientation","source_ref"],"OTHER","ORIENTATION_UNVERIFIED"),
("orientation_hash","s",["orientation","source_sha256"],"1"*64,"ORIENTATION_UNVERIFIED"),
("orientation_auto","s",["orientation","origin"],"AUTO","ORIENTATION_UNVERIFIED"),
("orientation_axes","s",["orientation","axes"],"UNKNOWN","ORIENTATION_UNVERIFIED"),
("orientation_scope","s",["orientation","scope","revision"],2,"ORIENTATION_UNVERIFIED"),
("duplicate_ref","s",["current_refs"],["REF:S","REF:S"],"CURRENT_REFS"),
("unresolved_ref","s",["current_refs"],["NONE"],"CURRENT_REFS"),
("missing_landmarks","s",["current_refs"],["REF:S"],"LANDMARK_MISSING"),
("duplicate_row","s",["landmarks",1,"ref"],"REF:S","LANDMARK_DUPLICATE"),
("duplicate_id","s",["landmarks",1,"id"],"S","LANDMARK_DUPLICATE"),
("foreign_landmark","s",["landmarks",0,"source_ref"],"OTHER","LANDMARK_SCOPE"),
("stale_landmark","s",["landmarks",0,"scope","revision"],2,"LANDMARK_SCOPE"),
("wrong_landmark_digest","s",["landmarks",0,"source_sha256"],"2"*64,"LANDMARK_SCOPE"),
("point_outside","s",["landmarks",0,"xy"],[-1,0],"LANDMARK_BOUNDS"),
("point_nan","s",["landmarks",0,"xy"],[math.nan,1],"LANDMARK_COORDINATES"),
("point_bool","s",["landmarks",0,"xy"],[True,1],"LANDMARK_COORDINATES"),
("automatic_unqualified","s",["landmarks",0,"origin"],"SRPOSE38_AUTO","LANDMARK_ORIGIN_UNQUALIFIED"),
("edited_landmark","s",["landmarks",0,"xy"],[310,200],"RECEIPT_BINDING"),
("changed_orientation_ref","s",["orientation","ref"],"ORI2","RECEIPT_BINDING"),
("changed_asset","s",["source","asset_id"],"AS2","RECEIPT_BINDING"),
("wrong_receipt_id","q",["receipt_id"],"R2","RECEIPT_DENIED"),
("revoked_receipt","s",["receipt","state"],"REVOKED","RECEIPT_DENIED"),
("wrong_action","s",["receipt","action"],"OTHER","RECEIPT_DENIED"),
("receipt_scope","s",["receipt","scope","case"],"C2","RECEIPT_DENIED"),
("receipt_digest","s",["receipt","binding_sha256"],"3"*64,"RECEIPT_BINDING"),
("receipt_after","s",["receipt","after_sha256"],"4"*64,"RECEIPT_BINDING"),
("receipt_before_format","s",["receipt","before_sha256"],"bad","RECEIPT_BINDING"),
("future_receipt","s",["receipt","validated_at"],"2026-01-03T00:00:00Z","RECEIPT_TIME"),
("invalid_receipt_time","s",["receipt","validated_at"],"invalidZ","RECEIPT_TIME"),
]
def negative(spec):
    _,where,path,value,reason=spec
    def test(self):
        q,s,p=fixture();change({"q":q,"s":s,"p":p}[where],path,value)
        self.assertBlocked(run(q,s,p),reason)
    return test
for spec in NEG:setattr(Gate,"test_refuse_"+spec[0],negative(spec))
if __name__=="__main__":unittest.main(verbosity=2)
