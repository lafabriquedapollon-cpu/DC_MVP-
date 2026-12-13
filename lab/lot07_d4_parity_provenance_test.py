"""D4 PARITY-03 isolated source fixture and independent visible PDF extraction."""
import copy
import hashlib
import io
import json
import re
import os
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from datetime import datetime
from urllib.parse import urlencode
assert os.environ.get("GITHUB_ACTIONS")=="true"
assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
assert os.environ.get("ENVIRONMENT")=="lot07_parity_rehearsal"
runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"backend/services")]
with tempfile.TemporaryDirectory(prefix="lot07-parity-",dir=runner) as tmp:
    root=Path(tmp).resolve();assert root.parent==runner and not list(root.iterdir())
    media=root/"media";media.mkdir();(root/"empty.env").touch()
    os.environ.update(MEDIA_ROOT=str(media),DATABASE_URL="sqlite:///:memory:",
        DIGITALCROWN_ENV_FILE=str(root/"empty.env"),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),SECRET_KEY=secrets.token_hex(32))
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from sqlalchemy.orm import Session
    from sqlcipher3 import dbapi2 as cipher
    from backend import models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_ingestion import ingest_clinical_asset_bytes
    from cephalo_parity_v2_lab import KEY,digest,VERSION,DEFAULT,ALTERNATE
    from cephalo_parity_provenance_pdf_lab import provenance_app
    import lot07_d4_provenance_test as prior
    import httpx,pymupdf,uvicorn
    from PIL import Image
    dbpath=root/"lab.db";key=secrets.token_hex(32)
    def connect():
        c=cipher.connect(str(dbpath));c.execute("PRAGMA key = '"+key+"'");c.execute("PRAGMA foreign_keys=ON")
        assert c.execute("PRAGMA cipher_version").fetchone()[0]
        return c
    engine=create_engine("sqlite://",module=cipher,creator=connect,poolclass=NullPool)
    models.Base.metadata.create_all(engine,tables=[models.User.__table__,models.Patient.__table__,models.CephaloAnalysis.__table__,ClinicalAsset.__table__])
    buf=io.BytesIO();Image.new("RGB",(1000,1000),(18,35,55)).save(buf,format="PNG");raw=buf.getvalue()
    sha=hashlib.sha256(raw).hexdigest()
    with Session(engine) as db:
        u=models.User(email="lab@example.invalid",hashed_password="disabled-lab",role=models.UserRole.DENTISTE)
        v=models.User(email="foreign@example.invalid",hashed_password="disabled-lab",role=models.UserRole.DENTISTE)
        db.add_all([u,v]);db.flush();actor=u.id
        p=models.Patient(nom="SYNTHETIC",prenom="LAB",date_naissance=datetime(2000,1,1),sexe="M",employer_id=u.id)
        foreign=models.Patient(nom="SYNTHETIC",prenom="FOREIGN",date_naissance=datetime(2000,1,1),sexe="M",employer_id=v.id)
        db.add_all([p,foreign]);db.flush();patient=p.id;other=foreign.id
        a=ingest_clinical_asset_bytes(db,employer_id=actor,patient_id=patient,asset_type="RADIOGRAPH",
            source_kind="IMPORT",content=raw,claimed_mime_type="image/png",source_ref="SRC1",media_root=media).asset
        asset=a.id;encrypted_path=media/a.storage_key
        study=models.CephaloAnalysis(patient_id=patient,image_original_path="synthetic/not-read.png",landmarks_data={},angles_data={})
        db.add(study);db.flush();sid=study.id;db.commit()
    def fixture(method="STEINER",plane=None,revision=3,edit=False):
        q,s,_=prior.fixture(method,plane)
        scope=dict(tenant=str(actor),patient=str(patient),study=str(sid),case="LAB",revision=revision)
        s["scope"]=scope.copy();s["source"].update(scope=scope.copy(),asset_id=str(asset),sha256=sha,byte_size=len(raw))
        s["orientation"].update(scope=scope.copy(),source_sha256=sha)
        for r in s["landmarks"]:
            r.update(scope=scope.copy(),source_sha256=sha)
            if edit and r["id"]=="A":r["xy"][0]+=5
        binding=digest(dict(version=VERSION,scope=scope,source=s["source"],orientation=s["orientation"],
            active=sorted(s["landmarks"],key=lambda r:r["id"]),method=method,plane=plane))
        s["receipt"].update(actor=str(actor),scope=scope.copy(),binding_sha256=binding,after_sha256=binding)
        entry=dict(asset_id=asset,snapshot=s,method=method,plane=plane)
        req=dict(patient=patient,study=sid,revision=revision,binding_sha256=binding,method=method,plane=plane)
        return entry,req
    def persist(entry):
        with Session(engine) as db:
            a=db.get(models.CephaloAnalysis,sid)
            a.angles_data={KEY:copy.deepcopy(entry),"metrics":{"legacy":{"value":987654321}},"scientific_read_path":{"authority":"FORGED"}}
            db.commit()
    app=provenance_app(engine,media,actor,root)
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(16)
    base="http://127.0.0.1:"+str(sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    for _ in range(200):
        if server.started:break
        time.sleep(.05)
    assert server.started
    # Independent extraction oracle: no imports from renderer or stage builder.
    def visible_records(raw):
        with pymupdf.open(stream=raw,filetype="pdf") as doc:
            assert len(doc)>0
            text=" ".join(" ".join(page.get_text().split()) for page in doc)
            assert "LAB NON CLINIQUE" in text and "CLINICAL_AUTHORITY_FALSE" in text
            assert "987654321" not in text
            pairs=re.findall(r"D4BEGIN_([A-Z]+)\s+(.*?)\s+D4END_\1\b",text)
            assert len(pairs)==5 and len({tag for tag,_ in pairs})==5,(pairs,text)
            assert text.count("D4BEGIN_")==text.count("D4END_")==5
            out={}
            for tag,body in pairs:
                items=body.split()
                assert all("=" in item for item in items),(tag,items)
                fields=[item.split("=",1) for item in items]
                assert len(dict(fields))==len(fields)
                out[tag]=dict(fields)
            return out
    def expected_records(entry,req,api):
        # Scope, source and binding from the stored fixture, not the PDF model.
        s=entry["snapshot"]["scope"]
        b=entry["snapshot"]["receipt"]["binding_sha256"]
        assert b==req["binding_sha256"]
        h=hashlib.sha256(raw).hexdigest()
        expected={"SCOPE":{"tenant":s["tenant"],"patient":s["patient"],"study":s["study"],"case":s["case"],
            "revision":str(s["revision"]),"method":req["method"],"plane":req["plane"] or "NONE",
            "receipt":entry["snapshot"]["receipt"]["id"],"contract":"LAB_D4_PARITY_V1",
            "format":"LAB_DECIMAL_1_HALF_UP_V1","clinical_authority":"false"},
            "HASH":{"source1":h[:32],"source2":h[32:],"binding1":b[:32],"binding2":b[32:]}}
        names=["S","N","A","B"] if req["method"]=="STEINER" else ["Po","Or","Me","L1_apex","L1_incisal", "TangentPosterior" if req["plane"]==DEFAULT else "Go"]
        refs=["REF:"+x for x in names]
        labels={"ANB","SNA","SNB"} if req["method"]=="STEINER" else {"FMA","FMIA","IMPA"}
        assert {r["label"] for r in api["rows"]}==labels
        assert api["scope"]==s and api["binding_sha256"]==b and api["source_sha256"]==h
        assert api["clinical_authority"] is False and api["status"]=="LAB_ONLY"
        for row in api["rows"]:
            name=row["label"]
            method_id="DC_LAB_"+req["method"]+"_"+name+"_V2"
            assert row["method_id"]==method_id and row["version"]==VERSION
            assert row["availability_status"]=="AVAILABLE" and row["unit"]=="deg" and row["landmark_refs"]==refs
            expected[name]={"method_id":method_id,"version":VERSION,"unit":"deg","status":"AVAILABLE",
                "raw":repr(row["value"]),"shown":row["display"].split()[0],"ref_count":str(len(refs))}
            expected[name].update({"ref"+str(i):ref for i,ref in enumerate(refs)})
        return expected
    class Gate(unittest.TestCase):
        def setUp(self):
            self.entry,self.req=fixture();persist(self.entry)
        def post(self,path,req):
            return httpx.post(base+path,json=req,timeout=30,trust_env=False)
        def api(self,req):
            r=self.post("/lab/projection",req);self.assertEqual(r.status_code,200,r.text)
            return r.json()
        def pdf(self,renderer,req):
            r=self.post("/lab/pdf/"+renderer,req);self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else "")
            self.assertEqual(r.headers["content-type"],"application/pdf")
            self.assertEqual(r.headers["x-lab-revision"],str(req["revision"]))
            self.assertEqual(r.headers["x-lab-binding"],req["binding_sha256"])
            self.assertEqual(r.headers["cache-control"],"no-store")
            return r.content
        def denied(self,renderer,req,code,reason=None):
            r=self.post("/lab/pdf/"+renderer,req);self.assertEqual(r.status_code,code,r.text)
            self.assertNotEqual(r.headers.get("content-type"),"application/pdf")
            self.assertFalse(r.content.startswith(b"%PDF"))
            if reason:self.assertEqual(r.json()["detail"],reason)
        def check(self,entry,req,oracle=None):
            api=self.api(req);exp=expected_records(entry,req,api)
            if oracle:
                for row in api["rows"]:self.assertAlmostEqual(row["value"],oracle[row["label"]],places=8)
            results={}
            for renderer in ("weasyprint","reportlab"):
                with self.subTest(renderer=renderer):
                    rawpdf=self.pdf(renderer,req)
                    self.assertEqual(visible_records(rawpdf),exp)
                    with pymupdf.open(stream=rawpdf,filetype="pdf") as doc:
                        full=" ".join(" ".join(pg.get_text().split()) for pg in doc)
                        self.assertIn("DOCUMENT CLINIQUE INCOMPLET" if renderer=="weasyprint" else "État documentaire : INCOMPLETE",full)
                        for row in api["rows"]:
                            # Independently require the human-readable table value on the same row as its label.
                            bands=[]
                            for pg in doc:
                                for rect in pg.search_for(row["display"]):
                                    band=pymupdf.Rect(0,rect.y0-5,pg.rect.width,rect.y1+5)
                                    line=" ".join(pg.get_textbox(band).split())
                                    if row["label"]+" V2" in line:bands.append(line)
                            self.assertEqual(len(bands),1,(renderer,row,bands))
                            self.assertIn("LAB NON CLINIQUE",bands[0])
                    results[renderer]=rawpdf
            self.assertEqual(set(results),{"weasyprint","reportlab"})
            with Session(engine) as db:
                self.assertEqual(db.get(models.CephaloAnalysis,sid).angles_data[KEY],entry)
            return exp,results
        def test_steiner_provenance(self):
            self.check(self.entry,self.req,{"ANB":2,"SNA":82,"SNB":80})
        def test_tweed_tangent_provenance(self):
            e,r=fixture("TWEED",DEFAULT);persist(e)
            self.check(e,r,{"FMA":25,"IMPA":90,"FMIA":65})
        def test_tweed_go_me_provenance(self):
            e,r=fixture("TWEED",ALTERNATE);persist(e)
            self.check(e,r,{"FMA":35,"IMPA":80,"FMIA":65})
        def test_revision_and_substitution(self):
            old,docs=self.check(self.entry,self.req)
            e,r=fixture(revision=4,edit=True);persist(e)
            for renderer in docs:self.denied(renderer,self.req,409,"STALE")
            new,newdocs=self.check(e,r)
            self.assertNotEqual(old["HASH"],new["HASH"])
            self.assertNotEqual(old["ANB"]["raw"],new["ANB"]["raw"])
            for renderer in docs:
                self.assertEqual(visible_records(docs[renderer]),old)
                self.assertNotEqual(visible_records(docs[renderer]),new)
                self.assertEqual(visible_records(newdocs[renderer]),new)
        def test_method_substitution(self):
            old,docs=self.check(self.entry,self.req)
            e,r=fixture("TWEED",DEFAULT);persist(e)
            for renderer in docs:self.denied(renderer,self.req,409,"METHOD_PLANE")
            new,_=self.check(e,r)
            for rawpdf in docs.values():self.assertNotEqual(visible_records(rawpdf),new)
        def test_foreign_scope_and_digest(self):
            for renderer in ("weasyprint","reportlab"):
                self.denied(renderer,{**self.req,"patient":other},409,"SCOPE")
                self.denied(renderer,{**self.req,"binding_sha256":"0"*64},409,"DIGEST")
        def test_injected_projection(self):
            for renderer in ("weasyprint","reportlab"):
                self.denied(renderer,{**self.req,"rows":[{"value":99}]},422)
                self.denied(renderer,{**self.req,"clinical_authority":True},422)
        def test_unknown_renderer(self):
            self.denied("unknown",self.req,404,"RENDERER")
    try:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
        assert result.wasSuccessful()
        print("PARITY03_VISIBLE_PDF_PROVENANCE_LAB_PASS",flush=True)
    finally:
        server.should_exit=True;thread.join(15);assert not thread.is_alive()
        sock.close();engine.dispose()
assert not root.exists()
print("PARITY03_TEMP_CLEANUP_PASS",flush=True)
