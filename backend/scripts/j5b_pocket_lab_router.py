"""J5-B1 test-only Pocket adapter. Never mounted by backend.main."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, JSONResponse

from backend import database
from backend.routers.mobile_legacy import _decode_mobile_identity
from backend.routers.auth import has_permission
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_recovery_v15 import read_pocket_completed_pdf, list_completed_references
from backend.scripts.j4_http_lab_router import Kind, _lab_boundary

PREFIX = "/api/mobile/j5-lab"


def make_router():
    with database.SessionLocal() as db:
        ledger._require_lab(db)
    router = APIRouter(prefix=PREFIX, include_in_schema=False)

    def mobile_actor(db, request):
        _lab_boundary(db, request)
        authorization = request.headers.get("authorization", "")
        if (not authorization.startswith("Bearer ") or request.cookies.get("access_token")
                or request.cookies.get(WORKSTATION_COOKIE)):
            raise HTTPException(401, "Explicit mobile bearer required")
        actor, _, _ = _decode_mobile_identity(authorization, db)
        if not has_permission(actor, "patients"):
            raise HTTPException(403, "Patient permission required")
        return actor

    @router.get("/{patient_id}/{kind}/receipts")
    def references(patient_id: int, kind: Kind, request: Request, db=Depends(database.get_db)):
        actor = mobile_actor(db, request)
        return JSONResponse({"receipts":list_completed_references(db, actor, patient_id, kind)},
                            headers={"Cache-Control":"no-store, private"})

    @router.get("/{patient_id}/{kind}/receipts/{receipt_id}/pdf")
    def deliver(patient_id: int, kind: Kind, receipt_id: str, request: Request,
                db=Depends(database.get_db)):
        actor = mobile_actor(db, request)
        content = read_pocket_completed_pdf(db, actor, patient_id, kind, receipt_id)
        return Response(content, media_type="application/pdf", headers={
            "Cache-Control": "no-store, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'attachment; filename="document.pdf"',
        })
    return router
