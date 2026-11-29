from __future__ import annotations

import base64
import hashlib
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import models
from backend.config import settings as app_settings
from backend.models_patient_companion import PatientCompanionAccess
from backend.routers.auth import get_current_user, require_permission
from backend.routers.patient_companion_common import (
    get_db,
    patient_identity,
    principal_for_access,
)
from backend.routers.workstation_mode import (
    WORKSTATION_COOKIE, _find_workstation, _require_pin, _token_hash,
    _access_session_jti, enforce_authenticated_workstation_access,
)
from backend.services.qr_service import qr_service
from backend.services.station_document_eligibility import (
    SelfServiceDocumentCandidate,
    StationEligibilityContext,
    evaluate_document_eligibility,
)
from backend.services.station_care_sheet import (
    AUTHORIZE_ACTION, WITHDRAW_ACTION, authorize_withdrawal,
    care_sheet_state, verified_care_sheet_bytes,
)
from backend.services.station_presence_receipt import (
    presence_receipt_verification_code,
    reliable_presence_proof,
    render_presence_receipt_pdf,
)
from backend.services.station_arrival_bridge import (
    cabinet_local_day_bounds,
    list_station_patient_appointments_for_today,
    mark_station_appointment_arrived,
    serialize_station_appointment,
    station_appointment_for_today,
)
from backend.services.station_wall_display import (
    WALL_CALL_TTL_SECONDS,
    bounded_public_waiting_entries,
    latest_active_wall_call,
    public_identity_label,
    waiting_appointments,
    wall_identity_mode,
)

router = APIRouter()
SESSION_TTL_SECONDS = 120
FALLBACK_FAILURE_LIMIT = 5
FALLBACK_FAILURE_WINDOW_SECONDS = 15 * 60
FALLBACK_MODES = {"phone_dob", "name_dob", "disabled"}


class StationPatientClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=32, max_length=256)
    accessId: str = Field(min_length=36, max_length=36)


class StationPatientFallback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    birthDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    phone: str | None = Field(default=None, min_length=5, max_length=32)
    firstName: str | None = Field(default=None, min_length=1, max_length=100)
    lastName: str | None = Field(default=None, min_length=1, max_length=100)


class StationPatientFallbackConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fallbackMode: Literal["phone_dob", "name_dob", "disabled"]
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


class StationWallCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticketNumber: int | None = Field(default=None, ge=1, le=999)


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _station_handoff_origin(request: Request) -> str:
    """Reject Host-header poisoning of a raw QR/NFC identity bearer link.

    Cabinet/production must publish one deliberately configured, HTTPS,
    non-loopback frontend origin reachable by the patient's device. Test/local
    can use only a loopback or TestClient Host if no explicit origin is set.
    """
    configured = str(app_settings.STATION_HANDOFF_PUBLIC_ORIGIN or "").strip()
    strict = str(app_settings.ENVIRONMENT).lower() in {"cabinet", "production"}
    if configured:
        origin = configured
    elif strict:
        raise HTTPException(status_code=503, detail="STATION_HANDOFF_ORIGIN_NOT_CONFIGURED")
    else:
        origin = str(request.base_url).rstrip("/")

    try:
        parsed = urlsplit(origin)
        _ = parsed.port  # Reject invalid port numbers before issuing a bearer URL.
        valid = (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        valid = False
        parsed = None
    if not valid or parsed is None:
        raise HTTPException(status_code=503, detail="STATION_HANDOFF_ORIGIN_INVALID")

    local = parsed.hostname.lower() in {"testserver", "localhost", "127.0.0.1", "::1"}
    if strict and (parsed.scheme != "https" or local):
        raise HTTPException(status_code=503, detail="STATION_HANDOFF_ORIGIN_INSECURE")
    if not configured and not local:
        raise HTTPException(status_code=503, detail="STATION_HANDOFF_ORIGIN_NOT_TRUSTED")
    return origin.rstrip("/")


def _normalized_text(raw: str | None) -> str:
    value = unicodedata.normalize("NFKD", raw or "")
    return " ".join("".join(ch for ch in value if not unicodedata.combining(ch)).casefold().split())


def _normalized_phone(raw: str | None) -> str:
    return re.sub(r"\D", "", raw or "")


def _fallback_mode(db: Session, employer_id: int) -> str:
    config = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == employer_id).first()
    value = str(getattr(config, "station_identification_fallback", "disabled") or "disabled") if config else "disabled"
    return value if value in FALLBACK_MODES else "disabled"


def _fallback_failures_in_window(db: Session, workstation_id: str, now: datetime) -> int:
    window_start = now - timedelta(seconds=FALLBACK_FAILURE_WINDOW_SECONDS)
    rows = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.workstation_id == workstation_id,
        models.WorkstationPatientSession.created_at >= window_start,
    ).all()
    return sum(int(item.fallback_failed_attempts or 0) for item in rows)


def _reserve_fallback_attempt(
    db: Session,
    row: models.WorkstationPatientSession,
    workstation_id: str,
    now: datetime,
) -> int:
    if _fallback_failures_in_window(db, workstation_id, now) >= FALLBACK_FAILURE_LIMIT:
        raise HTTPException(status_code=429, detail="STATION_FALLBACK_LOCKED")
    updated = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == row.id,
        models.WorkstationPatientSession.claimed_at.is_(None),
        models.WorkstationPatientSession.purged_at.is_(None),
        models.WorkstationPatientSession.expires_at > now,
    ).update(
        {
            models.WorkstationPatientSession.fallback_failed_attempts:
                models.WorkstationPatientSession.fallback_failed_attempts + 1,
        },
        synchronize_session=False,
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="STATION_SESSION_ALREADY_USED")
    db.commit()
    db.refresh(row)
    failures = _fallback_failures_in_window(db, workstation_id, now)
    if failures > FALLBACK_FAILURE_LIMIT:
        raise HTTPException(status_code=429, detail="STATION_FALLBACK_LOCKED")
    return failures


def _station_or_423(request: Request, db: Session, current_user: models.User) -> models.WorkstationMode:
    row = _find_workstation(request, db, int(current_user.get_employer_id()))
    if row is None or row.default_experience != "station":
        raise HTTPException(status_code=status.HTTP_423_LOCKED, detail="STATION_IDENTITY_REQUIRED")
    return row


def _expire_and_purge(db: Session, row: models.WorkstationPatientSession, now: datetime) -> bool:
    if row.purged_at is not None:
        return True
    if row.expires_at > now:
        return False
    from backend.services.station_session_cleanup import purge_expired_station_session_on_read
    purge_expired_station_session_on_read(
        db, session_id=row.id, employer_id=row.employer_id,
        now=now, actor="ttl_station_read",
    )
    return True


def _identified_station_session_or_error(session_id: str, request: Request, db: Session, current_user: models.User):
    workstation = _station_or_423(request, db, current_user)
    row = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == session_id,
        models.WorkstationPatientSession.employer_id == workstation.employer_id,
        models.WorkstationPatientSession.workstation_id == workstation.id,
        models.WorkstationPatientSession.purged_at.is_(None),
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")
    now = datetime.utcnow()
    if _expire_and_purge(db, row, now):
        raise HTTPException(status_code=409, detail="STATION_SESSION_INVALID_OR_USED")
    if row.claimed_at is None or row.patient_id is None:
        raise HTTPException(status_code=409, detail="STATION_PATIENT_NOT_IDENTIFIED")
    patient = db.query(models.Patient).filter(
        models.Patient.id == row.patient_id,
        models.Patient.employer_id == workstation.employer_id,
        models.Patient.deleted_at.is_(None),
    ).first()
    if patient is None:
        raise HTTPException(status_code=409, detail="STATION_SESSION_PATIENT_UNAVAILABLE")
    return workstation, row


@router.get("/patient-session/config")
def get_station_patient_session_config(
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = int(current_user.get_employer_id())
    response.headers["Cache-Control"] = "no-store"
    return {"fallbackMode": _fallback_mode(db, employer_id)}


@router.patch("/patient-session/config")
def update_station_patient_session_config(
    body: StationPatientFallbackConfig,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = int(current_user.get_employer_id())
    _require_pin(db, current_user, body.ownerPin)
    config = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == employer_id).first()
    if config is None:
        raise HTTPException(status_code=404, detail="CABINET_CONFIG_NOT_FOUND")
    config.station_identification_fallback = body.fallbackMode
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"fallbackMode": body.fallbackMode}


@router.post("/patient-session", status_code=201)
def create_station_patient_session(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation = _station_or_423(request, db, current_user)
    # Validate public handoff origin BEFORE mutating or purging station sessions.
    canonical_origin = _station_handoff_origin(request)
    now = datetime.utcnow()

    existing_ids = [
        sid for (sid,) in db.query(models.WorkstationPatientSession.id).filter(
            models.WorkstationPatientSession.workstation_id == workstation.id,
            models.WorkstationPatientSession.purged_at.is_(None),
        ).all()
    ]
    for old_sid in existing_ids:
        removed = db.query(models.WorkstationPatientSession).filter(
            models.WorkstationPatientSession.id == old_sid,
            models.WorkstationPatientSession.workstation_id == workstation.id,
            models.WorkstationPatientSession.purged_at.is_(None),
        ).update({
            models.WorkstationPatientSession.patient_access_id: None,
            models.WorkstationPatientSession.patient_id: None,
            models.WorkstationPatientSession.purged_at: now,
        }, synchronize_session=False)
        if removed == 1:
            db.add(models.AuditLog(
                employer_id=workstation.employer_id,
                user_id=current_user.id,
                action="STATION_DOCUMENT_SESSION_PURGED_REPLACED",
                resource_type="WorkstationPatientSession",
                resource_id=old_sid,
                details="patient_binding_cleared=true;actor=new_station_session",
            ))

    raw = secrets.token_urlsafe(32)
    row = models.WorkstationPatientSession(
        employer_id=workstation.employer_id,
        workstation_id=workstation.id,
        claim_token_hash=_hash(raw),
        created_at=now,
        expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="STATION_SESSION_CONCURRENT_REPLACEMENT") from exc
    db.refresh(row)

    handoff_url = canonical_origin + "/companion?stationSession=" + raw
    qr_data_url = "data:image/png;base64," + base64.b64encode(
        qr_service.generate_qr_bytes(handoff_url, qr_style="classic").getvalue()
    ).decode("ascii")
    response.headers["Cache-Control"] = "no-store"
    return {
        "sessionId": row.id,
        "handoffUrl": handoff_url,
        "qrDataUrl": qr_data_url,
        "expiresAt": row.expires_at,
        "nfcPayload": handoff_url,
        "fallbackMode": _fallback_mode(db, workstation.employer_id),
    }


@router.post("/patient-session/claim")
def claim_station_patient_session(
    body: StationPatientClaim,
    response: Response,
    db: Session = Depends(get_db),
    identity=Depends(patient_identity),
):
    now = datetime.utcnow()
    # A minted QR/NFC must stop being usable if its station is revoked,
    # switched out of kiosk mode, or rehomed to another cabinet. Never
    # authenticate an orphaned patient session merely by a valid token hash.
    active_station_ids = select(models.WorkstationMode.id).where(
        models.WorkstationMode.revoked_at.is_(None),
        models.WorkstationMode.default_experience == "station",
        models.WorkstationMode.employer_id == models.WorkstationPatientSession.employer_id,
    )
    row = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.claim_token_hash == _hash(body.token),
        models.WorkstationPatientSession.purged_at.is_(None),
        models.WorkstationPatientSession.claimed_at.is_(None),
        models.WorkstationPatientSession.expires_at > now,
        models.WorkstationPatientSession.workstation_id.in_(active_station_ids),
    ).first()
    if row is None:
        raise HTTPException(status_code=409, detail="STATION_SESSION_INVALID_OR_USED")

    principal, _patient = principal_for_access(db, identity, body.accessId)
    if int(principal.employer_id) != int(row.employer_id):
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")

    access = db.query(PatientCompanionAccess).filter(
        PatientCompanionAccess.public_id == principal.access_id,
        PatientCompanionAccess.identity_id == identity.id,
        PatientCompanionAccess.revoked_at.is_(None),
    ).first()
    if access is None:
        raise HTTPException(status_code=404, detail="PATIENT_CONTEXT_NOT_FOUND")

    updated = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == row.id,
        models.WorkstationPatientSession.claimed_at.is_(None),
        models.WorkstationPatientSession.purged_at.is_(None),
        models.WorkstationPatientSession.expires_at > now,
        models.WorkstationPatientSession.workstation_id.in_(active_station_ids),
    ).update(
        {
            models.WorkstationPatientSession.claimed_at: now,
            models.WorkstationPatientSession.patient_access_id: access.id,
            models.WorkstationPatientSession.patient_id: principal.patient_id,
        },
        synchronize_session=False,
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="STATION_SESSION_ALREADY_USED")
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"status": "identified", "sessionId": row.id}



@router.post("/patient-session/{session_id}/fallback")
def fallback_station_patient_session(
    session_id: str,
    body: StationPatientFallback,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation = _station_or_423(request, db, current_user)
    row = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == session_id,
        models.WorkstationPatientSession.employer_id == workstation.employer_id,
        models.WorkstationPatientSession.workstation_id == workstation.id,
        models.WorkstationPatientSession.purged_at.is_(None),
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")

    now = datetime.utcnow()
    if _expire_and_purge(db, row, now):
        raise HTTPException(status_code=409, detail="STATION_SESSION_INVALID_OR_USED")
    if row.claimed_at is not None:
        raise HTTPException(status_code=409, detail="STATION_SESSION_ALREADY_USED")

    mode = _fallback_mode(db, workstation.employer_id)
    if mode == "disabled":
        raise HTTPException(status_code=403, detail="STATION_FALLBACK_DISABLED")
    try:
        birth_start = datetime.strptime(body.birthDate, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="IDENTIFICATION_NOT_CONFIRMED") from None
    birth_end = birth_start + timedelta(days=1)

    expected_phone = ""
    expected_first = ""
    expected_last = ""
    if mode == "phone_dob":
        expected_phone = _normalized_phone(body.phone)
        if len(expected_phone) < 5:
            raise HTTPException(status_code=422, detail="IDENTIFICATION_NOT_CONFIRMED")
    else:
        expected_first = _normalized_text(body.firstName)
        expected_last = _normalized_text(body.lastName)
        if not expected_first or not expected_last:
            raise HTTPException(status_code=422, detail="IDENTIFICATION_NOT_CONFIRMED")

    reserved_failures = _reserve_fallback_attempt(db, row, workstation.id, now)

    candidates = db.query(models.Patient).filter(
        models.Patient.employer_id == workstation.employer_id,
        models.Patient.deleted_at.is_(None),
        models.Patient.date_naissance >= birth_start,
        models.Patient.date_naissance < birth_end,
    ).all()

    if mode == "phone_dob":
        matches = [
            patient
            for patient in candidates
            if expected_phone
            in {
                _normalized_phone(patient.telephone),
                _normalized_phone(patient.telephone_2),
                _normalized_phone(patient.telephone_3),
            }
        ]
    else:
        matches = [
            patient
            for patient in candidates
            if _normalized_text(patient.prenom) == expected_first
            and _normalized_text(patient.nom) == expected_last
        ]

    if len(matches) != 1:
        if reserved_failures >= FALLBACK_FAILURE_LIMIT:
            raise HTTPException(status_code=429, detail="STATION_FALLBACK_LOCKED")
        raise HTTPException(status_code=403, detail="IDENTIFICATION_NOT_CONFIRMED")

    patient = matches[0]
    updated = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == row.id,
        models.WorkstationPatientSession.claimed_at.is_(None),
        models.WorkstationPatientSession.purged_at.is_(None),
        models.WorkstationPatientSession.expires_at > now,
    ).update(
        {
            models.WorkstationPatientSession.claimed_at: now,
            models.WorkstationPatientSession.patient_id: patient.id,
            models.WorkstationPatientSession.fallback_failed_attempts:
                models.WorkstationPatientSession.fallback_failed_attempts - 1,
        },
        synchronize_session=False,
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="STATION_SESSION_ALREADY_USED")

    db.add(models.AuditLog(
        user_id=current_user.id,
        employer_id=workstation.employer_id,
        action="STATION_PATIENT_FALLBACK_IDENTIFIED",
        resource_type="WorkstationPatientSession",
        resource_id=row.id,
        details=f"Fallback station identity confirmed; mode={mode}; credentials not logged.",
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": "identified",
        "sessionId": row.id,
        "displayName": f"{patient.prenom or ''} {patient.nom or ''}".strip(),
    }


@router.get("/patient-session/{session_id}/appointments/today")
def station_patient_today_appointments(
    session_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation, row = _identified_station_session_or_error(session_id, request, db, current_user)
    appointments = list_station_patient_appointments_for_today(
        db,
        employer_id=workstation.employer_id,
        patient_id=row.patient_id,
    )
    response.headers["Cache-Control"] = "no-store"
    if not appointments:
        return {"status": "none", "appointments": [], "staffActionRequired": True}
    return {
        "status": "single" if len(appointments) == 1 else "multiple",
        "appointments": [serialize_station_appointment(item) for item in appointments],
        "staffActionRequired": False,
    }


@router.post("/patient-session/{session_id}/staff-assistance")
def request_station_staff_assistance(
    session_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    # The cabinet deployment uses SQLite/SQLCipher, where SELECT ... FOR UPDATE is
    # ignored. Acquire the database write lock before the read-then-insert sequence
    # so concurrent assistance requests cannot both create the one-shot audit event.
    sqlite = db.get_bind().dialect.name == "sqlite"
    if sqlite:
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))

    workstation, row = _identified_station_session_or_error(session_id, request, db, current_user)

    if not sqlite:
        db.query(models.WorkstationPatientSession).filter(
            models.WorkstationPatientSession.id == row.id,
            models.WorkstationPatientSession.employer_id == workstation.employer_id,
        ).with_for_update().one()

    appointments = list_station_patient_appointments_for_today(
        db,
        employer_id=workstation.employer_id,
        patient_id=row.patient_id,
    )
    if appointments:
        if sqlite:
            db.rollback()
        raise HTTPException(status_code=409, detail="STATION_STAFF_ASSISTANCE_NOT_REQUIRED")

    existing = db.query(models.AuditLog).filter(
        models.AuditLog.employer_id == workstation.employer_id,
        models.AuditLog.action == "STATION_STAFF_ASSISTANCE_REQUESTED",
        models.AuditLog.resource_type == "WorkstationPatientSession",
        models.AuditLog.resource_id == row.id,
    ).first()
    if existing is None:
        existing = models.AuditLog(
            user_id=current_user.id,
            employer_id=workstation.employer_id,
            action="STATION_STAFF_ASSISTANCE_REQUESTED",
            resource_type="WorkstationPatientSession",
            resource_id=row.id,
            severity="WARNING",
            details="Identified station visitor has no appointment today; staff assistance requested.",
            ip_address=request.client.host if request.client else None,
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
    response.headers["Cache-Control"] = "no-store"
    return {"status": "STAFF_NOTIFIED", "alertId": existing.id}


def _require_staff_workstation(request: Request, db: Session, user: models.User) -> None:
    # Staff endpoints share the canonical desktop boundary even though the
    # workstation router also hosts intentionally public Station actions.
    if _find_workstation(request, db, int(user.get_employer_id())) is None:
        raise HTTPException(status_code=423, detail="WORKSTATION_IDENTITY_REQUIRED")
    enforce_authenticated_workstation_access(
        request, db, user, session_jti=_access_session_jti(request),
    )


@router.get("/staff-assistance")
def list_station_staff_assistance(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission("agenda")),
):
    _require_staff_workstation(request, db, current_user)
    employer_id = int(current_user.get_employer_id())
    requests = db.query(models.AuditLog).filter(
        models.AuditLog.employer_id == employer_id,
        models.AuditLog.action == "STATION_STAFF_ASSISTANCE_REQUESTED",
        models.AuditLog.resource_type == "WorkstationPatientSession",
    ).order_by(models.AuditLog.timestamp.asc(), models.AuditLog.id.asc()).all()
    if not requests:
        response.headers["Cache-Control"] = "no-store"
        return {"alerts": []}

    request_ids = {str(item.id) for item in requests}
    acknowledged = db.query(models.AuditLog.resource_id).filter(
        models.AuditLog.employer_id == employer_id,
        models.AuditLog.action == "STATION_STAFF_ASSISTANCE_ACKNOWLEDGED",
        models.AuditLog.resource_type == "AuditLog",
        models.AuditLog.resource_id.in_(request_ids),
    ).all()
    acknowledged_ids = {str(item[0]) for item in acknowledged}
    alerts = [{
        "alertId": item.id,
        "requestedAt": item.timestamp,
    } for item in requests if str(item.id) not in acknowledged_ids]
    response.headers["Cache-Control"] = "no-store"
    return {"alerts": alerts}


@router.post("/staff-assistance/{alert_id}/acknowledge")
def acknowledge_station_staff_assistance(
    alert_id: int,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission("agenda")),
):
    _require_staff_workstation(request, db, current_user)
    employer_id = int(current_user.get_employer_id())
    sqlite = db.get_bind().dialect.name == "sqlite"
    if sqlite:
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))

    requested = db.query(models.AuditLog).filter(
        models.AuditLog.id == alert_id,
        models.AuditLog.employer_id == employer_id,
        models.AuditLog.action == "STATION_STAFF_ASSISTANCE_REQUESTED",
        models.AuditLog.resource_type == "WorkstationPatientSession",
    ).first()
    if requested is None:
        if sqlite:
            db.rollback()
        raise HTTPException(status_code=404, detail="STATION_STAFF_ASSISTANCE_NOT_FOUND")

    if not sqlite:
        requested = db.query(models.AuditLog).filter(
            models.AuditLog.id == requested.id,
            models.AuditLog.employer_id == employer_id,
        ).with_for_update().one()

    existing = db.query(models.AuditLog).filter(
        models.AuditLog.employer_id == employer_id,
        models.AuditLog.action == "STATION_STAFF_ASSISTANCE_ACKNOWLEDGED",
        models.AuditLog.resource_type == "AuditLog",
        models.AuditLog.resource_id == str(alert_id),
    ).first()
    if existing is None:
        db.add(models.AuditLog(
            user_id=current_user.id,
            employer_id=employer_id,
            action="STATION_STAFF_ASSISTANCE_ACKNOWLEDGED",
            resource_type="AuditLog",
            resource_id=str(alert_id),
            details="Station staff assistance acknowledged.",
            ip_address=request.client.host if request.client else None,
        ))
        db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ACKNOWLEDGED", "alertId": alert_id}


@router.get("/wall-display")
def station_wall_display(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation = _station_or_423(request, db, current_user)
    waiting = waiting_appointments(db, employer_id=workstation.employer_id)
    identity_mode = wall_identity_mode(db, workstation.employer_id)
    response.headers["Cache-Control"] = "no-store"
    return {
        "waitingCount": len(waiting),
        "entries": bounded_public_waiting_entries(waiting, mode=identity_mode),
        "currentCall": latest_active_wall_call(
            db,
            employer_id=workstation.employer_id,
            mode=identity_mode,
        ),
        "callTtlSeconds": WALL_CALL_TTL_SECONDS,
        "identityMode": identity_mode,
    }


@router.post("/wall-display/appointments/{appointment_id}/call")
def call_patient_on_station_wall(
    appointment_id: int,
    body: StationWallCall,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission("agenda")),
):
    _require_staff_workstation(request, db, current_user)
    employer_id = int(current_user.get_employer_id())
    now = datetime.now()
    start, end = cabinet_local_day_bounds(now)
    sqlite = db.get_bind().dialect.name == "sqlite"
    if sqlite:
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": employer_id})

    query = db.query(models.Appointment).filter(
        models.Appointment.id == appointment_id,
        models.Appointment.employer_id == employer_id,
        models.Appointment.deleted_at.is_(None),
        models.Appointment.datetime_start >= start,
        models.Appointment.datetime_start < end,
        models.Appointment.status == models.AppointmentStatus.EN_SALLE_ATTENTE,
    )
    appointment = query.first() if sqlite else query.with_for_update().first()
    if appointment is None:
        if sqlite:
            db.rollback()
        raise HTTPException(status_code=404, detail="WALL_DISPLAY_APPOINTMENT_NOT_CALLABLE")

    persisted_ticket = int(appointment.ticket_number) if appointment.ticket_number is not None else None
    persisted_valid = persisted_ticket is not None and 1 <= persisted_ticket <= 999
    persisted_collision = None
    if persisted_valid:
        persisted_collision = db.query(models.Appointment.id).filter(
            models.Appointment.employer_id == employer_id,
            models.Appointment.id != appointment.id,
            models.Appointment.deleted_at.is_(None),
            models.Appointment.datetime_start >= start,
            models.Appointment.datetime_start < end,
            models.Appointment.status == models.AppointmentStatus.EN_SALLE_ATTENTE,
            models.Appointment.ticket_number == persisted_ticket,
        ).first()

    repair_required = persisted_ticket is not None and (
        not persisted_valid or persisted_collision is not None
    )
    if persisted_ticket is None:
        if body.ticketNumber is None:
            if sqlite:
                db.rollback()
            raise HTTPException(status_code=409, detail="WALL_DISPLAY_TICKET_REQUIRED")
        ticket_number = int(body.ticketNumber)
    elif repair_required:
        if body.ticketNumber is None:
            if sqlite:
                db.rollback()
            detail = "WALL_DISPLAY_TICKET_INVALID" if not persisted_valid else "WALL_DISPLAY_TICKET_IN_USE"
            raise HTTPException(status_code=409, detail=detail)
        ticket_number = int(body.ticketNumber)
    else:
        ticket_number = persisted_ticket
        if body.ticketNumber is not None and int(body.ticketNumber) != ticket_number:
            if sqlite:
                db.rollback()
            raise HTTPException(status_code=409, detail="WALL_DISPLAY_TICKET_MISMATCH")

    collision = db.query(models.Appointment.id).filter(
        models.Appointment.employer_id == employer_id,
        models.Appointment.id != appointment.id,
        models.Appointment.deleted_at.is_(None),
        models.Appointment.datetime_start >= start,
        models.Appointment.datetime_start < end,
        models.Appointment.status == models.AppointmentStatus.EN_SALLE_ATTENTE,
        models.Appointment.ticket_number == ticket_number,
    ).first()
    if collision is not None:
        if sqlite:
            db.rollback()
        raise HTTPException(status_code=409, detail="WALL_DISPLAY_TICKET_IN_USE")

    if appointment.ticket_number != ticket_number:
        appointment.ticket_number = ticket_number

    event = models.AuditLog(
        timestamp=datetime.utcnow(),
        user_id=current_user.id,
        employer_id=employer_id,
        action="STATION_WALL_PATIENT_CALLED",
        resource_type="Appointment",
        resource_id=str(appointment.id),
        details=f"Staff-triggered wall call; display_ticket={ticket_number}; ttl_seconds={WALL_CALL_TTL_SECONDS}.",
        ip_address=request.client.host if request.client else None,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    response.headers["Cache-Control"] = "no-store"
    identity_mode = wall_identity_mode(db, employer_id)
    return {
        "status": "CALLED",
        "ticketNumber": ticket_number,
        "identityLabel": public_identity_label(appointment, identity_mode),
        "expiresAt": (event.timestamp + timedelta(seconds=WALL_CALL_TTL_SECONDS)).replace(tzinfo=timezone.utc),
    }


@router.post("/patient-session/{session_id}/appointments/{appointment_id}/arrive")
def station_patient_arrive(
    session_id: str,
    appointment_id: int,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation, row = _identified_station_session_or_error(session_id, request, db, current_user)
    appointment = station_appointment_for_today(
        db,
        appointment_id=appointment_id,
        employer_id=workstation.employer_id,
        patient_id=row.patient_id,
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="STATION_APPOINTMENT_NOT_FOUND")
    try:
        appointment, changed = mark_station_appointment_arrived(
            db,
            appointment=appointment,
            employer_id=workstation.employer_id,
            patient_id=row.patient_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if changed:
        db.add(models.AuditLog(
            user_id=current_user.id,
            employer_id=workstation.employer_id,
            action="STATION_APPOINTMENT_ARRIVED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            details="Arrival confirmed from registered Station; queue state not assigned.",
            ip_address=request.client.host if request.client else None,
        ))
        db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ARRIVED", "appointmentId": appointment.id}


@router.post("/documents/care-sheet/{document_id}/authorize-withdrawal")
def authorize_station_care_sheet_withdrawal(
    document_id: int, request: Request, response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission("accounting")),
):
    employer_id = int(current_user.get_employer_id())
    staff_workstation = _find_workstation(request, db, employer_id)
    if staff_workstation is None or staff_workstation.default_experience == "station":
        raise HTTPException(status_code=423, detail="STAFF_WORKSTATION_REQUIRED")
    document = db.query(models.DocumentArchive).join(
        models.Patient, models.Patient.id == models.DocumentArchive.patient_id,
    ).filter(
        models.DocumentArchive.id == document_id,
        models.Patient.employer_id == employer_id,
        models.Patient.deleted_at.is_(None),
    ).first()
    if document is None:
        raise HTTPException(status_code=404, detail="CARE_SHEET_NOT_FOUND")
    try:
        created = authorize_withdrawal(
            db, document, employer_id=employer_id, user_id=current_user.id,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    response.headers["Cache-Control"] = "no-store"
    return {"status": "AUTHORIZED", "documentId": document.id, "created": created}


@router.get("/patient-session/{session_id}/documents")
def station_available_documents(
    session_id: str, request: Request, response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation, row = _identified_station_session_or_error(
        session_id, request, db, current_user,
    )
    now = datetime.utcnow()
    context = StationEligibilityContext(
        tenant_id=workstation.employer_id, patient_id=row.patient_id,
        station_id=workstation.id, session_id=row.id,
        session_tenant_id=row.employer_id, session_patient_id=row.patient_id,
        session_station_id=row.workstation_id,
        session_created_at=row.created_at, session_claimed_at=row.claimed_at,
        session_expires_at=row.expires_at, session_purged_at=row.purged_at,
        station_tenant_id=workstation.employer_id,
        station_experience=workstation.default_experience,
        station_revoked_at=workstation.revoked_at, now=now,
    )
    documents = db.query(models.DocumentArchive).filter(
        models.DocumentArchive.patient_id == row.patient_id,
        models.DocumentArchive.status == models.DocumentStatus.ACTIF,
        models.DocumentArchive.is_latest_version.is_(True),
    ).order_by(models.DocumentArchive.id.desc()).limit(100).all()
    available = []
    for document in documents:
        state = care_sheet_state(db, document, employer_id=workstation.employer_id)
        decision = evaluate_document_eligibility(
            context,
            SelfServiceDocumentCandidate(
                document_id=str(document.id), tenant_id=workstation.employer_id,
                patient_id=document.patient_id, kind="care_sheet",
                is_active=True, is_latest_version=True,
                finalized=state.finalized,
                withdrawal_authorized=state.withdrawal_authorized,
            ),
        )
        if decision.eligible:
            available.append({"documentId": document.id, "kind": "care_sheet"})
    appointments = list_station_patient_appointments_for_today(
        db, employer_id=workstation.employer_id, patient_id=row.patient_id,
    )
    for appointment in appointments:
        proof = reliable_presence_proof(
            db, employer_id=workstation.employer_id,
            patient_id=row.patient_id, appointment=appointment,
        )
        if proof is None:
            continue
        decision = evaluate_document_eligibility(
            context,
            SelfServiceDocumentCandidate(
                document_id=f"presence-receipt:{appointment.id}:{proof.audit_id}",
                tenant_id=appointment.employer_id,
                patient_id=appointment.patient_id,
                kind="presence_receipt",
                is_active=appointment.deleted_at is None,
                is_latest_version=True,
                presence_confirmed=True,
                presence_proof_source=proof.source,
            ),
        )
        if decision.eligible:
            available.append({"documentId": appointment.id, "kind": "presence_receipt"})
    response.headers["Cache-Control"] = "no-store"
    return {"documents": available}


@router.get("/patient-session/{session_id}/documents/care-sheet/{document_id}")
def station_care_sheet(
    session_id: str, document_id: int, request: Request,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    # A shared Station must never receive patient document bytes or write a
    # clinical PDF to its local Downloads directory. Existing clients fail closed.
    _identified_station_session_or_error(session_id, request, db, current_user)
    raise HTTPException(status_code=423, detail="STATION_PDF_REQUIRES_PERSONAL_COMPANION")


@router.get("/patient-session/{session_id}/documents/presence-receipt/{appointment_id}")
def station_presence_receipt(
    session_id: str,
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    # Shared/kiosk Station must never receive clinical or attendance PDF bytes.
    # Presence receipts are delivered by authenticated personal Companion only.
    _identified_station_session_or_error(session_id, request, db, current_user)
    raise HTTPException(status_code=423, detail="STATION_PDF_REQUIRES_PERSONAL_COMPANION")


@router.get("/patient-session/{session_id}")
def station_patient_session_status(
    session_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    workstation = _station_or_423(request, db, current_user)
    row = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == session_id,
        models.WorkstationPatientSession.employer_id == workstation.employer_id,
        models.WorkstationPatientSession.workstation_id == workstation.id,
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")
    now = datetime.utcnow()
    if _expire_and_purge(db, row, now):
        return {"status": "expired", "sessionId": row.id}

    payload = {"status": "pending", "sessionId": row.id, "expiresAt": row.expires_at}
    if row.claimed_at is not None and row.patient_id is not None:
        patient = db.query(models.Patient).filter(
            models.Patient.id == row.patient_id,
            models.Patient.employer_id == row.employer_id,
            models.Patient.deleted_at.is_(None),
        ).first()
        if patient is None:
            raise HTTPException(status_code=409, detail="STATION_SESSION_PATIENT_UNAVAILABLE")
        payload = {
            "status": "identified",
            "sessionId": row.id,
            "displayName": f"{patient.prenom or ''} {patient.nom or ''}".strip(),
            "claimedAt": row.claimed_at,
            "companionPaired": row.patient_access_id is not None,
        }
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.post("/patient-session/{session_id}/purge", status_code=204)
def purge_station_patient_session(
    session_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    # Cleanup must remain possible after Station -> Cabinet mode changes or revocation.
    # Identity creation and document access still require active Station mode.
    # A revoked workstation must not access documents, but its authenticated,
    # device-bound session may still be scrubbed. The regular lookup excludes
    # revoked rows, so resolve ONLY the matching cookie hash for cleanup.
    raw_cookie = request.cookies.get(WORKSTATION_COOKIE)
    if not raw_cookie:
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")
    workstation = db.query(models.WorkstationMode).filter(
        models.WorkstationMode.token_hash == _token_hash(raw_cookie),
        models.WorkstationMode.employer_id == int(current_user.get_employer_id()),
    ).first()
    if workstation is None:
        raise HTTPException(status_code=404, detail="STATION_SESSION_NOT_FOUND")
    now = datetime.utcnow()
    updated = db.query(models.WorkstationPatientSession).filter(
        models.WorkstationPatientSession.id == session_id,
        models.WorkstationPatientSession.employer_id == workstation.employer_id,
        models.WorkstationPatientSession.workstation_id == workstation.id,
        models.WorkstationPatientSession.purged_at.is_(None),
    ).update(
        {
            models.WorkstationPatientSession.patient_access_id: None,
            models.WorkstationPatientSession.patient_id: None,
            models.WorkstationPatientSession.purged_at: now,
        },
        synchronize_session=False,
    )
    if updated:
        db.add(models.AuditLog(
            user_id=current_user.id,
            employer_id=workstation.employer_id,
            action="STATION_DOCUMENT_SESSION_PURGED_STATION",
            resource_type="WorkstationPatientSession",
            resource_id=session_id,
            details="patient_binding_cleared=true;actor=station_cookie",
            ip_address=request.client.host if request.client else None,
        ))
        db.commit()
    return Response(status_code=204)
