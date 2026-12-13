from backend.core.key_material import mobile_pairing_key_hex, MOBILE_KEY_VERSION
import hmac
"""
Routes PWA Mobile â€” LAN-first, zÃ©ro cloud.
Aucune donnÃ©e ne sort du rÃ©seau local du cabinet.
"""
import uuid
import hashlib
import json
import socket
import os
import re
from typing import Optional
from datetime import datetime, date, timedelta, time as dt_time, timezone
from fastapi import APIRouter, Depends, HTTPException, Header, Body, Request
from sqlalchemy import func, extract, text
from sqlalchemy.orm import Session, joinedload
from pydantic import BaseModel, Field, StrictInt
from jose import jwt, JWTError

from backend import models, database
from backend.security import SECRET_KEY, ALGORITHM
from backend.services.zka_crypto import encrypt_payload, decrypt_payload

router = APIRouter(tags=["Mobile ZKA"])


# â”€â”€ HELPERS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _create_mobile_jwt(user_id: int, role: str, employer_id: int | None = None, device_id: str | None = None) -> str:
    """Fallback local; backend.routers.mobile remplace ce helper avec le contrat canonique."""
    tenant_id = int(employer_id if employer_id is not None else user_id)
    payload = {
        "sub": str(user_id),
        "tenant_id": tenant_id,
        "device_id": device_id,
        "type": "mobile",
        "mobile_key_version": MOBILE_KEY_VERSION,
        "role": role,
        "jti": str(uuid.uuid4()),
        "exp": datetime.now(timezone.utc) + timedelta(hours=24),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _decode_mobile_identity(authorization: str, db: Session):
    err = HTTPException(status_code=401, detail="Token mobile invalide, expiré ou révoqué.")
    try:
        scheme, token = authorization.split(" ", 1)
        if scheme.lower() != "bearer":
            raise err
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "mobile" or payload.get("mobile_key_version") != MOBILE_KEY_VERSION:
            raise err
        jti = payload.get("jti")
        if not jti:
            raise err
        from backend.security import token_blacklist
        if token_blacklist.is_revoked(jti, db, mobile_epoch=payload.get("mobile_epoch")):
            raise err
        user_id = int(payload["sub"])
        tenant_id = int(payload["tenant_id"])
        device_id = payload.get("device_id")
        if not device_id:
            raise err
        user = db.query(models.User).filter(models.User.id == user_id).first()
        from backend.services import signup_email_otp_rehearsal as signup_otp
        approval = getattr(user, "approval_status", "approved") if user else None
        if (
            not user
            or not user.is_active
            or not signup_otp.auth_allowed(db,user)
            or (getattr(user, "employer_id", None) is not None and getattr(user, "is_archived", False))
            or user.get_employer_id() != tenant_id
            or (getattr(user, "employer_id", None) is not None and (approval or "approved") != "approved")
        ):
            raise err
        device = db.query(models.MobilePairedDevice).filter(
            models.MobilePairedDevice.device_id == device_id,
            models.MobilePairedDevice.user_id == user_id,
            models.MobilePairedDevice.employer_id == tenant_id,
            models.MobilePairedDevice.revoked_at.is_(None),
        ).first()
        if not device:
            raise err
        return user, tenant_id, payload
    except HTTPException:
        raise
    except (JWTError, ValueError, KeyError, TypeError):
        raise err


def get_mobile_user(
    authorization: str = Header(...),
    db: Session = Depends(database.get_db),
) -> models.User:
    user, _tenant_id, _payload = _decode_mobile_identity(authorization, db)
    return user


def get_mobile_employer_id(
    authorization: str = Header(...),
    db: Session = Depends(database.get_db),
) -> int:
    _user, tenant_id, _payload = _decode_mobile_identity(authorization, db)
    return tenant_id


def get_mobile_role(
    authorization: str = Header(...),
    db: Session = Depends(database.get_db),
) -> str:
    user, _tenant_id, _payload = _decode_mobile_identity(authorization, db)
    return user.role.value if hasattr(user.role, "value") else str(user.role)


def require_mobile_permission(permission_name):
    def dependency(
        authorization: str = Header(...),
        db: Session = Depends(database.get_db),
    ) -> models.User:
        user, _tenant_id, _payload = _decode_mobile_identity(authorization, db)
        from backend.routers.auth import has_permission
        if has_permission(user, permission_name):
            return user
        raise HTTPException(status_code=403, detail="Accès mobile refusé pour cette fonctionnalité.")
    return dependency


def get_mobile_finance_access(
    authorization: str = Header(...),
    db: Session = Depends(database.get_db),
) -> bool:
    user, _tenant_id, _payload = _decode_mobile_identity(authorization, db)
    from backend.routers.auth import has_permission
    return has_permission(user, ["accounting", "payments"])


def _detect_lan_ip() -> str:
    """Auto-détecte l'IP LAN courante via socket (robuste aux changements DHCP)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
        return lan_ip
    except Exception:
        return "127.0.0.1"


def get_lan_base_url() -> str:
    """URL backend canonique alignée sur le contrat réseau du launcher."""
    from backend.core.cabinet_topology import get_cabinet_base_url

    return get_cabinet_base_url()


def get_lan_frontend_url() -> str:
    """Frontend origin: cabinet/HTTPS follows the canonical server URL.

    An unprotected cabinet first boot listens on loopback only. Never advertise
    an inferred plaintext LAN origin to OAuth or mobile clients. The historical
    Vite :5173 LAN helper remains available only for non-HTTPS development.
    """
    from backend.core.cabinet_topology import resolve_cabinet_network

    network = resolve_cabinet_network()
    if network.environment in {"cabinet", "production"} or network.https_enabled:
        return network.base_url
    return f"http://{_detect_lan_ip()}:5173"


def resolve_frontend_url(configured: str | None) -> str:
    """
    Résout l'URL du frontend. Si la valeur configurée est vide ou pointe vers
    localhost / une IP LAN privée (valeur qui se périme au gré du DHCP), on
    auto-détecte l'IP LAN courante. Une URL non-locale (vrai domaine) est respectée.
    """
    configured = (configured or "").rstrip("/")
    is_local_or_lan = re.search(
        r"://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:|/|$)",
        configured,
    )
    if not configured or is_local_or_lan:
        return get_lan_frontend_url()
    return configured


# ── MAPPING STATUT RDV ────────────────────────────────────────────────────────
# Le mobile expose les cinq états opérationnels nécessaires au flux chairside.
_MOBILE_TO_BACKEND_STATUS = {
    "PLANIFIE": models.AppointmentStatus.PREVU,
    "EN_ATTENTE": models.AppointmentStatus.EN_SALLE_ATTENTE,
    "EN_COURS": models.AppointmentStatus.EN_FAUTEUIL,
    "TERMINE": models.AppointmentStatus.TERMINE,
    "ANNULE": models.AppointmentStatus.ANNULE,
}
_BACKEND_TO_MOBILE_STATUS = {
    models.AppointmentStatus.PREVU: "PLANIFIE",
    models.AppointmentStatus.CONFIRME: "PLANIFIE",
    models.AppointmentStatus.EN_SALLE_ATTENTE: "EN_ATTENTE",
    models.AppointmentStatus.EN_FAUTEUIL: "EN_COURS",
    models.AppointmentStatus.TERMINE: "TERMINE",
    models.AppointmentStatus.ANNULE: "ANNULE",
}


def _to_mobile_status(status) -> Optional[str]:
    """Convertit uniquement les statuts explicitement opérationnels pour Pocket."""
    if status is None:
        return None
    return _BACKEND_TO_MOBILE_STATUS.get(status)


# â”€â”€ PING â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@router.get("/ping", summary="Vérification de connectivité LAN")
def ping():
    return {"status": "ok", "mode": "lan"}


@router.get("/ca-cert", summary="Profil iOS (.mobileconfig) pour installation HTTPS sans friction")
def get_ca_cert():
    """
    Sert un profil Apple .mobileconfig contenant le certificat CA mkcert.
    Quand Safari ouvre ce fichier, iOS propose directement l'installation — aucune manipulation manuelle.
    Accessible sans authentification (clé publique uniquement).
    """
    import subprocess
    import pathlib
    import base64
    import uuid
    from fastapi.responses import Response as FastAPIResponse

    try:
        ca_root = subprocess.check_output(["mkcert", "-CAROOT"], text=True).strip()
        ca_file = pathlib.Path(ca_root) / "rootCA.pem"
    except Exception:
        ca_file = None

    if not ca_file or not ca_file.exists():
        raise HTTPException(status_code=404, detail="Certificat CA non trouvé. Lancez scripts/setup-https.ps1 d'abord.")

    # Lire le PEM et extraire les bytes DER (entre -----BEGIN/END CERTIFICATE-----)
    pem_text = ca_file.read_text()
    b64_lines = [l for l in pem_text.splitlines()
                 if l and not l.startswith("-----")]
    cert_b64 = "".join(b64_lines)

    profile_uuid = str(uuid.uuid4()).upper()
    payload_uuid = str(uuid.uuid4()).upper()

    mobileconfig = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>PayloadContent</key>
    <array>
        <dict>
            <key>PayloadCertificateFileName</key>
            <string>DigitalCrown-CA.crt</string>
            <key>PayloadContent</key>
            <data>{cert_b64}</data>
            <key>PayloadDescription</key>
            <string>Autorise la connexion sécurisée HTTPS au cabinet sur le réseau local.</string>
            <key>PayloadDisplayName</key>
            <string>Digital Crown — Certificat Cabinet</string>
            <key>PayloadIdentifier</key>
            <string>com.digitalcrown.ca.cert</string>
            <key>PayloadType</key>
            <string>com.apple.security.root</string>
            <key>PayloadUUID</key>
            <string>{payload_uuid}</string>
            <key>PayloadVersion</key>
            <integer>1</integer>
        </dict>
    </array>
    <key>PayloadDescription</key>
    <string>Active la connexion chiffrée entre cet iPhone et le logiciel Digital Crown de votre cabinet dentaire.</string>
    <key>PayloadDisplayName</key>
    <string>Digital Crown — Sécurité Cabinet</string>
    <key>PayloadIdentifier</key>
    <string>com.digitalcrown.profile</string>
    <key>PayloadOrganization</key>
    <string>Digital Crown</string>
    <key>PayloadRemovalDisallowed</key>
    <false/>
    <key>PayloadType</key>
    <string>Configuration</string>
    <key>PayloadUUID</key>
    <string>{profile_uuid}</string>
    <key>PayloadVersion</key>
    <integer>1</integer>
</dict>
</plist>"""

    return FastAPIResponse(
        content=mobileconfig.encode("utf-8"),
        media_type="application/x-apple-aspen-config",
        headers={"Content-Disposition": 'attachment; filename="DigitalCrown-Securite.mobileconfig"'},
    )


# â”€â”€ CLAIM TOKEN â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class ClaimTokenRequest(BaseModel):
    token: str = Field(min_length=1, max_length=128)
    client_public_key_hex: Optional[str] = Field(default=None, max_length=130)

@router.post(
    "/claim-token",
    summary="Échanger un token éphémère QR contre un JWT mobile",
    description="Secret QR haute entropie ou code manuel 6 chiffres, à usage unique 5 min. ECDH (secp256r1) est obligatoire.",
)
def claim_pairing_token(
    body: ClaimTokenRequest,
    request: Request,
    db: Session = Depends(database.get_db),
):
    from backend.utils.rate_limit import check_rate_limit
    check_rate_limit(request, scope="mobile-pairing")
    record = (
        db.query(models.ZKAPairingToken)
        .filter(
            ((models.ZKAPairingToken.token == body.token) | (models.ZKAPairingToken.manual_code == body.token)),
            models.ZKAPairingToken.used_at == None,  # noqa: E711
            models.ZKAPairingToken.expires_at > datetime.utcnow(),
        )
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="Token invalide, expiré ou déjà utilisé.")

    if not hmac.compare_digest(str(record.master_key or ""), mobile_pairing_key_hex()):
        raise HTTPException(status_code=409, detail="Ancien code mobile incompatible. Générez un nouveau QR.")

    user_id = getattr(record, "user_id", None)
    if not user_id:
        raise HTTPException(status_code=409, detail="Ancien code d'appairage non compatible. Générez un nouveau QR.")
    user = db.query(models.User).filter(models.User.id == user_id).first()
    from backend.services import signup_email_otp_rehearsal as signup_otp
    approval = getattr(user, "approval_status", "approved") if user else None
    if (
        not user
        or not user.is_active
        or not signup_otp.auth_allowed(db,user)
            or (getattr(user, "employer_id", None) is not None and getattr(user, "is_archived", False))
        or user.get_employer_id() != record.employer_id
        or (getattr(user, "employer_id", None) is not None and (approval or "approved") != "approved")
    ):
        raise HTTPException(status_code=403, detail="Utilisateur mobile non autorisé.")
    role = user.role.value if hasattr(user.role, "value") else str(user.role)

    # ZKA : le token one-shot n'est consommé qu'après validation complète du handshake.
    if not body.client_public_key_hex:
        raise HTTPException(
            status_code=400,
            detail="Appairage sécurisé requis : clé publique client (ECDH) manquante.",
        )

    device_id = str(uuid.uuid4())
    access_token = _create_mobile_jwt(
        user.id,
        role,
        employer_id=record.employer_id,
        device_id=device_id,
    )
    refresh_token = _create_mobile_refresh_jwt(
        user.id,
        role,
        employer_id=record.employer_id,
        device_id=device_id,
    )
    refresh_payload = jwt.decode(refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
    db.add(models.MobilePairedDevice(
        device_id=device_id,
        user_id=user.id,
        employer_id=record.employer_id,
        client_public_key_hex=body.client_public_key_hex,
        refresh_jti=refresh_payload["jti"],
    ))

    response_data = {
        "publicId": record.public_id,
        "role": role,
        "user_id": user.id,
        "tenant_id": record.employer_id,
        "device_id": device_id,
        "access_token": access_token,
        "refresh_token": refresh_token,
    }

    # ECDH Key Exchange pour sécuriser la transmission de la masterKey
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        client_pub_bytes = bytes.fromhex(body.client_public_key_hex)
        client_public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), client_pub_bytes)

        server_private_key = ec.generate_private_key(ec.SECP256R1())
        server_public_key = server_private_key.public_key().public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint
        )

        shared_key = server_private_key.exchange(ec.ECDH(), client_public_key)

        derived_key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=b'zka_mobile_bridge'
        ).derive(shared_key)

        aesgcm = AESGCM(derived_key)
        nonce = os.urandom(12)
        encrypted_master_key = aesgcm.encrypt(nonce, record.master_key.encode(), None)

        response_data["server_public_key_hex"] = server_public_key.hex()
        response_data["encrypted_master_key_hex"] = (nonce + encrypted_master_key).hex()
    except HTTPException:
        raise
    except Exception as e:
        import logging
        logging.error(f"Erreur ECDH: {e}")
        db.rollback()
        raise HTTPException(status_code=400, detail="Cle publique client invalide.")

    consumed_at = datetime.utcnow()
    claimed = (
        db.query(models.ZKAPairingToken)
        .filter(
            models.ZKAPairingToken.id == record.id,
            models.ZKAPairingToken.used_at == None,  # noqa: E711
            models.ZKAPairingToken.expires_at > consumed_at,
        )
        .update(
            {models.ZKAPairingToken.used_at: consumed_at},
            synchronize_session=False,
        )
    )
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Token déjà utilisé ou expiré.")
    db.commit()

    return response_data


# â”€â”€ SNAPSHOT LAN-FIRST â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@router.get(
    "/snapshot",
    summary="Snapshot temps rÃ©el du cabinet â€” LAN uniquement",
    description="Retourne agenda du jour, KPIs financiers et liste rouge. DonnÃ©es 100% locales.",
)
def get_mobile_snapshot(
    target_date: str = None,
    employer_id: int = Depends(get_mobile_employer_id),
    current_user: models.User = Depends(require_mobile_permission("agenda")),
    can_view_finance: bool = Depends(get_mobile_finance_access),
    role: str = Depends(get_mobile_role),
    db: Session = Depends(database.get_db),
):
    if target_date:
        today = datetime.strptime(target_date, "%Y-%m-%d").date()
    else:
        today = date.today()
    day_start = datetime.combine(today, dt_time.min)
    day_end = datetime.combine(today, dt_time.max)

    # â”€â”€ Agenda du jour â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    apts = (
        db.query(models.Appointment)
        .options(joinedload(models.Appointment.patient))
        .filter(
            models.Appointment.employer_id == employer_id,
            models.Appointment.datetime_start >= day_start,
            models.Appointment.datetime_start <= day_end,
            models.Appointment.status.in_([
                models.AppointmentStatus.PREVU,
                models.AppointmentStatus.CONFIRME,
                models.AppointmentStatus.EN_SALLE_ATTENTE,
                models.AppointmentStatus.EN_FAUTEUIL,
                models.AppointmentStatus.TERMINE,
            ]),
        )
        .order_by(models.Appointment.datetime_start)
        .all()
    )

    appointments = [
        {
            "id": a.id,
            "patient_id": a.patient_id,
            "time": a.datetime_start.strftime("%H:%M"),
            "patient_name": (
                f"{a.patient.prenom} {a.patient.nom}"
                if a.patient else (a.patient_name or "Patient inconnu")
            ),
            "phone": a.patient.telephone if a.patient else None,
            "motif": a.motif or "Consultation",
            "status": _to_mobile_status(a.status),
            "clinical_revision": a.clinical_revision,
            "duration_minutes": a.duration_minutes,
        }
        for a in apts
    ]

    # Les agrégats financiers ne sont même pas lus sans permission finance.
    # Nombre total patients 
    total_patients = (
        db.query(func.count(models.Patient.id))
        .filter(models.Patient.employer_id == employer_id)
        .scalar() or 0
    )

    from backend.routers.auth import is_superadmin_user
    is_superadmin = is_superadmin_user(current_user)

    if not can_view_finance:
        finance_data = {
            "today_revenue": 0.0,
            "month_revenue": 0.0,
            "month_variation": 0.0,
            "appointments_count": len(appointments),
            "weekly_revenue": [{"date": str(today - timedelta(days=6 - i)), "amount": 0.0} for i in range(7)],
            "total_patients": total_patients,
            "total_debt": 0.0,
        }
        debtors_data = []
    else:
        from backend.services.accounting_service import accounting_service
        kpis = accounting_service.get_finance_kpis(db, employer_id, today)
        finance_data = {
            "today_revenue": kpis["today_revenue"],
            "month_revenue": kpis["month_revenue"],
            "month_variation": kpis["month_variation"],
            "appointments_count": len(appointments),
            "weekly_revenue": kpis["weekly_revenue"],
            "total_patients": total_patients,
            "total_debt": kpis["total_debt"],
        }
        debtors_data = kpis["debtors"]

    data = {
        "generated_at": datetime.utcnow().isoformat(),
        "role": role,
        "is_superadmin": is_superadmin,
        "appointments": appointments,
        "finance": finance_data,
        "debtors": debtors_data,
    }
    
    return encrypt_payload(data)


# â”€â”€ MISE Ã€ JOUR STATUT RENDEZ-VOUS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class AppointmentStatusUpdate(BaseModel):
    status: str
    expected_revision: Optional[StrictInt] = Field(default=None, ge=0)


@router.patch(
    "/appointments/{appointment_id}/status",
    summary="Mettre Ã  jour le statut d'un rendez-vous depuis le mobile",
)
def update_appointment_status(
    appointment_id: int,
    body: AppointmentStatusUpdate,
    authorization: str = Header(...),
    action_id: Optional[str] = Header(None, alias="X-Mobile-Action-Id"),
    db: Session = Depends(database.get_db),
):
    """Bind status changes to a DB-owned revision and a durable scoped intent.

    Existing audit rows serve as committed receipts, in the same transaction.
    The revision CAS still prevents stale delivery if a receipt is unavailable.
    """
    from backend.routers.auth import has_permission

    # Authenticate before taking a write lock; repeat authorization within it.
    user, tenant_id, payload = _decode_mobile_identity(authorization, db)
    if not has_permission(user, "agenda"):
        raise HTTPException(status_code=403, detail="Accès mobile refusé pour cette fonctionnalité.")
    actor_id, device_id = user.id, payload["device_id"]
    try:
        dialect = db.get_bind().dialect.name
        if dialect == "sqlite":
            db.rollback()
            db.execute(text("BEGIN IMMEDIATE"))
        elif dialect == "postgresql":
            db.query(models.User).filter_by(id=actor_id).with_for_update().first()
            db.query(models.MobilePairedDevice).filter_by(device_id=device_id).with_for_update().first()
            db.expire_all()
        else:
            raise HTTPException(status_code=503, detail="MOBILE_STATUS_TRANSACTION_UNAVAILABLE")
        user, tenant_id, payload = _decode_mobile_identity(authorization, db)
        if user.id != actor_id or payload["device_id"] != device_id or not has_permission(user, "agenda"):
            raise HTTPException(status_code=403, detail="Accès mobile refusé pour cette fonctionnalité.")

        backend_status = _MOBILE_TO_BACKEND_STATUS.get(body.status)
        if backend_status is None:
            raise HTTPException(status_code=422, detail="Statut invalide.")
        query = db.query(models.Appointment).filter(
            models.Appointment.id == appointment_id,
            models.Appointment.employer_id == tenant_id,
            models.Appointment.deleted_at.is_(None),
        )
        apt = query.first() if dialect == "sqlite" else query.with_for_update().first()
        if apt is None:
            raise HTTPException(status_code=404, detail="Rendez-vous introuvable.")
        try:
            valid_id = action_id is not None and str(uuid.UUID(action_id)) == action_id
        except (ValueError, AttributeError):
            valid_id = False
        if not valid_id or body.expected_revision is None:
            raise HTTPException(status_code=409, detail="MOBILE_STATUS_INTENT_REQUIRED")

        key = hashlib.sha256(json.dumps(
            ["mobile-appointment-status-v1", tenant_id, actor_id, device_id, action_id],
            separators=(",", ":"),
        ).encode()).hexdigest()
        details = key + ":" + json.dumps(
            [appointment_id, body.expected_revision, body.status], separators=(",", ":")
        )
        existing = db.query(models.AuditLog).filter(
            models.AuditLog.employer_id == tenant_id,
            models.AuditLog.user_id == actor_id,
            models.AuditLog.action == "MOBILE_APPOINTMENT_STATUS_COMMITTED",
            models.AuditLog.resource_type == "Appointment",
            models.AuditLog.details.like(key + ":%"),
        ).all()
        result = {"id": appointment_id, "status": body.status}
        if existing:
            if len(existing) != 1 or existing[0].details != details or existing[0].resource_id != str(appointment_id):
                raise HTTPException(status_code=409, detail="MOBILE_STATUS_INTENT_CONFLICT")
            db.commit()
            return result
        if apt.clinical_revision != body.expected_revision:
            raise HTTPException(status_code=409, detail="MOBILE_STATUS_STALE_REVISION")
        # Even a same-status intent advances the revision via the existing DB trigger.
        changed = query.filter(models.Appointment.clinical_revision == body.expected_revision).update(
            {models.Appointment.status: backend_status}, synchronize_session=False
        )
        if changed != 1:
            raise HTTPException(status_code=409, detail="MOBILE_STATUS_STALE_REVISION")
        db.add(models.AuditLog(
            employer_id=tenant_id, user_id=actor_id,
            action="MOBILE_APPOINTMENT_STATUS_COMMITTED",
            resource_type="Appointment", resource_id=str(appointment_id), details=details,
        ))
        db.flush()
        db.expire(apt)
        if apt.clinical_revision != body.expected_revision + 1:
            raise HTTPException(status_code=503, detail="MOBILE_STATUS_REVISION_GUARD_UNAVAILABLE")
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/register-device")
def register_device(
    payload: dict = Body(...),
    employer_id: int = Depends(get_mobile_employer_id),
    db: Session = Depends(database.get_db),
):
    """E5 â€” Enregistre ou met Ã  jour le token FCM d'un appareil mobile."""
    token = payload.get("fcm_token", "").strip()
    platform = payload.get("platform", "android")
    if not token:
        raise HTTPException(status_code=422, detail="fcm_token required")
    existing = db.query(models.DeviceToken).filter(
        models.DeviceToken.fcm_token == token
    ).first()
    if existing:
        existing.employer_id = employer_id
        existing.platform = platform
    else:
        db.add(models.DeviceToken(employer_id=employer_id, fcm_token=token, platform=platform))
    db.commit()
    return {"status": "registered"}


from fastapi.responses import FileResponse
from backend.routers.accounting import get_accounting_honoraires
from backend.services.generators.report_gen import ReportGenerator

@router.get("/accounting/export-pdf")
def export_mobile_accounting_pdf(
    year: int, month: int,
    employer_id: int = Depends(get_mobile_employer_id),
    current_user: models.User = Depends(require_mobile_permission(["accounting", "payments"])),
    db: Session = Depends(database.get_db)
):
    
    data = get_accounting_honoraires(None, None, year, month, db, current_user)
    report_gen = ReportGenerator()
    filepath = report_gen.generate_accounting_report(
        items=data["items"], 
        total_amount=data["total_amount"], 
        filters={"month": month, "year": year}
    )
    return FileResponse(path=os.path.join(os.getcwd(), filepath), filename=f"Compta_{year}_{month}.pdf")

# ── LISTE DES PRATICIENS (vue secrétaire) ──────────────────────────────────────

@router.get("/dentists", summary="Liste des praticiens du cabinet — vue secrétaire mobile")
def get_mobile_dentists(
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    today = date.today()
    day_start = datetime.combine(today, dt_time.min)
    day_end = datetime.combine(today, dt_time.max)

    owner = db.query(models.User).filter(models.User.id == employer_id).first()
    sub_dentists = (
        db.query(models.User)
        .filter(
            models.User.employer_id == employer_id,
            models.User.role == models.UserRole.DENTISTE,
            models.User.is_active == True,  # noqa: E712
            models.User.is_archived.is_(False),
            models.User.approval_status == "approved",
        )
        .all()
    )
    all_dentists = ([owner] if owner else []) + list(sub_dentists)

    today_count = (
        db.query(func.count(models.Appointment.id))
        .filter(
            models.Appointment.employer_id == employer_id,
            models.Appointment.datetime_start >= day_start,
            models.Appointment.datetime_start <= day_end,
            models.Appointment.status != models.AppointmentStatus.ANNULE,
        )
        .scalar() or 0
    )

    result = [
        {
            "id": d.id,
            "name": d.nom_complet or d.email,
            "email": d.email,
            "today_appointments": today_count if i == 0 else 0,
        }
        for i, d in enumerate(all_dentists)
    ]
    return {"dentists": result}


# -- AGENDA MOBILE (CRUD) ------------------------------------------------------

class MobileAppointmentCreate(BaseModel):
    datetime_start: str
    patient_name: str
    patient_id: Optional[int] = None
    phone: Optional[str] = None
    motif: str
    duration_minutes: int
    praticien_id: Optional[int] = None  # required when authenticated actor isn't assignable practitioner

@router.get('/appointments', summary='Recuperer les RDV sur une periode')
def get_mobile_appointments(
    start_date: str,
    end_date: str,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    start_dt = datetime.strptime(start_date, '%Y-%m-%d')
    end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59)
    apts = db.query(models.Appointment).filter(
        models.Appointment.employer_id == employer_id,
        models.Appointment.datetime_start >= start_dt,
        models.Appointment.datetime_start <= end_dt
    ).all()
    data = [{
        'id': a.id,
        'datetime_start': a.datetime_start.isoformat(),
        'patient_name': f'{a.patient.prenom} {a.patient.nom}' if a.patient else a.patient_name,
        'patient_id': a.patient_id,
        'phone': a.patient.telephone if a.patient else a.phone,
        'motif': a.motif,
        'status': _to_mobile_status(a.status),
        'duration_minutes': a.duration_minutes
    } for a in apts if _to_mobile_status(a.status) is not None]
    return encrypt_payload({"data": data})

@router.post('/appointments')
def create_mobile_appointment(
    body: MobileAppointmentCreate,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    dt_start = datetime.fromisoformat(body.datetime_start.replace('Z', ''))
    patient = None
    patient_name = body.patient_name.strip()
    if body.patient_id is not None:
        patient = db.query(models.Patient).filter(
            models.Patient.id == body.patient_id,
            models.Patient.employer_id == employer_id,
            models.Patient.deleted_at.is_(None),
        ).first()
        if not patient:
            raise HTTPException(status_code=404, detail='Patient introuvable')
        patient_name = f'{patient.prenom} {patient.nom}'.strip()
    if not patient_name:
        raise HTTPException(status_code=422, detail='Nom patient requis')

    # Mobile must share the same practitioner, opening-hours, closure,
    # tenant, resource and conflict validation as Agenda and Crown Bot.
    # A secretary must provide the destination practitioner explicitly.
    from backend.routers.appointments import _create_appointment_validated
    from backend.schemas.appointments import AppointmentCreate
    new_apt = _create_appointment_validated(
        appt=AppointmentCreate(
            patient_id=patient.id if patient else None,
            patient_name=patient_name,
            phone=None if patient else body.phone,
            motif=body.motif,
            datetime_start=dt_start,
            duration_minutes=body.duration_minutes,
            praticien_id=body.praticien_id,
            status=models.AppointmentStatus.PREVU,
            source="mobile",
        ),
        db=db,
        current_user=_mobile_user,
    )
    return {'id': new_apt.id, 'status': 'created'}

@router.delete('/appointments/{appointment_id}')
def delete_mobile_appointment(
    appointment_id: int,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    apt = db.query(models.Appointment).filter(
        models.Appointment.id == appointment_id,
        models.Appointment.employer_id == employer_id
    ).first()
    if not apt:
        # Idempotent replay: an already-absent tenant-scoped RDV is already deleted.
        return {'status': 'deleted', 'already_absent': True}
    db.delete(apt)
    db.commit()
    return {'status': 'deleted', 'already_absent': False}

@router.get('/patients', summary='Liste simplifiée des patients pour le mobile')
def get_mobile_patients(
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("patients")),
    db: Session = Depends(database.get_db),
):
    pts = db.query(models.Patient).filter(
        models.Patient.employer_id == employer_id,
        models.Patient.deleted_at.is_(None),
    ).all()
    data = [{
        'id': p.id,
        'name': f'{p.prenom} {p.nom}'.strip(),
        'phone': p.telephone
    } for p in pts]
    return encrypt_payload({"data": data})

class MobilePatientCreate(BaseModel):
    nom: str
    prenom: str
    telephone: str
    sexe: str = "M"

@router.post('/patients', summary='Créer un patient depuis le mobile')
def create_mobile_patient(
    pt: MobilePatientCreate,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("patients")),
    db: Session = Depends(database.get_db)
):
    new_pt = models.Patient(
        nom=pt.nom,
        prenom=pt.prenom,
        telephone=pt.telephone,
        sexe=pt.sexe,
        employer_id=employer_id
    )
    db.add(new_pt)
    db.commit()
    db.refresh(new_pt)
    return {'id': new_pt.id, 'name': f"{new_pt.prenom} {new_pt.nom}".strip(), 'phone': new_pt.telephone}


import base64
import binascii
import io

@router.get('/patients/{patient_id}/documents', summary='Liste des documents à signer pour un patient')
def get_mobile_patient_documents(
    patient_id: int,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("patients")),
    db: Session = Depends(database.get_db),
):
    from backend.routers.documents import require_document_permission

    require_document_permission("devis", _mobile_user)
    pt = db.query(models.Patient).filter(
        models.Patient.id == patient_id,
        models.Patient.employer_id == employer_id
    ).first()
    if not pt:
        raise HTTPException(status_code=404, detail="Patient introuvable")

    docs = db.query(models.DocumentArchive).filter(
        models.DocumentArchive.patient_id == patient_id,
        models.DocumentArchive.status == models.DocumentStatus.ACTIF,
        models.DocumentArchive.document_type == models.DocumentType.DEVIS,
        models.DocumentArchive.is_latest_version.is_(True),
    ).order_by(models.DocumentArchive.created_at.desc()).all()

    res = []
    for d in docs:
        cdata = d.clinical_data or {}
        signed = cdata.get("signed", False)
        if signed:
            continue
        res.append({
            "id": d.id,
            "filename": d.original_filename or d.filename,
            "document_type": d.document_type.value,
            "created_at": d.created_at.strftime("%d/%m/%Y"),
            "signed": signed,
            "file_path": f"/api/documents/download/{d.id}"
        })
    return encrypt_payload({"data": res})


class SignatureSubmit(BaseModel):
    signature_base64: str

_MOBILE_SIGNATURE_MAX_BYTES = 2 * 1024 * 1024
_MOBILE_SIGNATURE_MAX_PIXELS = 8_000_000
_MOBILE_SIGNATURE_MIN_INK_PIXELS = 24
_MOBILE_SIGNATURE_PREFIX = "data:image/png;base64,"


def _validated_mobile_signature_png(signature_base64: str) -> bytes:
    from backend.services.patient_signature_png import validate_patient_signature_png

    return validate_patient_signature_png(
        signature_base64,
        max_bytes=_MOBILE_SIGNATURE_MAX_BYTES,
        max_pixels=_MOBILE_SIGNATURE_MAX_PIXELS,
        min_ink_pixels=_MOBILE_SIGNATURE_MIN_INK_PIXELS,
    )

@router.post('/documents/{document_id}/sign', summary='Signer un document électroniquement')
def sign_mobile_document(
    document_id: int,
    body: SignatureSubmit,
    employer_id: int = Depends(get_mobile_employer_id),
    _mobile_user: models.User = Depends(require_mobile_permission("patients")),
    db: Session = Depends(database.get_db),
):
    from backend.routers.documents import require_document_permission

    require_document_permission("devis", _mobile_user)
    doc = db.query(models.DocumentArchive).filter(
        models.DocumentArchive.id == document_id,
        models.DocumentArchive.status == models.DocumentStatus.ACTIF,
        models.DocumentArchive.document_type == models.DocumentType.DEVIS,
    ).with_for_update().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document introuvable")

    pt = db.query(models.Patient).filter(
        models.Patient.id == doc.patient_id,
        models.Patient.employer_id == employer_id
    ).first()
    if not pt:
        raise HTTPException(status_code=403, detail="Non autorisé")

    from backend.services.mobile_patient_signature import record_patient_signature

    sig_bytes = _validated_mobile_signature_png(body.signature_base64)
    signed_id = record_patient_signature(db, doc, pt, _mobile_user, sig_bytes)
    return {"status": "success", "signed": True, "document_id": signed_id}


