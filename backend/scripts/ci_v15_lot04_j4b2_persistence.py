"""J4-B2 native process interruption test; disposable synthetic LAB only."""
import json
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import signal
import subprocess
import sys
from uuid import uuid4

import sqlalchemy as sa
from reportlab.pdfgen import canvas
from backend import database, models
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4fixture
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_persistence_v15 import persist_lab_libre
from backend.services.document_issue_recovery_v15 import inspect_receipt
from backend.core.media_paths import get_media_root


def child(label):
    d4fixture.prepare_fonts()
    args = json.loads(os.environ["J4B2_SYNTH_ARGS"])
    data = (Path(os.environ["DC_LAB_ROOT"]) / ("fixture-" + label + ".pdf")).read_bytes()
    def checkpoint(stage):
        if stage == label:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes
                k = ctypes.WinDLL("kernel32", use_last_error=True)
                k.GetCurrentProcess.restype = wintypes.HANDLE
                k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
                k.TerminateProcess.restype = wintypes.BOOL
                k.TerminateProcess(k.GetCurrentProcess(), 77)
                raise RuntimeError("TerminateProcess unexpectedly returned")
            os.kill(os.getpid(), signal.SIGKILL)
    result = persist_lab_libre(*args, data, _checkpoint=checkpoint)
    print(json.dumps(result), flush=True)


def main():
    fixture._install_candidate_schema()
    d4fixture.prepare_fonts()
    labels = ("reserved", "file_written", "file_synced", "before_commit", "after_commit", "normal")
    cases = {}
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b2-owner@example.test")
        actor = fixture._make_user(db, "j4b2-actor@example.test", owner.id)
        station = fixture._make_station(db, owner.id, "J4B2")
        for label in labels:
            patient = fixture._make_patient(db, owner.id, "J4B2-" + label)
            out = BytesIO()
            pdf = canvas.Canvas(out)
            pdf.drawString(40, 700, "SYNTHETIC ONLY " + label)
            pdf.save()
            data = out.getvalue()
            p = Path(os.environ["DC_LAB_ROOT"]) / ("fixture-" + label + ".pdf")
            p.write_bytes(data)
            proof, session = d4fixture.confirmed(db, actor, patient, "libre", data)
            cases[label] = [actor.id, station.id, patient.id, proof, 1,
                            str(uuid4()), "j4b2-key-" + label, session]
        db.commit()
    database.engine.dispose()
    for label, args in cases.items():
        env = dict(os.environ, J4B2_SYNTH_ARGS=json.dumps(args))
        child_run = subprocess.run([sys.executable, "-m", "backend.scripts.ci_v15_lot04_j4b2_persistence", "--child", label],
                                   env=env, capture_output=True, text=True, timeout=60)
        if label == "normal":
            assert child_run.returncode == 0, child_run.stderr[-3000:]
        else:
            assert child_run.returncode == (77 if os.name == "nt" else -signal.SIGKILL), child_run.stderr[-3000:]
        database.engine.dispose()
        with database.SessionLocal() as db:
            t = ledger._table(db, ledger.TABLE_NAME)
            row = db.execute(sa.select(t).where(t.c.intent_id == args[5])).mappings().one()
            rid = row["id"]
            archives = db.query(models.DocumentArchive).filter_by(patient_id=args[2]).all()
            committed = label in ("after_commit", "normal")
            assert row["status"] == ("COMPLETED" if committed else "PROCESSING"), label
            assert len(archives) == int(committed), label
        files = list((get_media_root() / "archives" / str(args[2])).rglob("*.pdf"))
        assert len(files) == int(label != "reserved"), label
        before = {str(f): sha256(f.read_bytes()).hexdigest() for f in files}
        expected = "VERIFIED_COMPLETED_SNAPSHOT" if committed else "HOLD_MANUAL_REVIEW"
        assert inspect_receipt(args[0], args[1], args[2], rid)["outcome"] == expected
        replay = subprocess.run([sys.executable, "-m", "backend.scripts.ci_v15_lot04_j4b2_persistence", "--child", label],
                                env=env, capture_output=True, text=True, timeout=60)
        assert replay.returncode == 0, replay.stderr[-3000:]
        assert json.loads(replay.stdout.splitlines()[-1])["outcome"] == expected
        after = {str(f): sha256(f.read_bytes()).hexdigest() for f in
                 (get_media_root() / "archives" / str(args[2])).rglob("*.pdf")}
        assert before == after, label
        with database.SessionLocal() as db:
            assert db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count() == int(committed)
        print("J4B2_" + label.upper() + "_PASS", flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4B2_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2])
    else:
        main()
