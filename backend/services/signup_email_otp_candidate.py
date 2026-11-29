"""Unmounted email possession contract for pending owner signup.

Not a login MFA or a role grant. No SMTP transport, public endpoint, schema
migration or real account activation. Caller supplies trusted signup identity,
a dedicated server-side HMAC key and an explicitly enabled delivery adapter.
Commit successful issue and every verification attempt (including refusal);
rollback on delivery/storage errors. Never log or return the code.
"""
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import MetaData, Table, Column, Integer, String, DateTime, select, insert, update
from backend import models

metadata = MetaData()
email_verifications = Table("signup_email_verification_candidate", metadata,
    Column("user_id", Integer, primary_key=True),
    Column("email", String(255), nullable=False),
    Column("generation", String(64), nullable=False, unique=True),
    Column("digest", String(64), nullable=False),
    Column("sent_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("window_started", DateTime, nullable=False),
    Column("send_count", Integer, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("verified_at", DateTime))

TTL=timedelta(minutes=10)
COOLDOWN=timedelta(seconds=60)
WINDOW=timedelta(days=1)
MAX_SENDS=5
MAX_ATTEMPTS=5

class EmailVerificationRefused(Exception):
    pass

def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def _digest(key, user_id, email, generation, code):
    if type(key) is not bytes or len(key)<32:
        raise EmailVerificationRefused("verification unavailable")
    payload=json.dumps(["dc/signup-email-otp/v1",user_id,email,generation,code],
                       ensure_ascii=True,separators=(",",":")).encode("ascii")
    return hmac.new(key,payload,hashlib.sha256).hexdigest()

def _pending(db,user_id):
    if type(user_id) is not int or user_id<=0:
        raise EmailVerificationRefused("verification refused")
    u=db.query(models.User).filter_by(id=user_id).one_or_none()
    if (u is None or u.employer_id is not None or u.role!=models.UserRole.DENTISTE or
        u.is_active or u.is_licensed or u.is_archived or u.is_suspended or
        u.approval_status!="pending" or not u.email):
        raise EmailVerificationRefused("verification refused")
    return u

def _row(db,user_id):
    return db.execute(select(email_verifications).where(email_verifications.c.user_id==user_id)).mappings().one_or_none()

def stage_issue(db, *, user_id, key, deliver):
    """Deliver only via trusted adapter returning literal True; no code returned."""
    u=_pending(db,user_id)
    if not callable(deliver):
        raise EmailVerificationRefused("verification unavailable")
    t=email_verifications
    row=_row(db,user_id)
    now=_now()
    if row is not None and (row["verified_at"] is not None or now-row["sent_at"]<COOLDOWN):
        raise EmailVerificationRefused("verification refused")
    fresh=row is None or now-row["window_started"]>=WINDOW
    sends=1 if fresh else row["send_count"]+1
    if sends>MAX_SENDS:
        raise EmailVerificationRefused("verification refused")
    generation=secrets.token_hex(32)
    # A resend must not accidentally make the previous six digits valid again.
    # Bound retry count; no code returned on failure.
    for _ in range(16):
        code=f"{secrets.randbelow(1000000):06d}"
        if row is None or not hmac.compare_digest(row["digest"],_digest(key,user_id,row["email"],row["generation"],code)):
            break
    else:
        raise EmailVerificationRefused("verification unavailable")
    values=dict(email=u.email,generation=generation,digest=_digest(key,user_id,u.email,generation,code),
        sent_at=now,expires_at=now+TTL,window_started=now if fresh else row["window_started"],
        send_count=sends,attempts=0,verified_at=None)
    if row is None:
        db.execute(insert(t).values(user_id=user_id,**values))
    else:
        result=db.execute(update(t).where(t.c.user_id==user_id,t.c.generation==row["generation"],
            t.c.verified_at.is_(None),t.c.sent_at==row["sent_at"]).values(**values))
        if result.rowcount!=1:
            raise EmailVerificationRefused("verification refused")
    try:
        delivered=deliver(u.email,code)
    except Exception:
        raise EmailVerificationRefused("verification unavailable") from None
    if delivered is not True:
        raise EmailVerificationRefused("verification unavailable")

def stage_verify(db, *, user_id, key, code):
    """False is a committed denial, not an exception that rolls back attempts."""
    try:
        u=_pending(db,user_id)
    except EmailVerificationRefused:
        return False
    t=email_verifications
    row=_row(db,user_id)
    now=_now()
    if (row is None or row["email"]!=u.email or row["verified_at"] is not None or
        row["expires_at"]<=now or row["attempts"]>=MAX_ATTEMPTS):
        return False
    valid=type(code) is str and re.fullmatch(r"[0-9]{6}",code) is not None
    match=valid and hmac.compare_digest(row["digest"],_digest(key,user_id,u.email,row["generation"],code))
    values={"attempts":row["attempts"]+1}
    if match:
        values["verified_at"]=now
    result=db.execute(update(t).where(t.c.user_id==user_id,t.c.email==u.email,
        t.c.generation==row["generation"],t.c.attempts==row["attempts"],
        t.c.attempts<MAX_ATTEMPTS,t.c.verified_at.is_(None),t.c.expires_at>now).values(**values))
    return bool(match and result.rowcount==1)

def has_verified_email(db, *, user_id, email):
    """Evidence only. Does not approve, activate, license or grant SuperAdmin."""
    row=_row(db,user_id)
    return bool(row is not None and row["email"]==email and row["verified_at"] is not None)
