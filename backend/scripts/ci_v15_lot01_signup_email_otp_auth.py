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
from backend.services import superadmin_recovery_candidate as rec
from backend.services.mobile_biometric import b64url_encode as b64
import cbor2,hashlib
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
assert_lab()
assert os.environ["DC_TEST_SCOPE"]=="email-otp-auth"
rows=[];mailbox={}
password=os.environ["DC_SYNTH_PASSWORD"]
rotation_secret=secrets.token_hex(32)
next_rotation_secret=secrets.token_hex(32)
new_password=secrets.token_hex(24)
recovery_code=secrets.token_hex(32)
recovery_key=ec.generate_private_key(ec.SECP256R1())
recovery_cid=secrets.token_bytes(32)
pub=recovery_key.public_key().public_numbers()
recovery_cose=cbor2.dumps({1:2,3:-7,-1:1,-2:pub.x.to_bytes(32,"big"),-3:pub.y.to_bytes(32,"big")})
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
        otp.stage_bind_superadmin(db,user_id=principal_id,rotation_secret=rotation_secret)
        rec.stage_fixture_provision(db,user_id=principal_id,credential_id=recovery_cid,public_key=recovery_cose,recovery_code=recovery_code,confirm=True)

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
            db.execute(insert(otp.superadmin_identity).values(singleton=2,user_id=999999,email="ci-second@example.com",credential_binding="0"*64,generation="1"*64,rotation_digest=None))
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
        token=r.json()["access_token"];old_admin_refresh=r.json()["refresh_token"];headers={"Authorization":"Bearer "+token}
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
        # Local-only credential rotation: preserve the singleton and revoke the prior sessions.
        import uuid
        from backend.routers.mobile import _create_mobile_jwt,_create_mobile_refresh_jwt
        from backend.security import verify_password,SECRET_KEY,ALGORITHM,create_access_token
        from jose import jwt
        device_id=str(uuid.uuid4())
        mobile_access=_create_mobile_jwt(principal_id,"ADMIN",principal_id,device_id)
        mobile_refresh=_create_mobile_refresh_jwt(principal_id,"ADMIN",principal_id,device_id)
        jti=jwt.decode(mobile_refresh,SECRET_KEY,algorithms=[ALGORITHM])["jti"]
        with database.SessionLocal() as db:
            with db.begin():
                db.add(models.MobilePairedDevice(device_id=device_id,user_id=principal_id,employer_id=principal_id,client_public_key_hex="04"+"00"*64,refresh_jti=jti))
                pair=models.ZKAPairingToken(token=str(uuid.uuid4()),user_id=principal_id,employer_id=principal_id,public_id="SYNTHETIC",master_key=secrets.token_hex(32),role="ADMIN",expires_at=datetime.utcnow()+timedelta(minutes=5))
                db.add(pair);db.flush();pair_id=pair.id
                ordinary_id=db.query(models.User).filter_by(email="ci-owner@example.com").one().id
                other_device_id=str(uuid.uuid4())
                db.add(models.MobilePairedDevice(device_id=other_device_id,user_id=ordinary_id,employer_id=ordinary_id,client_public_key_hex="04"+"00"*64,refresh_jti=str(uuid.uuid4())))
        from backend.routers.mobile_legacy import _decode_mobile_identity
        from fastapi import HTTPException
        with database.SessionLocal() as db:
            check("old paired mobile token works before rotation",_decode_mobile_identity("Bearer "+mobile_access,db)[0].id==principal_id)
            before=dict(otp._identity(db))
        def rotate(**overrides):
            args=dict(user_id=principal_id,current_password=password,new_password=new_password,rotation_secret=rotation_secret,next_rotation_secret=next_rotation_secret,confirm=True)
            args.update(overrides)
            with database.SessionLocal() as db:
                with db.begin():otp.stage_rotate_superadmin(db,**args)
        def denied(**overrides):
            try:rotate(**overrides)
            except EmailVerificationRefused:return True
            return False
        check("rotation rejects missing explicit confirmation",denied(confirm=False))
        check("rotation rejects wrong current password",denied(current_password="wrong-synthetic-password"))
        check("rotation rejects wrong independent secret",denied(rotation_secret=secrets.token_hex(32)))
        check("rotation rejects reuse of independent secret",denied(next_rotation_secret=rotation_secret))
        check("rotation rejects ordinary user identity",denied(user_id=ordinary_id))
        check("rotation rejects unchanged password",denied(new_password=password))
        with database.SessionLocal() as db:
            check("denied rotations leave identity unchanged",dict(otp._identity(db))==before)
        try:
            with database.SessionLocal() as db:
                with db.begin():
                    otp.stage_rotate_superadmin(db,user_id=principal_id,current_password=password,new_password=new_password,rotation_secret=rotation_secret,next_rotation_secret=next_rotation_secret,confirm=True)
                    raise RuntimeError("synthetic rollback")
        except RuntimeError:
            pass
        with database.SessionLocal() as db:
            check("rotation rollback preserves credential binding and mobile device",dict(otp._identity(db))==before and verify_password(password,db.get(models.User,principal_id).hashed_password) and db.get(models.MobilePairedDevice,device_id).revoked_at is None and db.get(models.ZKAPairingToken,pair_id) is not None)
        # Old email-only signed token must be rejected even before rotation.
        async with httpx.AsyncClient(transport=transport,base_url=base) as isolated:
            legacy=create_access_token({"sub":settings.SUPERADMIN_EMAIL})
            r=await isolated.get("/api/auth/me",headers={"Authorization":"Bearer "+legacy})
            check("legacy email-only SuperAdmin JWT denied",r.status_code==401)
        rotate()
        with database.SessionLocal() as db:
            after=dict(otp._identity(db));u=db.get(models.User,principal_id)
            check("rotation preserves singleton principal and email",after["user_id"]==before["user_id"] and after["email"]==before["email"] and is_superadmin_user(u))
            check("rotation replaces generation credential and independent secret",all(after[k]!=before[k] for k in ("generation","credential_binding","rotation_digest")) and verify_password(new_password,u.hashed_password) and not verify_password(password,u.hashed_password))
            check("rotation revokes only targeted mobile device and pending pairing",db.get(models.MobilePairedDevice,device_id).revoked_at is not None and db.get(models.ZKAPairingToken,pair_id) is None and db.get(models.MobilePairedDevice,other_device_id).revoked_at is None)
            try:_decode_mobile_identity("Bearer "+mobile_access,db)
            except HTTPException as exc:check("old mobile access refused after rotation",exc.status_code==401)
            else:check("old mobile access refused after rotation",False)
            check("rotation audit atomic and unique",db.query(models.AuditLog).filter_by(user_id=principal_id,action="SUPERADMIN_CREDENTIAL_ROTATED").count()==1)
        check("consumed rotation secret cannot replay with new password",denied(current_password=new_password,new_password=secrets.token_hex(24),next_rotation_secret=secrets.token_hex(32)))
        r=await admin.get("/api/auth/me",headers=headers)
        check("old desktop access denied after rotation",r.status_code==401)
        r=await admin.post("/api/auth/refresh",json={"refresh_token":old_admin_refresh})
        check("old desktop refresh denied after rotation",r.status_code==401)
        # Independent synthetic workstation IP; the prior client retains its real rate-limit budget.
        fresh_transport=httpx.ASGITransport(app=app,client=("127.0.0.2",12346))
        async with httpx.AsyncClient(transport=fresh_transport,base_url=base) as fresh:
            r=await fresh.post("/api/mobile/refresh-token",json={"refresh_token":mobile_refresh})
            check("old mobile refresh denied after rotation",r.status_code==401)
            r=await fresh.post("/api/auth/login",data={"username":settings.SUPERADMIN_EMAIL,"password":password})
            check("old password denied after rotation",r.status_code==401)
            r=await fresh.post("/api/auth/login",data={"username":settings.SUPERADMIN_EMAIL,"password":new_password})
            check("new password authenticates same singleton",r.status_code==200)
            new_access=r.json()["access_token"]
            r=await fresh.get("/api/auth/me",headers={"Authorization":"Bearer "+new_access})
            check("new desktop session retains exact SuperAdmin identity",r.status_code==200 and r.json()["is_superadmin"] is True and r.json()["id"]==principal_id)
            admin_access=new_access
            # New refresh is obtained from the same signed generation via normal login.
            r=await fresh.post("/api/auth/login",data={"username":settings.SUPERADMIN_EMAIL,"password":new_password})
            admin_access=r.json()["access_token"]
            admin_refresh=r.json()["refresh_token"]

        # RECOVERY-01: true WebAuthn verifier with a software ES256 fixture.
        # No claim of hardware provenance or real trusted-workstation qualification.
        from sqlalchemy import update
        from sqlalchemy.exc import OperationalError
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        recovered_password=secrets.token_hex(24)
        replacement_code=secrets.token_hex(32)
        replacement_rotation=secrets.token_hex(32)
        args=dict(user_id=principal_id,code=recovery_code,new_password=recovered_password,
            next_code=replacement_code,next_rotation=replacement_rotation,confirm=True)
        def begin(**overrides):
            with database.SessionLocal() as db:
                with db.begin():return rec.stage_begin(db,**{**args,**overrides})
        def refused_begin(**overrides):
            try:begin(**overrides)
            except EmailVerificationRefused:return True
            return False
        def assertion(challenge,*,key=recovery_key,cid=recovery_cid,flags=5,origin=rec.ORIGIN,count=1):
            raw=json.dumps({"type":"webauthn.get","origin":origin,"challenge":b64(challenge),"crossOrigin":False},separators=(",",":")).encode()
            auth=hashlib.sha256(rec.RP_ID.encode()).digest()+bytes([flags])+count.to_bytes(4,"big")
            sig=key.sign(auth+hashlib.sha256(raw).digest(),ec.ECDSA(hashes.SHA256()))
            return {"id":b64(cid),"rawId":b64(cid),"type":"public-key","response":{"clientDataJSON":b64(raw),"authenticatorData":b64(auth),"signature":b64(sig)}}
        def complete(proof,**overrides):
            with database.SessionLocal() as db:
                with db.begin():return rec.stage_complete(db,assertion=proof,**{**args,**overrides})
        check("recovery refuses wrong independent code",refused_begin(code=secrets.token_hex(32)))
        check("recovery refuses missing explicit confirmation",refused_begin(confirm=False))
        check("recovery refuses different principal",refused_begin(user_id=ordinary_id))
        check("recovery refuses unchanged replacement code",refused_begin(next_code=recovery_code))
        check("recovery refuses same replacement factors",refused_begin(next_rotation=replacement_code))
        challenge=begin()
        check("recovery challenge cannot be replaced while live",refused_begin())
        check("recovery requires second proof not only code",not complete({}))
        check("recovery rejects forged WebAuthn signature",not complete(assertion(challenge,key=ec.generate_private_key(ec.SECP256R1()))))
        check("recovery rejects missing UV",not complete(assertion(challenge,flags=1)))
        check("recovery rejects foreign WebAuthn origin",not complete(assertion(challenge,origin="https://wrong.invalid")))
        check("recovery rejects changed intended password",not complete(assertion(challenge),new_password=secrets.token_hex(24)))
        check("recovery attempt budget denies valid proof after five failures",not complete(assertion(challenge)))
        with database.SessionLocal() as db:
            check("failed proof budget persisted",rec._row(db)["attempts"]==rec.MAX_ATTEMPTS)
        # Age only the synthetic challenge; never shorten real TTL.
        def expire():
            with database.SessionLocal() as db:
                with db.begin():db.execute(update(rec.recovery).values(expires_at=datetime.utcnow()-timedelta(seconds=1)))
        expire()
        check("recovery rejects expired challenge",not complete(assertion(challenge)))
        new_challenge=begin()
        check("recovery new challenge differs after expiry",new_challenge!=challenge)
        check("recovery rejects prior signed challenge",not complete(assertion(challenge)))
        good=assertion(new_challenge)
        with database.SessionLocal() as db:
            baseline_identity=dict(otp._identity(db));baseline_recovery=dict(rec._row(db))
        # A forced interruption after staging must not consume factors or change identity.
        try:
            with database.SessionLocal() as db:
                with db.begin():
                    assert rec.stage_complete(db,assertion=good,**args)
                    raise RuntimeError("synthetic interruption")
        except RuntimeError:
            pass
        with database.SessionLocal() as db:
            check("recovery interrupted transaction preserves all security state",
                dict(otp._identity(db))==baseline_identity and dict(rec._row(db))==baseline_recovery
                and verify_password(new_password,db.get(models.User,principal_id).hashed_password))
        # A new paired device and unused pairing created after the prior rotation.
        recovery_device=str(uuid.uuid4())
        recovery_mobile=_create_mobile_jwt(principal_id,"ADMIN",principal_id,recovery_device)
        recovery_refresh=_create_mobile_refresh_jwt(principal_id,"ADMIN",principal_id,recovery_device)
        recovery_jti=jwt.decode(recovery_refresh,SECRET_KEY,algorithms=[ALGORITHM])["jti"]
        with database.SessionLocal() as db:
            with db.begin():
                db.add(models.MobilePairedDevice(device_id=recovery_device,user_id=principal_id,employer_id=principal_id,client_public_key_hex="04"+"00"*64,refresh_jti=recovery_jti))
                pair=models.ZKAPairingToken(token=str(uuid.uuid4()),user_id=principal_id,employer_id=principal_id,public_id="SYNTHETIC",master_key=secrets.token_hex(32),role="ADMIN",expires_at=datetime.utcnow()+timedelta(minutes=5))
                db.add(pair);db.flush();recovery_pair=pair.id
        barrier=Barrier(2,timeout=15)
        def race():
            barrier.wait()
            try:return complete(good)
            except (OperationalError,EmailVerificationRefused):return False
        with ThreadPoolExecutor(max_workers=2) as workers:
            first=workers.submit(race);second=workers.submit(race)
            results=[first.result(timeout=30),second.result(timeout=30)]
        check("concurrent recovery commits exactly one winner",sorted(results)==[False,True])
        with database.SessionLocal() as db:
            identity=dict(otp._identity(db));state=dict(rec._row(db));u=db.get(models.User,principal_id)
            check("recovery preserves exact singleton identity",identity["user_id"]==baseline_identity["user_id"] and identity["email"]==baseline_identity["email"] and is_superadmin_user(u))
            check("recovery replaces credential generation and both independent codes",identity["generation"]!=baseline_identity["generation"] and identity["credential_binding"]!=baseline_identity["credential_binding"] and identity["rotation_digest"]!=baseline_identity["rotation_digest"] and state["code_digest"]!=baseline_recovery["code_digest"] and verify_password(recovered_password,u.hashed_password))
            check("recovery consumes challenge and persists signature counter",state["challenge"] is None and state["sign_count"]==1 and state["attempts"]==0)
            check("recovery revokes target device and pending pairing only",db.get(models.MobilePairedDevice,recovery_device).revoked_at is not None and db.get(models.ZKAPairingToken,recovery_pair) is None and db.get(models.MobilePairedDevice,other_device_id).revoked_at is None)
            check("recovery audit unique and transactional",db.query(models.AuditLog).filter_by(user_id=principal_id,action="SUPERADMIN_RECOVERED").count()==1)
        check("consumed recovery code cannot start a new ceremony",refused_begin())
        check("consumed recovery challenge cannot replay",not complete(good))
        isolated_transport=httpx.ASGITransport(app=app,client=("127.0.0.3",12347))
        async with httpx.AsyncClient(transport=isolated_transport,base_url=base) as isolated:
            r=await isolated.get("/api/auth/me",headers={"Authorization":"Bearer "+admin_access})
            check("recovered identity rejects old Desktop access",r.status_code==401)
            r=await isolated.post("/api/auth/refresh",json={"refresh_token":admin_refresh})
            check("recovered identity rejects old Desktop refresh",r.status_code==401)
            r=await isolated.post("/api/mobile/refresh-token",json={"refresh_token":recovery_refresh})
            check("recovered identity rejects old Pocket refresh",r.status_code==401)
            r=await isolated.post("/api/auth/login",data={"username":settings.SUPERADMIN_EMAIL,"password":new_password})
            check("recovery rejects previous password",r.status_code==401)
            r=await isolated.post("/api/auth/login",data={"username":settings.SUPERADMIN_EMAIL,"password":recovered_password})
            check("recovery new password authenticates",r.status_code==200)
            r=await isolated.get("/api/auth/me",headers={"Authorization":"Bearer "+r.json()["access_token"]})
            check("recovered session still exact SuperAdmin",r.status_code==200 and r.json()["is_superadmin"] is True and r.json()["id"]==principal_id)
        check("recovery exposes no public API routes",not any("recovery" in getattr(route,"path","") and "superadmin" in getattr(route,"path","") for route in app.routes))
        # Candidate IAM applies before issuing any additional Pocket credentials.
        from backend.core.key_material import mobile_pairing_key_hex
        from backend.routers.mobile import _resolve_bridge_target
        blocked_device=str(uuid.uuid4())
        blocked_access=_create_mobile_jwt(uid,"DENTISTE",uid,blocked_device)
        blocked_refresh=_create_mobile_refresh_jwt(uid,"DENTISTE",uid,blocked_device)
        blocked_jti=jwt.decode(blocked_refresh,SECRET_KEY,algorithms=[ALGORITHM])["jti"]
        with database.SessionLocal() as db:
            with db.begin():
                db.add(models.MobilePairedDevice(device_id=blocked_device,user_id=uid,employer_id=uid,client_public_key_hex="04"+"00"*64,refresh_jti=blocked_jti))
                blocked_pair=models.ZKAPairingToken(token=str(uuid.uuid4()),user_id=uid,employer_id=uid,public_id="SYNTHETIC",master_key=mobile_pairing_key_hex(),role="DENTISTE",expires_at=datetime.utcnow()+timedelta(minutes=5))
                db.add(blocked_pair);db.flush();blocked_pair_id=blocked_pair.id;blocked_pair_token=blocked_pair.token
        set_state(uid,approval_status="pending")
        with database.SessionLocal() as db:
            try:_resolve_bridge_target(db,db.get(models.User,uid),uid)
            except HTTPException as exc:check("Pocket bridge denies pending owner",exc.status_code==403)
            else:check("Pocket bridge denies pending owner",False)
            try:_decode_mobile_identity("Bearer "+blocked_access,db)
            except HTTPException as exc:check("Pocket access denies pending owner",exc.status_code==401)
            else:check("Pocket access denies pending owner",False)
        boundary_transport=httpx.ASGITransport(app=app,client=("127.0.0.4",12348))
        async with httpx.AsyncClient(transport=boundary_transport,base_url=base) as boundary:
            r=await boundary.post("/api/mobile/refresh-token",json={"refresh_token":blocked_refresh})
            check("Pocket refresh denies pending owner with active device",r.status_code==401)
            r=await boundary.post("/api/mobile/claim-token",json={"token":blocked_pair_token,"client_public_key_hex":"04"+"00"*64})
            check("Pocket claim denies pending owner before ECDH",r.status_code==403)
            with database.SessionLocal() as db:
                check("denied Pocket requests preserve pairing and refresh",db.get(models.ZKAPairingToken,blocked_pair_id).used_at is None and db.get(models.MobilePairedDevice,blocked_device).refresh_jti==blocked_jti)
            # Simulate only the provider network boundary, never the application OAuth guard.
            from unittest.mock import patch
            from backend.routers import auth as auth_router
            state=secrets.token_urlsafe(24)
            async def oauth_case(address,verified):
                def provider(req):
                    if str(req.url)==auth_router._GOOGLE_TOKEN_URL:
                        return httpx.Response(200,json={"access_token":"synthetic-provider-token"})
                    if str(req.url)==auth_router._GOOGLE_USERINFO_URL:
                        return httpx.Response(200,json={"email":address,"verified_email":verified,"name":"Synthetic"})
                    raise AssertionError("unexpected outbound URL")
                provider_client=httpx.AsyncClient(transport=httpx.MockTransport(provider))
                boundary.cookies.set(auth_router._GOOGLE_STATE_COOKIE,state,path="/api/auth/google")
                with patch.object(auth_router.httpx,"AsyncClient",return_value=provider_client):
                    response=await boundary.get("/api/auth/google/callback",params={"state":state,"code":"synthetic"},follow_redirects=False)
                return response
            r=await oauth_case(settings.SUPERADMIN_EMAIL,True)
            check("OAuth verified reserved address cannot mint SuperAdmin JWT",r.status_code in (302,307) and "error=account_inactive" in r.headers["location"] and not any(x.startswith("access_token=") for x in r.headers.get_list("set-cookie")))
            r=await oauth_case(email,True)
            check("OAuth pending owner denied despite verified provider email",r.status_code in (302,307) and "error=account_inactive" in r.headers["location"] and not any(x.startswith("access_token=") for x in r.headers.get_list("set-cookie")))
            set_state(uid,approval_status="approved")
            r=await oauth_case(email,False)
            check("OAuth unverified email denied for approved owner",r.status_code in (302,307) and "error=account_inactive" in r.headers["location"])
            r=await oauth_case(email,True)
            check("OAuth approved verified ordinary owner succeeds",r.status_code in (302,307) and "google=success" in r.headers["location"] and any(x.startswith("access_token=") for x in r.headers.get_list("set-cookie")))
            with patch.dict(os.environ,{"SUPERADMIN_SECRET":"synthetic-demo-secret"}):
                r=await boundary.get("/api/public/demo-requests",headers={"X-Superadmin-Secret":"synthetic-demo-secret"})
            check("legacy shared secret alone cannot read demo requests in LAB",r.status_code==403)

    assert len(rows)==108 and len({r["label"] for r in rows})==108
try:
    asyncio.run(run())
finally:
    mailbox.clear()
    Path(os.environ["DC_EVIDENCE"],"signup-email-otp-auth.json").write_text(json.dumps(rows,indent=2))
