"""W1 native Windows J4 transaction and competing-process negatives."""
import os
from pathlib import Path
import subprocess

from backend import database, models
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4
from backend.scripts.ci_v15_lot04_j4b6_filesystem import case, paths, receipt, effect, ROOT, LAB
from backend.scripts.ci_v15_lot04_j4_windows_primitives import child
from backend.services.document_issue_recovery_v15 import inspect_receipt

assert os.name == "nt"

def rejected(args,data,kind,checkpoint):
    try:
        effect(args,data,kind,checkpoint)
    except (OSError,RuntimeError):
        pass
    else:
        raise AssertionError("Unexpected committed effect")
    row = receipt(args)
    assert row["status"] == "PROCESSING"
    with database.SessionLocal() as db:
        assert db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count() == 0
    assert inspect_receipt(args[0],args[1],args[2],row["id"])["outcome"] == "HOLD_MANUAL_REVIEW"
    assert effect(args,data,kind)["outcome"] == "HOLD_MANUAL_REVIEW"

def main():
    fixture._install_candidate_schema()
    d4.prepare_fonts()
    args,data = case("w1-lock","certificat")
    calls = []
    def lock_probe(stage):
        if stage != "before_commit":
            return
        primary,legacy = paths(args,"certificat")
        for p in (primary,legacy):
            for mode in ("write","delete","rename"):
                assert child(mode,p,LAB/"unexpected-rename").startswith("DENIED "), mode
                calls.append(mode)
            assert child("rename",p.parent,LAB/"unexpected-parent").startswith("DENIED ")
            calls.append("parent")
    res = effect(args,data,"certificat",lock_probe)
    assert len(calls) == 8 and res["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
    primary,legacy = paths(args,"certificat")
    assert primary.read_bytes() == legacy.read_bytes() == data
    print("J4W1_DUAL_WRITE_LOCKED_COMMIT_PASS",flush=True)
    legacy.write_bytes(b"ALTERED SYNTHETIC")
    assert inspect_receipt(args[0],args[1],args[2],res["receipt_id"])["outcome"] == "HOLD_MANUAL_REVIEW"
    assert effect(args,data,"certificat")["outcome"] == "HOLD_MANUAL_REVIEW"
    assert legacy.read_bytes() == b"ALTERED SYNTHETIC"
    print("J4W1_POSTCOMMIT_LEGACY_HOLD_PASS",flush=True)
    for target in ("primary","legacy"):
        args,data = case("w1-collision-"+target,"certificat")
        touched=[]
        def collision(stage):
            if stage == "before_file_create":
                p=paths(args,"certificat")[int(target=="legacy")]
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(b"SENTINEL")
                touched.append(p)
        rejected(args,data,"certificat",collision)
        assert len(touched)==1 and touched[0].read_bytes()==b"SENTINEL"
        print("J4W1_"+target.upper()+"_COLLISION_PASS",flush=True)
    args,data = case("w1-junction","libre")
    sentinel=LAB/"junction-sentinel"
    sentinel.mkdir()
    links=[]
    def junction(stage):
        if stage=="before_file_create":
            p=paths(args,"libre")[0].parent
            p.parent.mkdir(parents=True,exist_ok=True)
            proc=subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(p),str(sentinel)],
                                capture_output=True,timeout=20)
            assert proc.returncode==0
            links.append(p)
    try:
        rejected(args,data,"libre",junction)
        assert len(links)==1 and not list(sentinel.iterdir())
    finally:
        for p in links:
            os.rmdir(p)
    print("J4W1_JUNCTION_NO_ESCAPE_PASS",flush=True)
    args,data=case("w1-link","libre")
    link=LAB/"extra-link.pdf"
    outcomes=[]
    def link_probe(stage):
        if stage=="before_commit":
            outcomes.append(child("link",paths(args,"libre")[0],link))
    try:
        res=effect(args,data,"libre",link_probe)
    except (OSError,RuntimeError):
        assert outcomes==["APPLIED"] and link.exists()
        row=receipt(args)
        assert row["status"]=="PROCESSING"
        with database.SessionLocal() as db:
            assert db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count()==0
        assert effect(args,data,"libre")["outcome"]=="HOLD_MANUAL_REVIEW"
    else:
        assert len(outcomes)==1 and outcomes[0].startswith("DENIED ")
        assert res["outcome"]=="VERIFIED_COMPLETED_SNAPSHOT" and not link.exists()
    print("J4W1_HARDLINK_DENIED_OR_ROLLED_BACK_PASS",flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4W1_SQLCIPHER_INTEGRITY_PASS",flush=True)

if __name__ == "__main__":
    main()
