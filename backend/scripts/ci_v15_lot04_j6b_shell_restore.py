"""J6-B exact real shell archive restore, synthetic CI only."""
from hashlib import sha256
import json,os,shutil,subprocess,sys
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlalchemy as sa
from backend import database
from backend.core.runtime_safety import database_target_fingerprint
from backend.scripts import ci_v15_lot04_j4b4_restore as oracle
from backend.services import document_issue_receipts_v15 as ledger

def main():
    assert os.environ.get("DC_TEST_SCOPE")=="cycle-ui-after"
    root=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True)
    lab=oracle.LAB
    assert lab.parent==Path(os.environ["RUNNER_TEMP"]).resolve()
    cases=json.loads((root/"j6b-shell-issued.json").read_text())
    assert len(cases)==5 and {x["kind"] for x in cases}==ledger.KINDS
    assert len({x["receipt"] for x in cases})==5
    expected_receipts=[]
    with database.SessionLocal() as db:
        ledger._require_lab(db)
        t=ledger._table(db,ledger.TABLE_NAME)
        a=ledger._table(db,"document_archives")
        k=ledger._table(db,ledger.KEY_TABLE_NAME)
        assert db.execute(sa.select(sa.func.count()).select_from(t)).scalar_one()==5
        assert db.execute(sa.select(sa.func.count()).select_from(k)).scalar_one()==5
        for x in cases:
            row=db.execute(sa.select(t).where(t.c.id==x["receipt"])).mappings().one()
            assert row["status"]=="COMPLETED" and row["proof_id"]==x["proof"]
            assert row["document_kind"]==x["kind"] and row["patient_id"]==x["patientId"]
            assert row["document_revision"]==x["revision"] and row["document_sha256"]==x["sha256"] and row["document_size"]==x["size"]
            arch=db.execute(sa.select(a).where(a.c.id==row["archive_id"])).mappings().one()
            assert arch["file_hash"]==x["sha256"] and arch["file_size"]==x["size"]
            file=oracle.ROOT/arch["file_path"].removeprefix("static/")
            assert file.is_relative_to(oracle.ROOT/"archives") and not file.is_symlink()
            content=file.read_bytes()
            assert len(content)==x["size"] and sha256(content).hexdigest()==x["sha256"]
            legacy=list((oracle.ROOT/"documents").rglob(file.name))
            assert len(legacy)==int(x["kind"]!="libre")
            assert not legacy or legacy[0].read_bytes()==content
            expected_receipts.append([row["actor_id"],row["workstation_id"],row["patient_id"],row["id"],"VERIFIED_COMPLETED_SNAPSHOT"])
    oracle.integrity()
    expected={"tables":oracle.snapshot(),"media":oracle.inventory(),"receipts":expected_receipts}
    with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        result=conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()
        assert tuple(result)==(0,0,0)
    database.engine.dispose()
    dbpath=lab/"fresh-rehearsal.db"
    wal=Path(str(dbpath)+"-wal")
    assert not wal.exists() or wal.stat().st_size==0
    assert dbpath.read_bytes()[:16]!=b"SQLite format 3\x00"
    with TemporaryDirectory(prefix="dc-j6b-restore-",dir=os.environ["RUNNER_TEMP"]) as tmp:
        restore=Path(tmp)
        restored_db=restore/dbpath.name
        shutil.copyfile(dbpath,restored_db)
        shutil.copytree(oracle.ROOT,restore/"rehearsal-media")
        assert sha256(restored_db.read_bytes()).digest()==sha256(dbpath.read_bytes()).digest()
        (restore/"expected.json").write_text(json.dumps(expected))
        home=restore/"home"
        home.mkdir()
        for part in ("config","runtime","data"):
            (home/part).mkdir()
        url="sqlite:///"+str(restored_db)
        env=dict(os.environ,DC_LAB_ROOT=str(restore),MEDIA_ROOT=str(restore/"rehearsal-media"),DATABASE_URL=url,
                 DIGITALCROWN_ISOLATION_DB_FINGERPRINT=database_target_fingerprint(url),
                 HOME=str(home),XDG_CONFIG_HOME=str(home/"config"),XDG_RUNTIME_DIR=str(home/"runtime"),XDG_DATA_HOME=str(home/"data"))
        proc=subprocess.run([sys.executable,"-m","backend.scripts.ci_v15_lot04_j4b4_restore","--restore"],env=env,capture_output=True,text=True,timeout=90)
        assert proc.returncode==0 and "RESTORED_DB_MEDIA_RECEIPTS_PASS" in proc.stdout,"isolated restore failed"
    (root/"j6b-restore-proof.json").write_text(json.dumps({"five_exact_archives":True,"five_receipts":True,"five_keys":True,"encrypted_database":True,"isolated_restore":True,"integrity":True,"media_count":len(expected["media"])}))
    print("J6B_SHELL_EXACT_FIVE_RESTORE_PASS",flush=True)
if __name__=="__main__":
    main()
