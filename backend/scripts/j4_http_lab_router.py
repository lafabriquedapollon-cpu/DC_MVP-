"""J4 HTTP integration boundary: disposable LAB only, never mounted by backend.main.

No production authority, no client-supplied actor, workstation, session or PDF.
The caller supplies a confirmed proof reference and an idempotent intent.
"""
from pathlib import Path
from hmac import compare_digest
import os
from typing import Literal
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, StrictInt, StrictBool, Field
from backend import database, models
from backend.routers.auth import get_current_user
from backend.routers.documents import require_document_permission, _validation_session_jti
from backend.routers.workstation_mode import _find_workstation, WORKSTATION_COOKIE
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_validation_v15 as validation
from backend.services.document_issue_persistence_v15 import persist_lab_document
from backend.services.document_issue_recovery_v15 import inspect_receipt, read_completed_pdf, list_completed_references
from backend.core.media_paths import get_media_root

PREFIX="/api/documents/j4-lab"
UUID_PATTERN=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
Kind=Literal["libre","certificat","ordonnance","devis","honoraires"]

class IssueRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    proof_id: str=Field(pattern=UUID_PATTERN)
    revision: StrictInt=Field(gt=0)
    intent_id: str=Field(pattern=UUID_PATTERN)
    confirm: StrictBool

def _lab_boundary(db, request):
    ledger._require_lab(db)
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    runner=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (root.parent!=runner or get_media_root()!=root/"rehearsal-media"
            or Path(database.engine.url.database).resolve()!=root/"fresh-rehearsal.db"
            or request.client is None or request.client.host!="127.0.0.1"):
        raise HTTPException(503,"LAB boundary rejected")

def _guard(db, request):
    _lab_boundary(db,request)
    # The existing Desktop UI sends its access JWT both as HttpOnly cookie and
    # explicit Authorization. Accept only byte-identical credentials, never
    # silently select one of two sessions. No cookie-only access, even for GET.
    # Authorization is a non-simple browser header (CORS preflight); pin the
    # exact loopback Vite Origin as an independent CSRF check. No production mount.
    auth = request.headers.getlist("authorization")
    if len(auth) != 1 or not auth[0].startswith("Bearer ") or not auth[0][7:]:
        raise HTTPException(401,"Explicit bearer required")
    token = auth[0][7:]
    raw_names = [part.split("=",1)[0].strip()
                 for field in request.headers.getlist("cookie")
                 for part in field.split(";") if "=" in part]
    if raw_names.count("access_token") > 1 or raw_names.count(WORKSTATION_COOKIE) > 1:
        raise HTTPException(401,"Ambiguous LAB credentials")
    access_cookie = request.cookies.get("access_token")
    if "access_token" in raw_names or access_cookie is not None:
        if not access_cookie or not compare_digest(access_cookie.encode("utf-8"),token.encode("utf-8")):
            raise HTTPException(401,"Ambiguous LAB credentials")
        if request.headers.getlist("origin") != ["http://127.0.0.1:5173"]:
            raise HTTPException(403,"LAB browser origin required")
    elif request.headers.getlist("origin") not in ([],["http://127.0.0.1:5173"]):
        raise HTTPException(403,"LAB browser origin rejected")
    return _validation_session_jti(request)

def _scope(db,request,actor,patient,kind):
    jti=_guard(db,request)
    require_document_permission(kind,actor)
    station=_find_workstation(request,db,actor.get_employer_id())
    if station is None or station.default_experience=="station":
        raise HTTPException(423,"Desktop workstation required")
    identity=ledger._identity(db,actor,station.id,patient)
    return identity,jti

def make_router():
    # Never create this router outside the explicitly isolated test process.
    with database.SessionLocal() as db:
        ledger._require_lab(db)
    router=APIRouter(prefix=PREFIX,include_in_schema=False)

    @router.get("/{patient_id}/{kind}/issue-state/{revision}")
    def issue_state(patient_id:int,kind:Kind,revision:int,request:Request,
                    db=Depends(database.get_db),actor=Depends(get_current_user)):
        identity,_jti=_scope(db,request,actor,patient_id,kind)
        if revision <= 0:
            raise HTTPException(422,"Revision invalid")
        t=ledger._table(db,ledger.TABLE_NAME)
        # Same durable uniqueness scope as reserve_document_intent, including
        # pending/HOLD reservations and attempts on other authorized stations.
        reserved=db.execute(sa.select(t.c.id).where(
            t.c.employer_id==identity[0],t.c.actor_id==identity[1],
            t.c.patient_id==identity[3],t.c.document_kind==kind,
            t.c.document_version==revision)).first() is not None
        return JSONResponse({"revision":revision,"reserved":reserved},
                            headers={"Cache-Control":"no-store, private"})

    @router.post("/{patient_id}/{kind}/issue")
    def issue(patient_id:int,kind:Kind,body:IssueRequest,request:Request,
              db=Depends(database.get_db),actor=Depends(get_current_user)):
        identity,jti=_scope(db,request,actor,patient_id,kind)
        if body.confirm is not True:
            raise HTTPException(422,"Explicit confirmation required")
        key=request.headers.get("Idempotency-Key","")
        if not 16<=len(key)<=128 or not key.isascii() or not all(c.isalnum() or c in "-_" for c in key):
            raise HTTPException(422,"Invalid idempotency key")
        t=validation.table(db)
        proof=db.execute(sa.select(t).where(t.c.id==body.proof_id,
             t.c.employer_id==identity[0],t.c.actor_id==identity[1],
             t.c.author_id==identity[1],t.c.patient_id==patient_id,t.c.kind==kind)).mappings().one_or_none()
        if proof is None:
            raise HTTPException(404,"Proof not found")
        content=validation._capture_pdf(get_media_root()/"documents",proof["preview_path"])
        # Independent connection owns the reservation and archive transaction.
        db.rollback()
        result=persist_lab_document(identity[1],identity[2],patient_id,body.proof_id,
              body.revision,body.intent_id,key,jti,content,kind=kind)
        return JSONResponse(result,headers={"Cache-Control":"no-store"})

    @router.get("/{patient_id}/{kind}/receipts")
    def references(patient_id:int,kind:Kind,request:Request,
                   db=Depends(database.get_db),actor=Depends(get_current_user)):
        identity,_jti=_scope(db,request,actor,patient_id,kind)
        return JSONResponse({"receipts":list_completed_references(
            db,actor,patient_id,kind,identity[2])},headers={"Cache-Control":"no-store, private"})

    @router.get("/{patient_id}/{kind}/receipts/{receipt_id}")
    def receipt(patient_id:int,kind:Kind,receipt_id:str,request:Request,
                db=Depends(database.get_db),actor=Depends(get_current_user)):
        identity,jti=_scope(db,request,actor,patient_id,kind)
        t=ledger._table(db,ledger.TABLE_NAME)
        row=db.execute(sa.select(t.c.id).where(t.c.id==receipt_id,t.c.employer_id==identity[0],
               t.c.actor_id==identity[1],t.c.workstation_id==identity[2],
               t.c.patient_id==patient_id,t.c.document_kind==kind)).first()
        if row is None:
            raise HTTPException(404,"Receipt not found")
        db.rollback()
        return JSONResponse(inspect_receipt(identity[1],identity[2],patient_id,receipt_id),
                            headers={"Cache-Control":"no-store"})

    @router.get("/{patient_id}/{kind}/receipts/{receipt_id}/pdf")
    def deliver(patient_id:int,kind:Kind,receipt_id:str,request:Request,
                db=Depends(database.get_db),actor=Depends(get_current_user)):
        identity,_jti=_scope(db,request,actor,patient_id,kind)
        content=read_completed_pdf(db,actor,identity[2],patient_id,kind,receipt_id)
        return Response(content,media_type="application/pdf",headers={
            "Cache-Control":"no-store, private",
            "Pragma":"no-cache",
            "X-Content-Type-Options":"nosniff",
            "Content-Disposition":'attachment; filename="document.pdf"',
        })
    return router
