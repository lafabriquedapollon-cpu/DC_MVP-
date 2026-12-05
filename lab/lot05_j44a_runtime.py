"""Real FastAPI startup/shutdown, actual ORM/SQLCipher and offline backup LAB."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import uuid

from backend.services import offline_backup_runtime_lab as offline


def mark(name):
    print("J44A_" + name + "_PASS", flush=True)


def seed():
    from backend import database, models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user, _make_patient
    _, _, media = offline.guard()
    with database.SessionLocal() as db:
        owner = _make_user(db, "j44a-owner@example.invalid")
        patient = _make_patient(db, owner.id, "J44A-ONLY")
        asset = ClinicalAsset(employer_id=owner.id, patient_id=patient.id, asset_type="PHOTO",
                              source_kind="UPLOAD", source_ref="PATIENT_PROFILE_PHOTO")
        db.add(asset)
        db.flush()
        store_clinical_asset_bytes(db, employer_id=owner.id, patient_id=patient.id,
                                   asset_id=asset.id, content=b"FAKE_J44A_ASSET")
        patient.photo_url = f"/api/patients/{patient.id}/photo"
        config = models.CabinetConfig(owner_id=owner.id, is_initialized=True,
                                      nom_cabinet="J44A SYNTHETIC", nom_praticien="J44A SYNTHETIC")
        db.add(config)
        db.flush()
        def fake(name, value):
            path = media / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
            return name
        config.logo_path = fake("clinics/" + config.public_id + "/logo.png", b"FAKE_LOGO")
        config.letterhead_path = fake("clinics/" + config.public_id + "/letterhead.png", b"FAKE_LETTERHEAD")
        fake("uploads/radios/ceph.png", b"FAKE_CEPH")
        fake("uploads/panoramic/pano.png", b"FAKE_PANO")
        db.add(models.CephaloAnalysis(patient_id=patient.id, image_original_path="radios/ceph.png"))
        db.add(models.PanoramicAnalysis(patient_id=patient.id, image_path="panoramic/pano.png"))
        pdf = b"%PDF-1.4\n% SYNTHETIC BACKUP ONLY\n"
        path = fake("documents/fake.pdf", pdf)
        thumb = fake("documents/fake-thumb.png", b"FAKE_THUMB")
        db.add(models.DocumentArchive(patient_id=patient.id, uploaded_by_id=owner.id,
            document_type=models.DocumentType.DOCUMENT_LIBRE, filename="fake.pdf",
            original_filename="fake.pdf", document_group_id=str(uuid.uuid4()),
            file_hash=hashlib.sha256(pdf).hexdigest(), file_size=len(pdf),
            file_path="static/" + path, thumbnail_path="static/" + thumb))
        db.commit()


def runtime(port, initial):
    # Acquire lock before importing backend.main or database.
    with offline.exclusive(port):
        from backend import database
        from backend.main import app
        import uvicorn
        if initial:
            seed()
        if app.dependency_overrides or database.engine.dialect.driver != "pysqlcipher":
            raise RuntimeError("J44A_RUNTIME_NOT_REAL")
        try:
            uvicorn.run(app, host="127.0.0.1", port=port, lifespan="on", access_log=False,
                        log_level="warning", proxy_headers=False)
        finally:
            database.engine.dispose()


def expected_error(fn, error):
    try:
        fn()
    except (ValueError, RuntimeError) as exc:
        if str(exc) != error:
            raise RuntimeError("UNEXPECTED_REFUSAL:" + str(exc).split(":")[0]) from None
    else:
        raise RuntimeError("EXPECTED_REFUSAL_MISSING:" + error)


def main():
    root, db, media = offline.guard()
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.core.key_material import sqlcipher_passphrase
    key = sqlcipher_passphrase()
    schema, empty = offline.inventory(db, key)
    if any(v for k,v in empty.items() if k != "alembic_version"):
        raise RuntimeError("NOT_FRESH_BASELINE")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    supervisor = RuntimeSupervisor(port, runtime_dir=root / "runtime")
    cabinet = str(uuid.uuid4())
    def start(initial):
        # Child errors deliberately not printed: no secret-bearing runtime logs.
        p = subprocess.Popen([sys.executable, "-B", "-m", "lab.lot05_j44a_runtime",
                              "runtime", str(port), "seed" if initial else "restart"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 90
        while p.poll() is None and time.monotonic() < deadline:
            if supervisor.is_ready():
                return p
            time.sleep(.2)
        if p.poll() is None:
            p.kill()
        p.wait(timeout=10)
        raise RuntimeError("J44A_REAL_RUNTIME_NOT_READY")
    def stop(p):
        if p.poll() is not None:
            raise RuntimeError("J44A_RUNTIME_EXITED_EARLY")
        p.send_signal(signal.SIGTERM)
        try:
            code = p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)
            raise RuntimeError("J44A_RUNTIME_DRAIN_TIMEOUT") from None
        if code not in (0, -signal.SIGTERM):
            raise RuntimeError("J44A_RUNTIME_SHUTDOWN_FAILED")
    p = start(True)
    try:
        mark("REAL_STARTUP")
        expected_error(lambda: offline.backup(port, schema, cabinet), "OFFLINE_RUNTIME_BUSY")
        mark("ACTIVE_RUNTIME_REFUSED")
    finally:
        stop(p)
    offline._sidecars(db)
    # Native SQLCipher: query-only connection refuses an actual write and
    # must clean up its own WAL handles, including after a refused statement.
    from sqlcipher3 import dbapi2 as sqlcipher
    with closing(offline._conn(db, key)) as probe:
        try:
            probe.execute("CREATE TABLE j44a_query_only_probe(x INTEGER)")
        except sqlcipher.OperationalError as exc:
            if "readonly" not in str(exc).lower():
                raise
        else:
            raise RuntimeError("QUERY_ONLY_WRITE_ALLOWED")
    offline._sidecars(db)
    mark("REAL_EXIT_AND_NO_SIDECARS")
    # No runtime connections. All mutation probes use only disposable fixture.
    from sqlcipher3 import dbapi2 as sqlcipher
    def mutate(sql):
        with closing(sqlcipher.connect(str(db))) as conn:
            conn.execute("PRAGMA key = '" + key + "'")
            conn.execute(sql)
            conn.commit()
    missing = media / "uploads/panoramic/pano.png"
    saved = missing.read_bytes()
    missing.unlink()
    try:
        expected_error(lambda: offline.backup(port, schema, cabinet), "OFFLINE_MISSING_REFERENCE")
    finally:
        missing.write_bytes(saved)
    offline._sidecars(db)
    mark("MISSING_LEGACY_MEDIA_REFUSED")
    pdf = media / "documents/fake.pdf"
    saved = pdf.read_bytes()
    pdf.write_bytes(b"FAKE_CHANGED")
    try:
        expected_error(lambda: offline.backup(port, schema, cabinet), "OFFLINE_DOCUMENT_HASH")
    finally:
        pdf.write_bytes(saved)
    offline._sidecars(db)
    mark("DOCUMENT_CORRUPTION_REFUSED")
    mutate("CREATE TABLE j44a_unknown (x TEXT)")
    try:
        expected_error(lambda: offline.backup(port, schema, cabinet), "OFFLINE_SCHEMA_DRIFT")
        mutate("INSERT INTO j44a_unknown VALUES ('FAKE_UNCLASSIFIED')")
        expected_error(lambda: offline.backup(port, schema, cabinet),
                       "OFFLINE_UNREVIEWED_POPULATED_TABLE:j44a_unknown")
    finally:
        mutate("DROP TABLE j44a_unknown")
    mark("UNKNOWN_SCHEMA_AND_POPULATED_TABLE_REFUSED")
    # Independent process contends for the same native lock during maintenance.
    with offline.exclusive(port):
        challenger = subprocess.run([sys.executable, "-B", "-m", "lab.lot05_j44a_runtime",
                                     "contend", str(port)], capture_output=True, timeout=15)
        if challenger.returncode != 0 or challenger.stdout.strip() != b"J44A_LOCK_REFUSED":
            raise RuntimeError("MAINTENANCE_LOCK_NOT_EXCLUSIVE")
    mark("MAINTENANCE_LOCK_EXCLUSIVE")
    result = offline.backup(port, schema, cabinet)
    if result["status"] != "OFFLINE_RUNTIME_LAB_VERIFIED" or result["cabinet_backup_verified"]:
        raise RuntimeError("FALSE_CABINET_STATUS")
    expected = {"cephalo_analyses.image_original_path":1, "panoramic_analyses.image_path":1,
                "cabinet_configs.logo_path":1, "cabinet_configs.letterhead_path":1,
                "document_archives.file_path":1, "document_archives.thumbnail_path":1,
                "patients.photo_url":1, "clinical_assets.storage_key":1}
    if result["reference_counts"] != expected or result["files"] != 7:
        raise RuntimeError("REFERENCE_ORACLE_MISMATCH")
    print("J44A_SCHEMA_INVENTORY tables=" + str(result["tables"]) + " columns=" +
          str(result["columns"]) + " references=8 files=7", flush=True)
    mark("PAIR_RESTORED_ALL_ROWS_SCHEMA_REFERENCES")
    p = start(False)
    try:
        mark("REAL_RESTART")
    finally:
        stop(p)
    mark("FINAL_CLEAN_SHUTDOWN")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "runtime":
        runtime(int(sys.argv[2]), sys.argv[3] == "seed")
    elif len(sys.argv) == 3 and sys.argv[1] == "contend":
        expected_error(lambda: offline.backup(int(sys.argv[2]), {}, str(uuid.uuid4())),
                       "OFFLINE_RUNTIME_BUSY")
        print("J44A_LOCK_REFUSED")
    else:
        main()
