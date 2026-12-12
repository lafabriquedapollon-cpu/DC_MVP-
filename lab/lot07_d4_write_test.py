"""Actual SQLCipher and ORM, real archive row lock; synthetic study only."""
import copy
import hashlib
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier
assert os.environ.get("GITHUB_ACTIONS")=="true"
assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
assert os.environ.get("ENVIRONMENT")=="lot07_write_rehearsal"
runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory(prefix="lot07-write-rehearsal-",dir=runner) as tmp:
    root=Path(tmp).resolve()
    assert root.parent==runner and not list(root.iterdir())
    (root/"media").mkdir()
    (root/"empty.env").touch()
    os.environ.update(MEDIA_ROOT=str(root/"media"),DATABASE_URL="sqlite:///:memory:",
        DIGITALCROWN_ENV_FILE=str(root/"empty.env"),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),
        SECRET_KEY=secrets.token_hex(32))
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    from backend import models
    from cephalo_write_v2_lab import KEY,digest,transact,Rejected
    import pymupdf
    class Gate(unittest.TestCase):
        def setUp(self):
            self.folder=Path(tempfile.mkdtemp(prefix="case-",dir=root))
            self.path=self.folder/"lab.db"
            key=secrets.token_hex(32)
            path=self.path
            def connect():
                c=cipher.connect(str(path))
                c.execute("PRAGMA key = '"+key+"'")
                c.execute("PRAGMA foreign_keys=ON")
                assert c.execute("PRAGMA cipher_version").fetchone()[0]
                assert c.execute("PRAGMA foreign_keys").fetchone()==(1,)
                return c
            self.engine=create_engine("sqlite://",module=cipher,creator=connect,poolclass=NullPool)
            models.Base.metadata.create_all(self.engine,tables=[models.User.__table__,models.Patient.__table__,
                models.CephaloAnalysis.__table__,models.DocumentArchive.__table__])
            with Session(self.engine) as db:
                users=[models.User(email=f"lab-{i}@example.invalid",hashed_password="disabled-lab",
                       role=models.UserRole.DENTISTE) for i in range(2)]
                db.add_all(users);db.flush();self.a,self.b=[u.id for u in users]
                patients=[models.Patient(nom="SYNTHETIC",prenom=str(i),date_naissance=datetime(2000,1,1),
                    sexe="M",employer_id=t) for i,t in enumerate((self.a,self.a,self.b))]
                db.add_all(patients);db.flush();self.p,self.q,self.r=[p.id for p in patients]
                s=models.CephaloAnalysis(patient_id=self.p,image_original_path="synthetic/not-read.png",
                    landmarks_data={"S":[10,20]},angles_data={KEY:{"case":"LAB","source":"fixture-only",
                    "method":"LAB_METHOD_A","revision":1,"digest":"","audit":[],
                    "dependent":{"status":"LAB_CURRENT","value":12},
                    "receipt":{"status":"LAB_CURRENT"},"independent":{"fixture_note":"unchanged"}},"legacy":{"keep":True}})
                db.add(s);db.flush();self.study=s.id
                g=copy.deepcopy(s.angles_data);g[KEY]["digest"]=digest(s);s.angles_data=g
                db.commit()
            self.pdf=self.folder/"fixture.pdf"
            with pymupdf.open() as doc:
                page=doc.new_page();page.insert_text((72,72),"SYNTHETIC LAB ONLY");doc.save(str(self.pdf))
            self.raw=self.pdf.read_bytes()
            self.fixture=(str(self.pdf),hashlib.sha256(self.raw).hexdigest(),len(self.raw))
            self.initial=self.snapshot()
        def tearDown(self):
            self.engine.dispose()
        def snapshot(self):
            with Session(self.engine) as db:
                a=db.get(models.CephaloAnalysis,self.study)
                rows=db.query(models.DocumentArchive).order_by(models.DocumentArchive.id).all()
                return copy.deepcopy(dict(landmarks=a.landmarks_data,ratio=a.mm_per_pixel,
                    calibrated=a.is_calibrated,calibration=a.calibration_data,angles=a.angles_data,
                    digest=digest(a),archives=[(r.id,r.file_hash,r.file_size,r.clinical_data) for r in rows]))
        def call(self,action="landmark",value=None,snap=None,**kw):
            s=self.initial if snap is None else snap
            args=dict(tenant=self.a,patient=self.p,study=self.study,actor=self.a,
                expected_revision=s["angles"][KEY]["revision"],expected_digest=s["digest"],
                action=action,value=[11,21] if value is None and action=="landmark" else value,
                archive_fixture=self.fixture)
            args.update(kw)
            return transact(self.engine,**args)
        def reject(self,reason,**kw):
            before=self.snapshot()
            with self.assertRaisesRegex(Rejected,"^"+reason+"$"):self.call(**kw)
            self.assertEqual(before,self.snapshot())
        def race(self,x,y):
            barrier=Barrier(2)
            def work(args):
                barrier.wait(timeout=10)
                try:return ("ok",self.call(**args))
                except Rejected as e:return ("refused",str(e))
            with ThreadPoolExecutor(max_workers=2) as pool:
                fs=[pool.submit(work,args) for args in (x,y)]
                return [f.result(timeout=40) for f in fs]
        def assert_edit(self):
            s=self.snapshot();g=s["angles"][KEY]
            self.assertEqual(g["revision"],2);self.assertEqual(g["digest"],s["digest"])
            self.assertEqual(g["dependent"],{"status":"NOT_COMPUTABLE","value":None})
            self.assertEqual(g["receipt"],{"status":"INVALIDATED","previous_revision":1})
            self.assertEqual(g["independent"],self.initial["angles"][KEY]["independent"])
            self.assertEqual(s["angles"]["legacy"],self.initial["angles"]["legacy"])
            self.assertEqual(len(g["audit"]),1);self.assertEqual(g["audit"][0]["actor"],self.a)
            self.assertEqual(g["audit"][0]["before"],self.initial["digest"])
            self.assertEqual(g["audit"][0]["after"],s["digest"])
            return s
        def test_edit(self):
            self.assertEqual(self.call(),2);self.assertEqual(self.assert_edit()["landmarks"],{"S":[11,21]})
        def test_calibration(self):
            self.call(action="calibration",value=.2);s=self.assert_edit()
            self.assertEqual(s["ratio"],.2);self.assertFalse(s["calibrated"])
        def test_method(self):
            self.call(action="method",value="LAB_METHOD_B")
            self.assertEqual(self.assert_edit()["angles"][KEY]["method"],"LAB_METHOD_B")
        def test_stale(self):
            self.call();self.reject("STALE")
        def test_bad_digest(self):self.reject("STALE",expected_digest="0"*64)
        def test_scope_tenant(self):self.reject("SCOPE",tenant=self.b)
        def test_scope_patient(self):self.reject("SCOPE",patient=self.q)
        def test_scope_study(self):self.reject("SCOPE",study=999999)
        def test_actor_foreign(self):self.reject("ACTOR",actor=self.b)
        def test_actor_revoked(self):
            with Session(self.engine) as db:
                db.get(models.User,self.a).is_active=False;db.commit()
            self.reject("ACTOR")
        def test_invalid_landmark(self):self.reject("LANDMARK",value=[96,20])
        def test_invalid_calibration(self):self.reject("CALIBRATION",action="calibration",value=0)
        def test_rollback_after_flush(self):self.reject("INJECTED",fail_after_flush=True)
        def test_archive_rollback(self):self.reject("INJECTED",action="archive",fail_after_flush=True)
        def test_two_writers(self):
            out=self.race(dict(value=[12,22]),dict(value=[13,23]))
            self.assertCountEqual(out,[("ok",2),("refused","STALE")])
            self.assertIn(self.assert_edit()["landmarks"],[{"S":[12,22]},{"S":[13,23]}])
        def test_edit_vs_calibration(self):
            out=self.race(dict(value=[12,22]),dict(action="calibration",value=.3))
            self.assertCountEqual(out,[("ok",2),("refused","STALE")])
            s=self.assert_edit()
            self.assertTrue((s["landmarks"]=={"S":[12,22]}) != (s["ratio"]==.3))
        def test_archive_first_preserved(self):
            self.call(action="archive");arch=self.snapshot()["archives"]
            self.assertEqual(len(arch),1);self.call()
            self.assertEqual(self.assert_edit()["archives"],arch);self.assertEqual(self.pdf.read_bytes(),self.raw)
        def test_edit_first_reject_archive(self):
            self.call();self.reject("STALE",action="archive")
            self.reject("UNAVAILABLE",action="archive",snap=self.snapshot())
        def test_archive_vs_edit(self):
            out=self.race(dict(action="archive"),dict(value=[12,22]))
            self.assertEqual(out[1],("ok",2))
            self.assertIn(out[0],[("ok",1),("refused","STALE")])
            s=self.assert_edit()
            self.assertEqual(len(s["archives"]),int(out[0]==("ok",1)))
            if s["archives"]:self.assertEqual(s["archives"][0][3]["lab_revision"],1)
            self.assertEqual(self.pdf.read_bytes(),self.raw)
        def test_duplicate_archive(self):
            self.call(action="archive");self.reject("ALREADY_ARCHIVED",action="archive")
        def test_aba(self):
            self.call(value=[12,22]);self.call(value=[10,20],snap=self.snapshot())
            s=self.snapshot();self.assertEqual(s["digest"],self.initial["digest"])
            self.assertEqual(s["angles"][KEY]["revision"],3);self.reject("STALE")
        def test_reopen_encrypted(self):
            self.call();self.engine.dispose();self.assert_edit()
            with Session(self.engine) as db:
                self.assertEqual(db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one(),"ok")
                self.assertTrue(db.connection().exec_driver_sql("PRAGMA cipher_version").scalar_one())
            self.assertNotEqual(self.path.read_bytes()[:16],b"SQLite format 3\x00")
            with sqlite3.connect(self.path) as plain:
                with self.assertRaises(sqlite3.DatabaseError):plain.execute("SELECT * FROM patients").fetchall()
        def test_archive_tamper(self):
            self.pdf.write_bytes(self.raw+b"x");self.reject("ARCHIVE_INTEGRITY",action="archive")
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
    assert result.wasSuccessful()
    print("WRITE02_REAL_SQLCIPHER_CAS_LAB_PASS",flush=True)
assert not root.exists()
print("WRITE02_TEMP_CLEANUP_PASS",flush=True)
