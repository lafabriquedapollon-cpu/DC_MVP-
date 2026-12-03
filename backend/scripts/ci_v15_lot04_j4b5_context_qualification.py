"""J4-B5 qualification: current D4 proof at the native LAB effect boundary."""
from io import BytesIO
from pathlib import Path
from uuid import uuid4
import time
import sqlalchemy as sa
from reportlab.pdfgen import canvas
from backend import database, models
from backend.core.media_paths import get_media_root
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_validation_v15 as validation
from backend.services.document_draft_store_v15 import save_draft
from backend.services.document_issue_persistence_v15 import persist_lab_libre
from backend.services.document_issue_recovery_v15 import inspect_receipt


def case(label):
    out = BytesIO()
    pdf = canvas.Canvas(out)
    pdf.drawString(40, 700, "SYNTHETIC D4 " + label)
    pdf.save()
    data = out.getvalue()
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b5-" + label + "-owner@example.test")
        actor = fixture._make_user(db, "j4b5-" + label + "-actor@example.test", owner.id)
        patient = fixture._make_patient(db, owner.id, label)
        station = fixture._make_station(db, owner.id, label)
        proof, session = d4.confirmed(db, actor, patient, "libre", data)
        args = [actor.id, station.id, patient.id, proof, 1, str(uuid4()), "j4b5-" + label, session]
    return args, data


def mutate(args, label):
    with database.SessionLocal() as db:
        t = validation.table(db)
        proof = db.execute(sa.select(t).where(t.c.id == args[3])).mappings().one()
        if label == "patient":
            db.get(models.Patient, args[2]).prenom = "CHANGED SYNTHETIC"
        elif label == "permission":
            db.get(models.User, args[0]).permissions = {"clinical": False}
        elif label == "request":
            db.execute(t.update().where(t.c.id == args[3]).values(request_sha256="0"*64))
        elif label == "future":
            db.execute(t.update().where(t.c.id == args[3]).values(confirmed_at=int(time.time())+60))
        elif label == "preview":
            path = get_media_root() / "documents" / proof["preview_path"]
            raw = path.read_bytes()
            path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        elif label == "draft":
            payload = d4.editor("libre")
            payload["content"] = "CHANGED SYNTHETIC"
            save_draft(db, db.get(models.User, args[0]), args[2], "libre", 1, {"data": payload})
        else:
            raise AssertionError(label)
        db.commit()


def state(args, reserved=False, completed=False):
    with database.SessionLocal() as db:
        t = ledger._table(db, ledger.TABLE_NAME)
        rows = db.execute(sa.select(t).where(t.c.intent_id == args[5])).mappings().all()
        assert len(rows) == int(reserved or completed)
        assert db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count() == int(completed)
        if rows:
            assert rows[0]["status"] == ("COMPLETED" if completed else "PROCESSING")
    files = list((get_media_root() / "archives" / str(args[2])).rglob("*.pdf"))
    assert len(files) == int(completed)


def main():
    fixture._install_candidate_schema()
    d4.prepare_fonts()
    args, data = case("positive")
    result = persist_lab_libre(*args, data)
    assert result["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
    assert persist_lab_libre(*args, data) == result
    state(args, completed=True)
    print("J4B5_CURRENT_D4_AND_REPLAY_PASS", flush=True)
    for label, code in (("patient",409),("permission",403),("request",409),("future",409),("preview",409),("draft",409)):
        args, data = case(label)
        mutate(args, label)
        fixture._expect_http(code, lambda: persist_lab_libre(*args, data))
        state(args)
        print("J4B5_" + label.upper() + "_DENIED_PASS", flush=True)
    args, data = case("session")
    args[-1] = str(uuid4())
    fixture._expect_http(409, lambda: persist_lab_libre(*args, data))
    state(args)
    print("J4B5_OTHER_SESSION_DENIED_PASS", flush=True)
    args, data = case("postreserve")
    def checkpoint(stage):
        if stage == "reserved":
            mutate(args, "patient")
    fixture._expect_http(409, lambda: persist_lab_libre(*args, data, _checkpoint=checkpoint))
    state(args, reserved=True)
    with database.SessionLocal() as db:
        t = ledger._table(db, ledger.TABLE_NAME)
        rid = db.execute(sa.select(t.c.id).where(t.c.intent_id == args[5])).scalar_one()
    assert inspect_receipt(args[0],args[1],args[2],rid)["outcome"] == "HOLD_MANUAL_REVIEW"
    print("J4B5_CONTEXT_CHANGED_AFTER_RESERVE_HOLD_PASS", flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4B5_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    main()
