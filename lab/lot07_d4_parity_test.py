"""Real SQLCipher + encrypted Media Core + HTTP loopback + Chromium + two PDF engines."""
import copy
import hashlib
import io
import json
import math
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
    from cephalo_parity_v2_lab import KEY,app_for,render_lab_pdf,display,digest,VERSION,DEFAULT,ALTERNATE,Blocked
    import lot07_d4_provenance_test as prior
    import httpx,pymupdf,uvicorn
    from PIL import Image
    from playwright.sync_api import sync_playwright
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
    app=app_for(engine,media,actor)
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(16)
    base="http://127.0.0.1:"+str(sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    for _ in range(200):
        if server.started:break
        time.sleep(.05)
    assert server.started
    class Gate(unittest.TestCase):
        def setUp(self):
            self.entry,self.req=fixture();persist(self.entry)
        def api(self,req=None):return httpx.post(base+"/lab/projection",json=self.req if req is None else req,timeout=10,trust_env=False)
        def check_block(self,req=None,code=409,reason=None):
            r=self.api(req);self.assertEqual(r.status_code,code);self.assertNotIn("rows",r.json())
            if reason:self.assertEqual(r.json()["detail"],reason)
        def browser(self,req,expected=None):
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
                try:
                    page=browser.new_page()
                    page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(base+"/") else route.abort())
                    page.goto(base+"/lab?"+urlencode({"request":json.dumps(req)}))
                    page.wait_for_function("document.getElementById('state').textContent !== 'Chargement'")
                    self.assertEqual(page.locator("#state").inner_text(),"LAB_ONLY" if expected else "BLOCKED")
                    rows=page.locator("#rows tr").all()
                    if not expected:self.assertEqual(len(rows),0);return
                    self.assertEqual(len(rows),3)
                    self.assertEqual(page.locator("#identity").inner_text()," | ".join([expected["scope"]["tenant"],expected["scope"]["patient"],expected["scope"]["study"],expected["scope"]["case"],str(expected["scope"]["revision"]),expected["binding_sha256"],expected["source_sha256"],expected["method"],expected["plane"] or "NONE"]))
                    for tr,row in zip(rows,expected["rows"]):
                        self.assertEqual(tr.locator("td").all_inner_texts(),[row["label"],row["display"],row["method_id"],row["version"],row["availability_status"]])
                finally:browser.close()
        def positive(self,method,plane,oracle):
            entry,req=fixture(method,plane);persist(entry)
            r=self.api(req);self.assertEqual(r.status_code,200,r.text);data=r.json()
            self.assertIs(data["clinical_authority"],False);self.assertEqual(data["status"],"LAB_ONLY")
            self.assertEqual(data["binding_sha256"],req["binding_sha256"]);self.assertEqual(data["source_sha256"],sha)
            self.assertEqual(data["scope"],entry["snapshot"]["scope"]);self.assertEqual(data["plane"],plane)
            self.assertEqual(len(data["rows"]),3)
            for row in data["rows"]:
                n=oracle[row["label"]];self.assertAlmostEqual(row["value"],n,places=8)
                self.assertEqual(row["display"],str(n)+",0 deg")
                self.assertEqual(row["method_id"],"DC_LAB_"+method+"_"+row["label"]+"_V2")
            self.browser(req,data)
            folder=Path(tempfile.mkdtemp(dir=root,prefix="pdf-"))
            for renderer in ("weasyprint","reportlab"):
                with self.subTest(renderer=renderer):
                    pdf=render_lab_pdf(data,folder,renderer)
                    with pymupdf.open(pdf) as doc:
                        self.assertGreater(len(doc),0)
                        text=" ".join(" ".join(page.get_text().split()) for page in doc)
                        self.assertIn("LAB NON CLINIQUE",text)
                        # The actual HTML template localizes the state; ReportLab prints the enum.
                        self.assertIn("DOCUMENT CLINIQUE INCOMPLET" if renderer=="weasyprint" else "État documentaire : INCOMPLETE",text)
                        self.assertIn("CLINICAL_AUTHORITY_FALSE",text)
                        self.assertIn(f"ÉTUDE CÉPHALO ID : {sid} | RÉVISION : {req['revision']}",text.upper())
                        self.assertIn("LAB NON CLINIQUE | "+method+" | "+(plane or "NONE"),text)
                        self.assertNotIn("987654321",text)
                        # Extract real visible PDF text by row bounding box, not embedded metadata.
                        for row in data["rows"]:
                            matches=[]
                            for page in doc:
                                for rect in page.search_for(row["display"]):
                                    band=pymupdf.Rect(0,rect.y0-5,page.rect.width,rect.y1+5)
                                    line=page.get_textbox(band)
                                    if row["label"] in line:matches.append(line)
                            self.assertEqual(len(matches),1,(renderer,row,matches,text))
                            self.assertIn(row["label"]+" V2"," ".join(matches[0].split()))
                            self.assertIn("LAB NON CLINIQUE"," ".join(matches[0].split()))
            with Session(engine) as db:
                self.assertEqual(db.get(models.CephaloAnalysis,sid).angles_data[KEY],entry)
        def test_steiner_full(self):self.positive("STEINER",None,{"ANB":2,"SNA":82,"SNB":80})
        def test_tweed_tangent_full(self):self.positive("TWEED",DEFAULT,{"FMA":25,"IMPA":90,"FMIA":65})
        def test_tweed_go_me_full(self):self.positive("TWEED",ALTERNATE,{"FMA":35,"IMPA":80,"FMIA":65})
        def test_stale(self):
            e,r=fixture(revision=4,edit=True);persist(e)
            self.check_block(reason="STALE");self.browser(self.req)
            out=self.api(r);self.assertEqual(out.status_code,200);self.assertNotEqual(out.json()["binding_sha256"],self.req["binding_sha256"])
        def test_bad_scope(self):self.check_block({**self.req,"patient":other},reason="SCOPE")
        def test_bad_digest(self):self.check_block({**self.req,"binding_sha256":"0"*64},reason="DIGEST")
        def test_bad_method(self):self.check_block({**self.req,"method":"TWEED"},reason="METHOD_PLANE")
        def test_bad_plane(self):self.check_block({**self.req,"plane":DEFAULT},reason="METHOD_PLANE")
        def test_client_injection(self):self.check_block({**self.req,"values":[987654321]},code=422)
        def test_receipt_revoked(self):
            self.entry["snapshot"]["receipt"]["state"]="REVOKED";persist(self.entry);self.check_block(reason="RECEIPT_DENIED")
        def test_missing_landmark(self):
            self.entry["snapshot"]["current_refs"].remove("REF:A");persist(self.entry);self.check_block(reason="LANDMARK_MISSING")
        def test_null_landmark(self):
            self.entry["snapshot"]["landmarks"][0]["xy"]=[None,10];persist(self.entry);self.check_block(reason="LANDMARK_COORDINATES")
        def test_source_tampered(self):
            old=encrypted_path.read_bytes()
            try:
                encrypted_path.write_bytes(old[:-1]+bytes([old[-1]^1]));self.check_block(reason="SOURCE")
            finally:encrypted_path.write_bytes(old)
        def test_rounding(self):
            for a,b in [(2.25,"2,3"),(-2.25,"-2,3"),(-.04,"0,0"),(.05,"0,1"),(0,"0,0"),(82.123456,"82,1")]:self.assertEqual(display(a),b)
            for a in (None,math.nan,math.inf,True,"1"):
                with self.assertRaises(Blocked):display(a)
        def test_db_encryption(self):
            with Session(engine) as db:self.assertEqual(db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one(),"ok")
            self.assertNotEqual(dbpath.read_bytes()[:16],b"SQLite format 3\x00")
            with sqlite3.connect(dbpath) as plain:
                with self.assertRaises(sqlite3.DatabaseError):plain.execute("SELECT * FROM patients").fetchall()
            self.assertTrue(encrypted_path.read_bytes().startswith(b"DCM1"))
    try:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
        assert result.wasSuccessful()
        print("PARITY02_SQLCIPHER_HTTP_CHROMIUM_TWO_PDF_LAB_PASS",flush=True)
    finally:
        server.should_exit=True;thread.join(15);assert not thread.is_alive()
        sock.close();engine.dispose()
assert not root.exists()
print("PARITY02_TEMP_CLEANUP_PASS",flush=True)
