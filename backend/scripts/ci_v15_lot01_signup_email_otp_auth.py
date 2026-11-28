"""Actual application HTTP routes via ASGI, SQLCipher, in-memory synthetic delivery.
No SMTP, cloud provider, patient data or real account. OAuth provider not exercised.
"""
import asyncio,json,os,secrets
from pathlib import Path
import httpx
from backend.main import app
from backend import database,models
from backend.routers.external_lab_rehearsal import assert_lab
from backend.services import signup_email_otp_rehearsal as otp
from backend.services.signup_email_otp_candidate import _row
assert_lab()
assert os.environ["DC_TEST_SCOPE"]=="email-otp-auth"
rows=[];mailbox={}
password=os.environ["DC_SYNTH_PASSWORD"]
email="ci-otp-signup@example.com"
unknown="ci-otp-unknown@example.com"
base="http://127.0.0.1:8008"
origin={"Origin":base}
def deliver(address,code):
    if address=="ci-otp-failure@example.com":
        return False
    mailbox[address]=code
    return True
otp.configure(key=secrets.token_bytes(32),deliver=deliver)
app.include_router(otp.create_router(),prefix="/api/auth")
from backend.routers.auth import is_superadmin_user
from backend.services.signup_email_otp_candidate import EmailVerificationRefused
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from backend.config import settings
with database.SessionLocal() as db:
    with db.begin():
        principal=db.query(models.User).filter_by(email=settings.SUPERADMIN_EMAIL).one()
        principal_id=principal.id
        assert not is_superadmin_user(principal)
        otp.stage_bind_superadmin(db,user_id=principal_id)

def check(label,value):
    row={"label":label,"pass":bool(value)};rows.append(row);print(json.dumps(row),flush=True);assert row["pass"],label
def snapshot(address):
    with database.SessionLocal() as db:
        u=db.query(models.User).filter_by(email=address).one_or_none()
        if u is None:return None
        r=_row(db,u.id)
        return (u.id,u.is_active,u.is_licensed,u.approval_status,u.role.value,r["attempts"] if r else None,r["verified_at"] is not None if r else False)
def set_state(uid,**values):
    with database.SessionLocal() as db:
        with db.begin():
            u=db.get(models.User,uid)
            for k,v in values.items():setattr(u,k,v)
def signup(address):
    return dict(email=address,password=password,nom_complet="CI Synthetic Applicant",accept_terms=True,accept_privacy=True)
async def run():
    with database.SessionLocal() as db:
        bound=db.get(models.User,principal_id)
        check("persisted singleton grants only provisioned synthetic admin",is_superadmin_user(bound))
        ordinary=db.query(models.User).filter_by(email="ci-owner@example.com").one()
        check("cabinet owner is not SuperAdmin",not is_superadmin_user(ordinary))
        db.expunge(bound)
        check("detached identity cannot obtain SuperAdmin",not is_superadmin_user(bound))
    with database.SessionLocal() as db:
        try:
            otp.stage_bind_superadmin(db,user_id=principal_id)
        except EmailVerificationRefused:
            check("second provisioning refused",True)
        else:check("second provisioning refused",False)
        db.rollback()
    with database.SessionLocal() as db:
        try:
            db.execute(insert(otp.superadmin_identity).values(singleton=2,user_id=999999,email="ci-second@example.com",credential_binding="0"*64))
            db.commit()
        except IntegrityError:
            db.rollback();check("database rejects a second singleton slot",True)
        else:check("database rejects a second singleton slot",False)
    with database.SessionLocal() as db:
        bound=db.get(models.User,principal_id)
        bound.is_suspended=True
        check("suspended bound account denied",not is_superadmin_user(bound))
        db.rollback()
        bound=db.get(models.User,principal_id)
        bound.hashed_password="synthetic-changed-hash"
        check("changed credential invalidates binding",not is_superadmin_user(bound))
        db.rollback()
        bound=db.get(models.User,principal_id)
        bound.email="ci-changed@example.com"
        check("changed email invalidates binding",not is_superadmin_user(bound))
        db.rollback()
    transport=httpx.ASGITransport(app=app,client=("127.0.0.1",12345))
    async with httpx.AsyncClient(transport=transport,base_url=base,follow_redirects=False) as applicant, httpx.AsyncClient(transport=transport,base_url=base,follow_redirects=False) as admin:
        r=await admin.post("/api/auth/login",data={"username":"ci-platform-admin@example.com","password":password})
        check("existing platform admin authenticates",r.status_code==200)
        token=r.json()["access_token"];headers={"Authorization":"Bearer "+token}
        r=await admin.get("/api/workstation/state",headers=headers)
        check("existing platform admin workstation bootstraps",r.status_code==200)
        reserved=await applicant.post("/api/auth/signup",json=signup(settings.SUPERADMIN_EMAIL.upper()))
        check("reserved email signup generic no OTP delivery",reserved.status_code==202 and reserved.json()=={"status":"request_received"} and settings.SUPERADMIN_EMAIL not in mailbox)
        r=await applicant.post("/api/auth/signup",json=signup(email))
        check("real signup generic accepted without user or secret",r.status_code==202 and r.json()=={"status":"request_received"})
        uid=snapshot(email)[0];code=mailbox[email]
        check("signup pending inactive unlicensed",snapshot(email)[1:5]==(False,False,"pending","DENTISTE"))
        duplicate=await applicant.post("/api/auth/signup",json=signup(email))
        check("duplicate signup indistinguishable response",duplicate.status_code==202 and duplicate.json()==r.json() and mailbox[email]==code)
        failure=await applicant.post("/api/auth/signup",json=signup("ci-otp-failure@example.com"))
        check("failed delivery generic and atomic rollback",failure.status_code==202 and failure.json()==r.json() and snapshot("ci-otp-failure@example.com") is None)
        verify_path="/api/auth/signup-email/verify"
        resend_path="/api/auth/signup-email/resend"
        body={"email":email,"password":password,"code":code}
        v=await applicant.post(verify_path,json={**body,"email":unknown},headers=origin)
        check("unknown verification generic refused",v.status_code==200 and v.json()=={"verified":False})
        v=await applicant.post(verify_path,json={**body,"password":"wrong-synthetic-password"},headers=origin)
        check("wrong password generic refused without consuming OTP",v.status_code==200 and v.json()=={"verified":False} and snapshot(email)[5]==0)
        v=await applicant.post(verify_path,json=body,headers={"Origin":"https://invalid.example"})
        check("foreign origin verification refused",v.status_code==403 and snapshot(email)[5]==0)
        v=await applicant.post(resend_path,json={"email":email,"password":password},headers=origin)
        check("resend cooldown generic and no new code",v.status_code==202 and mailbox[email]==code)
        from datetime import datetime,timedelta
        from backend.routers.superadmin import _generate_trial_code
        with database.SessionLocal() as db:
            with db.begin():
                trials={}
                for kind,address in (("pending",email),("reserved",settings.SUPERADMIN_EMAIL)):
                    t=models.TrialActivationCode(code=_generate_trial_code(),email=address,trial_days=30,expires_at=datetime.utcnow()+timedelta(days=1),created_by_admin_id=principal_id)
                    db.add(t);db.flush();trials[kind]=(t.id,t.code,address)
        for kind,(trial_id,trial_code,address) in trials.items():
            preview=await applicant.get("/api/public/trial-code/"+trial_code)
            check("valid trial preview reaches activation precondition "+kind,preview.status_code==200 and preview.json()["email"]==address)
            r=await applicant.post("/api/public/activate-trial",json={**signup(address),"code":trial_code})
            check("trial activation blocked for "+kind,r.status_code==409 and r.json().get("detail")=="Verification et approbation requises.")
            with database.SessionLocal() as db:
                check("refused trial remains unconsumed "+kind,db.get(models.TrialActivationCode,trial_id).consumed_at is None)
        p="/api/superadmin/clients/"+str(uid)
        r=await admin.post(p+"/validate",headers=headers)
        check("actual admin approval refused before email proof",r.status_code==409 and snapshot(email)[1:4]==(False,False,"pending"))
        r=await admin.post(p+"/grant-license?action=1m",headers=headers)
        check("license grant refused before approval",r.status_code==409 and not snapshot(email)[2])
        # Pending flag must prevent auth even if a legacy writer flips active.
        set_state(uid,is_active=True)
        r=await applicant.post("/api/auth/login",data={"username":email,"password":password})
        check("pending active account cannot authenticate",r.status_code==403)
        set_state(uid,is_active=False)
        wrong="000000" if code!="000000" else "111111"
        v=await applicant.post(verify_path,json={**body,"code":wrong},headers=origin)
        check("wrong code refusal committed",v.status_code==200 and v.json()=={"verified":False} and snapshot(email)[5]==1)
        v=await applicant.post(verify_path,json=body,headers=origin)
        check("real verify endpoint proves possession",v.status_code==200 and v.json()=={"verified":True} and snapshot(email)[6])
        check("verified still pending inactive unlicensed",snapshot(email)[1:5]==(False,False,"pending","DENTISTE"))
        v=await applicant.post(verify_path,json=body,headers=origin)
        check("HTTP replay denied",v.status_code==200 and v.json()=={"verified":False})
        r=await applicant.post("/api/auth/login",data={"username":email,"password":password})
        check("verified but unapproved login denied",r.status_code==403)
        r=await admin.post(p+"/validate",headers=headers)
        check("existing admin route approves verified applicant",r.status_code==200 and snapshot(email)[1:5]==(True,True,"approved","DENTISTE"))
        r=await admin.post(p+"/validate",headers=headers)
        check("duplicate approval refused",r.status_code==409)
        r=await applicant.post("/api/auth/login",data={"username":email,"password":password})
        check("approved verified applicant login accepted",r.status_code==200)
        access=r.json()["access_token"];refresh=r.json()["refresh_token"]
        h={"Authorization":"Bearer "+access}
        r=await applicant.get("/api/auth/me",headers=h)
        check("approved verified identity is not SuperAdmin",r.status_code==200 and r.json()["is_superadmin"] is False)
        r=await applicant.get("/api/superadmin/clients",headers=h)
        check("ordinary approved account denied real SuperAdmin endpoint",r.status_code==403)
        with database.SessionLocal() as db:
            u=db.get(models.User,uid)
            u.role=models.UserRole.ADMIN
            check("cabinet ADMIN role cannot elevate",not is_superadmin_user(u))
            db.rollback()
            u=db.get(models.User,uid)
            u.email=settings.SUPERADMIN_EMAIL.upper()
            # No commit: exercise a competing identity in the actual policy.
            check("case variant on another identity cannot elevate",not is_superadmin_user(u) and not otp.auth_allowed(db,u))
            db.rollback()
        set_state(uid,approval_status="pending")
        r=await applicant.get("/api/auth/me",headers=h)
        check("existing access token refused after approval lost",r.status_code==401)
        r=await applicant.post("/api/auth/refresh",json={"refresh_token":refresh})
        check("existing refresh refused after approval lost",r.status_code==401)
        set_state(uid,approval_status="approved")
        with database.SessionLocal() as db:
            u=db.get(models.User,uid)
            check("same gate denies changed email",otp.auth_allowed(db,u) and (setattr(u,"email","different@example.com") is None) and not otp.auth_allowed(db,u))
            db.rollback()
        r=await applicant.post("/api/auth/refresh",json={"refresh_token":refresh})
        check("verified approved refresh succeeds",r.status_code==200)
    assert len(rows)==44 and len({r["label"] for r in rows})==44
try:
    asyncio.run(run())
finally:
    mailbox.clear()
    Path(os.environ["DC_EVIDENCE"],"signup-email-otp-auth.json").write_text(json.dumps(rows,indent=2))
