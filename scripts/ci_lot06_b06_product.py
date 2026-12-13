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

 
def synthetic_observation_media(session, key, receipt, capture, content, previous, checkpoint, call, check, pipe, *, outage):
    """J4b2: real Windows Desktop review/transfer; controller supplies negative probes and verifies DB.
 
    This is not a new API, native permission, or replacement for the Desktop review.
    No clinical runtime path imports this harness.
    """
    from cryptography.exceptions import InvalidSignature
    from jose import jwt
    from sqlalchemy import text
    from backend import database, models
    from backend.config import settings
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_ingestion import validate_clinical_import_payload
    from backend.services.clinical_asset_service import create_clinical_asset
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes, read_clinical_asset_bytes
    from backend.services import imaging_acquisition_denial_proof_v15 as boundary
    from scripts.lot06_b06_native_rpc import observation_bytes, observation_digest
 
    root=g2_guard()
    require(session.backend is not None and session.backend.lab==root and
            database.engine.dialect.driver=="pysqlcipher","OBS_MEDIA_SCOPE")
    tenant,patient,staff=(session.context[k] for k in ("tenant","patient","staff"))
    source="B06_SYNTHETIC_OBSERVATION:"+capture["capture"]
    media=root/"rehearsal-media"
    action="B06_SYNTHETIC_OBSERVATION_STORED"
    anchor=boundary.next_anchor(previous,3,observation_digest(capture),1)
    proof_raw=bytes.fromhex(receipt["payload"])
    proof_sig=bytes.fromhex(receipt["signature"])
    proof_digest=hashlib.sha256(proof_raw+proof_sig).hexdigest()
    provenance={"synthetic_only":True,"capture":capture["capture"],
                "native_observation_sha256":proof_digest,"native_anchor":anchor}
    def live_context():
        me=checked(session.owner.get("/api/auth/me"),200,"OBS_MEDIA_ME")
        station=checked(session.owner.get("/api/workstation/bootstrap"),200,"OBS_MEDIA_STATION")
        record=checked(session.owner.get("/api/patients/"+str(patient)),200,"OBS_MEDIA_PATIENT")
        token=session.owner.cookies.get("access_token")
        claims=jwt.decode(token,settings.SECRET_KEY,algorithms=[settings.ALGORITHM])
        current={**session.context,"staff":me["id"],"tenant":record["employer_id"],
                 "patient":record["id"],"station":str(station["workstationId"]),
                 "session_hash":hashlib.sha256(b"DC/B06/IAM/ACCESS-JTI/v1\x00"+claims["jti"].encode()).hexdigest()}
        require(station["defaultExperience"]=="cabinet" and station["enrollmentRequired"] is False and
                current==session.context,"OBS_MEDIA_LIVE_BINDING")
        return current
    def authorize(evidence, data, expected):
        if type(evidence) is not dict or set(evidence)!={"payload","signature"}:
            raise ValueError("OBS_MEDIA_EVIDENCE")
        raw=bytes.fromhex(evidence["payload"]);sig=bytes.fromhex(evidence["signature"])
        key.verify(sig,raw)
        if (raw!=observation_bytes(capture,previous,anchor) or capture["context"]!=expected or
                expected!=live_context() or len(data)!=capture["byte_size"] or
                hashlib.sha256(data).hexdigest()!=capture["sha256"]):
            raise ValueError("OBS_MEDIA_BINDING")
        state=call("status")
        if (checkpoint()!={"seq":3,"anchor":anchor} or state["anchor_seq"]!=3 or
                state["anchor_consistent"] is not True or state["revoked"] is not False or
                state["clinical_enabled"] is not False or state["consumed"]!=1):
            raise ValueError("OBS_MEDIA_NATIVE_NOT_ACTIVE")
        if validate_clinical_import_payload(data,claimed_mime_type="image/png",
                                             original_filename="synthetic.png").content!=data:
            raise ValueError("OBS_MEDIA_BYTES")
    def find(db):
        return db.query(ClinicalAsset).filter_by(employer_id=tenant,patient_id=patient,
                  created_by=staff,source_kind="IMPORT",asset_type="RADIOGRAPH",source_ref=source,
                  parent_asset_id=None).one_or_none()
    def count_audit(db):
        return db.execute(text("SELECT count(*) FROM audit_logs WHERE action=:a AND employer_id=:t AND user_id=:u"),
                          {"a":action,"t":tenant,"u":staff}).scalar_one()
    def snapshot():
        with database.SessionLocal() as db:
            return (tuple(db.query(ClinicalAsset.id,ClinicalAsset.sha256,ClinicalAsset.storage_key)
                         .order_by(ClinicalAsset.id).all()),count_audit(db))
    def verify(db,row):
        require(row is not None and row.provenance_json==provenance and row.sha256==capture["sha256"] and
                row.byte_size==len(content) and read_clinical_asset_bytes(db,employer_id=tenant,
                patient_id=patient,asset_id=row.id,media_root=media)==content,"OBS_MEDIA_READBACK")
        n=db.execute(text("SELECT count(*) FROM audit_logs WHERE action=:a AND employer_id=:t AND user_id=:u "
                          "AND resource_type='ClinicalAsset' AND resource_id=:i"),
                     {"a":action,"t":tenant,"u":staff,"i":str(row.id)}).scalar_one()
        require(n==1,"OBS_MEDIA_AUDIT")
        return row.id
    def transfer(evidence, data, expected, *, fail=False):
        authorize(evidence,data,expected)
        with database.SessionLocal() as db:
            row=find(db)
            if row is None:
                row=create_clinical_asset(db,employer_id=tenant,patient_id=patient,
                    created_by=staff,asset_type="RADIOGRAPH",source_kind="IMPORT",source_ref=source,
                    original_filename="synthetic.png",mime_type="image/png",provenance_json=provenance)
                store_clinical_asset_bytes(db,employer_id=tenant,patient_id=patient,
                                          asset_id=row.id,content=data,media_root=media)
                db.add(models.AuditLog(employer_id=tenant,user_id=staff,action=action,
                    resource_type="ClinicalAsset",resource_id=str(row.id),severity="INFO",
                    details="Synthetic observation rehearsal only"))
                db.flush()
                verify(db,row)
                if fail:
                    db.rollback()
                    raise ValueError("OBS_MEDIA_TEST_ROLLBACK")
                db.commit()
            else:
                verify(db,row)
        with database.SessionLocal() as db:
            return verify(db,find(db))
    initial=snapshot()
    require(initial[1]==0,"OBS_MEDIA_FRESH_AUDIT")
    check("OBS_MEDIA_REAL_SESSION",live_context()==session.context)
    for label,evidence,data,context in (
        ("ABSENT",None,content,session.context),
        ("FORGED",{**receipt,"signature":"00"*64},content,session.context),
        ("BYTES",receipt,content[:-1]+bytes([content[-1]^1]),session.context),
        ("CONTEXT",receipt,content,{**session.context,"patient":patient+1}),
    ):
        try:transfer(evidence,data,context)
        except (ValueError,InvalidSignature):check("OBS_MEDIA_"+label+"_DENIED",snapshot()==initial)
        else:raise RuntimeError("OBS_MEDIA_NEGATIVE_ACCEPTED")
    try:transfer(receipt,content,session.context,fail=True)
    except ValueError as exc:check("OBS_MEDIA_ROLLBACK",str(exc)=="OBS_MEDIA_TEST_ROLLBACK" and snapshot()==initial)
    else:raise RuntimeError("OBS_MEDIA_ROLLBACK_MISSING")
    # Positive commit is exclusively triggered by the existing Desktop UI.
    route="/api/imaging/acquisition/synthetic-review/"+str(patient)
    session.backend.review_capture={k:capture[k] for k in ("capture","sha256")}
    session.backend.bind(session.context,key,pipe)
    import httpx
    with httpx.Client(base_url=session.backend.url,trust_env=False,timeout=30) as anon:
        check("DESKTOP_TRANSFER_ANON_DENIED",anon.get(route).status_code==401)
    check("DESKTOP_TRANSFER_TENANT_DENIED",session.other.post(route+"/transfer",json=session.backend.review_capture).status_code==403)
    check("DESKTOP_TRANSFER_EARLY_DENIED",session.owner.post(route+"/transfer",json=session.backend.review_capture).status_code==409 and snapshot()==initial)
    page=session.browser_page
    page.reload(wait_until="domcontentloaded",timeout=45000)
    panel=page.locator("[data-b06-review]")
    panel.wait_for(timeout=45000)
    image=panel.get_by_role("img",name="Capture de test non attribuée")
    image.wait_for(timeout=30000)
    page.wait_for_function("()=>{const e=document.querySelector('[data-b06-review] img');return e&&e.complete&&e.naturalWidth>0;}")
    record=checked(session.owner.get("/api/patients/"+str(patient)),200,"DESKTOP_REVIEW_PATIENT")
    dossier=panel.get_by_label("Numéro de dossier")
    dob=panel.get_by_label("Date de naissance (JJ/MM/AAAA)")
    confirm=panel.get_by_role("button",name="Confirmer la revue synthétique")
    dossier.fill("WRONG")
    dob.press_sequentially("01012000")
    panel.get_by_role("checkbox").check()
    check("DESKTOP_REVIEW_WRONG_ID_DISABLED",confirm.is_disabled())
    dossier.fill(record["numero_dossier"])
    panel.get_by_role("checkbox").uncheck()
    check("DESKTOP_REVIEW_NO_CONSENT_DISABLED",confirm.is_disabled())
    panel.get_by_role("checkbox").check()
    require(confirm.is_enabled(),"DESKTOP_REVIEW_CONFIRM_READY")
    with page.expect_response(lambda response:response.url==session.backend.url+route and response.request.method=="POST") as response:
        confirm.click()
    reviewed=response.value.json()
    check("DESKTOP_NATIVE_REVIEW",response.value.status==200 and reviewed["status"]=="SYNTHETIC_REVIEWED" and
          reviewed["capture"]==capture["capture"] and reviewed["sha256"]==capture["sha256"] and
          reviewed["clinical_enabled"] is False and reviewed["server_confirmed"] is False and snapshot()==initial)
    check("DESKTOP_TRANSFER_WRONG_HASH_DENIED",session.owner.post(route+"/transfer",json={
        "capture":capture["capture"],"sha256":"0"*64}).status_code==409 and snapshot()==initial)
    button=panel.get_by_role("button",name="Stocker dans Media Core (test)")
    button.wait_for(timeout=15000)
    def refused_transfer():
        with page.expect_response(lambda response:response.url==session.backend.url+route+"/transfer" and
                response.request.method=="POST",timeout=30000) as refused:
            button.click()
        check("DESKTOP_NATIVE_OUTAGE_503",refused.value.status==503 and snapshot()==initial)
        panel.get_by_role("alert").filter(has_text="Stockage synthétique non confirmé").wait_for(timeout=15000)
        check("DESKTOP_NATIVE_OUTAGE_NO_RECEIPT",panel.locator("[data-b06-transfer-receipt]").count()==0)
    outage(refused_transfer)
    with page.expect_response(lambda response:response.url==session.backend.url+route+"/transfer" and response.request.method=="POST") as response:
        button.click()
    result=response.value.json()
    check("DESKTOP_NATIVE_TRANSFER_HTTP",response.value.status==200 and result["status"]=="SYNTHETIC_MEDIA_STORED" and
          result["capture"]==capture["capture"] and result["sha256"]==capture["sha256"] and
          result["clinical_enabled"] is False and result["server_confirmed"] is False)
    panel.locator("[data-b06-transfer-receipt]").wait_for(timeout=15000)
    asset=result["asset_id"]
    with database.SessionLocal() as db:check("DESKTOP_NATIVE_TRANSFER_READBACK",verify(db,find(db))==asset)
    terminal=snapshot()
    check("OBS_MEDIA_SINGLE_ASSET",len(terminal[0])==len(initial[0])+1 and terminal[1]==1)
    check("OBS_MEDIA_SERIAL_RETRY",checked(session.owner.post(route+"/transfer",json=session.backend.review_capture),200,"DESKTOP_RETRY")==result and snapshot()==terminal)
    database.engine.dispose()
    session.backend.bind(session.context,key,pipe)
    check("OBS_MEDIA_RESTART",checked(session.owner.post(route+"/transfer",json=session.backend.review_capture),200,"DESKTOP_RESTART")==result and snapshot()==terminal)
    with database.SessionLocal() as db:
        row=find(db)
        path=media.joinpath(*row.storage_key.split("/"))
        check("OBS_MEDIA_ENCRYPTED",path.is_relative_to(media) and path.read_bytes().startswith(b"DCM1"))
        try:read_clinical_asset_bytes(db,employer_id=tenant+1,patient_id=patient,asset_id=asset,media_root=media)
        except Exception:check("OBS_MEDIA_CROSS_TENANT_DENIED",True)
        else:raise RuntimeError("OBS_MEDIA_CROSS_TENANT_ACCEPTED")
    def after_revocation():
        try:transfer(receipt,content,session.context)
        except ValueError as exc:
            check("OBS_MEDIA_REVOKED_DENIED",str(exc)=="OBS_MEDIA_NATIVE_NOT_ACTIVE" and snapshot()==terminal)
        else:raise RuntimeError("OBS_MEDIA_REVOKED_ACCEPTED")
        check("DESKTOP_NATIVE_REVOKED_DENIED",session.owner.post(route+"/transfer",json=session.backend.review_capture).status_code==503 and snapshot()==terminal)
        database.engine.dispose()
        print("B06_NATIVE_DESKTOP_TRANSFER_FUE_PASS clinical=false server_confirmed=false software_uv_only=true",flush=True)
    return after_revocation
 
 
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
def product_session(runner,token,admin,*,split=False,credentials=None,desktop=False):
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
        require(not desktop or split,"PRODUCT_DESKTOP_SPLIT_REQUIRED")
        if split:
            from scripts.ci_lot06_b06_product_backend import ProcessBackend
            import httpx
            backend=stack.enter_context(ProcessBackend(runner,lab,token,admin,credentials,desktop=desktop))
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
        browser_context=None
        page=None
        if desktop:
            from playwright.sync_api import sync_playwright
            from urllib.parse import urlsplit
            require(backend.url=="http://127.0.0.1:8008","PRODUCT_DESKTOP_ORIGIN")
            driver=stack.enter_context(sync_playwright())
            executable=Path(driver.chromium.executable_path).resolve(strict=True)
            browser_root=Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).resolve(strict=True)
            require(executable.is_file() and executable.is_relative_to(browser_root),"PRODUCT_DESKTOP_PINNED_CHROMIUM")
            browser=driver.chromium.launch(executable_path=str(executable),headless=True,args=["--disable-background-networking","--disable-sync",
                "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            stack.callback(browser.close)
            browser_context=browser.new_context(viewport={"width":1440,"height":900},service_workers="block")
            stack.callback(browser_context.close)
            browser_context.route("**/*",lambda route:route.continue_() if urlsplit(route.request.url).scheme in ("blob","data") or
                route.request.url.startswith(backend.url+"/") else route.abort())
            page=browser_context.new_page()
            page.goto(backend.url+"/login",wait_until="domcontentloaded",timeout=45000)
            page.locator("input[type=email]").fill("ci-owner@example.com")
            page.locator("input[type=password]").fill(password)
            with page.expect_response(lambda r:r.url==backend.url+"/api/auth/login" and r.request.method=="POST",timeout=45000) as login:
                page.locator("button[type=submit]").first.click()
            login_response=login.value
            require(login_response.status==200,"PRODUCT_DESKTOP_LOGIN")
            auth=login_response.json()
            def browser_api(method,path,data=None):
                r=browser_context.request.fetch(backend.url+path,method=method,data=data,timeout=30000)
                require(r.status==200,"PRODUCT_DESKTOP_WORKSTATION_HTTP_"+str(r.status))
                return r.json()
            browser_api("GET","/api/workstation/state")
            pin=str(secrets.randbelow(900000)+100000)
            browser_api("POST","/api/workstation/owner-pin",{"accountPassword":password,"newPin":pin})
            mode=browser_api("POST","/api/workstation/mode",{"mode":"cabinet","ownerPin":pin})
            station=browser_api("GET","/api/workstation/bootstrap")
            require(mode["defaultExperience"]==station["defaultExperience"]=="cabinet" and
                    station["enrollmentRequired"] is False,"PRODUCT_DESKTOP_CABINET")
            cookies={c["name"]:c["value"] for c in browser_context.cookies(backend.url)}
            require(cookies.get("access_token")==auth["access_token"] and cookies.get("dc_workstation"),"PRODUCT_DESKTOP_COOKIES")
            # Copy only the browser-issued synthetic cookies to the controller memory jar; never inject browser auth.
            for name,value in cookies.items():owner.cookies.set(name,value,domain="127.0.0.1",path="/")
            print("B06_NATIVE_DESKTOP_REAL_LOGIN_CABINET_PASS",flush=True)
        else:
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
        session=ProductSession(app,owner,other,ctx,auth["refresh_token"],token,backend)
        if desktop:
            with page.expect_response(lambda r:r.url==backend.url+"/api/patients/"+str(patient["id"]) and
                    r.request.method=="GET" and r.status==200,timeout=45000) as patient_response:
                page.goto(backend.url+"/patients/"+str(patient["id"])+"?tab=radiology",wait_until="domcontentloaded",timeout=45000)
            require(patient_response.value.json()["id"]==patient["id"],"PRODUCT_DESKTOP_PATIENT_HTTP")
            heading=page.get_by_role("heading",name=patient["nom"].upper()+" "+patient["prenom"],exact=True)
            heading.wait_for(timeout=45000)
            print("B06_NATIVE_DESKTOP_PATIENT_RENDER_PASS",flush=True)
            def browser_binding():
                # Browser must keep its own original login and workstation cookie across native service/backend restart.
                cookies={c["name"]:c["value"] for c in browser_context.cookies(backend.url)}
                require(cookies.get("access_token")==auth["access_token"] and
                        cookies.get("dc_workstation")==owner.cookies.get("dc_workstation"),"PRODUCT_DESKTOP_SESSION_DRIFT")
                actual=browser_context.request.get(backend.url+"/api/auth/me",timeout=30000)
                active=browser_context.request.get(backend.url+"/api/workstation/bootstrap",timeout=30000)
                require(heading.is_visible() and actual.status==active.status==200 and actual.json()["id"]==ctx["staff"] and
                        str(active.json()["workstationId"])==ctx["station"] and active.json()["defaultExperience"]=="cabinet",
                        "PRODUCT_DESKTOP_LIVE_BINDING")
                return True
            session.browser_binding=browser_binding
            session.browser_page=page
            require(browser_binding(),"PRODUCT_DESKTOP_INITIAL_BINDING")
        yield session
