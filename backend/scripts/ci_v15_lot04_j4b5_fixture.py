"""Synthetic D4-confirmed previews for isolated J4 persistence tests."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from backend.core.media_paths import get_media_root
from backend.services import document_validation_v15 as v
from backend.services.document_draft_store_v15 import save_draft
from backend.services.document_preview_token import create_document_preview_token
from backend.services.premium_document_headers import register_document_fonts


def prepare_fonts():
    register_document_fonts(SimpleNamespace(font_path=str(Path("backend/static/assets/fonts/Outfit-Regular.ttf").resolve())))


def editor(kind):
    date = "2026-12-03"
    if kind == "libre":
        return dict(editor_schema="libre-v1", title="Synthetic", content="Synthetic only",
                    custom_patient="", custom_date="", doc_date=date, hide_patient_header=False,
                    page_size="A4", alignment="left")
    if kind == "certificat":
        return dict(editor_schema="certificat-v1", certif_type="Certificat de Présence",
                    days=0, start_date="", custom_content="", doc_date=date)
    if kind == "ordonnance":
        return dict(editor_schema="ordonnance-v1", drugs=[dict(id=1, name="SYNTHETIC TEST ONLY",
                    dosage="", forme="", posologie="", type="EXAMEN")],
                    indication="", show_legal_annotations=False, doc_date=date)
    result = dict(editor_schema=kind+"-v1", items=[dict(id=1, description="Synthetic only",
                  dent="", price=10)], doc_date=date)
    if kind == "honoraires":
        result.update(payment_status="EN_ATTENTE", payment_mode="", is_accounted=False,
                      is_global_note=False, installments=[])
    assert kind in ("devis", "honoraires")
    return result


def confirmed(db, actor, patient, kind, content):
    # Explicit permissions only for disposable test actors. No authorization bypass.
    actor.permissions = {"clinical": True, "patients": True, "prescriptions": True, "accounting": True}
    db.commit()
    session = str(uuid4())
    docs = get_media_root() / "documents"
    relative = "cycle-previews-v1/preview-j4b5/2026/12/" + str(uuid4()) + ".pdf"
    path = docs / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    row = save_draft(db, actor, patient.id, kind, 0, {"data": editor(kind)})
    row, req, context = v.current(db, actor, patient.id, kind, actor.id, session)
    token = create_document_preview_token(actor.get_employer_id(), relative)
    proof = v.register_preview(db, actor, patient.id, kind, actor.id,
        (row["id"], row["revision"], row["payload_sha256"], context),
        "static/documents/" + relative + "?preview_token=" + token, docs, session)
    result = v.confirm(db, actor, patient.id, kind, proof["proof_id"], proof["revision"],
                       proof["preview_sha256"], docs, session)
    assert result["issuance_authorized"] is False
    return proof["proof_id"], session
