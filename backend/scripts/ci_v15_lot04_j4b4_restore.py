"""J4-B4: five synthetic document kinds and offline coherent restore, Linux LAB."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import sqlalchemy as sa
from reportlab.pdfgen import canvas

from backend import database, models
from backend.core.media_paths import get_media_root
from backend.core.runtime_safety import database_target_fingerprint
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_persistence_v15 import persist_lab_document
from backend.services.document_issue_recovery_v15 import inspect_receipt

LAB = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
ROOT = get_media_root()
NAMES = (ledger.TABLE_NAME, ledger.KEY_TABLE_NAME, "document_archives",
         "document_drafts_v15", "document_validation_v15", "users", "patients",
         "workstation_modes", "actes", "payments", "installment_plans", "installments")


def snapshot():
    with database.SessionLocal() as db:
        return fixture._table_snapshot(db, NAMES)


def inventory():
    return {p.relative_to(ROOT).as_posix(): [p.stat().st_size, sha256(p.read_bytes()).hexdigest()]
            for p in sorted(ROOT.rglob("*")) if p.is_file()}


def integrity():
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()


def restore_check():
    expected = json.loads((LAB / "expected.json").read_text())
    assert snapshot() == expected["tables"]
    assert inventory() == expected["media"]
    for actor, station, patient, rid, verdict in expected["receipts"]:
        assert inspect_receipt(actor, station, patient, rid)["outcome"] == verdict
    integrity()
    print("RESTORED_DB_MEDIA_RECEIPTS_PASS", flush=True)


def main():
    fixture._install_candidate_schema()
    cases = []
    kinds = ("libre", "certificat", "ordonnance", "devis", "honoraires")
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b4-owner@example.test")
        actor = fixture._make_user(db, "j4b4-actor@example.test", owner.id)
        station = fixture._make_station(db, owner.id, "J4B4")
        for label, kind in [(k, k) for k in kinds] + [("hold", "certificat")]:
            patient = fixture._make_patient(db, owner.id, "J4B4-" + label)
            proof, _, _, _ = fixture._make_proof(db, actor, patient, kind=kind)
            out = BytesIO()
            pdf = canvas.Canvas(out)
            pdf.drawString(40, 700, "SYNTHETIC ONLY " + label)
            pdf.save()
            data = out.getvalue()
            t = ledger._table(db, "document_validation_v15")
            db.execute(t.update().where(t.c.id == proof).values(
                preview_sha256=sha256(data).hexdigest(), preview_size=len(data)))
            cases.append((label, kind, [actor.id, station.id, patient.id, proof, 1,
                          str(uuid4()), "j4b4-key-" + label], data))
        db.commit()
    business = ("actes", "payments", "installment_plans", "installments")
    initial = snapshot()
    receipts = []
    for label, kind, args, data in cases:
        if label == "hold":
            def fault(stage):
                if stage == "file_synced":
                    raise RuntimeError("SYNTHETIC_INTERRUPTION")
            try:
                persist_lab_document(*args, data, kind=kind, _checkpoint=fault)
            except RuntimeError as exc:
                assert str(exc) == "SYNTHETIC_INTERRUPTION"
            else:
                raise AssertionError("Expected interrupted transaction")
        else:
            assert persist_lab_document(*args, data, kind=kind)["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
        with database.SessionLocal() as db:
            t = ledger._table(db, ledger.TABLE_NAME)
            row = db.execute(sa.select(t).where(t.c.intent_id == args[5])).mappings().one()
            rid = row["id"]
            archives = db.query(models.DocumentArchive).filter_by(patient_id=args[2]).all()
            assert row["status"] == ("PROCESSING" if label == "hold" else "COMPLETED")
            assert len(archives) == int(label != "hold")
            if archives:
                assert archives[0].document_type == models.DocumentType[ledger.ARCHIVE_TYPES[kind]]
        paths = list((ROOT / "archives" / str(args[2])).rglob("*.pdf"))
        assert len(paths) == 1 and paths[0].read_bytes() == data
        legacy = list((ROOT / "documents").rglob(paths[0].name))
        assert len(legacy) == int(kind != "libre")
        if legacy:
            assert legacy[0].read_bytes() == data
        verdict = "HOLD_MANUAL_REVIEW" if label == "hold" else "VERIFIED_COMPLETED_SNAPSHOT"
        before = inventory()
        assert persist_lab_document(*args, data, kind=kind)["outcome"] == verdict
        assert inventory() == before
        assert inspect_receipt(args[0], args[1], args[2], rid)["outcome"] == verdict
        receipts.append([args[0], args[1], args[2], rid, verdict])
        print("J4B4_" + label.upper() + "_PASS", flush=True)
    assert all(snapshot()[name] == initial[name] for name in business)
    print("J4B4_BUSINESS_UNCHANGED_PASS", flush=True)
    integrity()
    expected = {"tables": snapshot(), "media": inventory(), "receipts": receipts}
    # Quiescent synthetic DB: all workers stopped, checkpoint before copy.
    with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        result = conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()
        assert result[0] == 0 and result[1] == 0 and result[2] == 0
    database.engine.dispose()
    dbpath = LAB / "fresh-rehearsal.db"
    wal = Path(str(dbpath) + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0
    assert dbpath.read_bytes()[:16] != b"SQLite format 3\x00"
    with TemporaryDirectory(prefix="dc-j4b4-restore-", dir=os.environ["RUNNER_TEMP"]) as tmp:
        restore = Path(tmp)
        restored_db = restore / dbpath.name
        shutil.copyfile(dbpath, restored_db)
        shutil.copytree(ROOT, restore / "rehearsal-media")
        assert sha256(restored_db.read_bytes()).digest() == sha256(dbpath.read_bytes()).digest()
        (restore / "expected.json").write_text(json.dumps(expected))
        home = restore / "home"
        home.mkdir()
        for part in ("config", "runtime", "data"):
            (home / part).mkdir()
        url = "sqlite:///" + str(restored_db)
        env = dict(os.environ, DC_LAB_ROOT=str(restore), MEDIA_ROOT=str(restore / "rehearsal-media"),
                   DATABASE_URL=url, DIGITALCROWN_ISOLATION_DB_FINGERPRINT=database_target_fingerprint(url),
                   HOME=str(home), XDG_CONFIG_HOME=str(home / "config"),
                   XDG_RUNTIME_DIR=str(home / "runtime"), XDG_DATA_HOME=str(home / "data"))
        proc = subprocess.run([sys.executable, "-m", "backend.scripts.ci_v15_lot04_j4b4_restore", "--restore"],
                              env=env, capture_output=True, text=True, timeout=90)
        assert proc.returncode == 0, proc.stderr[-3000:]
        assert "RESTORED_DB_MEDIA_RECEIPTS_PASS" in proc.stdout
    print("J4B4_OFFLINE_RESTORE_PASS", flush=True)
    integrity()
    print("J4B4_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--restore"]:
        restore_check()
    else:
        main()
