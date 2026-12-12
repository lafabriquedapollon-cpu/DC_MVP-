"""CPV2-02C candidate: mobile-scoped LOT04 drafts and validation.

Not mounted by backend.main. Only the disposable isolated qualification app
can mount it. No issuance route: LOT04 receipts require real workstation
authority, which must never be fabricated from a mobile device identity.
"""
import re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, StrictInt
from backend import database, models
from backend.routers.auth import has_permission
from backend.routers.mobile_legacy import _decode_mobile_identity
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.routers.documents import (
    DraftWriteV15, ValidationConfirmV15, DOCS_DIR, generate_document,
    require_document_permission, _require_validation_lab_schema,
)
from backend.services import document_validation_v15 as validation
from backend.services.document_draft_store_v15 import read_draft, save_draft
from backend.services.document_issue_recovery_v15 import list_completed_references, read_pocket_completed_pdf
from backend.services.practitioner_policy import is_assignable_practitioner
from backend.scripts.j4_http_lab_router import _lab_boundary
from backend.services.document_issue_receipts_v15 import _require_lab

PREFIX = "/api/mobile/documents-v15"
Kind = Literal["ordonnance", "certificat", "devis", "honoraires", "libre"]
HEADERS = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"}
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: StrictInt

def scope(db, request, patient_id, kind):
    _lab_boundary(db, request)
    auth = request.headers.getlist("authorization")
    if (len(auth) != 1 or not auth[0].startswith("Bearer ") or not auth[0][7:]
            or "access_token" in request.cookies or WORKSTATION_COOKIE in request.cookies):
        raise HTTPException(401, "Explicit mobile bearer required")
    if request.headers.getlist("origin") not in ([], ["http://127.0.0.1:5173"], ["https://digitalcrown.local:8005"]):
        raise HTTPException(403, "Origin rejected")
    actor, tenant, claims = _decode_mobile_identity(auth[0], db)
    if not has_permission(actor, "patients"):
        raise HTTPException(403, "Patient permission required")
    require_document_permission(kind, actor)
    if not is_assignable_practitioner(actor, tenant):
        raise HTTPException(403, "Practitioner required")
    patient = db.query(models.Patient.id).filter(
        models.Patient.id == patient_id, models.Patient.employer_id == tenant,
        models.Patient.deleted_at.is_(None),
    ).first()
    if patient is None:
        raise HTTPException(404, "Patient not found")
    _require_validation_lab_schema(db)
    # Authenticated JTI is bound to the exact paired device by the verified
    # mobile token. Existing D4 context binds this JTI, actor and patient.
    return actor, claims["jti"]

def json_response(value):
    return JSONResponse(value, headers=HEADERS)

def make_router():
    with database.SessionLocal() as db:
        _require_lab(db)
    router = APIRouter(prefix=PREFIX, include_in_schema=False)

    @router.get("/{patient_id}/{kind}/draft")
    def draft(patient_id: int, kind: Kind, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        return json_response({"draft": read_draft(db, actor, patient_id, kind)})

    @router.put("/{patient_id}/{kind}/draft")
    def save(patient_id: int, kind: Kind, body: DraftWriteV15, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        return json_response({"draft": save_draft(db, actor, patient_id, kind, body.expected_revision, body.payload)})

    @router.post("/{patient_id}/{kind}/preview")
    async def preview(patient_id: int, kind: Kind, body: PreviewRequest, request: Request, db=Depends(database.get_db)):
        actor, jti = scope(db, request, patient_id, kind)
        actor_id = actor.id
        row, req, context = validation.current(db, actor, patient_id, kind, actor_id, jti)
        if row["revision"] != body.expected_revision:
            raise HTTPException(409, "Stale revision")
        before = (row["id"], row["revision"], row["payload_sha256"], context)
        db.rollback()
        result = await generate_document(req, archive=False, preview=True, force=False, db=db, current_user=actor)
        db.rollback()
        actor, current_jti = scope(db, request, patient_id, kind)
        if actor.id != actor_id or current_jti != jti:
            raise HTTPException(401, "Session changed")
        proof = validation.register_preview(db, actor, patient_id, kind, actor_id, before, result["pdf_url"], DOCS_DIR, jti)
        # Do not expose the legacy preview URL/token to Pocket. Only the scoped
        # authenticated review endpoint can deliver the verified raster.
        return json_response({k: v for k, v in proof.items() if k != "pdf_url"})

    @router.get("/{patient_id}/{kind}/review/{proof_id}")
    def review(patient_id: int, kind: Kind, proof_id: str, request: Request, db=Depends(database.get_db)):
        actor, jti = scope(db, request, patient_id, kind)
        if not re.fullmatch(UUID, proof_id):
            raise HTTPException(404, "Proof not found")
        return json_response(validation.review_pages(db, actor, patient_id, kind, proof_id, DOCS_DIR, jti))

    @router.post("/{patient_id}/{kind}/confirm")
    def confirm(patient_id: int, kind: Kind, body: ValidationConfirmV15, request: Request, db=Depends(database.get_db)):
        actor, jti = scope(db, request, patient_id, kind)
        if body.confirm is not True:
            raise HTTPException(422, "Explicit confirmation required")
        return json_response(validation.confirm(db, actor, patient_id, kind, body.proof_id,
            body.expected_revision, body.preview_sha256, DOCS_DIR, jti))

    @router.get("/{patient_id}/{kind}/receipts")
    def references(patient_id: int, kind: Kind, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        return json_response({"receipts": list_completed_references(db, actor, patient_id, kind)})

    @router.get("/{patient_id}/{kind}/receipts/{receipt_id}/pdf")
    def deliver(patient_id: int, kind: Kind, receipt_id: str, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        content = read_pocket_completed_pdf(db, actor, patient_id, kind, receipt_id)
        return Response(content, media_type="application/pdf", headers={
            **HEADERS, "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'attachment; filename="document.pdf"',
        })
    return router
