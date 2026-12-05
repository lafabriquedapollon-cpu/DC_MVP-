"""J4-B3: native process races and bounded tmpfs ENOSPC; synthetic LAB."""
import errno
import json
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from reportlab.pdfgen import canvas

from backend import database, models
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4fixture
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_persistence_v15 import persist_lab_libre
from backend.services.document_issue_recovery_v15 import inspect_receipt
from backend.core.media_paths import get_media_root


LAB = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
ROOT = get_media_root()
GOOD = "VERIFIED_COMPLETED_SNAPSHOT"
HOLD = "HOLD_MANUAL_REVIEW"


def status(args):
    with database.SessionLocal() as db:
        t = ledger._table(db, ledger.TABLE_NAME)
        rows = db.execute(sa.select(t).where(t.c.intent_id == args[5])).mappings().all()
        assert len(rows) == 1
        return rows[0]["id"], rows[0]["status"], db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count()


def files(args):
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (ROOT / "archives" / str(args[2])).rglob("*.pdf")}


def child(label):
    d4fixture.prepare_fonts()
    args = json.loads(os.environ["J4B3_ARGS"])
    round_name, worker = label.rsplit("-", 1)
    data = (LAB / (round_name + ".pdf")).read_bytes()
    (LAB / ("ready-" + label)).touch(exist_ok=False)

    def await_marker(name):
        deadline = time.monotonic() + 30
        while not (LAB / name).exists():
            if time.monotonic() > deadline:
                raise RuntimeError("Race barrier timeout: " + name)
            time.sleep(.01)

    await_marker("start-" + round_name)
    ordered = round_name == "race-ordered"
    observed = False
    if ordered and worker == "b":
        # Real SQLCipher interleaving: pause before the version lookup.
        def before_version_lookup(conn, cursor, statement, parameters, context, executemany):
            nonlocal observed
            if (not observed and statement.lstrip().upper().startswith("SELECT")
                    and "FROM document_issue_receipts_v15" in statement
                    and "document_issue_receipts_v15.document_version =" in statement
                    and "document_issue_receipts_v15.employer_id =" in statement):
                observed = True
                (LAB / "ordered-at-version").touch(exist_ok=False)
                await_marker("ordered-winner-complete")
        sa.event.listen(database.engine, "before_cursor_execute", before_version_lookup)
    if ordered and worker == "a":
        await_marker("ordered-at-version")
    result = persist_lab_libre(*args, data)
    if ordered and worker == "a":
        assert result["outcome"] == GOOD
        (LAB / "ordered-winner-complete").touch(exist_ok=False)
    if ordered and worker == "b":
        assert observed and result["outcome"] == GOOD
    print(json.dumps(result), flush=True)


def main():
    fixture._install_candidate_schema()
    d4fixture.prepare_fonts()
    assert ROOT == LAB / "rehearsal-media" and ROOT.is_mount()
    fs = os.statvfs(ROOT)
    assert 0 < fs.f_blocks * fs.f_frsize <= 8 * 1024 * 1024
    cases = {}
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b3-owner@example.test")
        actor = fixture._make_user(db, "j4b3-actor@example.test", owner.id)
        for label in ("race", "race-ordered", "full", "revoked", "expired", "mismatch"):
            station = fixture._make_station(db, owner.id, "J4B3-" + label)
            patient = fixture._make_patient(db, owner.id, "J4B3-" + label)
            out = BytesIO()
            pdf = canvas.Canvas(out)
            pdf.drawString(40, 700, "SYNTHETIC ONLY " + label)
            pdf.save()
            data = out.getvalue()
            proof, session = d4fixture.confirmed(db, actor, patient, "libre", data)
            cases[label] = ([actor.id, station.id, patient.id, proof, 1,
                             str(uuid4()), "j4b3-key-" + label, session], data)
        db.commit()
    database.engine.dispose()
    for round_name in ("race", "race-ordered"):
        args, data = cases[round_name]
        (LAB / (round_name + ".pdf")).write_bytes(data)
        children = []
        try:
            for label in ("a", "b"):
                other = list(args)
                other[6] += "-" + label
                children.append(subprocess.Popen(
                    [sys.executable, "-m", "backend.scripts.ci_v15_lot04_j4b3_negative", "--child", round_name + "-" + label],
                    env=dict(os.environ, J4B3_ARGS=json.dumps(other)),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            deadline = time.monotonic() + 30
            while not all((LAB / ("ready-" + round_name + "-" + k)).exists() for k in ("a", "b")):
                assert time.monotonic() < deadline and all(p.poll() is None for p in children)
                time.sleep(.02)
            (LAB / ("start-" + round_name)).touch(exist_ok=False)
            for proc in children:
                stdout, stderr = proc.communicate(timeout=60)
                assert proc.returncode == 0, stderr[-3000:]
                assert json.loads(stdout.splitlines()[-1])["outcome"] in (GOOD, HOLD)
        finally:
            for proc in children:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        database.engine.dispose()
        rid, state, count = status(args)
        assert state == "COMPLETED" and count == 1 and len(files(args)) == 1
        assert inspect_receipt(args[0], args[1], args[2], rid)["outcome"] == GOOD
        with database.SessionLocal() as db:
            t = ledger._table(db, ledger.KEY_TABLE_NAME)
            assert db.execute(sa.select(sa.func.count()).select_from(t).where(t.c.receipt_id == rid)).scalar_one() == 2
        print("J4B3_TWO_PROCESS_TWO_KEYS_PASS" if round_name == "race" else "J4B3_ORDERED_VERSION_RACE_PASS", flush=True)
    args, data = cases["full"]
    filler = ROOT / "synthetic-fill.bin"
    try:
        with filler.open("xb", buffering=0) as f:
            for _ in range(129):
                try:
                    f.write(b"x" * 65536)
                except OSError as exc:
                    assert exc.errno == errno.ENOSPC
                    break
            else:
                raise AssertionError("Expected bounded tmpfs ENOSPC")
        assert os.statvfs(ROOT).f_bavail == 0
        try:
            persist_lab_libre(*args, data)
        except OSError as exc:
            assert exc.errno == errno.ENOSPC
        else:
            raise AssertionError("Disk-full operation unexpectedly succeeded")
    finally:
        filler.unlink(missing_ok=True)
    rid, state, count = status(args)
    assert state == "PROCESSING" and count == 0
    before = files(args)
    assert persist_lab_libre(*args, data)["outcome"] == HOLD
    assert files(args) == before and status(args)[2] == 0
    print("J4B3_REAL_ENOSPC_NO_REPLAY_PASS", flush=True)
    for label, code in (("revoked", 403), ("expired", 409)):
        args, data = cases[label]
        def checkpoint(stage):
            if stage != "reserved":
                return
            with database.SessionLocal() as db:
                if label == "revoked":
                    db.get(models.WorkstationMode, args[1]).revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
                else:
                    t = ledger._table(db, "document_validation_v15")
                    db.execute(t.update().where(t.c.id == args[3]).values(expires_at=int(time.time()) - 1))
                db.commit()
        fixture._expect_http(code, lambda: persist_lab_libre(*args, data, _checkpoint=checkpoint))
        rid, state, count = status(args)
        assert state == "PROCESSING" and count == 0 and not files(args)
        print("J4B3_" + label.upper() + "_AFTER_RESERVE_PASS", flush=True)
    args, data = cases["mismatch"]
    # Valid PDF from another intent, not a malformed PDF.
    fixture._expect_http(409, lambda: persist_lab_libre(*args, cases["race"][1]))
    with database.SessionLocal() as db:
        t = ledger._table(db, ledger.TABLE_NAME)
        assert not db.execute(sa.select(t.c.id).where(t.c.intent_id == args[5])).fetchall()
    assert not files(args)
    print("J4B3_WRONG_PDF_NO_RESERVATION_PASS", flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4B3_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2])
    else:
        main()
