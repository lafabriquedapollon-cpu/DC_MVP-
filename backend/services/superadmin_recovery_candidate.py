"""RECOVERY-01: offline, trusted local synthetic LAB only. No public route.
Software WebAuthn fixture proves verification, not physical authenticator security.
All stage calls require an explicit caller-owned transaction.
"""
from datetime import datetime,timedelta
import hashlib,hmac,json,re,secrets
from sqlalchemy import Table,Column,Integer,String,LargeBinary,DateTime,CheckConstraint,select,insert,update
from webauthn import verify_authentication_response
from backend import models
from backend.security import get_password_hash,verify_password
from backend.services import signup_email_otp_rehearsal as otp
from backend.services.signup_email_otp_candidate import EmailVerificationRefused
from backend.services.mobile_biometric import b64url_encode,b64url_decode

RP_ID="recovery.digitalcrown.invalid"
ORIGIN="https://"+RP_ID
TTL=timedelta(minutes=3)
MAX_ATTEMPTS=5
recovery=Table("superadmin_recovery_candidate",otp.metadata,
    Column("singleton",Integer,primary_key=True),
    Column("user_id",Integer,nullable=False,unique=True),
    Column("credential_id",LargeBinary,nullable=False),
    Column("public_key",LargeBinary,nullable=False),
    Column("sign_count",Integer,nullable=False),
    Column("code_digest",String(64),nullable=False),
    Column("challenge",LargeBinary,nullable=True),
    Column("generation",String(64),nullable=True),
    Column("intent_digest",String(64),nullable=True),
    Column("expires_at",DateTime,nullable=True),
    Column("attempts",Integer,nullable=False),
    CheckConstraint("singleton = 1",name="recovery_singleton_candidate"))

def _guard(db):
    from backend.routers.external_lab_rehearsal import assert_lab
    assert_lab()
    if not otp.enabled() or not db.in_transaction():
        raise EmailVerificationRefused("recovery refused")

def _code(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}",value):
        raise EmailVerificationRefused("recovery refused")
    return hashlib.sha256(b"dc/recovery-code/v1:"+bytes.fromhex(value)).hexdigest()

def _row(db):
    return db.execute(select(recovery).where(recovery.c.singleton==1)).mappings().one_or_none()

def _principal(db,user_id):
    identity=otp._identity(db)
    if type(user_id) is not int or not identity or identity["user_id"]!=user_id:
        raise EmailVerificationRefused("recovery refused")
    u=db.get(models.User,user_id)
    if not u or not otp.superadmin_allowed(u):
        raise EmailVerificationRefused("recovery refused")
    return u,identity

def stage_fixture_provision(db,*,user_id,credential_id,public_key,recovery_code,confirm):
    """Trusted initial fixture provisioning only, before any public auth.
    Real enrollment and attestation deliberately not implemented.
    """
    _guard(db)
    u,identity=_principal(db,user_id)
    if confirm is not True or _row(db) is not None or type(credential_id) is not bytes or not 16<=len(credential_id)<=1024 or type(public_key) is not bytes or not 32<=len(public_key)<=2048:
        raise EmailVerificationRefused("recovery refused")
    db.execute(insert(recovery).values(singleton=1,user_id=u.id,credential_id=credential_id,
        public_key=public_key,sign_count=0,code_digest=_code(recovery_code),attempts=0))

def _intent(u,identity,code,new_password,next_code,next_rotation):
    if type(new_password) is not str or not 12<=len(new_password.encode("utf-8"))<=72:
        raise EmailVerificationRefused("recovery refused")
    current=_code(code);replacement=_code(next_code)
    rotation=otp._rotation_digest(next_rotation)
    if current==replacement or rotation==identity["rotation_digest"] or next_code==next_rotation or code==next_rotation or verify_password(new_password,u.hashed_password):
        raise EmailVerificationRefused("recovery refused")
    # Bind the exact requested credential/secret changes to a single challenge.
    body=json.dumps(["dc/recovery-intent/v1",u.id,identity["generation"],new_password,replacement,rotation],separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(bytes.fromhex(code),body,hashlib.sha256).hexdigest(),replacement,rotation

def stage_begin(db,*,user_id,code,new_password,next_code,next_rotation,confirm):
    _guard(db)
    u,identity=_principal(db,user_id)
    row=_row(db)
    if confirm is not True or not row or row["user_id"]!=u.id or not hmac.compare_digest(row["code_digest"],_code(code)):
        raise EmailVerificationRefused("recovery refused")
    now=datetime.utcnow()
    if row["challenge"] is not None and row["expires_at"]>now and row["generation"]==identity["generation"]:
        raise EmailVerificationRefused("recovery refused")
    digest,_,_=_intent(u,identity,code,new_password,next_code,next_rotation)
    challenge=secrets.token_bytes(32)
    result=db.execute(update(recovery).where(recovery.c.singleton==1,recovery.c.code_digest==row["code_digest"],
        recovery.c.challenge.is_(None) if row["challenge"] is None else recovery.c.challenge==row["challenge"]
    ).values(challenge=challenge,generation=identity["generation"],intent_digest=digest,expires_at=now+TTL,attempts=0))
    if result.rowcount!=1:
        raise EmailVerificationRefused("recovery refused")
    return challenge

def stage_complete(db,*,user_id,code,new_password,next_code,next_rotation,confirm,assertion):
    """Commit False to persist failed assertion attempts; rollback any exception."""
    _guard(db)
    u,identity=_principal(db,user_id)
    row=_row(db)
    now=datetime.utcnow()
    if (confirm is not True or not row or row["user_id"]!=u.id or row["challenge"] is None
        or row["generation"]!=identity["generation"] or row["expires_at"]<=now or row["attempts"]>=MAX_ATTEMPTS):
        return False
    # A failed proof spends one of the bounded attempts. CAS prevents lost increments.
    count=db.execute(update(recovery).where(recovery.c.singleton==1,recovery.c.challenge==row["challenge"],
        recovery.c.generation==identity["generation"],recovery.c.attempts==row["attempts"],recovery.c.expires_at>now
    ).values(attempts=row["attempts"]+1))
    if count.rowcount!=1:
        return False
    try:
        if not hmac.compare_digest(row["code_digest"],_code(code)):
            return False
        intent,replacement,rotation=_intent(u,identity,code,new_password,next_code,next_rotation)
        if not hmac.compare_digest(intent,row["intent_digest"]) or type(assertion) is not dict:
            return False
        if len(json.dumps(assertion))>8192:
            return False
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON")
                result[key]=value
            return result
        client=json.loads(b64url_decode(assertion["response"]["clientDataJSON"]),object_pairs_hook=unique)
        auth_data=b64url_decode(assertion["response"]["authenticatorData"])
        expected_id=b64url_encode(row["credential_id"])
        # Narrow non-backup, UV+UP ES256 assertion profile for the candidate.
        # A real physical key still requires attestation and LOT10 validation.
        if (client.get("crossOrigin",False) is not False or "topOrigin" in client
            or assertion.get("id")!=expected_id or assertion.get("rawId")!=expected_id
            or len(auth_data)!=37 or auth_data[32]!=5):
            return False
        proof=verify_authentication_response(credential=assertion,expected_challenge=row["challenge"],
            expected_rp_id=RP_ID,expected_origin=ORIGIN,credential_public_key=row["public_key"],
            credential_current_sign_count=row["sign_count"],require_user_verification=True)
        if not proof.user_verified or proof.credential_id!=row["credential_id"] or int(proof.new_sign_count)<=row["sign_count"]:
            return False
    except Exception:
        return False
    # All three state changes, targeted revocation and audit are one transaction.
    changed=db.execute(update(models.User).where(models.User.id==u.id,models.User.email==u.email,
        models.User.hashed_password==u.hashed_password,models.User.is_active.is_(True),
        models.User.is_suspended.is_(False),models.User.is_archived.is_(False),
        models.User.role==models.UserRole.ADMIN,models.User.employer_id.is_(None),
        models.User.approval_status=="approved").values(hashed_password=get_password_hash(new_password)))
    if changed.rowcount!=1:
        raise EmailVerificationRefused("recovery refused")
    db.refresh(u)
    changed=db.execute(update(otp.superadmin_identity).where(otp.superadmin_identity.c.singleton==1,
        otp.superadmin_identity.c.user_id==u.id,otp.superadmin_identity.c.generation==identity["generation"],
        otp.superadmin_identity.c.credential_binding==identity["credential_binding"]
    ).values(credential_binding=otp._binding(u),generation=secrets.token_hex(32),rotation_digest=rotation))
    if changed.rowcount!=1:
        raise EmailVerificationRefused("recovery refused")
    changed=db.execute(update(recovery).where(recovery.c.singleton==1,recovery.c.challenge==row["challenge"],
        recovery.c.code_digest==row["code_digest"],recovery.c.attempts==row["attempts"]+1
    ).values(code_digest=replacement,sign_count=int(proof.new_sign_count),challenge=None,generation=None,intent_digest=None,expires_at=None,attempts=0))
    if changed.rowcount!=1:
        raise EmailVerificationRefused("recovery refused")
    db.execute(update(models.MobilePairedDevice).where(models.MobilePairedDevice.user_id==u.id,
        models.MobilePairedDevice.employer_id==u.id,models.MobilePairedDevice.revoked_at.is_(None)).values(revoked_at=now))
    db.query(models.ZKAPairingToken).filter(models.ZKAPairingToken.user_id==u.id,
        models.ZKAPairingToken.employer_id==u.id,models.ZKAPairingToken.used_at.is_(None)).delete(synchronize_session=False)
    db.add(models.AuditLog(user_id=u.id,employer_id=u.id,action="SUPERADMIN_RECOVERED",
        resource_type="User",resource_id=str(u.id),severity="WARNING"))
    return True
