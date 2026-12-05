"""J4-B1 real SQLCipher and real synthetic PDF, no clinical route."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from reportlab.pdfgen import canvas

from backend import database, models
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_recovery_v15 import inspect_receipt
from backend.services.archive_service import ArchiveService
from backend.core.media_paths import get_media_root


def main():
    fixture._install_candidate_schema()
    output = BytesIO()
    pdf = canvas.Canvas(output)
    pdf.drawString(50, 700, "CI SYNTHETIC ONLY")
    pdf.save()
    content = output.getvalue()
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b-owner@example.test")
        actor = fixture._make_user(db, "j4b-actor@example.test", owner.id)
        other = fixture._make_user(db, "j4b-other@example.test", owner.id)
        patient = fixture._make_patient(db, owner.id, "J4B-A")
        patient2 = fixture._make_patient(db, owner.id, "J4B-B")
        station = fixture._make_station(db, owner.id, "J4B")
        actor_id, other_id, p, p2, st = actor.id, other.id, patient.id, patient2.id, station.id
        proof, _, _, _ = fixture._make_proof(db, actor, patient)
        pending_proof, _, _, _ = fixture._make_proof(db, actor, patient2)
        proofs = ledger._table(db, "document_validation_v15")
        db.execute(proofs.update().where(proofs.c.id == proof).values(
            preview_sha256=sha256(content).hexdigest(), preview_size=len(content)))
        db.commit()
        received = ledger.reserve_document_intent(
            db, actor, st, p, "libre", proof, 1, str(uuid4()), "j4b-real-pdf-key")
        pending = ledger.reserve_document_intent(
            db, actor, st, p2, "libre", pending_proof, 1, str(uuid4()), "j4b-pending-key")
        rid = received["receipt_id"]
        archive, _ = ArchiveService(db).archive_document(
            p, content, "j4b-synthetic.pdf", models.DocumentType.DOCUMENT_LIBRE,
            uploaded_by_id=actor_id, is_accounted=False, commit=False)
        aid, original = archive.id, archive.file_path
        ledger.complete_with_existing_archive(db, actor, st, p, rid, aid)
        db.commit()
    target = get_media_root() / original.removeprefix("static/")
    names = (ledger.TABLE_NAME, ledger.KEY_TABLE_NAME, "document_archives")
    def snapshot():
        with database.SessionLocal() as db:
            return fixture._table_snapshot(db, names)
    def expect(label, expected, *, patient_id=p, receipt_id=rid):
        before = snapshot()
        result = inspect_receipt(actor_id, st, patient_id, receipt_id)
        assert result == {"receipt_id": receipt_id, "outcome": expected}, label
        assert before == snapshot(), label
        print("J4B1_" + label + "_PASS", flush=True)
    good, hold = "VERIFIED_COMPLETED_SNAPSHOT", "HOLD_MANUAL_REVIEW"
    expect("REAL_PDF", good)
    database.engine.dispose()
    expect("REOPEN", good)
    expect("PROCESSING_NO_REPLAY", hold, patient_id=p2, receipt_id=pending["receipt_id"])
    with database.SessionLocal() as db:
        ledger.mark_review_required(db, db.get(models.User, actor_id),
                                    pending["receipt_id"], "OPERATOR_HOLD")
    expect("REVIEW_NO_REPLAY", hold, patient_id=p2, receipt_id=pending["receipt_id"])
    target.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    expect("SAME_SIZE_TAMPER", hold)
    target.write_bytes(content)
    target.unlink()
    expect("MISSING_FILE", hold)
    outside = Path(os.environ["DC_LAB_ROOT"]) / "outside-synthetic.pdf"
    outside.write_bytes(content)
    target.symlink_to(outside)
    expect("SYMLINK_REFUSED", hold)
    target.unlink()
    target.write_bytes(content)
    with database.SessionLocal() as db:
        a = db.get(models.DocumentArchive, aid)
        a.file_path = "static/archives/../outside-synthetic.pdf"
        db.commit()
    expect("TRAVERSAL_REFUSED", hold)
    with database.SessionLocal() as db:
        db.get(models.DocumentArchive, aid).file_path = original
        db.commit()
    expect("RESTORED_BYTES", good)
    before = snapshot()
    fixture._expect_http(404, lambda: inspect_receipt(other_id, st, p, rid))
    assert before == snapshot()
    print("J4B1_OTHER_ACTOR_DENIED_PASS", flush=True)
    with database.SessionLocal() as db:
        from datetime import datetime, timezone
        db.get(models.WorkstationMode, st).revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
    fixture._expect_http(403, lambda: inspect_receipt(actor_id, st, p, rid))
    assert before == snapshot()
    print("J4B1_REVOKED_DENIED_PASS", flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4B1_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    main()
