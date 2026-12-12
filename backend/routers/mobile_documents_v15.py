"""CPV2-02C candidate: mobile-scoped LOT04 drafts and validation.

Not mounted by backend.main. Only the disposable isolated qualification app
can mount it. Issuance uses a typed mobile device authority on the fresh candidate schema.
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
from backend.services import document_issue_receipts_v15 as ledger, document_issue_recovery_v15 as recovery
from backend.services.document_issue_persistence_v15 import persist_lab_document
from backend.scripts.j4_http_lab_router import IssueRequest
import sqlalchemy as sa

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

    @router.get("/{patient_id}/availability")
    def availability(patient_id: int, request: Request, db=Depends(database.get_db)):
        kinds = []
        for kind in ("libre", "certificat", "ordonnance", "devis", "honoraires"):
            try:
                scope(db, request, patient_id, kind)
                kinds.append(kind)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
        return json_response({"kinds": kinds})

    @router.get("/{patient_id}/{kind}/issue-state/{revision}")
    def issue_state(patient_id: int, kind: Kind, revision: int, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        table = ledger._table(db, ledger.TABLE_NAME)
        reserved = db.execute(sa.select(table.c.id).where(
            table.c.employer_id == actor.get_employer_id(), table.c.actor_id == actor.id,
            table.c.patient_id == patient_id, table.c.document_kind == kind,
            table.c.document_version == revision)).first() is not None
        return json_response({"reserved": reserved})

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

    @router.post("/{patient_id}/{kind}/issue")
    def issue(patient_id: int, kind: Kind, body: IssueRequest, request: Request, db=Depends(database.get_db)):
        actor, jti = scope(db, request, patient_id, kind)
        if body.confirm is not True:
            raise HTTPException(422, "Explicit confirmation required")
        auth = request.headers["authorization"]
        _, _, claims = _decode_mobile_identity(auth, db)
        device = claims["device_id"]
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]):
            raise HTTPException(422, "Invalid idempotency key")
        table = ledger._table(db, ledger.TABLE_NAME)
        if "mobile_device_id" not in table.c:
            raise HTTPException(503, "Mobile receipt schema unavailable")
        proof_table = validation.table(db)
        proof = db.execute(sa.select(proof_table).where(
            proof_table.c.id == body.proof_id, proof_table.c.employer_id == actor.get_employer_id(),
            proof_table.c.actor_id == actor.id, proof_table.c.patient_id == patient_id,
            proof_table.c.kind == kind)).mappings().one_or_none()
        if proof is None:
            raise HTTPException(404, "Proof not found")
        content = validation._capture_pdf(DOCS_DIR, proof["preview_path"])
        actor_id = actor.id
        db.rollback()
        return json_response(persist_lab_document(actor_id, device, patient_id, body.proof_id,
            body.revision, body.intent_id, keys[0], jti, content, kind=kind, mobile_authorization=auth))

    @router.get("/{patient_id}/{kind}/receipts")
    def references(patient_id: int, kind: Kind, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        refs = list_completed_references(db, actor, patient_id, kind)
        table = ledger._table(db, ledger.TABLE_NAME)
        if "mobile_device_id" in table.c:
            _, _, claims = _decode_mobile_identity(request.headers["authorization"], db)
            rows = db.execute(sa.select(table).where(table.c.employer_id == actor.get_employer_id(),
                table.c.actor_id == actor.id, table.c.patient_id == patient_id, table.c.document_kind == kind,
                table.c.mobile_device_id == claims["device_id"], table.c.status == "COMPLETED")
                .order_by(table.c.completed_at.desc()).limit(20)).mappings().all()
            refs += [dict(receipt_id=row["id"],revision=row["document_revision"],
                sha256=row["document_sha256"],size=row["document_size"]) for row in rows]
        return json_response({"receipts": refs[:20]})

    @router.get("/{patient_id}/{kind}/receipts/{receipt_id}/pdf")
    def deliver(patient_id: int, kind: Kind, receipt_id: str, request: Request, db=Depends(database.get_db)):
        actor, _ = scope(db, request, patient_id, kind)
        table = ledger._table(db, ledger.TABLE_NAME)
        row = None
        if "mobile_device_id" in table.c:
            row = db.execute(sa.select(table).where(table.c.id == receipt_id,
                table.c.employer_id == actor.get_employer_id(), table.c.actor_id == actor.id,
                table.c.patient_id == patient_id, table.c.document_kind == kind)).mappings().one_or_none()
        if row is not None and row["mobile_device_id"] is not None:
            _, _, claims = _decode_mobile_identity(request.headers["authorization"], db)
            if row["mobile_device_id"] != claims["device_id"]:
                raise HTTPException(404, "Receipt not found")
            content = recovery._completed_bytes(db, row)
            if content is None:
                raise HTTPException(409, "Document unavailable or on hold")
        else:
            content = read_pocket_completed_pdf(db, actor, patient_id, kind, receipt_id)
        return Response(content, media_type="application/pdf", headers={
            **HEADERS, "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'attachment; filename="document.pdf"',
        })
    return router
