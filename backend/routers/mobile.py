from backend.core.key_material import mobile_pairing_key_hex, MOBILE_KEY_VERSION
"""Canonical mobile auth wrapper: user identity + tenant scope + rotating device refresh + contextual bridge."""
from datetime import datetime, timedelta, timezone
import base64
import logging
import os
import secrets
import uuid

from fastapi import Depends, HTTPException, Header, Query, Response
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, contains_eager

from backend import database, models, schemas
from backend.services import signup_email_otp_rehearsal as signup_otp
from backend.routers.auth import has_permission, is_superadmin_user, require_permission, is_archived_team_member
from backend.security import ALGORITHM, SECRET_KEY, token_blacklist
from . import admin_legacy as _admin_legacy
from . import mobile_legacy as _legacy
from .mobile_legacy import *  # noqa: F401,F403

logger = logging.getLogger(__name__)
MOBILE_REFRESH_TTL = timedelta(days=30)

_BRIDGE_DESTINATION_CODES = {
    "agenda": "a",
    "finance": "f",
    "lab": "l",
    "assistant": "b",
    "security": "s",
    "dentists": "d",
    "superadmin": "x",
}
_BRIDGE_CODE_DESTINATIONS = {code: destination for destination, code in _BRIDGE_DESTINATION_CODES.items()}
_BRIDGE_LABELS = {
    "agenda": "Digital Crown Pocket",
    "finance": "Finance",
    "lab": "Labo",
    "assistant": "Assistant",
    "security": "Sécurité",
    "dentists": "Équipe praticiens",
    "superadmin": "SuperAdmin",
}


def _mobile_jti(employer_id: int, now: datetime) -> str:
    issued_us = int(now.timestamp() * 1_000_000)
    return f"mobile:{int(employer_id)}:{issued_us}:{uuid.uuid4().hex}"


def _create_mobile_jwt(
    user_id: int,
    role: str,
    employer_id: int | None = None,
    device_id: str | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    tenant_id = int(employer_id if employer_id is not None else user_id)
    payload = {
        "sub": str(user_id),
        "tenant_id": tenant_id,
        "device_id": device_id,
        "type": "mobile",
        "mobile_key_version": MOBILE_KEY_VERSION,
        "role": role,
        "jti": _mobile_jti(tenant_id, now),
        "mobile_epoch": token_blacklist.current_mobile_epoch(tenant_id),
        "iat": now,
        "exp": now + timedelta(hours=24),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _create_mobile_refresh_jwt(
    user_id: int,
    role: str,
    employer_id: int,
    device_id: str,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tenant_id": int(employer_id),
        "device_id": device_id,
        "type": "mobile_refresh",
        "mobile_key_version": MOBILE_KEY_VERSION,
        "role": role,
        "jti": _mobile_jti(int(employer_id), now),
        "mobile_epoch": token_blacklist.current_mobile_epoch(int(employer_id)),
        "iat": now,
        "exp": now + MOBILE_REFRESH_TTL,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


_legacy._create_mobile_jwt = _create_mobile_jwt
_legacy._create_mobile_refresh_jwt = _create_mobile_refresh_jwt
router = _legacy.router


def _remove_legacy_creation_route(path: str) -> None:
    """Remove only legacy POST creators while preserving mobile GET/status/delete routes."""
    for route in list(router.routes):
        methods = getattr(route, "methods", set()) or set()
        if getattr(route, "path", None) == path and "POST" in methods:
            router.routes.remove(route)


_remove_legacy_creation_route('/appointments')
_remove_legacy_creation_route('/patients')


def _role_name(user: models.User) -> str:
    return user.role.value if hasattr(user.role, "value") else str(user.role)


def _approval_value(user: models.User) -> str:
    value = getattr(user, "approval_status", None)
    return getattr(value, "value", value) or "approved"


def _allowed_bridge_destinations(user: models.User) -> list[str]:
    """General desktop bridge opens only the canonical Pocket role home."""
    if not has_permission(user, "agenda") and not is_superadmin_user(user):
        return []
    return ["agenda"]


def _create_bridge_token(destination: str) -> str:
    code = _BRIDGE_DESTINATION_CODES.get(destination)
    if code is None:
        raise ValueError("Destination mobile non reconnue")
    return f"{code}.{secrets.token_urlsafe(24)}"


def _bridge_destination_from_token(token: str | None) -> str:
    if not token or "." not in token:
        return "agenda"
    code = token.split(".", 1)[0]
    return _BRIDGE_CODE_DESTINATIONS.get(code, "agenda")


def _bridge_target_users(db: Session, current_user: models.User) -> list[models.User]:
    employer_id = current_user.get_employer_id()
    users = db.query(models.User).filter(
        or_(models.User.id == employer_id, models.User.employer_id == employer_id)
    ).order_by(models.User.id.asc()).all()
    result = []
    for user in users:
        if not user.is_active or is_archived_team_member(user) or not signup_otp.auth_allowed(db,user):
            continue
        if user.id != employer_id and _approval_value(user) != "approved":
            continue
        if not _allowed_bridge_destinations(user):
            continue
        result.append(user)
    return result


def _resolve_bridge_target(db: Session, current_user: models.User, target_user_id: int) -> models.User:
    employer_id = current_user.get_employer_id()
    target = db.query(models.User).filter(models.User.id == target_user_id).first()
    if not target or target.get_employer_id() != employer_id:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable dans ce cabinet.")
    if not target.is_active or is_archived_team_member(target) or not signup_otp.auth_allowed(db,target) or (target.id != employer_id and _approval_value(target) != "approved"):
        raise HTTPException(status_code=403, detail="Utilisateur inactif ou non approuvé.")
    if not _allowed_bridge_destinations(target):
        raise HTTPException(status_code=403, detail="Cet utilisateur ne peut pas ouvrir l'expérience mobile.")
    return target


class BridgePairingRequest(BaseModel):
    target_user_id: int
    destination: str = "agenda"


class BridgeDestinationRequest(BaseModel):
    credential: str


@router.get('/bridge-options', summary='Options autorisées du pont mobile contextuel')
def get_mobile_bridge_options(
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("admin")),
):
    targets = []
    for user in _bridge_target_users(db, current_user):
        destinations = _allowed_bridge_destinations(user)
        targets.append({
            "id": user.id,
            "name": user.nom_complet or user.email,
            "email": user.email,
            "role": _role_name(user),
            "is_current_user": user.id == current_user.id,
            "destinations": [
                {"id": destination, "label": _BRIDGE_LABELS[destination]}
                for destination in destinations
            ],
        })
    return {"targets": targets, "expires_in": 300}


@router.post('/bridge-pairing', summary='Générer un pont mobile ciblé et éphémère')
def create_mobile_bridge_pairing(
    body: BridgePairingRequest,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_permission("admin")),
):
    destination = body.destination.strip().lower()
    target = _resolve_bridge_target(db, current_user, body.target_user_id)
    allowed = _allowed_bridge_destinations(target)
    if destination not in allowed:
        raise HTTPException(status_code=403, detail="Destination mobile non autorisée pour cet utilisateur.")

    employer_id = current_user.get_employer_id()
    config = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == employer_id).first()
    master_key = mobile_pairing_key_hex()
    if not config or not master_key:
        raise HTTPException(status_code=404, detail="Configuration ZKA incomplète.")

    now = datetime.utcnow()
    db.query(models.ZKAPairingToken).filter(
        models.ZKAPairingToken.employer_id == employer_id,
        models.ZKAPairingToken.expires_at < now,
    ).delete()

    pairing_token = _create_bridge_token(destination)
    manual_code = None
    for _ in range(20):
        candidate = f"{secrets.randbelow(900000) + 100000:06d}"
        collision = db.query(models.ZKAPairingToken).filter(
            models.ZKAPairingToken.manual_code == candidate,
            models.ZKAPairingToken.used_at.is_(None),
            models.ZKAPairingToken.expires_at > now,
        ).first()
        if collision is None:
            manual_code = candidate
            break
    if manual_code is None:
        raise HTTPException(status_code=503, detail="Impossible de générer un code mobile unique.")

    record = models.ZKAPairingToken(
        token=pairing_token,
        manual_code=manual_code,
        employer_id=employer_id,
        user_id=target.id,
        public_id=config.public_id,
        master_key=master_key,
        role=_role_name(target),
        expires_at=now + timedelta(minutes=5),
    )

    base_url = _legacy.get_lan_base_url()
    qr_payload = f"{base_url}/mobile/onboarding?token={pairing_token}"
    try:
        qr_bytes = _admin_legacy.QRService.generate_qr_bytes(
            qr_payload,
            color="#4F46E5",
            box_size=10,
            add_logo=False,
            qr_style="classic",
        )
        img_str = base64.b64encode(qr_bytes.getvalue()).decode()
    except Exception as exc:
        db.rollback()
        logger.error("Contextual mobile QR generation failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Échec de génération du QR Code.") from exc

    db.add(record)
    db.commit()
    db.refresh(record)

    _admin_legacy.audit_service.log(
        db=db,
        user_id=current_user.id,
        employer_id=employer_id,
        action="MOBILE_CONTEXTUAL_BRIDGE_ISSUED",
        resource_type="ZKAPairingToken",
        resource_id=str(record.id),
        severity="WARNING",
        details=(
            f"Pont mobile généré pour user_id={target.id}; destination={destination}; "
            "aucune donnée patient encodée."
        ),
    )

    return {
        "qr_code": f"data:image/png;base64,{img_str}",
        "expires_in": 300,
        "lan_url": base_url,
        "token_code": manual_code,
        "target_user_id": target.id,
        "target_user_name": target.nom_complet or target.email,
        "target_role": _role_name(target),
        "destination": destination,
        "destination_label": _BRIDGE_LABELS[destination],
        "contains_patient_data": False,
    }


@router.post('/bridge-destination', summary='Résoudre la destination serveur après appairage')
def resolve_mobile_bridge_destination(
    body: BridgeDestinationRequest,
    mobile_user: models.User = Depends(_legacy.get_mobile_user),
    db: Session = Depends(database.get_db),
):
    credential = body.credential.strip()
    if not credential:
        return {"destination": "agenda", "label": _BRIDGE_LABELS["agenda"], "fallback": True}

    record = db.query(models.ZKAPairingToken).filter(
        or_(models.ZKAPairingToken.token == credential, models.ZKAPairingToken.manual_code == credential)
    ).order_by(models.ZKAPairingToken.id.desc()).first()
    if not record or record.used_at is None:
        raise HTTPException(status_code=404, detail="Pont mobile introuvable ou non consommé.")
    if record.user_id != mobile_user.id or record.employer_id != mobile_user.get_employer_id():
        raise HTTPException(status_code=403, detail="Pont mobile incompatible avec cette session.")

    requested = _bridge_destination_from_token(record.token)
    allowed = _allowed_bridge_destinations(mobile_user)
    destination = requested if requested in allowed else "agenda"
    return {
        "destination": destination,
        "label": _BRIDGE_LABELS[destination],
        "fallback": destination != requested,
    }


@router.post('/appointments', summary='Créer un rendez-vous depuis Pocket via le contrat agenda canonique')
def create_mobile_appointment_canonical(
    appt: schemas.AppointmentCreate,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(require_mobile_permission("agenda")),
):
    from backend.routers import appointments as _appointments

    # Pocket does not expose practitioner selection in the quick flow. A dentist
    # acts as themselves; an assistant defaults to the cabinet owner/practitioner.
    if appt.praticien_id is None:
        role = _role_name(mobile_user)
        practitioner_id = mobile_user.id if role in {"DENTISTE", "ADMIN"} else mobile_user.get_employer_id()
        appt = appt.model_copy(update={"praticien_id": practitioner_id})
    return _appointments.create_appointment(appt, db, mobile_user)


@router.post('/patients', summary='Créer un patient depuis Pocket via le contrat patient canonique')
def create_mobile_patient_canonical(
    patient: schemas.PatientCreate,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(require_mobile_permission("patients")),
):
    from backend.routers import patients as _patients

    created = _patients.create_patient(patient, False, db, mobile_user)
    return {
        "id": created.id,
        "nom": created.nom,
        "prenom": created.prenom,
        "telephone": created.telephone,
        "name": f"{created.prenom or ''} {created.nom or ''}".strip(),
        "phone": created.telephone,
    }


@router.get('/patients/{patient_id}/photo', summary='Photo patient canonique pour session mobile appairée')
def get_mobile_patient_profile_photo(
    patient_id: int,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(require_mobile_permission("patients")),
):
    from backend.routers import patients as _patients

    return _patients.read_patient_profile_photo(patient_id, db, mobile_user)



_FINANCIAL_NOTIFICATION_PREFIXES = (
    "OVERDUE_PAYMENT",
    "HIGH_VALUE_RISK",
    "ORTHO_SEMESTER_",
)


def _mobile_notification_allowed(user: models.User, alert) -> bool:
    alert_type = str(getattr(alert, "alert_type", "") or "")
    if alert_type.startswith(_FINANCIAL_NOTIFICATION_PREFIXES):
        return has_permission(user, ["accounting", "payments"])
    return True


def _serialize_mobile_notification(alert) -> dict:
    patient = getattr(alert, "patient", None)
    priority = getattr(alert, "priority", None)
    priority = getattr(priority, "value", priority)
    patient_name = None
    if patient is not None:
        patient_name = f"{getattr(patient, 'prenom', '') or ''} {getattr(patient, 'nom', '') or ''}".strip() or None
    return {
        "id": alert.id,
        "patient_id": alert.patient_id,
        "patient_name": patient_name,
        "type": alert.alert_type,
        "title": alert.title,
        "message": alert.message,
        "priority": priority,
        "created_at": alert.created_at.isoformat() if alert.created_at else None,
    }


@router.get('/notifications', summary='Notifications mobiles non lues du cabinet')
def get_mobile_notifications(
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    employer_id = mobile_user.get_employer_id()
    now = datetime.now()
    query = (
        db.query(models.ProactiveAlert)
        .outerjoin(models.Patient, models.ProactiveAlert.patient_id == models.Patient.id)
        .options(contains_eager(models.ProactiveAlert.patient))
        .filter(
            models.ProactiveAlert.employer_id == employer_id,
            models.ProactiveAlert.is_read == False,  # noqa: E712
            or_(models.ProactiveAlert.expires_at.is_(None), models.ProactiveAlert.expires_at > now),
            or_(models.ProactiveAlert.patient_id.is_(None), models.Patient.deleted_at.is_(None)),
            or_(models.ProactiveAlert.snoozed_until.is_(None), models.ProactiveAlert.snoozed_until <= now),
        )
    )
    if not has_permission(mobile_user, ["accounting", "payments"]):
        query = query.filter(
            ~or_(*[
                models.ProactiveAlert.alert_type.like(f"{prefix}%")
                for prefix in _FINANCIAL_NOTIFICATION_PREFIXES
            ])
        )
    alerts = (
        query
        .order_by(models.ProactiveAlert.priority, models.ProactiveAlert.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "total": len(alerts),
        "alerts": [_serialize_mobile_notification(alert) for alert in alerts],
    }


@router.patch('/notifications/{alert_id}/read', summary='Marquer une notification mobile comme lue')
def mark_mobile_notification_read(
    alert_id: int,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    employer_id = mobile_user.get_employer_id()
    alert = db.query(models.ProactiveAlert).filter(
        models.ProactiveAlert.id == alert_id,
        models.ProactiveAlert.employer_id == employer_id,
    ).first()
    if not alert or not _mobile_notification_allowed(mobile_user, alert):
        raise HTTPException(status_code=404, detail='Notification introuvable')
    alert.is_read = True
    db.commit()
    return {"status": "ok"}


@router.patch('/notifications/{alert_id}/snooze', summary='Reporter une notification mobile de 24 heures')
def snooze_mobile_notification(
    alert_id: int,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    employer_id = mobile_user.get_employer_id()
    alert = db.query(models.ProactiveAlert).filter(
        models.ProactiveAlert.id == alert_id,
        models.ProactiveAlert.employer_id == employer_id,
    ).first()
    if not alert or not _mobile_notification_allowed(mobile_user, alert):
        raise HTTPException(status_code=404, detail='Notification introuvable')
    now = datetime.now()
    alert.snoozed_until = now + timedelta(hours=24)
    if not alert.expires_at or alert.expires_at < alert.snoozed_until + timedelta(days=1):
        alert.expires_at = alert.snoozed_until + timedelta(days=1)
    db.commit()
    return {"status": "ok", "snoozed_until": alert.snoozed_until.isoformat()}


class MobileRefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=4096)


@router.post('/refresh-token', summary='Renouveler la session mobile appairée')
def refresh_mobile_credentials(
    body: MobileRefreshRequest,
    db: Session = Depends(database.get_db),
):
    err = HTTPException(status_code=401, detail='Session mobile expirée ou révoquée.')
    try:
        payload = jwt.decode(body.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get('type') != 'mobile_refresh' or payload.get('mobile_key_version') != MOBILE_KEY_VERSION:
            raise err
        jti = payload.get('jti')
        device_id = payload.get('device_id')
        if not jti or not device_id or token_blacklist.is_revoked(
            jti, db, mobile_epoch=payload.get("mobile_epoch")
        ):
            raise err
        user_id = int(payload['sub'])
        tenant_id = int(payload['tenant_id'])
    except HTTPException:
        raise
    except (JWTError, ValueError, KeyError, TypeError):
        raise err

    device = db.query(models.MobilePairedDevice).filter(
        models.MobilePairedDevice.device_id == device_id,
        models.MobilePairedDevice.user_id == user_id,
        models.MobilePairedDevice.employer_id == tenant_id,
        models.MobilePairedDevice.revoked_at.is_(None),
    ).first()
    user = db.query(models.User).filter(models.User.id == user_id).first()
    approval = getattr(user, "approval_status", "approved") if user else None
    if (
        not device
        or not user
        or not user.is_active
        or not signup_otp.auth_allowed(db,user)
        or is_archived_team_member(user)
        or user.get_employer_id() != tenant_id
        or (getattr(user, "employer_id", None) is not None and (approval or "approved") != "approved")
    ):
        raise err
    if device.refresh_jti != jti:
        device.revoked_at = datetime.utcnow()
        db.commit()
        raise err

    role = _role_name(user)
    access_token = _create_mobile_jwt(user.id, role, tenant_id, device_id)
    refresh_token = _create_mobile_refresh_jwt(user.id, role, tenant_id, device_id)
    refresh_payload = jwt.decode(refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
    device.refresh_jti = refresh_payload['jti']
    device.last_seen_at = datetime.utcnow()
    db.commit()
    return {
        'access_token': access_token,
        'refresh_token': refresh_token,
        'device_id': device_id,
        'user_id': user.id,
        'tenant_id': tenant_id,
        'role': role,
    }

@router.post('/revoke-device', summary='Délier uniquement cet appareil mobile')
def revoke_current_mobile_device(
    authorization: str = Header(...),
    db: Session = Depends(database.get_db),
):
    # Authenticate the paired mobile JWT directly, not desktop auth and not
    # a caller-supplied device ID. Never revoke the other phones of this cabinet.
    user, tenant_id, payload = _legacy._decode_mobile_identity(authorization, db)
    device = db.query(models.MobilePairedDevice).filter(
        models.MobilePairedDevice.device_id == payload['device_id'],
        models.MobilePairedDevice.user_id == user.id,
        models.MobilePairedDevice.employer_id == tenant_id,
        models.MobilePairedDevice.revoked_at.is_(None),
    ).first()
    if not device:
        raise HTTPException(status_code=401, detail='Appareil déjà révoqué.')
    device.revoked_at = datetime.utcnow()
    db.commit()
    return {'revoked': True}


def _require_mobile_roles(user: models.User, allowed: set[str]) -> None:
    if _role_name(user) not in allowed:
        raise HTTPException(status_code=403, detail="Accès mobile refusé pour ce rôle.")


@router.get('/stock/access', summary='Stock Pocket — autorisations de mutation')
def mobile_stock_access(
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    # Server is authoritative; do not infer write grants from the patients module.
    return {"can_write": has_permission(mobile_user, "stock_write")}


@router.get('/stock/items', summary='Stock Pocket — liste')
def mobile_stock_items(
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    from backend.routers import stock as _stock
    return _stock.get_stock_items(db, mobile_user)


@router.post('/stock/items', summary='Stock Pocket — ajout rapide')
def mobile_create_stock_item(
    payload: dict,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("stock_write")),
):
    from backend.routers import stock as _stock
    return _stock.create_stock_item(_stock.StockItemCreate(**payload), db, mobile_user)


@router.patch('/stock/items/{item_id}', summary='Stock Pocket — mouvement court')
def mobile_update_stock_item(
    item_id: int,
    payload: dict,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("stock_write")),
):
    from backend.routers import stock as _stock
    return _stock.update_stock_item(item_id, payload, db, mobile_user)


@router.get('/lab-jobs', summary='Labo Pocket — travaux contextualisés')
def mobile_lab_jobs(
    response: Response,
    patient_id: int | None = Query(default=None, gt=0),
    practitioner_id: int | None = Query(default=None, gt=0),
    authorization: str | None = Header(default=None),
    db: Session = Depends(database.get_db),
):
    # Pocket only: preserve the desktop route and existing canonical identity
    # decoder (including its dynamically installed biometric gate).
    from backend.services.zka_crypto import encrypt_payload
    from backend.routers.auth import require_elite_license
    no_store = {"Cache-Control": "no-store"}
    response.headers.update(no_store)
    try:
        if not authorization:
            raise HTTPException(status_code=401, detail="Session mobile requise.")
        user, tenant, _ = _legacy._decode_mobile_identity(authorization, db)
        _require_mobile_roles(user, {"DENTISTE", "ADMIN"})
        if is_superadmin_user(user) or tenant != user.get_employer_id() or not has_permission(user, "patients"):
            raise HTTPException(status_code=403, detail="Accès mobile refusé.")
        require_elite_license(current_user=user, db=db)
        if patient_id is not None and not db.query(models.Patient.id).filter(
            models.Patient.id == patient_id, models.Patient.employer_id == tenant,
            models.Patient.deleted_at.is_(None),
        ).first():
            raise HTTPException(status_code=404, detail="Patient introuvable.")
        practitioner_scope = or_(models.User.id == tenant, models.User.employer_id == tenant)
        if practitioner_id is not None and not db.query(models.User.id).filter(
            models.User.id == practitioner_id, practitioner_scope,
            models.User.role.in_([models.UserRole.DENTISTE, models.UserRole.ADMIN]),
        ).first():
            raise HTTPException(status_code=404, detail="Praticien introuvable.")
        # Exact job -> act -> patient -> practitioner links; never infer a
        # practitioner from the requester or accept a client-supplied tenant.
        query = (db.query(models.LabJob, models.Patient, models.User)
            .join(models.Patient, models.LabJob.patient_id == models.Patient.id)
            .join(models.Acte, (models.LabJob.act_id == models.Acte.id) &
                  (models.Acte.patient_id == models.Patient.id))
            .join(models.User, models.Acte.praticien_id == models.User.id)
            .filter(models.Patient.employer_id == tenant,
                    models.Patient.deleted_at.is_(None), practitioner_scope,
                    models.User.role.in_([models.UserRole.DENTISTE, models.UserRole.ADMIN])))
        if patient_id is not None:
            query = query.filter(models.Patient.id == patient_id)
        if practitioner_id is not None:
            query = query.filter(models.User.id == practitioner_id)
        rows = []
        for job, patient, practitioner in query.order_by(models.LabJob.deadline, models.LabJob.id).all():
            rows.append({
                "id": job.id, "patient_id": patient.id, "act_id": job.act_id,
                "patient_name": f"{patient.prenom or ''} {patient.nom or ''}".strip(),
                "practitioner_id": practitioner.id, "practitioner_name": practitioner.nom_complet,
                "lab_id": job.lab_id, "material": job.material, "shade": job.shade,
                "type": job.type, "tooth_number": job.tooth_number,
                "deadline": job.deadline.isoformat() if job.deadline else None,
                "status": job.status.value if job.status else None,
                "is_remake": job.is_remake, "is_late": job.is_late,
            })
        return encrypt_payload({"data": rows})
    except HTTPException as exc:
        raise HTTPException(exc.status_code, exc.detail,
                            headers={**(exc.headers or {}), **no_store}) from None


@router.patch('/lab-jobs/{job_id}', summary='Labo Pocket — mise à jour courte')
def mobile_update_lab_job(
    job_id: int,
    payload: dict,
    response: Response,
    authorization: str | None = Header(default=None),
    db: Session = Depends(database.get_db),
):
    # Match the contextual GET authority without changing the Desktop route.
    from backend.routers.auth import require_elite_license
    from sqlalchemy.exc import SQLAlchemyError

    no_store = {"Cache-Control": "no-store"}
    response.headers.update(no_store)
    try:
        if not authorization:
            raise HTTPException(status_code=401, detail="Session mobile requise.")
        user, tenant, _ = _legacy._decode_mobile_identity(authorization, db)
        _require_mobile_roles(user, {"DENTISTE", "ADMIN"})
        if is_superadmin_user(user) or tenant != user.get_employer_id() or not has_permission(user, "patients"):
            raise HTTPException(status_code=403, detail="Accès mobile refusé.")
        require_elite_license(current_user=user, db=db)
        if set(payload) != {"status"} or not isinstance(payload["status"], str):
            raise HTTPException(status_code=422, detail="Statut laboratoire invalide.")
        try:
            new_status = models.LabJobStatus(payload["status"])
        except ValueError:
            raise HTTPException(status_code=422, detail="Statut laboratoire invalide.") from None
        # Same patient / act / practitioner boundary as the read projection.
        practitioner_scope = or_(models.User.id == tenant, models.User.employer_id == tenant)
        authorized_job = (db.query(models.LabJob.id)
            .join(models.Patient, models.LabJob.patient_id == models.Patient.id)
            .join(models.Acte, (models.LabJob.act_id == models.Acte.id) &
                  (models.Acte.patient_id == models.Patient.id))
            .join(models.User, models.Acte.praticien_id == models.User.id)
            .filter(models.LabJob.id == job_id, models.Patient.employer_id == tenant,
                    models.Patient.deleted_at.is_(None), practitioner_scope,
                    models.User.role.in_([models.UserRole.DENTISTE, models.UserRole.ADMIN])))
        # Keep the scope predicate on the UPDATE itself; never delegate an
        # unchecked dictionary to the legacy desktop mutation.
        changed = (db.query(models.LabJob)
            .filter(models.LabJob.id == job_id, models.LabJob.id.in_(authorized_job.statement))
            .update({models.LabJob.status: new_status}, synchronize_session=False))
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=404, detail="Travail laboratoire introuvable.")
        db.commit()
        return {"id": job_id, "status": new_status.value}
    except HTTPException as exc:
        raise HTTPException(exc.status_code, exc.detail,
                            headers={**(exc.headers or {}), **no_store}) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Travail laboratoire indisponible.",
                            headers=no_store) from None


@router.get('/partner-orders/meta', summary='Marketplace Pocket — stratégie')
def mobile_partner_order_meta(
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    _require_mobile_roles(mobile_user, {"DENTISTE", "ADMIN"})
    from backend.routers import partner_orders as _orders
    return _orders.get_partner_order_meta(mobile_user)


@router.get('/partner-catalog/meta', summary='Marketplace Pocket — métadonnées')
def mobile_partner_catalog_meta(
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    _require_mobile_roles(mobile_user, {"DENTISTE", "ADMIN"})
    from backend.routers import partner_catalog as _catalog
    return _catalog.get_partner_catalog_meta(mobile_user)


@router.get('/partner-catalog/suppliers', summary='Marketplace Pocket — fournisseurs')
def mobile_partner_suppliers(
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    _require_mobile_roles(mobile_user, {"DENTISTE", "ADMIN"})
    from backend.routers import partner_catalog as _catalog
    return _catalog.list_suppliers(offset=0, limit=None, db=db, current_user=mobile_user)


@router.get('/partner-catalog/products', summary='Marketplace Pocket — produits')
def mobile_partner_products(
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    _require_mobile_roles(mobile_user, {"DENTISTE", "ADMIN"})
    from backend.routers import partner_catalog as _catalog
    return _catalog.list_products(
        supplier_id=None, category=None, specialty=None, q=None,
        offset=0, limit=None, db=db, current_user=mobile_user,
    )


@router.post('/partner-orders', summary='Marketplace Pocket — brouillon')
def mobile_create_partner_order(
    payload: dict,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("patients")),
):
    _require_mobile_roles(mobile_user, {"DENTISTE", "ADMIN"})
    from backend.routers import partner_orders as _orders
    body = _orders.PartnerOrderCreateIn(**payload)
    return _orders.create_partner_order(body, db, mobile_user)


# Pocket Frontdesk facade: desktop JWT endpoints remain strictly inaccessible
# with a paired-device token. Domain transitions are reused, with the Pocket
# pairing + role/permission + tenant checks performed before delegation.
@router.get('/frontdesk/pending', summary='Accueil Pocket — demandes du cabinet')
async def mobile_frontdesk_pending(
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("agenda")),
):
    from backend.routers import frontdesk as _frontdesk
    return await _frontdesk.list_pending_appointments(db=db, current_user=mobile_user)


@router.post('/frontdesk/requests/{appointment_id}/{action}', summary='Accueil Pocket — action courte')
async def mobile_frontdesk_action(
    appointment_id: int,
    action: str,
    db: Session = Depends(database.get_db),
    mobile_user: models.User = Depends(_legacy.require_mobile_permission("agenda")),
):
    from backend.routers import frontdesk as _frontdesk
    actions = {
        'confirm': _frontdesk.confirm_appointment,
        'reject': _frontdesk.reject_appointment,
        'request-confirmation': _frontdesk.request_patient_confirmation,
    }
    handler = actions.get(action)
    if handler is None:
        raise HTTPException(status_code=404, detail="Action Accueil inconnue.")
    return await handler(appointment_id=appointment_id, db=db, current_user=mobile_user)
