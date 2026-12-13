"""Actual B06 rehearsal, Windows SCM/observer and signed native RPC.

Nominal scenario: real loopback HTTP and separate standard-user backend.
The deterministic revoke-after-issue regression retains P2 TestClient.
Independent controller provisions only synthetic one-use admissions.
No clinical activation, production binding or hardware UV claim.
"""
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from scripts.j5_owner_broker import require
from scripts.lot06_b06_desktop_lab import PRODUCT_REHEARSAL_ROUTE, RP, ORIGIN, decode


def checked(response, status, label):
    require(response.status_code==status, label+"_HTTP_"+str(response.status_code))
    return response.json() if status!=204 else None


def g2_guard():
    from backend.core.runtime_safety import is_explicitly_isolated
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    require(os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true" and
            os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and
            os.getenv("ENVIRONMENT")=="e2e_install_rehearsal" and
            root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) and
            root.name.startswith("dc-b06-product-") and
            os.environ["DATABASE_URL"]==f"sqlite:///{root/'fresh-rehearsal.db'}" and
            os.environ["MEDIA_ROOT"]==str(root/"rehearsal-media") and
            is_explicitly_isolated(os.environ["DATABASE_URL"]),"G2_ISOLATED_SCOPE")
    return root


def g2_sources():
    from io import BytesIO
    from PIL import Image
    result=[]
    for color in ((13,67,121),(201,71,39)):
        out=BytesIO()
        Image.new("RGB",(48,32),color).save(out,format="PNG")
        result.append(out.getvalue())
    return result


def g2_crash(tenant,patient,staff):
    """Real encrypted store writes in an uncommitted transaction; abrupt process exit."""
    root=g2_guard()
    from backend import database
    from backend.services.clinical_asset_service import create_clinical_asset
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes
    from backend.services.clinical_photo_normalization import normalize_clinical_photo
    require(database.engine.dialect.driver=="pysqlcipher","G2_SQLCIPHER")
    db=database.SessionLocal()
    for raw in g2_sources():
        asset=create_clinical_asset(db,employer_id=tenant,patient_id=patient,
                    created_by=staff,asset_type="PHOTO",source_kind="UPLOAD",
                    source_ref="G2_SYNTHETIC_INTERRUPTED",mime_type="image/jpeg")
        stored=store_clinical_asset_bytes(db,employer_id=tenant,patient_id=patient,
                    asset_id=asset.id,content=normalize_clinical_photo(raw),
                    media_root=root/"rehearsal-media")
        require(not stored.deduplicated,"G2_EXPECT_FRESH_BLOB")
    print("B06_G2_UNCOMMITTED_ENCRYPTED_WRITE_PASS",flush=True)
    os._exit(73)  # deliberately omit commit and normal DB/process cleanup


def g2_recovery(session,key,pipe,check,call):
    """Reconcile only through the authorized product upload; never guess ownership.

    Unknown orphans remain encrypted and untouched. No GC, move, delete, or
    automatic attachment. The upload can create historical metadata on retry;
    only physical deduplication and read-only inventory idempotence are claimed.
    """
    root=g2_guard()
    backend=session.backend
    require(backend is not None and backend.lab==root,"G2_REAL_BACKEND")
    from backend import database
    from backend.models_media_core import ClinicalAsset
    from backend.models import Patient
    from backend.services.clinical_photo_normalization import normalize_clinical_photo
    from backend.services.clinical_asset_storage import (
        _storage_key,_read_verified_path,read_clinical_asset_bytes)
    from sqlalchemy import select
    tenant,patient,staff=(session.context[k] for k in ("tenant","patient","staff"))
    raws=g2_sources()
    content=[normalize_clinical_photo(raw) for raw in raws]
    media=root/"rehearsal-media"
    keys=[_storage_key(tenant,hashlib.sha256(data).hexdigest()) for data in content]
    paths=[media.joinpath(*k.split("/")) for k in keys]
    require(len(set(keys))==2 and all(p.is_relative_to(media) for p in paths),"G2_LOCATORS")
    route="/api/patients/"+str(patient)+"/photo"
    def refs():
        with database.SessionLocal() as db:
            return tuple(db.execute(select(ClinicalAsset.id,ClinicalAsset.storage_key).where(
                ClinicalAsset.employer_id==tenant).order_by(ClinicalAsset.id)).all())
    def candidate_count():
        referenced={r[1] for r in refs()}
        return sum(p.is_file() and not p.is_symlink() and k not in referenced
                   for p,k in zip(paths,keys))
    def verified_blobs():
        for data,p in zip(content,paths):
            require(p.is_file() and not p.is_symlink() and p.read_bytes().startswith(b"DCM1"),
                    "G2_ENCRYPTED_BLOB")
            require(_read_verified_path(p,employer_id=tenant,digest=hashlib.sha256(data).hexdigest(),
                                       byte_size=len(data))==data,"G2_AUTHENTICATED_BLOB")
        return tuple(hashlib.sha256(p.read_bytes()).hexdigest() for p in paths)
    initial=refs()
    require(not any(p.exists() for p in paths),"G2_INITIAL_ABSENT")
    native_before=call("status")
    backend.stop()
    database.engine.dispose()
    command=[sys.executable,"-B","-c",
             "import sys; from scripts.ci_lot06_b06_product import g2_crash; g2_crash(*map(int,sys.argv[1:]))",
             str(tenant),str(patient),str(staff)]
    crashed=subprocess.run(command,timeout=60)
    check("G2_ABRUPT_EXIT",crashed.returncode==73)
    check("G2_SQL_ROLLBACK",refs()==initial)
    ciphertext=verified_blobs()
    check("G2_ORPHANS_RETAINED",candidate_count()==2)
    check("G2_INVENTORY_REPEATABLE",candidate_count()==2 and verified_blobs()==ciphertext)
    database.engine.dispose()
    backend.bind(session.context,key,pipe)
    check("G2_NO_FALSE_PHOTO",session.owner.get(route).status_code==404)
    def upload(client):
        return client.post(route,files={"file":("synthetic.png",raws[0],"image/png")})
    check("G2_OTHER_TENANT_DENIED",upload(session.other).status_code==403)
    check("G2_DENIAL_INVARIANT",refs()==initial and verified_blobs()==ciphertext)
    response=upload(session.owner)
    created=checked(response,200,"G2_PRODUCT_REIMPORT")
    check("G2_EXISTING_CIPHERTEXT_REUSED",verified_blobs()==ciphertext)
    check("G2_ONLY_AUTHORIZED_REFERENCE",candidate_count()==1 and
          sum(r[1]==keys[0] for r in refs())==1 and all(r[1]!=keys[1] for r in refs()))
    with database.SessionLocal() as db:
        row=db.get(ClinicalAsset,created["asset_id"])
        require(row is not None and row.patient_id==patient and row.employer_id==tenant,
                "G2_BOUND_ASSET_SCOPE")
        check("G2_PLAINTEXT_VERIFIED",read_clinical_asset_bytes(db,employer_id=tenant,
              patient_id=patient,asset_id=row.id,media_root=media)==content[0])
        check("G2_PHOTO_LINK_PERSISTED",bool(db.get(Patient,patient).photo_url))
    photo=session.owner.get(route)
    check("G2_PRODUCT_READ",photo.status_code==200 and photo.headers.get("content-type")=="image/jpeg"
          and len(photo.content)>0)
    check("G2_OTHER_TENANT_READ_DENIED",session.other.get(route).status_code==403)
    after=refs()
    database.engine.dispose()
    backend.bind(session.context,key,pipe)
    check("G2_RESTART_PERSISTENCE",refs()==after and session.owner.get(route).content==photo.content)
    check("G2_UNKNOWN_ORPHAN_PRESERVED",candidate_count()==1 and verified_blobs()==ciphertext)
    check("G2_NATIVE_INVARIANT",call("status")==native_before)
    database.engine.dispose()
    print("B06_G2_PRODUCT_REIMPORT_PASS unknown_orphan_retained=true destructive_actions=false",flush=True)


class ProductSession:
    def __init__(self, app, owner, other, context, refresh, token, backend=None):
        self.app=app
        self.owner=owner
        self.other=other
        self.context=context
        self.refresh=refresh
        self.token=token
        self.backend=backend

    def exercise(self,call,reject,key,check,fixture,revoke,pipe,*,recovery=None,observation=None):
        from backend.routers.imaging_acquisition_b06 import R9Binding
        from backend.services import imaging_acquisition_denial_proof_v15 as boundary
        from scripts.ci_j5_02c_recovery_lab import assertion
        ctx=boundary.Context(**self.context)
        path=PRODUCT_REHEARSAL_ROUTE
        challenge=path+"/challenge?patient_id="+str(ctx.patient)
        import win32security
        from cryptography.exceptions import InvalidSignature
        from backend.services.imaging_acquisition_native_client_v15 import NativeAuthority,verify_response
        native=NativeAuthority(pipe,key)
        def invoke(fn,*args):
            win32security.ImpersonateLoggedOnUser(self.token)
            try:return fn(*args)
            finally:win32security.RevertToSelf()
        class Remote:
            def challenge(self):
                return invoke(native.challenge)
            def issue_desktop(self,patient_id,credential):
                result=invoke(native.issue_desktop,patient_id,credential)
                if revoke is not None:
                    ack=call("revoke",envelope=revoke())
                    check("PRODUCT_REVOCATION_ACK",ack["revoked"] is True and ack["anchor_seq"]==2)
                return result
            def consume(self,payload,signature):
                return invoke(native.consume,payload,signature)

        def inert(response,status):
            body=checked(response,status,"PRODUCT_DENIAL")
            return body=={"status":"DEV_DENIAL" if status==403 else "B06_AUTHORITY_UNAVAILABLE",
                          "server_confirmed":False,"clinical_enabled":False}

        check("PRODUCT_NO_BINDING_503",inert(self.owner.get(challenge),503))
        if self.backend is not None:
            require(revoke is None,"PRODUCT_SPLIT_NOMINAL_ONLY")
            self.backend.bind(self.context,key,pipe)
            check("PRODUCT_SEPARATE_BACKEND_SID",self.backend.verified)
        else:
            self.app.state.b06_denial_authority=R9Binding(ctx,key,Remote())
        try:
            check("PRODUCT_RAW_ISSUE_DENIED",reject("issue",context=self.context))
            check("PRODUCT_UNSIGNED_CHALLENGE_DENIED",reject("challenge"))
            check("PRODUCT_UNSIGNED_CONSUME_DENIED",reject("consume",payload="",signature=""))
            if observation is None:
                check("PRODUCT_OBSERVATION_PROFILE_DENIED",reject("product_exchange",operation="observe_synthetic",
                      payload={"capture":"0"*32,"sha256":"0"*64}))
            # Independently verify a real signed service reply; changing the
            # result or request nonce must invalidate it before use.
            envelope=call("product_exchange",operation="challenge",payload={})
            frame=envelope["request"]
            check("PRODUCT_SIGNED_RPC",verify_response(frame,envelope,key)["rp_id"]==RP)
            for label,req,reply in (
                ("PRODUCT_RPC_FORGERY_DENIED",frame,{**envelope,"result":{"accepted":True}}),
                ("PRODUCT_RPC_REPLAY_DENIED",{**frame,"request_id":secrets.token_hex(16)},envelope),
            ):
                try:verify_response(req,reply,key)
                except (ValueError,InvalidSignature):check(label,True)
                else:raise RuntimeError(label)
            check("PRODUCT_CROSS_TENANT",self.other.get(challenge).status_code==403)
            check("PRODUCT_CALLER_CONTEXT_DENIED",self.owner.post(path,json={
                "patient_id":ctx.patient,"credential":{},"tenant":ctx.tenant}).status_code==422)
            q=checked(self.owner.get(challenge),200,"PRODUCT_CHALLENGE")
            check("PRODUCT_CHALLENGE",q["rp_id"]==RP)
            ch=decode(q["challenge"])
            def post(proof):
                return self.owner.post(path,json={"patient_id":ctx.patient,"credential":proof})
            bad=assertion(fixture,ch,origin="https://wrong.invalid",rp=RP,flags=5,count=1)
            check("PRODUCT_WRONG_ORIGIN",inert(post(bad),503))
            bad=assertion(fixture,ch,origin=ORIGIN,rp=RP,flags=1,count=1)
            check("PRODUCT_NO_UV",inert(post(bad),503))
            check("PRODUCT_NO_FALSE_AUDIT",call("status")["audit_count"]==0)
            proof=assertion(fixture,ch,origin=ORIGIN,rp=RP,flags=5,count=1)
            check("PRODUCT_NATIVE_DENIAL",inert(post(proof),503 if revoke else 403))
            state=call("status")
            check("PRODUCT_DURABLE_STATE",state["audit_count"]==1 and
                  state["consumed"]==(0 if revoke else 1) and state["anchor_seq"]==2 and
                  state["anchor_consistent"] is True and state["revoked"] is bool(revoke))
            check("PRODUCT_REPLAY_503",inert(post(proof),503))
            check("PRODUCT_CHALLENGE_TERMINAL",inert(self.owner.get(challenge),503))
            if recovery is not None:
                recovery(proof,post,inert,challenge)
                g2_recovery(self,key,pipe,check,call)
            if observation is not None:
                require(revoke is None and self.backend is not None,"OBSERVATION_PRODUCT_SCOPE")
                observation()
            # Retain the exact old access token to demonstrate actual logout invalidation.
            token=self.owner.cookies.get("access_token")
            station=self.owner.cookies.get("dc_workstation")
            require(bool(token) and bool(station),"PRODUCT_SESSION_COOKIES")
            checked(self.owner.post("/api/auth/logout",json={"refresh_token":self.refresh}),204,"PRODUCT_LOGOUT")
            self.owner.cookies.clear()
            self.owner.cookies.set("dc_workstation",station)
            check("PRODUCT_IAM_REVOKED",self.owner.get(challenge,headers={
                "Authorization":"Bearer "+token}).status_code==401)
            check("PRODUCT_NO_CLINICAL",call("status")["clinical_enabled"] is False)
            print("B06_PRODUCT_REHEARSAL_PASS software_uv_only=true controller_process_shared="+
                  str(self.backend is None).lower(),flush=True)
        finally:
            if self.backend is None:
                del self.app.state.b06_denial_authority


@contextmanager
def product_session(runner,token,admin,*,split=False,credentials=None):
    require(os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true" and
            os.getenv("RUNNER_ENVIRONMENT")=="github-hosted","PRODUCT_HOSTED_WINDOWS_ONLY")
    with tempfile.TemporaryDirectory(prefix="dc-b06-product-",dir=runner) as tmp, ExitStack() as stack:
        lab=Path(tmp).resolve(strict=True)
        require(lab.parent==runner,"PRODUCT_FRESH_ROOT")
        for directory in ("home","appdata","localappdata","rehearsal-media"):
            (lab/directory).mkdir()
        os.environ.update({
            "DC_LAB_ROOT":str(lab),"HOME":str(lab/"home"),
            "USERPROFILE":str(lab/"home"),"APPDATA":str(lab/"appdata"),
            "LOCALAPPDATA":str(lab/"localappdata"),
            "ENVIRONMENT":"e2e_install_rehearsal","ALLOWED_ORIGINS":"http://127.0.0.1",
            "DATABASE_URL":f"sqlite:///{lab/'fresh-rehearsal.db'}",
            "MEDIA_ROOT":str(lab/"rehearsal-media"),"DC_SYNTH_PASSWORD":secrets.token_urlsafe(24),
            "SECRET_KEY":secrets.token_hex(32),"CABINET_MASTER_KEY_HEX":secrets.token_hex(32),
            "SQLCIPHER_KEY_HEX":secrets.token_hex(32),"MOBILE_PAIRING_KEY_HEX":secrets.token_hex(32),
            "DIGITALCROWN_ISOLATED_RUNTIME":"true","TELEMETRY_ENABLED":"false",
            "GOOGLE_CLIENT_ID":"","GOOGLE_CLIENT_SECRET":"","SMTP_HOST":"",
            "PATIENT_COMPANION_RELAY_URL":"","PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET":"",
        })
        from backend.core.runtime_safety import database_target_fingerprint
        os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(os.environ["DATABASE_URL"])
        require(not (lab/"fresh-rehearsal.db").exists(),"PRODUCT_NONFRESH")
        subprocess.run([sys.executable,"-B","-m","backend.scripts.ci_fresh_backend_rehearsal"],check=True,timeout=180)
        subprocess.run([sys.executable,"-B","-m","backend.scripts.ci_desktop_integration","seed"],check=True,timeout=120)
        from backend.config import settings
        from jose import jwt
        app=None
        backend=None
        if split:
            from scripts.ci_lot06_b06_product_backend import ProcessBackend
            import httpx
            backend=stack.enter_context(ProcessBackend(runner,lab,token,admin,credentials))
            owner=stack.enter_context(httpx.Client(base_url=backend.url,trust_env=False,timeout=30,
                                                   headers={"Connection":"close"}))
            other=stack.enter_context(httpx.Client(base_url=backend.url,trust_env=False,timeout=30,
                                                   headers={"Connection":"close"}))
        else:
            from backend.main import app
            from backend import database
            from backend.routers.imaging_acquisition_b06 import development_allowed
            from fastapi.testclient import TestClient
            require(development_allowed() and settings.ENVIRONMENT=="e2e_install_rehearsal" and
                    database.engine.dialect.driver=="pysqlcipher","PRODUCT_RUNTIME")
            stack.callback(database.engine.dispose)
            owner=stack.enter_context(TestClient(app,base_url="http://127.0.0.1"))
            other=TestClient(app,base_url="http://127.0.0.1")
            stack.callback(other.close)
        checked(owner.get("/health"),200,"PRODUCT_HEALTH")
        password=os.environ["DC_SYNTH_PASSWORD"]
        def enroll(client,email):
            auth=checked(client.post("/api/auth/login",data={"username":email,"password":password}),200,"PRODUCT_LOGIN")
            checked(client.get("/api/workstation/state"),200,"PRODUCT_WORKSTATION")
            pin=str(secrets.randbelow(900000)+100000)
            checked(client.post("/api/workstation/owner-pin",json={"accountPassword":password,"newPin":pin}),200,"PRODUCT_PIN")
            mode=checked(client.post("/api/workstation/mode",json={"mode":"cabinet","ownerPin":pin}),200,"PRODUCT_MODE")
            station=checked(client.get("/api/workstation/bootstrap"),200,"PRODUCT_BOOTSTRAP")
            require(mode["defaultExperience"]==station["defaultExperience"]=="cabinet" and
                    station["enrollmentRequired"] is False,"PRODUCT_CABINET")
            return auth,station
        auth,station=enroll(owner,"ci-owner@example.com")
        enroll(other,"ci-other@example.com")
        me=checked(owner.get("/api/auth/me"),200,"PRODUCT_ME")
        p=owner.post("/api/patients/",json={"nom":"CI-SYNTHETIC","prenom":"Fixture",
                                           "date_naissance":"2000-01-01","sexe":"F"})
        require(p.status_code in (200,201),"PRODUCT_CREATE_PATIENT_HTTP_"+str(p.status_code))
        patient=p.json()
        require(patient["employer_id"]==me["id"],"PRODUCT_PATIENT_TENANT")
        payload=jwt.decode(auth["access_token"],settings.SECRET_KEY,algorithms=[settings.ALGORITHM])
        jti=payload["jti"]
        require(isinstance(jti,str) and bool(jti),"PRODUCT_REAL_JTI")
        ctx={"tenant":patient["employer_id"],"staff":me["id"],"patient":patient["id"],
             "station":str(station["workstationId"]),
             "session_hash":hashlib.sha256(b"DC/B06/IAM/ACCESS-JTI/v1\x00"+jti.encode("utf-8")).hexdigest(),
             "nonce":secrets.token_hex(32),"route":PRODUCT_REHEARSAL_ROUTE}
        yield ProductSession(app,owner,other,ctx,auth["refresh_token"],token,backend)
