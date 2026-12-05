"""J4-B5 diagnostic: actual D4 confirmation and stale context, no issuance."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import os
import time

import sqlalchemy as sa
from reportlab.pdfgen import canvas
from backend import database, models
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.services import document_validation_v15 as v
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_draft_store_v15 import save_draft
from backend.services.document_preview_token import create_document_preview_token
from backend.services.premium_document_headers import register_document_fonts

def main():
    fixture._install_candidate_schema()
    register_document_fonts(SimpleNamespace(font_path=str(Path("backend/static/assets/fonts/Outfit-Regular.ttf").resolve())))
    root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    docs = root / "d4-context-diagnostic"
    relative = "cycle-previews-v1/preview-j4b5/2026/12/synthetic.pdf"
    path = docs / relative
    path.parent.mkdir(parents=True)
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(40, 700, "SYNTHETIC ONLY - D4 context diagnostic")
    pdf.save()
    path.write_bytes(buf.getvalue())
    session = str(uuid4())
    payload = {"data": dict(editor_schema="libre-v1", title="Synthetic", content="Synthetic only",
        custom_patient="", custom_date="", doc_date="2026-12-03", hide_patient_header=False,
        page_size="A4", alignment="left")}
    kind = "libre"
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "j4b5-owner@example.test")
        actor = fixture._make_user(db, "j4b5-actor@example.test", owner.id)
        actor.permissions = {"clinical": True}
        patient = fixture._make_patient(db, owner.id, "D4-CONTEXT")
        station = fixture._make_station(db, owner.id, "D4-CONTEXT")
        aid, pid, sid, eid = actor.id, patient.id, station.id, owner.id
        db.commit()
        actor = db.get(models.User, aid)
        save_draft(db, actor, pid, kind, 0, payload)
        row, req, context = v.current(db, actor, pid, kind, aid, session)
        token = create_document_preview_token(eid, relative)
        proof = v.register_preview(db, actor, pid, kind, aid,
            (row["id"], row["revision"], row["payload_sha256"], context),
            "static/documents/" + relative + "?preview_token=" + token, docs, session)
        result = v.confirm(db, actor, pid, kind, proof["proof_id"], proof["revision"],
                           proof["preview_sha256"], docs, session)
        assert result["issuance_authorized"] is False and result["confirmed_at"] > 0
    with database.SessionLocal() as db:
        actor = db.get(models.User, aid)
        identity = ledger._identity(db, actor, sid, pid)
        binding = ledger._proof_binding(db, identity, proof["proof_id"], kind, proof["revision"], int(time.time()))
        assert binding["document_sha256"] == proof["preview_sha256"]
        assert v.current(db, actor, pid, kind, aid, session)[2] == context
        assert v.current(db, actor, pid, kind, aid, str(uuid4()))[2] != context
        print("J4B5_D4_CONFIRM_AND_SESSION_BINDING_OBSERVED", flush=True)
    with database.SessionLocal() as db:
        patient = db.get(models.Patient, pid)
        patient.prenom = "D4-CONTEXT-CHANGED"
        db.commit()
    with database.SessionLocal() as db:
        actor = db.get(models.User, aid)
        row, req, changed = v.current(db, actor, pid, kind, aid, session)
        assert changed != context and row["revision"] == proof["revision"]
        identity = ledger._identity(db, actor, sid, pid)
        # Diagnostic only. Do not call reserve, complete, persist or archive.
        # An accepted stale binding is a gap, never a qualification PASS.
        from fastapi import HTTPException
        try:
            ledger._proof_binding(db, identity, proof["proof_id"], kind, proof["revision"], int(time.time()))
        except HTTPException as exc:
            assert exc.status_code in (401, 403, 409)
            print("J4B5_STALE_CONTEXT_REFUSED", flush=True)
        else:
            print("J4B5_STALE_CONTEXT_GAP_CONFIRMED", flush=True)
        assert db.query(models.DocumentArchive).count() == 0
        assert db.execute(sa.select(sa.func.count()).select_from(ledger._table(db, ledger.TABLE_NAME))).scalar_one() == 0
        assert db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        print("J4B5_NO_RECEIPT_NO_ARCHIVE_INTEGRITY_PASS", flush=True)

if __name__ == "__main__":
    main()
