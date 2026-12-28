"""Opt-in, process-local wiring of the email verification candidate.
Only the isolated CI harness can configure it. No real mail transport or migration.
"""
from datetime import datetime, timedelta
import json
import hashlib
import hmac
import re
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, update, Table, Column, Integer, String, CheckConstraint, select, insert
from sqlalchemy.orm import object_session
from sqlalchemy.exc import IntegrityError, OperationalError
from backend import database, models
from backend.config import settings
from backend.security import get_password_hash, verify_password, verify_dummy_password
from backend.utils.rate_limit import check_rate_limit
from backend.services.signup_email_otp_candidate import (
    metadata, _row, stage_issue, stage_verify, has_verified_email, EmailVerificationRefused,
)

# Singleton contract in isolated candidate metadata, never a production migration.
superadmin_identity = Table("superadmin_identity_candidate", metadata,
    Column("singleton", Integer, primary_key=True),
    Column("user_id", Integer, nullable=False, unique=True),
    Column("email", String(255), nullable=False, unique=True),
    Column("credential_binding", String(64), nullable=False),
    Column("generation", String(64), nullable=False),
    Column("rotation_digest", String(64), nullable=True),
    CheckConstraint("singleton = 1", name="superadmin_singleton_candidate"))
_key = None
_deliver = None

def _binding(user):
    import hashlib
    # Fail closed if the account is recreated or its credential changes.
    # A future approved rotation must explicitly re-provision the binding.
    return hashlib.sha256((str(user.id)+"\\0"+str(user.email)+"\\0"+str(user.hashed_password)).encode()).hexdigest()

def _rotation_digest(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}",value):
        raise EmailVerificationRefused("rotation refused")
    return hashlib.sha256(b"dc/superadmin-rotation/v1:"+bytes.fromhex(value)).hexdigest()

def _identity(db):
    return db.execute(select(superadmin_identity).where(superadmin_identity.c.singleton==1)).mappings().one_or_none()

def stage_bind_superadmin(db, *, user_id, rotation_secret=None):
    """Trusted fixture provisioning only; no endpoint or self-enrolment."""
    from backend.routers.external_lab_rehearsal import assert_lab
    assert_lab()
    u=db.get(models.User,user_id)
    if not u or not reserved(u.email) or u.employer_id is not None or u.role!=models.UserRole.ADMIN or not u.is_active or u.approval_status!="approved" or u.is_archived or u.is_suspended:
        raise EmailVerificationRefused("binding refused")
    if db.query(models.User).filter(func.lower(func.trim(models.User.email))==u.email.strip().lower()).count()!=1:
        raise EmailVerificationRefused("binding refused")
    if db.execute(select(superadmin_identity.c.singleton)).first() is not None:
        raise EmailVerificationRefused("binding refused")
    db.execute(insert(superadmin_identity).values(singleton=1,user_id=u.id,email=u.email.strip().lower(),credential_binding=_binding(u),generation=secrets.token_hex(32),rotation_digest=_rotation_digest(rotation_secret) if rotation_secret is not None else None))

def _legacy_principal(user):
    return user is None or getattr(user, "principal_kind", "legacy") == "legacy"

def superadmin_allowed(user):
    """No email-only privilege within enabled candidate. Detached/missing DB fails closed."""
    if not _legacy_principal(user) or user is None or not user.email or not reserved(user.email):
        return False
    if not enabled():
        return True  # Legacy runtime unchanged until explicit release gate.
    if user.employer_id is not None or user.role!=models.UserRole.ADMIN or not user.is_active or user.approval_status!="approved" or user.is_archived or user.is_suspended:
        return False
    db=object_session(user)
    if db is None:
        return False
    try:
        row=db.execute(select(superadmin_identity).where(superadmin_identity.c.singleton==1)).mappings().one_or_none()
        return bool(row and row["user_id"]==user.id and row["email"]==user.email.strip().lower() and row["credential_binding"]==_binding(user))
    except (IntegrityError,OperationalError):
        return False


def desktop_claims(db,user):
    if not _legacy_principal(user):
        raise HTTPException(403,"Access refused")
    data={"sub":user.email}
    if enabled() and reserved(user.email):
        if not superadmin_allowed(user):
            raise HTTPException(403,"Access refused")
        data["dc_superadmin_generation"]=_identity(db)["generation"]
    return data

def desktop_token_allowed(db,user,payload):
    if not _legacy_principal(user):
        return False
    if not enabled():
        return True
    if reserved(user.email):
        row=_identity(db)
        generation=payload.get("dc_superadmin_generation")
        return bool(row and type(generation) is str and hmac.compare_digest(row["generation"],generation))
    return "dc_superadmin_generation" not in payload

def stage_rotate_superadmin(db, *, user_id, current_password, new_password, rotation_secret, next_rotation_secret, confirm):
    """Trusted local LAB procedure; no endpoint. Caller commits or rolls back whole transaction.
    Current password + separately provisioned 256-bit secret + explicit confirmation.
    No lost-password reset or email-only recovery. Consume secret by replacement.
    """
    from backend.routers.external_lab_rehearsal import assert_lab
    assert_lab()
    if not enabled() or confirm is not True or type(user_id) is not int:
        raise EmailVerificationRefused("rotation refused")
    if (type(current_password) is not str or type(new_password) is not str
        or not 1<=len(current_password.encode("utf-8"))<=72
        or not 12<=len(new_password.encode("utf-8"))<=72
        or current_password==new_password):
        raise EmailVerificationRefused("rotation refused")
    presented=_rotation_digest(rotation_secret)
    replacement=_rotation_digest(next_rotation_secret)
    u=db.get(models.User,user_id)
    row=_identity(db)
    if (not u or not row or not superadmin_allowed(u)
        or row["user_id"]!=user_id or not row["rotation_digest"]
        or not hmac.compare_digest(row["rotation_digest"],presented)
        or hmac.compare_digest(presented,replacement)
        or not verify_password(current_password,u.hashed_password)):
        raise EmailVerificationRefused("rotation refused")
    old_hash=u.hashed_password
    new_hash=get_password_hash(new_password)
    generation=secrets.token_hex(32)
    # Both CAS operations and device revocation belong to the same transaction.
    changed=db.execute(update(models.User).where(models.User.id==user_id,
        models.User.email==u.email,models.User.hashed_password==old_hash,
        models.User.is_active.is_(True),models.User.is_archived.is_(False),
        models.User.is_suspended.is_(False),models.User.employer_id.is_(None),
        models.User.role==models.UserRole.ADMIN,models.User.approval_status=="approved"
    ).values(hashed_password=new_hash))
    if changed.rowcount!=1:
        raise EmailVerificationRefused("rotation refused")
    db.refresh(u)
    changed=db.execute(update(superadmin_identity).where(superadmin_identity.c.singleton==1,
        superadmin_identity.c.user_id==user_id,
        superadmin_identity.c.generation==row["generation"],
        superadmin_identity.c.rotation_digest==presented,
        superadmin_identity.c.credential_binding==row["credential_binding"]
    ).values(credential_binding=_binding(u),generation=generation,rotation_digest=replacement))
    if changed.rowcount!=1:
        raise EmailVerificationRefused("rotation refused")
    db.execute(update(models.MobilePairedDevice).where(models.MobilePairedDevice.user_id==user_id,
        models.MobilePairedDevice.employer_id==user_id,models.MobilePairedDevice.revoked_at.is_(None)
    ).values(revoked_at=datetime.utcnow()))
    db.query(models.ZKAPairingToken).filter(models.ZKAPairingToken.user_id==user_id,
        models.ZKAPairingToken.employer_id==user_id,models.ZKAPairingToken.used_at.is_(None)).delete(synchronize_session=False)
    # Audit contains only identity and action, never a credential or generation.
    db.add(models.AuditLog(user_id=user_id,employer_id=user_id,action="SUPERADMIN_CREDENTIAL_ROTATED",
        resource_type="User",resource_id=str(user_id),severity="INFO"))

def configure(*, key, deliver):
    global _key, _deliver
    from backend.routers.external_lab_rehearsal import assert_lab
    assert_lab()
    if _key is not None or type(key) is not bytes or len(key)<32 or not callable(deliver):
        raise RuntimeError("invalid isolated OTP configuration")
    metadata.create_all(database.engine)
    _key, _deliver = key, deliver

def enabled():
    return _key is not None and _deliver is not None

def reserved(email):
    return bool(settings.SUPERADMIN_EMAIL.strip() and
                email.strip().lower()==settings.SUPERADMIN_EMAIL.strip().lower())

def managed(db,user):
    return enabled() and user is not None and _row(db,user.id) is not None

def auth_allowed(db,user):
    if not _legacy_principal(user):
        return False
    if not enabled() or user is None:
        return True
    if reserved(user.email):
        return superadmin_allowed(user)
    identity=_identity(db)
    if identity is not None and identity['user_id']==user.id:
        return False
    if user.employer_id is not None:
        return True
    if user.approval_status!="approved":
        return False
    if not managed(db,user):
        return True  # Existing LAB identities, not a production backfill decision.
    return (not reserved(user.email) and not user.is_archived and not user.is_suspended
            and has_verified_email(db,user_id=user.id,email=user.email))

def approval_required(db,user):
    return enabled() and (managed(db,user) or
        (user.employer_id is None and user.approval_status=="pending"))

def stage_approval(db,user):
    if (user.employer_id is not None or user.role!=models.UserRole.DENTISTE
        or user.approval_status!="pending" or user.is_active or user.is_licensed
        or user.is_archived or user.is_suspended or reserved(user.email)
        or not has_verified_email(db,user_id=user.id,email=user.email)):
        raise HTTPException(409,"Verification et approbation requises.")
    result=db.execute(update(models.User).where(models.User.id==user.id,
        models.User.email==user.email,models.User.approval_status=="pending",
        models.User.is_active.is_(False),models.User.is_licensed.is_(False),
        models.User.is_archived.is_(False),models.User.is_suspended.is_(False),
        models.User.employer_id.is_(None),models.User.role==models.UserRole.DENTISTE
    ).values(approval_status="approved",is_active=True,is_licensed=True,
             license_expires_at=datetime.utcnow()+timedelta(days=30)))
    if result.rowcount!=1:
        raise HTTPException(409,"Verification et approbation requises.")

def response(data,status=200):
    return JSONResponse(data,status_code=status,headers={"Cache-Control":"no-store"})

def accepted():
    return response({"status":"request_received"},202)

def signup(db,req):
    if not enabled():
        raise RuntimeError("OTP rehearsal disabled")
    email=str(req.email).strip().lower()
    if reserved(email) or db.query(models.User.id).filter(func.lower(models.User.email)==email).first():
        return accepted()
    try:
        u=models.User(email=email,hashed_password=get_password_hash(req.password),
            role=models.UserRole.DENTISTE,nom_complet=req.nom_complet,
            telephone_mobile=req.telephone_mobile,adresse_complete=req.adresse_complete,
            approval_status="pending",is_active=False,is_licensed=False)
        db.add(u);db.flush()
        stage_issue(db,user_id=u.id,key=_key,deliver=_deliver)
        db.commit()
    except (EmailVerificationRefused,IntegrityError,OperationalError,ValueError):
        db.rollback()
    return accepted()

async def body(request,keys):
    if not enabled():
        raise HTTPException(404,"Unavailable")
    if (request.headers.get("origin")!=str(request.base_url).rstrip("/") or
        request.headers.get("content-type","").split(";")[0]!="application/json"):
        raise HTTPException(403,"Request refused")
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>2048:
            raise HTTPException(413,"Request refused")
    try:
        data=json.loads(raw)
        if type(data) is not dict or set(data)!=set(keys) or any(type(data[k]) is not str for k in keys):
            raise ValueError()
        if not 1<=len(data["email"])<=255 or not 1<=len(data["password"])<=128 or len(data.get("code",""))>32:
            raise ValueError()
    except (ValueError,UnicodeError):
        raise HTTPException(400,"Request refused") from None
    return data

def authenticated_pending(db,data):
    u=db.query(models.User).filter(func.lower(models.User.email)==data["email"].strip().lower()).first()
    if u is None:
        verify_dummy_password()
        return None
    try:
        ok=verify_password(data["password"],u.hashed_password)
    except (ValueError,TypeError):
        ok=False
    if not ok or not managed(db,u) or reserved(u.email):
        return None
    return u

def create_router():
    if not enabled():
        raise RuntimeError("OTP rehearsal disabled")
    router=APIRouter()
    @router.post("/signup-email/resend")
    async def resend(request:Request,db=Depends(database.get_db)):
        check_rate_limit(request,"signup-email-resend")
        data=await body(request,("email","password"))
        u=authenticated_pending(db,data)
        if u is not None:
            try:
                stage_issue(db,user_id=u.id,key=_key,deliver=_deliver)
                db.commit()
            except (EmailVerificationRefused,IntegrityError,OperationalError):
                db.rollback()
        return accepted()
    @router.post("/signup-email/verify")
    async def verify(request:Request,db=Depends(database.get_db)):
        check_rate_limit(request,"signup-email-verify",max_attempts=20)
        data=await body(request,("email","password","code"))
        u=authenticated_pending(db,data)
        ok=False
        if u is not None:
            try:
                ok=stage_verify(db,user_id=u.id,key=_key,code=data["code"])
                db.commit()
            except (EmailVerificationRefused,IntegrityError,OperationalError):
                db.rollback();ok=False
        return response({"verified":bool(ok)})
    return router
