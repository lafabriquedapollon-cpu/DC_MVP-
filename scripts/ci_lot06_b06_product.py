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


class ProductSession:
    def __init__(self, app, owner, other, context, refresh, token, backend=None):
        self.app=app
        self.owner=owner
        self.other=other
        self.context=context
        self.refresh=refresh
        self.token=token
        self.backend=backend

    def exercise(self,call,reject,key,check,fixture,revoke,pipe,*,recovery=None):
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
