"""Real encrypted synthetic LAB database; delivery only to in-memory test mailbox.
No public endpoints or real email. Evidence contains labels and booleans only.
"""
import os,json,secrets,re
from pathlib import Path
from datetime import timedelta
from sqlalchemy import update,select
from backend import database,models
from backend.security import get_password_hash
from backend.routers.external_lab_rehearsal import assert_lab
from backend.services.signup_email_otp_candidate import (
    metadata,email_verifications,stage_issue,stage_verify,has_verified_email,
    EmailVerificationRefused,_now,MAX_ATTEMPTS,MAX_SENDS,TTL,COOLDOWN,
)
assert_lab()
assert os.environ.get("DC_TEST_SCOPE")=="email-otp"
key=secrets.token_bytes(32)
mailbox={}
rows=[]
t=email_verifications

def check(label,ok):
    row={"label":label,"pass":bool(ok)};rows.append(row);print(json.dumps(row),flush=True);assert row["pass"],label

def mail(email,code):
    mailbox[email]=code
    return True

def issue(uid,deliver=mail):
    with database.SessionLocal() as db:
        with db.begin():
            return stage_issue(db,user_id=uid,key=key,deliver=deliver)

def refused(uid,deliver=mail):
    try:issue(uid,deliver)
    except EmailVerificationRefused:return True
    return False

def verify(uid,code):
    with database.SessionLocal() as db:
        with db.begin():
            return stage_verify(db,user_id=uid,key=key,code=code)

def snapshot(uid):
    with database.SessionLocal() as db:
        return dict(db.execute(select(t).where(t.c.user_id==uid)).mappings().one())

def edit(uid,**values):
    with database.SessionLocal() as db:
        with db.begin():db.execute(update(t).where(t.c.user_id==uid).values(**values))

def verified(uid,email):
    with database.SessionLocal() as db:return has_verified_email(db,user_id=uid,email=email)

def user(uid):
    with database.SessionLocal() as db:
        u=db.get(models.User,uid)
        return (u.email,u.is_active,u.is_licensed,u.approval_status,u.role)

def run():
    metadata.create_all(database.engine)
    with database.SessionLocal() as db:
        with db.begin():
            ids={}
            for label in ("verify","locked","resend","expired","delivery","quota","changed"):
                u=models.User(email=f"synthetic-otp-{label}@example.invalid",hashed_password=get_password_hash(os.environ["DC_SYNTH_PASSWORD"]),
                    role=models.UserRole.DENTISTE,is_active=False,is_licensed=False,approval_status="pending")
                db.add(u);db.flush();ids[label]=u.id
            owner=db.query(models.User).filter_by(email="ci-owner@example.com").one().id
    a=ids["verify"];ae=user(a)[0]
    check("active owner cannot request pending signup OTP",refused(owner))
    check("unknown user cannot request OTP",refused(2**30))
    check("new pending account has no verified email",not verified(a,ae))
    check("issue returns no plaintext code",issue(a) is None)
    code=mailbox[ae];row=snapshot(a)
    check("synthetic delivery receives exactly six digits",re.fullmatch(r"[0-9]{6}",code) is not None)
    check("persisted digest is not plaintext",len(row["digest"])==64 and row["digest"]!=code and code not in (row["generation"],row["email"]))
    check("ten minute challenge lifetime",row["expires_at"]-row["sent_at"]==TTL)
    check("immediate resend refused",refused(a) and snapshot(a)["generation"]==row["generation"])
    wrong="000000" if code!="000000" else "111111"
    check("incorrect code refused and attempt persisted",not verify(a,wrong) and snapshot(a)["attempts"]==1)
    check("non-ASCII or malformed code refused",not verify(a,"１２３４５６") and snapshot(a)["attempts"]==2)
    check("correct code verifies pending email",verify(a,code) and verified(a,ae))
    check("verification never activates approves licenses or elevates",user(a)==(ae,False,False,"pending",models.UserRole.DENTISTE))
    check("verified code cannot replay",not verify(a,code))
    check("verified generation cannot be reissued",refused(a))
    check("verification bound to exact email",not verified(a,"different@example.invalid"))
    b=ids["locked"];issue(b);bc=mailbox[user(b)[0]]
    wrong="000000" if bc!="000000" else "111111"
    check("five wrong attempts are durably counted",all(not verify(b,wrong) for _ in range(MAX_ATTEMPTS)) and snapshot(b)["attempts"]==MAX_ATTEMPTS)
    check("correct code after lock refused",not verify(b,bc) and not verified(b,user(b)[0]))
    c=ids["resend"];issue(c);ce=user(c)[0];old=mailbox[ce];first=snapshot(c)
    edit(c,sent_at=_now()-COOLDOWN-timedelta(seconds=1))
    issue(c);new=mailbox[ce]
    check("resend creates fresh generation and different code",snapshot(c)["generation"]!=first["generation"] and new!=old)
    check("resend invalidates old code",not verify(c,old))
    check("resend verifies only current code",verify(c,new))
    d=ids["expired"];issue(d);de=user(d)[0];dc=mailbox[de]
    edit(d,expires_at=_now()-timedelta(seconds=1))
    check("expired exact valid code refused",not verify(d,dc) and not verified(d,de))
    e=ids["delivery"];ee=user(e)[0]
    check("missing delivery refuses issue",refused(e,None))
    check("simulated delivery failure rolls back challenge",refused(e,lambda *_:False))
    with database.SessionLocal() as db:
        check("failed delivery leaves no usable challenge",db.execute(select(t.c.user_id).where(t.c.user_id==e)).first() is None)
    check("delivery exception fails closed",refused(e,lambda *_:(_ for _ in ()).throw(RuntimeError("synthetic"))))
    issue(e);ec=mailbox[ee]
    check("valid delivery may follow failed transaction",verify(e,ec))
    q=ids["quota"];issue(q)
    for _ in range(MAX_SENDS-1):
        edit(q,sent_at=_now()-COOLDOWN-timedelta(seconds=1));issue(q)
    edit(q,sent_at=_now()-COOLDOWN-timedelta(seconds=1))
    check("daily resend quota persists across sessions",refused(q) and snapshot(q)["send_count"]==MAX_SENDS)
    edit(q,window_started=_now()-timedelta(days=1,seconds=1))
    issue(q);check("daily quota resets after elapsed window",snapshot(q)["send_count"]==1)
    f=ids["changed"];issue(f);fe=user(f)[0];fc=mailbox[fe]
    with database.SessionLocal() as db:
        with db.begin():db.get(models.User,f).email="synthetic-otp-changed-new@example.invalid"
    check("email change invalidates prior code",not verify(f,fc) and not verified(f,user(f)[0]))
    check("other account cannot use verified challenge",not verify(f,code))
    # No account-state transition performed by this service.
    check("all pending accounts remain inactive and unlicensed",all(user(i)[1:]==(False,False,"pending",models.UserRole.DENTISTE) for i in ids.values()))
    assert len(rows)==31 and len({r["label"] for r in rows})==31

try:run()
finally:
    mailbox.clear()
    Path(os.environ["DC_EVIDENCE"],"signup-email-otp.json").write_text(json.dumps(rows,indent=2))
