"""V1.5-00.3 trusted workstation-mode contract."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.routers.auth import get_current_user, get_current_user_optional, has_permission, is_superadmin_user
from backend.security import ALGORITHM, SECRET_KEY, get_password_hash, verify_password
from backend.utils.rate_limit import (
    enforce_failure_rate_limit,
    record_rate_limit_failure,
    reset_rate_limit_failures,
)

router = APIRouter(tags=["Workstation Mode"])
get_db = database.get_db
logger = logging.getLogger(__name__)

WORKSTATION_COOKIE = "dc_workstation"
ESCAPE_COOKIE = "dc_station_escape"
ESCAPE_TTL_MINUTES = 5
PAIRING_TTL_MINUTES = 10
PAIRING_FAILURE_LIMIT = 5
PAIRING_FAILURE_WINDOW_SECONDS = 10 * 60


class OwnerPinSetup(BaseModel):
    accountPassword: str = Field(min_length=1, max_length=256)
    newPin: str = Field(pattern=r"^\d{4,8}$")


class WorkstationEnrollment(BaseModel):
    accountPassword: str = Field(min_length=1, max_length=256)


class PairingCodeIssue(BaseModel):
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


class PairingClaim(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")
    displayName: str = Field(min_length=1, max_length=80)


class WorkstationRename(BaseModel):
    displayName: str = Field(min_length=1, max_length=80)
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


class WorkstationRevoke(BaseModel):
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


class ModeChange(BaseModel):
    mode: Literal["cabinet", "station", "control_center"]
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


class StationEscape(BaseModel):
    ownerPin: str = Field(pattern=r"^\d{4,8}$")


def _employer_id(user: models.User) -> int:
    return int(user.get_employer_id())


def _cookie_secure() -> bool:
    env = getattr(settings, "ENVIRONMENT", "development").lower()
    https = __import__("os").getenv("DIGITALCROWN_ENABLE_HTTPS", "false").lower() in {"1", "true", "yes", "on"}
    return env == "production" or (env == "cabinet" and https)


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _pairing_code_pepper() -> bytes:
    configured = str(getattr(settings, "PAIRING_CODE_PEPPER", "") or "").strip()
    if configured:
        return configured.encode("utf-8")
    # Backwards-compatible local/test fallback: domain-separated derivation,
    # never the raw application SECRET_KEY used directly as the pairing HMAC key.
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        b"digital-crown/workstation-pairing-pepper/v1",
        hashlib.sha256,
    ).digest()


def _pairing_code_hash(employer_id: int, code: str) -> str:
    message = f"{employer_id}:{code}".encode("utf-8")
    return hmac.new(_pairing_code_pepper(), message, hashlib.sha256).hexdigest()


def _normalized_display_name(value: str) -> str:
    normalized = " ".join(value.split())
    if not normalized:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Station name is required")
    if len(normalized) > 80:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Station name is too long")
    return normalized


def _access_session_jti(request: Request) -> str | None:
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1]
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if payload.get("type") != "access":
        return None
    jti = payload.get("jti")
    return str(jti) if jti else None


def _set_workstation_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        WORKSTATION_COOKIE,
        raw,
        max_age=60 * 60 * 24 * 365 * 5,
        httponly=True,
        secure=_cookie_secure(),
        samesite="strict",
        path="/",
    )
def _authorized_admin(user: models.User) -> bool:
    return is_superadmin_user(user) or has_permission(user, "admin")


def _can_configure_pin(user: models.User) -> bool:
    if is_superadmin_user(user):
        return True
    employer_id = _employer_id(user)
    return user.employer_id is None and int(user.id) == employer_id


def _add_audit_entry(
    db: Session,
    *,
    user: models.User,
    action: str,
    resource_type: str,
    resource_id: str,
    details: str,
    request: Request,
) -> None:
    db.add(models.AuditLog(
        user_id=user.id,
        employer_id=_employer_id(user),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        ip_address=request.client.host if request.client else None,
    ))


def _commit_with_audit(
    db: Session,
    *,
    user: models.User,
    action: str,
    resource_type: str,
    resource_id: str,
    details: str,
    request: Request,
) -> None:
    try:
        _add_audit_entry(
            db,
            user=user,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details,
            request=request,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Atomic workstation audit commit failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workstation change could not be audited",
        ) from exc


def _enforce_failure_limit_with_audit(
    request: Request,
    db: Session,
    user: models.User,
    *,
    scope: str,
    action: str,
    resource_id: str,
) -> None:
    try:
        enforce_failure_rate_limit(request, scope=scope, max_attempts=5)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            _commit_with_audit(
                db,
                user=user,
                action=action,
                resource_type="WorkstationSecurity",
                resource_id=resource_id,
                details="Privileged workstation action blocked by failure-only rate limit.",
                request=request,
            )
        raise


def _find_workstation(request: Request, db: Session, employer_id: int | None = None) -> models.WorkstationMode | None:
    raw = request.cookies.get(WORKSTATION_COOKIE)
    if not raw:
        return None
    query = db.query(models.WorkstationMode).filter(
        models.WorkstationMode.token_hash == _token_hash(raw),
        models.WorkstationMode.revoked_at.is_(None),
    )
    if employer_id is not None:
        query = query.filter(models.WorkstationMode.employer_id == employer_id)
    return query.first()


def _touch_workstation(db: Session, row: models.WorkstationMode) -> None:
    now = datetime.utcnow()
    if row.last_seen_at is not None and (now - row.last_seen_at).total_seconds() < 60:
        return
    try:
        row.last_seen_at = now
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        logger.warning("Workstation heartbeat could not be persisted", exc_info=True)


def _station_status(row: models.WorkstationMode) -> str:
    if row.revoked_at is not None:
        return "revoked"
    if row.last_seen_at is None:
        return "offline"
    return "recent" if (datetime.utcnow() - row.last_seen_at).total_seconds() <= 120 else "offline"


def _tenant_has_workstations(db: Session, employer_id: int) -> bool:
    return (
        db.query(models.WorkstationMode.id)
        .filter(models.WorkstationMode.employer_id == employer_id)
        .first()
        is not None
    )


def _create_workstation_row(
    db: Session,
    user: models.User,
    *,
    display_name: str | None = None,
) -> tuple[models.WorkstationMode, str]:
    raw = secrets.token_urlsafe(32)
    row = models.WorkstationMode(
        employer_id=_employer_id(user),
        token_hash=_token_hash(raw),
        display_name=_normalized_display_name(display_name) if display_name is not None else None,
        default_experience=None,
        mode_revision=0,
        last_seen_at=datetime.utcnow(),
        updated_by_user_id=user.id,
    )
    db.add(row)
    db.flush()
    return row, raw


def _register_workstation(
    request: Request,
    response: Response,
    db: Session,
    user: models.User,
    *,
    display_name: str | None = None,
) -> models.WorkstationMode:
    row, raw = _create_workstation_row(db, user, display_name=display_name)
    _commit_with_audit(
        db,
        user=user,
        action="WORKSTATION_REGISTERED",
        resource_type="WorkstationMode",
        resource_id=row.id,
        details="Opaque server-side workstation identity registered.",
        request=request,
    )
    db.refresh(row)
    _set_workstation_cookie(response, raw)
    response.delete_cookie(ESCAPE_COOKIE, path="/")
    return row


def _get_or_create_workstation(
    request: Request,
    response: Response,
    db: Session,
    user: models.User,
) -> models.WorkstationMode:
    employer_id = _employer_id(user)
    row = _find_workstation(request, db, employer_id)
    if row is not None:
        return row

    if _tenant_has_workstations(db, employer_id):
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="WORKSTATION_ENROLLMENT_REQUIRED",
        )

    return _register_workstation(request, response, db, user)
def _security_policy(db: Session, employer_id: int) -> models.WorkstationSecurityPolicy | None:
    return (
        db.query(models.WorkstationSecurityPolicy)
        .filter(models.WorkstationSecurityPolicy.employer_id == employer_id)
        .first()
    )


def _pairing_policy_for_update(db: Session, employer_id: int) -> models.WorkstationSecurityPolicy:
    policy = (
        db.query(models.WorkstationSecurityPolicy)
        .filter(models.WorkstationSecurityPolicy.employer_id == employer_id)
        .with_for_update()
        .first()
    )
    if policy is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Owner PIN is not configured")
    return policy


def _pairing_window_is_expired(policy: models.WorkstationSecurityPolicy, now: datetime) -> bool:
    started = policy.pairing_failure_window_started_at
    return started is None or (now - started).total_seconds() >= PAIRING_FAILURE_WINDOW_SECONDS


def _reset_pairing_failure_state(policy: models.WorkstationSecurityPolicy) -> None:
    policy.pairing_failed_attempts = 0
    policy.pairing_failure_window_started_at = None
    policy.pairing_locked_until = None


def _begin_persistent_pairing_attempt(
    db: Session,
    *,
    employer_id: int,
    user: models.User,
    request: Request,
) -> tuple[models.WorkstationSecurityPolicy, datetime]:
    """Acquire the tenant policy lock and keep it through pairing verification."""
    now = datetime.utcnow()
    try:
        policy = _pairing_policy_for_update(db, employer_id)
        if _pairing_window_is_expired(policy, now):
            _reset_pairing_failure_state(policy)

        if int(policy.pairing_failed_attempts or 0) >= PAIRING_FAILURE_LIMIT:
            started = policy.pairing_failure_window_started_at or now
            locked_until = policy.pairing_locked_until or (
                started + timedelta(seconds=PAIRING_FAILURE_WINDOW_SECONDS)
            )
            policy.pairing_locked_until = locked_until
            retry_after = max(1, int((locked_until - now).total_seconds()))
            _add_audit_entry(
                db,
                user=user,
                action="WORKSTATION_PAIRING_DB_RATE_LIMITED",
                resource_type="WorkstationSecurity",
                resource_id=str(employer_id),
                details="Pairing claim blocked by persistent tenant-wide failure limit.",
                request=request,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many pairing attempts",
                headers={"Retry-After": str(retry_after)},
            )

        # Do not commit here: the row lock intentionally remains held until the
        # code attempt either records a failure or commits a successful pairing.
        return policy, now
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Persistent workstation pairing rate-limit check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Pairing security state unavailable",
        ) from exc


def _record_persistent_pairing_failure_locked(
    policy: models.WorkstationSecurityPolicy,
    now: datetime,
) -> None:
    if policy.pairing_failure_window_started_at is None:
        policy.pairing_failure_window_started_at = now
    policy.pairing_failed_attempts = int(policy.pairing_failed_attempts or 0) + 1
    if policy.pairing_failed_attempts >= PAIRING_FAILURE_LIMIT:
        started = policy.pairing_failure_window_started_at or now
        policy.pairing_locked_until = started + timedelta(seconds=PAIRING_FAILURE_WINDOW_SECONDS)


def _require_pin(db: Session, user: models.User, pin: str) -> models.WorkstationSecurityPolicy:
    if not _authorized_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin/owner required")
    policy = _security_policy(db, _employer_id(user))
    if policy is None or not policy.owner_pin_hash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Owner PIN is not configured")
    if not verify_password(pin, policy.owner_pin_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid owner PIN")
    return policy


def _escape_payload(request: Request, row: models.WorkstationMode) -> dict | None:
    raw = request.cookies.get(ESCAPE_COOKIE)
    if not raw:
        return None
    try:
        payload = jwt.decode(raw, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if (
        payload.get("type") != "workstation_escape"
        or payload.get("wsid") != row.id
        or int(payload.get("tenant", -1)) != int(row.employer_id)
        or int(payload.get("rev", -1)) != int(row.mode_revision or 0)
    ):
        return None
    return payload


def _escape_authorized(
    request: Request,
    row: models.WorkstationMode,
    user: models.User,
    session_jti: str | None = None,
) -> bool:
    payload = _escape_payload(request, row)
    current_jti = session_jti or _access_session_jti(request)
    return bool(
        payload
        and current_jti
        and str(payload.get("sub", "")) == str(user.id)
        and str(payload.get("sid", "")) == current_jti
    )


def _escape_expires_at(
    request: Request,
    row: models.WorkstationMode,
    user: models.User,
    session_jti: str | None = None,
) -> int | None:
    payload = _escape_payload(request, row)
    if not _escape_authorized(request, row, user, session_jti=session_jti):
        return None
    try:
        return int(payload.get("exp"))
    except (TypeError, ValueError):
        return None


def enforce_workstation_access_from_values(
    *,
    db: Session,
    user: models.User,
    workstation_cookie: str | None,
    escape_cookie: str | None,
    session_jti: str | None,
) -> None:
    """Transport-neutral Station authority used by HTTP and long-lived channels."""
    employer_id = _employer_id(user)
    row = None
    if workstation_cookie:
        row = (
            db.query(models.WorkstationMode)
            .filter(
                models.WorkstationMode.token_hash == _token_hash(workstation_cookie),
                models.WorkstationMode.employer_id == employer_id,
                models.WorkstationMode.revoked_at.is_(None),
            )
            .first()
        )

    if row is None:
        if workstation_cookie or _tenant_has_workstations(db, employer_id):
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="WORKSTATION_IDENTITY_REQUIRED",
            )
        return

    escape_authorized = False
    if row.default_experience == "station" and escape_cookie and session_jti:
        try:
            payload = jwt.decode(escape_cookie, SECRET_KEY, algorithms=[ALGORITHM])
            escape_authorized = bool(
                payload.get("type") == "workstation_escape"
                and payload.get("wsid") == row.id
                and int(payload.get("tenant", -1)) == int(row.employer_id)
                and int(payload.get("rev", -1)) == int(row.mode_revision or 0)
                and str(payload.get("sub", "")) == str(user.id)
                and str(payload.get("sid", "")) == session_jti
            )
        except (JWTError, TypeError, ValueError):
            escape_authorized = False

    if row.default_experience == "station" and not escape_authorized:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="WORKSTATION_STATION_LOCKED",
        )


def enforce_authenticated_workstation_access(
    request: Request,
    db: Session,
    user: models.User,
    *,
    session_jti: str | None,
) -> None:
    enforce_workstation_access_from_values(
        db=db,
        user=user,
        workstation_cookie=request.cookies.get(WORKSTATION_COOKIE),
        escape_cookie=request.cookies.get(ESCAPE_COOKIE),
        session_jti=session_jti,
    )


def _workstation_theme(db: Session, employer_id: int) -> dict | None:
    # Display-only projection; never expose clinic identity, contacts or records.
    config = db.query(models.CabinetConfig).filter(
        models.CabinetConfig.owner_id == employer_id
    ).first()
    if config is None:
        return None
    return {
        "selected_theme": config.selected_theme,
        "primary_color": config.primary_color,
        "secondary_color": config.secondary_color,
        "accent_color": config.accent_color,
        "app_accent_color": getattr(config, "app_accent_color", None),
    }


def _state_payload(request: Request, row: models.WorkstationMode, user: models.User, db: Session) -> dict:
    policy = _security_policy(db, _employer_id(user))
    session_jti = _access_session_jti(request)
    escape_authorized = _escape_authorized(request, row, user, session_jti=session_jti)
    return {
        "workstationId": row.id,
        "displayName": row.display_name,
        "lastSeenAt": row.last_seen_at,
        "defaultExperience": row.default_experience,
        "pinConfigured": bool(policy and policy.owner_pin_hash),
        "canManage": _authorized_admin(user),
        "canConfigurePin": _can_configure_pin(user),
        "theme": _workstation_theme(db, _employer_id(user)),
        "stationLocked": row.default_experience == "station",
        "stationEscapeAuthorized": escape_authorized,
        "stationEscapeExpiresAt": _escape_expires_at(request, row, user, session_jti=session_jti),
        "enrollmentRequired": False,
    }


@router.get("/bootstrap")
async def bootstrap_state(
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.User | None = Depends(get_current_user_optional),
):
    employer_id = _employer_id(current_user) if current_user is not None else None
    policy = _security_policy(db, employer_id) if employer_id is not None else None
    has_clinic_config = False
    if current_user is not None and employer_id is not None:
        has_clinic_config = (
            db.query(models.CabinetConfig.id)
            .filter(models.CabinetConfig.owner_id == employer_id)
            .first()
            is not None
        )

    auth_context = {
        "authenticated": current_user is not None,
        "hasClinicConfig": has_clinic_config,
        "pinConfigured": bool(policy and policy.owner_pin_hash),
        "canManage": _authorized_admin(current_user) if current_user is not None else False,
        "canConfigurePin": _can_configure_pin(current_user) if current_user is not None else False,
    }

    row = _find_workstation(request, db, employer_id)
    if row is None:
        enrollment_required = bool(
            current_user is not None
            and employer_id is not None
            and _tenant_has_workstations(db, employer_id)
        )
        return {
            "workstationId": None,
            "displayName": None,
            "defaultExperience": None,
            "stationLocked": False,
            "stationEscapeAuthorized": False,
            "stationEscapeExpiresAt": None,
            "enrollmentRequired": enrollment_required,
            **auth_context,
        }

    _touch_workstation(db, row)

    # Escape authority is user- and access-session-bound. Anonymous bootstrap
    # may reveal only the workstation's non-sensitive routing mode.
    if current_user is not None:
        session_jti = _access_session_jti(request)
        escape_authorized = _escape_authorized(request, row, current_user, session_jti=session_jti)
        escape_expires_at = _escape_expires_at(request, row, current_user, session_jti=session_jti)
    else:
        escape_authorized = False
        escape_expires_at = None
    return {
        "workstationId": row.id,
        "displayName": row.display_name,
        "defaultExperience": row.default_experience,
        "stationLocked": row.default_experience == "station",
        "stationEscapeAuthorized": escape_authorized,
        "stationEscapeExpiresAt": escape_expires_at,
        "enrollmentRequired": False,
        "theme": _workstation_theme(db, employer_id) if current_user is not None and employer_id is not None else None,
        **auth_context,
    }


@router.get("/registry")
def list_workstations(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    if not _authorized_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    rows = (
        db.query(models.WorkstationMode)
        .filter(models.WorkstationMode.employer_id == _employer_id(current_user))
        .order_by(models.WorkstationMode.created_at.asc())
        .all()
    )
    return [
        {
            "workstationId": row.id,
            "displayName": row.display_name,
            "defaultExperience": row.default_experience,
            "revoked": row.revoked_at is not None,
            "status": _station_status(row),
            "lastSeenAt": row.last_seen_at,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        }
        for row in rows
    ]


@router.post("/pairing-code")
def issue_pairing_code(
    payload: PairingCodeIssue,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = _employer_id(current_user)
    scope = f"workstation-pairing-code:{employer_id}"
    _enforce_failure_limit_with_audit(
        request,
        db,
        current_user,
        scope=scope,
        action="WORKSTATION_PAIRING_CODE_RATE_LIMITED",
        resource_id=str(employer_id),
    )
    try:
        _require_pin(db, current_user, payload.ownerPin)
    except HTTPException as exc:
        if exc.detail == "Invalid owner PIN":
            record_rate_limit_failure(request, scope)
        raise

    # Serialize code issuance per cabinet. The DB unique partial index is the
    # final invariant; this row lock avoids turning a normal concurrent issue
    # race into a uniqueness error on PostgreSQL.
    pairing_policy = (
        db.query(models.WorkstationSecurityPolicy)
        .filter(models.WorkstationSecurityPolicy.employer_id == employer_id)
        .with_for_update()
        .one()
    )
    _reset_pairing_failure_state(pairing_policy)

    now = datetime.utcnow()
    for stale in db.query(models.WorkstationPairingCode).filter(
        models.WorkstationPairingCode.employer_id == employer_id,
        models.WorkstationPairingCode.used_at.is_(None),
    ).all():
        stale.used_at = now

    code = None
    code_hash = None
    for _attempt in range(20):
        candidate = f"{secrets.randbelow(1_000_000):06d}"
        candidate_hash = _pairing_code_hash(employer_id, candidate)
        exists = db.query(models.WorkstationPairingCode.id).filter(
            models.WorkstationPairingCode.code_hash == candidate_hash
        ).first()
        if exists is None:
            code = candidate
            code_hash = candidate_hash
            break
    if code is None or code_hash is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Pairing code unavailable")
    expires_at = now + timedelta(minutes=PAIRING_TTL_MINUTES)
    db.add(models.WorkstationPairingCode(
        employer_id=employer_id,
        code_hash=code_hash,
        expires_at=expires_at,
        created_by_user_id=current_user.id,
    ))
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_PAIRING_CODE_ISSUED",
        resource_type="WorkstationPairingCode",
        resource_id=str(employer_id),
        details=f"Single-use pairing code issued; ttl_minutes={PAIRING_TTL_MINUTES}; secret not logged.",
        request=request,
    )
    reset_rate_limit_failures(request, scope)
    return {"code": code, "expiresAt": expires_at}


@router.post("/pair")
def pair_workstation(
    payload: PairingClaim,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = _employer_id(current_user)
    if _find_workstation(request, db, employer_id) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workstation is already paired")

    pairing_policy, now = _begin_persistent_pairing_attempt(
        db,
        employer_id=employer_id,
        user=current_user,
        request=request,
    )
    consumed = (
        db.query(models.WorkstationPairingCode)
        .filter(
            models.WorkstationPairingCode.employer_id == employer_id,
            models.WorkstationPairingCode.code_hash == _pairing_code_hash(employer_id, payload.code),
            models.WorkstationPairingCode.used_at.is_(None),
            models.WorkstationPairingCode.expires_at >= now,
        )
        .update(
            {models.WorkstationPairingCode.used_at: now},
            synchronize_session=False,
        )
    )
    if consumed != 1:
        _record_persistent_pairing_failure_locked(pairing_policy, now)
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception("Persistent workstation pairing failure counter could not be committed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Pairing security state unavailable",
            ) from exc
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or expired pairing code")

    try:
        row, raw = _create_workstation_row(
            db,
            current_user,
            display_name=payload.displayName,
        )
        _reset_pairing_failure_state(pairing_policy)
        _add_audit_entry(
            db,
            user=current_user,
            action="WORKSTATION_REGISTERED",
            resource_type="WorkstationMode",
            resource_id=row.id,
            details="Opaque server-side workstation identity registered.",
            request=request,
        )
        _add_audit_entry(
            db,
            user=current_user,
            action="WORKSTATION_PAIRED",
            resource_type="WorkstationMode",
            resource_id=row.id,
            details="Workstation paired with single-use code; secret not logged.",
            request=request,
        )
        # Critical atomic boundary: code consumption + workstation row + both audit
        # records must commit together. Any failure rolls the whole pairing back.
        db.commit()
        db.refresh(row)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Atomic workstation pairing transaction failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workstation pairing could not be committed",
        ) from exc

    _set_workstation_cookie(response, raw)
    response.delete_cookie(ESCAPE_COOKIE, path="/")
    return _state_payload(request, row, current_user, db)


@router.patch("/{workstation_id}/name")
def rename_workstation(
    workstation_id: str,
    payload: WorkstationRename,
    request: Request,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    scope = f"workstation-rename:{_employer_id(current_user)}:{workstation_id}"
    _enforce_failure_limit_with_audit(
        request, db, current_user, scope=scope,
        action="WORKSTATION_RENAME_RATE_LIMITED", resource_id=workstation_id,
    )
    try:
        _require_pin(db, current_user, payload.ownerPin)
    except HTTPException as exc:
        if exc.detail == "Invalid owner PIN":
            record_rate_limit_failure(request, scope)
        raise
    row = (
        db.query(models.WorkstationMode)
        .filter(
            models.WorkstationMode.id == workstation_id,
            models.WorkstationMode.employer_id == _employer_id(current_user),
            models.WorkstationMode.revoked_at.is_(None),
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workstation not found")
    previous = row.display_name
    row.display_name = _normalized_display_name(payload.displayName)
    row.updated_by_user_id = current_user.id
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_RENAMED",
        resource_type="WorkstationMode",
        resource_id=row.id,
        details=f"Display name changed; previous={previous!r}; current={row.display_name!r}.",
        request=request,
    )
    reset_rate_limit_failures(request, scope)
    return {"workstationId": row.id, "displayName": row.display_name}


@router.post("/{workstation_id}/revoke")
def revoke_workstation(
    workstation_id: str,
    payload: WorkstationRevoke,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    scope = f"workstation-revoke:{_employer_id(current_user)}:{workstation_id}"
    _enforce_failure_limit_with_audit(
        request, db, current_user, scope=scope,
        action="WORKSTATION_REVOKE_RATE_LIMITED", resource_id=workstation_id,
    )
    try:
        _require_pin(db, current_user, payload.ownerPin)
    except HTTPException as exc:
        if exc.detail == "Invalid owner PIN":
            record_rate_limit_failure(request, scope)
        raise
    row = (
        db.query(models.WorkstationMode)
        .filter(
            models.WorkstationMode.id == workstation_id,
            models.WorkstationMode.employer_id == _employer_id(current_user),
            models.WorkstationMode.revoked_at.is_(None),
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workstation not found")
    row.revoked_at = datetime.utcnow()
    row.mode_revision = int(row.mode_revision or 0) + 1
    row.updated_by_user_id = current_user.id
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_REVOKED",
        resource_type="WorkstationMode",
        resource_id=row.id,
        details="Workstation identity revoked.",
        request=request,
    )
    current_raw = request.cookies.get(WORKSTATION_COOKIE)
    if current_raw and _token_hash(current_raw) == row.token_hash:
        response.delete_cookie(WORKSTATION_COOKIE, path="/")
        response.delete_cookie(ESCAPE_COOKIE, path="/")
    reset_rate_limit_failures(request, scope)
    return {"ok": True, "workstationId": row.id}


@router.post("/enroll")
def enroll_workstation(
    payload: WorkstationEnrollment,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = _employer_id(current_user)
    scope = f"workstation-enroll:{employer_id}"
    _enforce_failure_limit_with_audit(
        request,
        db,
        current_user,
        scope=scope,
        action="WORKSTATION_ENROLLMENT_RATE_LIMITED",
        resource_id=str(employer_id),
    )
    if not _can_configure_pin(current_user):
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_ENROLLMENT_REJECTED",
            resource_type="WorkstationMode",
            resource_id=str(employer_id),
            details="Workstation enrollment rejected: primary owner required.",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Primary owner required")
    if (getattr(current_user, "principal_kind", "legacy") != "legacy" or
            (not is_superadmin_user(current_user) and not verify_password(payload.accountPassword, current_user.hashed_password))):
        record_rate_limit_failure(request, scope)
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_ENROLLMENT_REJECTED",
            resource_type="WorkstationMode",
            resource_id=str(employer_id),
            details="Workstation enrollment rejected: current account password invalid.",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Current password is invalid")

    reset_rate_limit_failures(request, scope)
    existing = _find_workstation(request, db, employer_id)
    if existing is not None:
        return _state_payload(request, existing, current_user, db)

    row = _register_workstation(request, response, db, current_user)
    return _state_payload(request, row, current_user, db)


@router.get("/state")
def get_state(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    row = _get_or_create_workstation(request, response, db, current_user)
    _touch_workstation(db, row)
    return _state_payload(request, row, current_user, db)


@router.post("/owner-pin")
def configure_owner_pin(
    payload: OwnerPinSetup,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    employer_id = _employer_id(current_user)
    scope = f"workstation-owner-pin:{employer_id}"
    _enforce_failure_limit_with_audit(
        request,
        db,
        current_user,
        scope=scope,
        action="WORKSTATION_OWNER_PIN_RATE_LIMITED",
        resource_id=str(employer_id),
    )
    if not _can_configure_pin(current_user):
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_OWNER_PIN_REJECTED",
            resource_type="WorkstationSecurityPolicy",
            resource_id=str(employer_id),
            details="Owner PIN setup rejected: primary owner required.",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Primary owner required")
    if (getattr(current_user, "principal_kind", "legacy") != "legacy" or
            (not is_superadmin_user(current_user) and not verify_password(payload.accountPassword, current_user.hashed_password))):
        record_rate_limit_failure(request, scope)
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_OWNER_PIN_REJECTED",
            resource_type="WorkstationSecurityPolicy",
            resource_id=str(employer_id),
            details="Owner PIN setup rejected: current account password invalid.",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Current password is invalid")

    policy = _security_policy(db, employer_id)
    if policy is None:
        policy = models.WorkstationSecurityPolicy(employer_id=employer_id)
        db.add(policy)
    policy.owner_pin_hash = get_password_hash(payload.newPin)
    policy.updated_by_user_id = current_user.id
    # PIN rotation revokes every outstanding Station escape for the tenant,
    # including copied/replayed cookies that the browser can no longer delete.
    for workstation in db.query(models.WorkstationMode).filter(
        models.WorkstationMode.employer_id == employer_id
    ).all():
        workstation.mode_revision = int(workstation.mode_revision or 0) + 1
        workstation.updated_by_user_id = current_user.id
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_OWNER_PIN_CONFIGURED",
        resource_type="WorkstationSecurityPolicy",
        resource_id=str(employer_id),
        details="Owner PIN configured or rotated; PIN value not logged.",
        request=request,
    )
    reset_rate_limit_failures(request, scope)
    response.delete_cookie(ESCAPE_COOKIE, path="/")
    return {"ok": True}


@router.post("/mode")
def change_mode(
    payload: ModeChange,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    row = _get_or_create_workstation(request, response, db, current_user)
    scope = f"workstation-mode-pin:{_employer_id(current_user)}:{row.id}"
    _enforce_failure_limit_with_audit(
        request,
        db,
        current_user,
        scope=scope,
        action="WORKSTATION_MODE_RATE_LIMITED",
        resource_id=row.id,
    )
    try:
        _require_pin(db, current_user, payload.ownerPin)
    except HTTPException as exc:
        if exc.detail == "Invalid owner PIN":
            record_rate_limit_failure(request, scope)
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_MODE_REJECTED",
            resource_type="WorkstationMode",
            resource_id=row.id,
            details=f"Mode change rejected; target={payload.mode}; reason={exc.detail}.",
            request=request,
        )
        raise

    previous = row.default_experience
    row.default_experience = payload.mode
    row.mode_revision = int(row.mode_revision or 0) + 1
    row.updated_by_user_id = current_user.id
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_MODE_CHANGED",
        resource_type="WorkstationMode",
        resource_id=row.id,
        details=f"{previous or 'hub'} -> {payload.mode}",
        request=request,
    )
    reset_rate_limit_failures(request, scope)
    response.delete_cookie(ESCAPE_COOKIE, path="/")
    return _state_payload(request, row, current_user, db)


@router.post("/station/escape")
def authorize_station_escape(
    payload: StationEscape,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    row = _get_or_create_workstation(request, response, db, current_user)
    scope = f"workstation-station-escape:{_employer_id(current_user)}:{row.id}"
    _enforce_failure_limit_with_audit(
        request,
        db,
        current_user,
        scope=scope,
        action="WORKSTATION_STATION_ESCAPE_RATE_LIMITED",
        resource_id=row.id,
    )
    try:
        _require_pin(db, current_user, payload.ownerPin)
    except HTTPException as exc:
        if exc.detail == "Invalid owner PIN":
            record_rate_limit_failure(request, scope)
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_STATION_ESCAPE_REJECTED",
            resource_type="WorkstationMode",
            resource_id=row.id,
            details=f"Station escape rejected; reason={exc.detail}.",
            request=request,
        )
        raise

    if row.default_experience != "station":
        _commit_with_audit(
            db,
            user=current_user,
            action="WORKSTATION_STATION_ESCAPE_REJECTED",
            resource_type="WorkstationMode",
            resource_id=row.id,
            details="Station escape rejected: workstation is not in Station mode.",
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workstation is not locked in Station mode")

    reset_rate_limit_failures(request, scope)
    session_jti = _access_session_jti(request)
    if not session_jti:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Access session required")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ESCAPE_TTL_MINUTES)
    token = jwt.encode(
        {
            "type": "workstation_escape",
            "wsid": row.id,
            "tenant": _employer_id(current_user),
            "sub": str(current_user.id),
            "sid": session_jti,
            "rev": int(row.mode_revision or 0),
            "iat": now,
            "exp": expires_at,
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )
    response.set_cookie(
        ESCAPE_COOKIE,
        token,
        max_age=ESCAPE_TTL_MINUTES * 60,
        httponly=True,
        secure=_cookie_secure(),
        samesite="strict",
        path="/",
    )
    _commit_with_audit(
        db,
        user=current_user,
        action="WORKSTATION_STATION_ESCAPE_AUTHORIZED",
        resource_type="WorkstationMode",
        resource_id=row.id,
        details=f"Temporary Hub escape authorized for {ESCAPE_TTL_MINUTES} minutes.",
        request=request,
    )
    return {
        "ok": True,
        "expiresInSeconds": ESCAPE_TTL_MINUTES * 60,
        "expiresAt": int(expires_at.timestamp()),
    }
