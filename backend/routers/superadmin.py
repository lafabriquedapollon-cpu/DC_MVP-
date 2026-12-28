import secrets
from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.main import invalidate_license_cache
from backend.routers.auth import get_current_user, is_superadmin_user
from backend.schemas.superadmin import (
    ClientBaseStats,
    ClientOut,
    LicenseHistoryOut,
    SendRenewalEmailRequest,
    TrialActivationCodeCreate,
    TrialActivationCodeOut,
    UpdateClientNotes,
)
from backend.services.license_service import LicenseService
from backend.services import signup_email_otp_rehearsal as signup_otp
from backend.services.notification_service import notification_service
from backend.services.subscription_policy import (
    count_reserved_team_usage,
    get_team_limits,
    plan_can_accommodate,
)

router = APIRouter(tags=["SuperAdmin"])

_SUPERADMIN_EMAIL = settings.SUPERADMIN_EMAIL.lower().strip()


def verify_superadmin(current_user: models.User = Depends(get_current_user)):
    current_email = current_user.email.lower().strip()
    if is_superadmin_user(current_user):
        return current_user
    raise HTTPException(status_code=403, detail="Accès refusé. Réservé au SuperAdmin.")


def add_license_history(db: Session, user_id: int, admin_id: int, action: str, duration: int = None):
    history = models.LicenseHistory(
        user_id=user_id,
        admin_id=admin_id,
        action=action,
        duration=duration,
    )
    db.add(history)


def _build_activation_url(code: str) -> str:
    base_url = settings.APP_PUBLIC_URL.rstrip("/")
    return f"{base_url}/activate?code={code}"


def _serialize_trial_code(code: models.TrialActivationCode) -> TrialActivationCodeOut:
    return TrialActivationCodeOut(
        id=code.id,
        code=code.code,
        email=code.email,
        nom_complet=code.nom_complet,
        cabinet_name=code.cabinet_name,
        trial_days=code.trial_days,
        notes=code.notes,
        expires_at=code.expires_at,
        consumed_at=code.consumed_at,
        revoked_at=code.revoked_at,
        created_at=code.created_at,
        activation_url=_build_activation_url(code.code),
    )


def _generate_trial_code() -> str:
    # 128 bits of entropy; legacy codes remain valid because validation is format-agnostic.
    chunks = [secrets.token_hex(4).upper() for _ in range(4)]
    return "DC-" + "-".join(chunks)


@router.get("/clients", response_model=List[ClientOut])
def get_clients(db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    clients = db.query(models.User).filter(
        models.User.role.in_([models.UserRole.ADMIN, models.UserRole.DENTISTE]),
        models.User.employer_id == None,
    ).all()

    result = []
    for c in clients:
        total_patients = db.query(models.Patient).filter(models.Patient.employer_id == c.id).count()
        patients_subquery = db.query(models.Patient.id).filter(models.Patient.employer_id == c.id).subquery()
        total_pano = db.query(models.PanoramicAnalysis).filter(models.PanoramicAnalysis.patient_id.in_(patients_subquery)).count()
        total_ceph = db.query(models.CephaloAnalysis).filter(models.CephaloAnalysis.patient_id.in_(patients_subquery)).count()

        c_dict = c.__dict__.copy()
        c_dict["stats"] = ClientBaseStats(
            total_patients=total_patients,
            total_ia_panoramique=total_pano,
            total_ia_cephalo=total_ceph,
        )
        result.append(c_dict)
    return result


@router.post("/clients/{user_id}/validate")
def validate_client(
    user_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if getattr(user, "principal_kind", "legacy") != "legacy":
        raise HTTPException(status_code=403, detail="Access refused")

    if signup_otp.approval_required(db,user):
        signup_otp.stage_approval(db,user)
        add_license_history(db,user_id,admin.id,"COMPTE_VALIDE_ESSAI_30J",30)
        db.commit()
        invalidate_license_cache(user.email)
        return {"status":"success","message":"Compte verifie et approuve en LAB."}

    user.is_active = True
    now = datetime.utcnow()
    user.is_licensed = True
    user.license_expires_at = now + timedelta(days=30)

    add_license_history(db, user_id, admin.id, "COMPTE_VALIDE_ESSAI_30J", 30)
    db.commit()

    invalidate_license_cache(user.email)
    cabinet = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == user.id).first()
    if cabinet:
        background_tasks.add_task(
            LicenseService().write_license,
            public_id=cabinet.public_id,
            active=True,
            expiration_date=user.license_expires_at,
        )

    try:
        from backend.services.email_service import email_service

        background_tasks.add_task(
            email_service.send_account_activated,
            user.email,
            user.nom_complet,
            user.license_expires_at,
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("Email activation non programme pour %s: %s", user.email, e)

    return {"status": "success", "message": f"Compte de {user.email} activé avec 30 jours d'essai."}


@router.get("/trial-codes", response_model=List[TrialActivationCodeOut])
def list_trial_codes(
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    codes = (
        db.query(models.TrialActivationCode)
        .order_by(models.TrialActivationCode.created_at.desc())
        .all()
    )
    return [_serialize_trial_code(code) for code in codes]


@router.post("/trial-codes", response_model=TrialActivationCodeOut)
def create_trial_code(
    payload: TrialActivationCodeCreate,
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    expires_in_days = max(1, min(payload.expires_in_days, 60))
    trial_days = max(1, min(payload.trial_days, 90))

    code = models.TrialActivationCode(
        code=_generate_trial_code(),
        email=payload.email.lower().strip(),
        nom_complet=(payload.nom_complet or "").strip() or None,
        cabinet_name=(payload.cabinet_name or "").strip() or None,
        trial_days=trial_days,
        notes=(payload.notes or "").strip() or None,
        expires_at=datetime.utcnow() + timedelta(days=expires_in_days),
        created_by_admin_id=admin.id,
    )
    db.add(code)
    db.commit()
    db.refresh(code)
    return _serialize_trial_code(code)


@router.post("/trial-codes/{code_id}/revoke", response_model=TrialActivationCodeOut)
def revoke_trial_code(
    code_id: int,
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    code = db.query(models.TrialActivationCode).filter(models.TrialActivationCode.id == code_id).first()
    if not code:
        raise HTTPException(status_code=404, detail="Code introuvable.")
    if code.consumed_at:
        raise HTTPException(status_code=400, detail="Ce code a déjà été consommé.")

    code.revoked_at = datetime.utcnow()
    db.commit()
    db.refresh(code)
    return _serialize_trial_code(code)


@router.post("/clients/{user_id}/grant-license")
def grant_license(
    user_id: int,
    background_tasks: BackgroundTasks,
    action: str = Query(...),
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if getattr(user, "principal_kind", "legacy") != "legacy":
        raise HTTPException(status_code=403, detail="Access refused")

    if signup_otp.approval_required(db,user) and not signup_otp.auth_allowed(db,user):
        raise HTTPException(409,"Verification et approbation requises.")
    now = datetime.utcnow()
    current_expiry = user.license_expires_at if user.license_expires_at and user.license_expires_at > now else now

    if action == "1m":
        duration = 30
    elif action == "3m":
        duration = 90
    elif action == "6m":
        duration = 180
    elif action == "1y":
        duration = 365
    elif action == "revoke":
        user.license_expires_at = now - timedelta(days=1)
        user.is_licensed = False
        add_license_history(db, user_id, admin.id, "revoke")
        db.commit()

        invalidate_license_cache(user.email)
        cabinet = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == user.id).first()
        if cabinet:
            background_tasks.add_task(
                LicenseService().write_license,
                public_id=cabinet.public_id,
                active=False,
                expiration_date=user.license_expires_at,
            )
        return {"status": "success", "license_expires_at": user.license_expires_at}
    else:
        raise HTTPException(status_code=400, detail="Action non valide.")

    user.license_expires_at = current_expiry + timedelta(days=duration)
    user.is_licensed = True
    add_license_history(db, user_id, admin.id, "grant", duration)
    db.commit()

    invalidate_license_cache(user.email)
    cabinet = db.query(models.CabinetConfig).filter(models.CabinetConfig.owner_id == user.id).first()
    if cabinet:
        background_tasks.add_task(
            LicenseService().write_license,
            public_id=cabinet.public_id,
            active=True,
            expiration_date=user.license_expires_at,
        )

    return {"status": "success", "license_expires_at": user.license_expires_at}


@router.patch("/clients/{user_id}/archive")
def archive_client(user_id: int, db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    user.is_archived = not user.is_archived
    add_license_history(db, user_id, admin.id, "archive" if user.is_archived else "unarchive")
    db.commit()
    invalidate_license_cache(user.email)
    return {"status": "success", "is_archived": user.is_archived}


@router.patch("/clients/{user_id}/suspend")
def suspend_client(user_id: int, db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if getattr(user, "principal_kind", "legacy") != "legacy":
        raise HTTPException(status_code=403, detail="Access refused")

    user.is_suspended = not user.is_suspended
    add_license_history(db, user_id, admin.id, "suspend" if user.is_suspended else "unsuspend")
    db.commit()
    invalidate_license_cache(user.email)
    return {"status": "success", "is_suspended": user.is_suspended}


@router.patch("/clients/{user_id}/plan")
def set_client_plan(
    user_id: int,
    plan: str = Query(...),
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(verify_superadmin),
):
    """Change le pack d'abonnement (GOLD/PREMIUM/ELITE) d'un client.

    License validity remains independent. A plan change is rejected if the
    target finite quota cannot accommodate the client's approved or pending
    team; no account is silently deactivated.
    """
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    valid_plans = {p.value for p in models.SubscriptionPlan}
    if plan not in valid_plans:
        raise HTTPException(status_code=400, detail=f"Pack invalide. Valeurs autorisées : {sorted(valid_plans)}")

    usage = count_reserved_team_usage(db, user.id)
    if not plan_can_accommodate(plan, usage):
        limits = get_team_limits(plan)
        dentist_limit = "illimité" if limits.dentists is None else str(limits.dentists)
        secretary_limit = "illimité" if limits.secretaries is None else str(limits.secretaries)
        raise HTTPException(
            status_code=409,
            detail=(
                f"Passage au pack {plan} impossible : équipe réservée "
                f"{usage.dentists} dentiste(s) / {usage.secretaries} assistante(s), "
                f"limites cibles {dentist_limit} / {secretary_limit}. "
                "Réduisez d'abord l'équipe active ou en attente."
            ),
        )

    user.subscription_plan = plan
    add_license_history(db, user_id, admin.id, f"SET_PLAN_{plan}")
    db.commit()
    invalidate_license_cache(user.email)
    return {"status": "success", "subscription_plan": user.subscription_plan}


@router.patch("/clients/{user_id}/notes")
def update_client_notes(user_id: int, data: UpdateClientNotes, db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    user.internal_notes = data.internal_notes
    db.commit()
    return {"status": "success", "internal_notes": user.internal_notes}


@router.get("/clients/{user_id}/license-history", response_model=List[LicenseHistoryOut])
def get_license_history(user_id: int, db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    history = db.query(models.LicenseHistory).filter(models.LicenseHistory.user_id == user_id).order_by(models.LicenseHistory.timestamp.desc()).all()
    return history


@router.post("/clients/{user_id}/send-renewal-email")
def send_renewal_email(user_id: int, data: SendRenewalEmailRequest, db: Session = Depends(database.get_db), admin: models.User = Depends(verify_superadmin)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    phone = user.telephone_mobile or user.telephone_fixe
    if not phone:
        add_license_history(db, user_id, admin.id, "renewal_whatsapp_skipped_no_phone")
        db.commit()
        raise HTTPException(
            status_code=409,
            detail="Aucun numéro de téléphone trouvé pour l'envoi WhatsApp.",
        )

    msg = f"Bonjour Dr. {user.nom_complet}, votre licence Digital Crown expire bientôt. {data.message}"
    sent = notification_service.send_whatsapp_via_whatsmate(phone, msg)
    if not sent:
        add_license_history(db, user_id, admin.id, "renewal_whatsapp_failed")
        db.commit()
        raise HTTPException(
            status_code=502,
            detail="Échec de l'envoi WhatsApp de relance.",
        )

    add_license_history(db, user_id, admin.id, "renewal_whatsapp_sent")
    db.commit()
    return {
        "status": "success",
        "message": f"WhatsApp de relance envoyé avec succès à {phone}.",
    }


# Marketplace P10 mounts only after the legacy SuperAdmin module itself is loaded,
# avoiding backend.routers package-initializer cycles while still registering the
# governance models before application lifespan create_all().
from backend.routers import partner_superadmin as partner_superadmin
router.include_router(partner_superadmin.router)
