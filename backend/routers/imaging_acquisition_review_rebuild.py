"""Actual Desktop IAM, rehearsal-only review. Never issues a clinical ACK."""
import hashlib
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session
from backend import database, models
from backend.routers.auth import get_current_user, has_permission
from backend.routers.workstation_mode import _find_workstation
from backend.services.imaging_acquisition_review_rebuild import ReviewQueue, allowed, NativeSyntheticReviewQueue, native_review_allowed

router = APIRouter()
HEADERS = {"Cache-Control": "no-store"}


def scope(request, db, user, patient_id):
    queue = getattr(request.app.state, "b06_review_queue", None)
    native=type(queue) is NativeSyntheticReviewQueue and native_review_allowed(queue.root)
    if not native and (not allowed() or type(queue) is not ReviewQueue):
        raise HTTPException(404, "B06_REVIEW_UNAVAILABLE")
    if not has_permission(user, "patients") or not has_permission(user, ["cephalo", "panoramic"]):
        raise HTTPException(403, "B06_REVIEW_PERMISSION")
    tenant = int(user.get_employer_id())
    if (tenant, patient_id, int(user.id)) != queue.scope:
        raise HTTPException(403, "B06_REVIEW_SCOPE")
    station = _find_workstation(request, db, tenant)
    jti = getattr(request.state, "authenticated_access_jti", None)
    if station is None or station.default_experience != "cabinet":
        raise HTTPException(423, "B06_REVIEW_STATION")
    if not isinstance(jti, str) or not jti:
        raise HTTPException(401, "B06_REVIEW_SESSION")
    patient = db.query(models.Patient).filter(models.Patient.id == patient_id,
        models.Patient.employer_id == tenant, models.Patient.deleted_at.is_(None)).one_or_none()
    if patient is None or not patient.numero_dossier:
        raise HTTPException(403, "B06_REVIEW_PATIENT")
    prefix=b"DC/B06/IAM/ACCESS-JTI/v1\x00" if native else b""
    context=(str(station.id),hashlib.sha256(prefix+jti.encode()).hexdigest())
    if native and not queue.matches(context):
        raise HTTPException(403,"B06_REVIEW_SCOPE")
    return queue,context,patient


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    challenge: str = Field(pattern=r"^[0-9a-f]{64}$")
    capture: str = Field(pattern=r"^[0-9a-f]{32}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    numero_dossier: str = Field(min_length=1, max_length=20)
    date_naissance: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    confirmed: StrictBool


@router.get("/synthetic-review/{patient_id}")
def inventory(patient_id: int, request: Request, db: Session = Depends(database.get_db),
              user: models.User = Depends(get_current_user)):
    queue, context, _ = scope(request, db, user, patient_id)
    try:
        return JSONResponse(queue.inspect(context), headers=HEADERS)
    except Exception:
        raise HTTPException(503, "B06_REVIEW_UNAVAILABLE") from None


@router.get("/synthetic-review/{patient_id}/preview")
def preview(patient_id: int, request: Request,
            x_dc_review_challenge: str = Header(max_length=64),
            db: Session = Depends(database.get_db), user: models.User = Depends(get_current_user)):
    queue, context, _ = scope(request, db, user, patient_id)
    try:
        return Response(queue.preview(x_dc_review_challenge, context), media_type="image/png", headers=HEADERS)
    except Exception:
        raise HTTPException(409, "B06_REVIEW_PREVIEW_REFUSED") from None


@router.post("/synthetic-review/{patient_id}")
def confirm(patient_id: int, data: Confirmation, request: Request,
            db: Session = Depends(database.get_db), user: models.User = Depends(get_current_user)):
    queue, context, patient = scope(request, db, user, patient_id)
    if (data.confirmed is not True or data.numero_dossier != patient.numero_dossier
            or data.date_naissance != patient.date_naissance.date().isoformat()):
        raise HTTPException(409, "B06_REVIEW_IDENTITY")
    try:
        return JSONResponse(queue.review(data.challenge, context, data.capture, data.sha256), headers=HEADERS)
    except Exception:
        raise HTTPException(503, "B06_REVIEW_NOT_CONFIRMED") from None


class SyntheticTransfer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    capture: str = Field(pattern=r"^[0-9a-f]{32}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/synthetic-review/{patient_id}/transfer")
def transfer(patient_id: int, data: SyntheticTransfer, request: Request,
             db: Session = Depends(database.get_db),
             user: models.User = Depends(get_current_user)):
    queue, context, _ = scope(request, db, user, patient_id)
    engine = getattr(request.app.state, "b06_synthetic_writer", None)
    if engine is None:
        raise HTTPException(503, "B06_TRANSFER_UNAVAILABLE")
    try:
        return JSONResponse(queue.transfer_reviewed_synthetic(engine, context=context,
            capture=data.capture, digest=data.sha256), headers=HEADERS)
    except ValueError as exc:
        if str(exc) in {"B06_TRANSFER_NOT_REVIEWED", "B06_TRANSFER_CONTEXT"}:
            raise HTTPException(409, "B06_TRANSFER_REFUSED") from None
        raise HTTPException(503, "B06_TRANSFER_NOT_CONFIRMED") from None
    except Exception:
        raise HTTPException(503, "B06_TRANSFER_NOT_CONFIRMED") from None
