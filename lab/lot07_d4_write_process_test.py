"""D4-WRITE-03: spawned-process SQLCipher transaction qualification, synthetic only."""
import copy
import hashlib
import multiprocessing as mp
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

def isolated():
    assert os.environ.get("GITHUB_ACTIONS")=="true"
    assert os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
    assert os.environ.get("ENVIRONMENT")=="lot07_write_rehearsal"

def make_engine(path,key):
    isolated()
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    def connect():
        c=cipher.connect(str(path))
        c.execute("PRAGMA key = '"+key+"'")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=FULL")
        assert c.execute("PRAGMA cipher_version").fetchone()[0]
        assert c.execute("PRAGMA foreign_keys").fetchone()==(1,)
        assert c.execute("PRAGMA synchronous").fetchone()==(2,)
        return c
    return create_engine("sqlite://",module=cipher,creator=connect,poolclass=NullPool)

def worker(path,key,args,pipe,pause_flush=False,pause_commit=False):
    isolated()
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from cephalo_write_v2_lab import transact,Rejected
    engine=make_engine(path,key)
    # Observe the actual shared archive lock SQL, not a process lock.
    @event.listens_for(engine,"before_cursor_execute")
    def attempted(conn,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith("UPDATE CEPHALO_ANALYSES") and "image_original_path" in statement:
            pipe.send(("lock_attempt",os.getpid()))
    @event.listens_for(engine,"after_cursor_execute")
    def acquired(conn,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith("UPDATE CEPHALO_ANALYSES") and "image_original_path" in statement:
            pipe.send(("lock_acquired",os.getpid()))
    if pause_flush:
        @event.listens_for(Session,"after_flush_postexec")
        def hold(session,context):
            pipe.send(("flushed",os.getpid()))
            if not pipe.poll(20) or pipe.recv()!="commit":
                raise RuntimeError("LAB synchronization failed")
    try:
        pipe.send(("ready",os.getpid()))
        if not pipe.poll(20) or pipe.recv()!="go":
            raise RuntimeError("LAB start failed")
        try:
            revision=transact(engine,**args)
            if pause_commit:
                pipe.send(("committed_before_ack",os.getpid()))
                if not pipe.poll(20) or pipe.recv()!="ack":
                    raise RuntimeError("LAB ack synchronization failed")
            pipe.send(("result",("ok",revision)))
        except Rejected as exc:
            pipe.send(("result",("refused",str(exc))))
    finally:
        engine.dispose()
        pipe.close()

class Gate(unittest.TestCase):
    def setUp(self):
        from sqlalchemy.orm import Session
        from backend import models
        from cephalo_write_v2_lab import KEY,digest
        import pymupdf
        self.children=[]
        self.addCleanup(self.cleanup)
        self.folder=Path(tempfile.mkdtemp(prefix="case-",dir=ROOT))
        self.path=self.folder/"lab.db"
        self.key=secrets.token_hex(32)
        self.engine=make_engine(self.path,self.key)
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
                "dependent":{"status":"LAB_CURRENT","value":12},"receipt":{"status":"LAB_CURRENT"},
                "independent":{"fixture_note":"unchanged"}},"legacy":{"keep":True}})
            db.add(s);db.flush();self.study=s.id
            g=copy.deepcopy(s.angles_data);g[KEY]["digest"]=digest(s);s.angles_data=g;db.commit()
        self.pdf=self.folder/"fixture.pdf"
        with pymupdf.open() as doc:
            page=doc.new_page();page.insert_text((72,72),"SYNTHETIC LAB ONLY");doc.save(str(self.pdf))
        self.raw=self.pdf.read_bytes()
        self.fixture=(str(self.pdf),hashlib.sha256(self.raw).hexdigest(),len(self.raw))
        self.initial=self.snapshot()
    def cleanup(self):
        for p,pipe in self.children:
            if p.is_alive():p.kill()
            p.join(10)
            assert not p.is_alive()
            pipe.close()
            p.close()
        if hasattr(self,"engine"):self.engine.dispose()
    def snapshot(self):
        from sqlalchemy.orm import Session
        from backend import models
        from cephalo_write_v2_lab import digest
        with Session(self.engine) as db:
            a=db.get(models.CephaloAnalysis,self.study)
            rows=db.query(models.DocumentArchive).order_by(models.DocumentArchive.id).all()
            return copy.deepcopy(dict(landmarks=a.landmarks_data,ratio=a.mm_per_pixel,
                calibrated=a.is_calibrated,calibration=a.calibration_data,angles=a.angles_data,
                digest=digest(a),archives=[(r.id,r.file_hash,r.file_size,r.clinical_data) for r in rows]))
    def args(self,action="landmark",value=None,snap=None,**kw):
        from cephalo_write_v2_lab import KEY
        s=self.initial if snap is None else snap
        out=dict(tenant=self.a,patient=self.p,study=self.study,actor=self.a,
            expected_revision=s["angles"][KEY]["revision"],expected_digest=s["digest"],action=action,
            value=[11,21] if value is None and action=="landmark" else value,archive_fixture=self.fixture)
        out.update(kw);return out
    def start(self,args,hold=False,ack=False):
        ctx=mp.get_context("spawn")
        parent,child=ctx.Pipe()
        p=ctx.Process(target=worker,args=(str(self.path),self.key,args,child,hold,ack))
        p.start();child.close();self.children.append((p,parent))
        self.marker((p,parent),"ready")
        parent.send("go")
        return p,parent
    def read(self,pair):
        p,pipe=pair
        self.assertTrue(pipe.poll(40),"child did not report expected event")
        return pipe.recv()
    def marker(self,pair,name):
        p,_=pair
        self.assertEqual(self.read(pair),(name,p.pid))
        self.assertNotEqual(p.pid,os.getpid())
    def result(self,pair):
        p,_=pair
        kind,data=self.read(pair);self.assertEqual(kind,"result")
        p.join(10);self.assertEqual(p.exitcode,0)
        return data
    def single(self,**args):
        pair=self.start(self.args(**args))
        self.marker(pair,"lock_attempt");self.marker(pair,"lock_acquired")
        return self.result(pair)
    def ordered(self,first,second,abort=False):
        a=self.start(self.args(**first),hold=True)
        self.marker(a,"lock_attempt");self.marker(a,"lock_acquired");self.marker(a,"flushed")
        b=self.start(self.args(**second))
        self.assertNotEqual(a[0].pid,b[0].pid)
        self.marker(b,"lock_attempt")
        # B has reached SQL execution while A has flushed but not committed.
        self.assertFalse(b[1].poll(.25),"second writer unexpectedly acquired held write lock")
        if abort:
            a[0].kill();a[0].join(10);self.assertEqual(a[0].exitcode,-9)
            first_result=("killed",None)
        else:
            a[1].send("commit");first_result=self.result(a)
        self.marker(b,"lock_acquired")
        return first_result,self.result(b)
    def verify_edit(self,action="landmark"):
        from cephalo_write_v2_lab import KEY
        self.engine.dispose()
        s=self.snapshot();g=s["angles"][KEY]
        self.assertEqual(g["revision"],2);self.assertEqual(g["digest"],s["digest"])
        self.assertEqual(g["dependent"],{"status":"NOT_COMPUTABLE","value":None})
        self.assertEqual(g["receipt"],{"status":"INVALIDATED","previous_revision":1})
        self.assertEqual(g["independent"],self.initial["angles"][KEY]["independent"])
        self.assertEqual(s["angles"]["legacy"],self.initial["angles"]["legacy"])
        self.assertEqual(len(g["audit"]),1)
        self.assertEqual(g["audit"][0]["action"],action)
        self.assertEqual(g["audit"][0]["before"],self.initial["digest"])
        self.assertEqual(g["audit"][0]["after"],s["digest"])
        self.assertEqual(self.pdf.read_bytes(),self.raw)
        self.integrity()
        return s
    def integrity(self):
        from sqlalchemy.orm import Session
        with Session(self.engine) as db:
            self.assertEqual(db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one(),"ok")
            self.assertTrue(db.connection().exec_driver_sql("PRAGMA cipher_version").scalar_one())
            self.assertEqual(db.connection().exec_driver_sql("PRAGMA synchronous").scalar_one(),2)
        self.assertNotEqual(self.path.read_bytes()[:16],b"SQLite format 3\x00")
        with sqlite3.connect(self.path) as plain:
            with self.assertRaises(sqlite3.DatabaseError):plain.execute("SELECT * FROM patients").fetchall()
    def test_two_edits(self):
        self.assertEqual(self.ordered(dict(value=[12,22]),dict(value=[13,23])),(("ok",2),("refused","STALE")))
        self.assertEqual(self.verify_edit()["landmarks"],{"S":[12,22]})
    def test_edit_before_calibration(self):
        self.assertEqual(self.ordered(dict(value=[12,22]),dict(action="calibration",value=.3)),(("ok",2),("refused","STALE")))
        self.assertIsNone(self.verify_edit()["ratio"])
    def test_calibration_before_edit(self):
        self.assertEqual(self.ordered(dict(action="calibration",value=.3),dict(value=[12,22])),(("ok",2),("refused","STALE")))
        s=self.verify_edit("calibration");self.assertEqual(s["ratio"],.3);self.assertFalse(s["calibrated"])
        self.assertEqual(s["landmarks"],self.initial["landmarks"])
    def test_archive_before_edit(self):
        self.assertEqual(self.ordered(dict(action="archive"),dict(value=[12,22])),(("ok",1),("ok",2)))
        s=self.verify_edit();self.assertEqual(len(s["archives"]),1)
        self.assertEqual(s["archives"][0][3],dict(lab_revision=1,lab_digest=self.initial["digest"],clinical_authority=False))
    def test_edit_before_archive(self):
        self.assertEqual(self.ordered(dict(value=[12,22]),dict(action="archive")),(("ok",2),("refused","STALE")))
        s=self.verify_edit();self.assertEqual(s["archives"],[])
        self.assertEqual(self.single(action="archive",snap=s),("refused","UNAVAILABLE"))
    def test_duplicate_archive(self):
        self.assertEqual(self.ordered(dict(action="archive"),dict(action="archive")),(("ok",1),("refused","ALREADY_ARCHIVED")))
        s=self.snapshot();self.assertEqual(len(s["archives"]),1);self.assertEqual(s["angles"],self.initial["angles"]);self.integrity()
    def test_kill_edit_then_waiting_edit(self):
        self.assertEqual(self.ordered(dict(value=[12,22]),dict(value=[13,23]),abort=True),(("killed",None),("ok",2)))
        self.assertEqual(self.verify_edit()["landmarks"],{"S":[13,23]})
    def test_kill_archive_then_waiting_edit(self):
        self.assertEqual(self.ordered(dict(action="archive"),dict(value=[13,23]),abort=True),(("killed",None),("ok",2)))
        self.assertEqual(self.verify_edit()["archives"],[])
    def test_injected_rollback_cross_process(self):
        self.assertEqual(self.single(fail_after_flush=True),("refused","INJECTED"))
        self.assertEqual(self.snapshot(),self.initial);self.integrity()
        self.assertEqual(self.single(),("ok",2));self.verify_edit()
    def test_kill_after_commit_before_ack(self):
        pair=self.start(self.args(),ack=True)
        self.marker(pair,"lock_attempt");self.marker(pair,"lock_acquired");self.marker(pair,"committed_before_ack")
        pair[0].kill();pair[0].join(10);self.assertEqual(pair[0].exitcode,-9)
        committed=self.verify_edit()
        self.assertEqual(self.single(),("refused","STALE"))
        self.assertEqual(self.snapshot(),committed)
    def test_aba_across_processes(self):
        self.assertEqual(self.single(value=[12,22]),("ok",2))
        self.assertEqual(self.single(value=[10,20],snap=self.snapshot()),("ok",3))
        s=self.snapshot();self.assertEqual(s["digest"],self.initial["digest"])
        self.assertEqual(s["angles"]["lab_write_v2"]["revision"],3)
        self.assertEqual(self.single(),("refused","STALE"));self.assertEqual(s,self.snapshot());self.integrity()

def main():
    global ROOT
    isolated()
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="lot07-write03-",dir=runner) as tmp:
        ROOT=Path(tmp).resolve()
        assert ROOT.parent==runner and not list(ROOT.iterdir())
        (ROOT/"media").mkdir();(ROOT/"empty.env").touch()
        os.environ.update(MEDIA_ROOT=str(ROOT/"media"),DATABASE_URL="sqlite:///:memory:",
            DIGITALCROWN_ENV_FILE=str(ROOT/"empty.env"),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),
            SECRET_KEY=secrets.token_hex(32))
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Gate))
        assert result.wasSuccessful()
        print("WRITE03_REAL_SPAWN_SQLCIPHER_CAS_LAB_PASS",flush=True)
    assert not ROOT.exists()
    print("WRITE03_TEMP_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    main()
