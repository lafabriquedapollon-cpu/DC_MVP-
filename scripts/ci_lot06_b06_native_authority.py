"""Native hosted Windows CI fixture, using the existing J5 SCM utilities."""
import dataclasses
from contextlib import ExitStack
import hashlib
import json
import os
import pathlib
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import win32api
import win32con
import win32file
import win32net
import win32security
import win32service
import pywintypes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey,Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from scripts.ci_j5_04c_native_broker import sc,acl,account,request,SC
from scripts.j5_owner_broker import require,user_sid,sid_text
from scripts.lot06_b06_native_authority import NAME,MODE,FIXTURE_CONTEXT,load_boundary
from scripts.lot06_b06_anchor_lab import NAME as ANCHOR_NAME,MODE as ANCHOR_MODE,CHECKPOINT_DOMAIN


def stopped(name=NAME):
    manager=win32service.OpenSCManager(None,None,win32service.SC_MANAGER_CONNECT)
    try:
        service=win32service.OpenService(manager,name,win32service.SERVICE_QUERY_STATUS)
        try:
            for _ in range(100):
                if win32service.QueryServiceStatus(service)[1]==win32service.SERVICE_STOPPED:
                    return
                time.sleep(.2)
            raise RuntimeError("SERVICE_STOP_TIMEOUT")
        finally:win32service.CloseServiceHandle(service)
    finally:win32service.CloseServiceHandle(manager)



def desktop_http_checks(call,reject,b,key,check,f,root,state,context,revoke=None):
    from scripts.ci_j5_02c_recovery_lab import assertion
    from scripts.lot06_b06_desktop_lab import decode,RP,ORIGIN
    from scripts.lot06_b06_http_lab import loopback
    snapshot=root/"before-consumption.db"
    class Remote:
        signed=None
        def challenge(self):
            return call("challenge")
        def issue_desktop(self,patient_id,credential):
            self.signed=call("issue_desktop",patient_id=patient_id,credential=credential)
            shutil.copyfile(state/"audit.db",snapshot)
            shutil.copyfile(root/"anchor-state"/"anchor.db",root/"before-consumption-anchor.db")
            if revoke is not None:
                ack=call("revoke",envelope=revoke())
                check("REVOCATION_ACK_ANCHORED",ack["revoked"] is True and ack["anchor_seq"]==2)
            return self.signed
        def consume(self,payload,signature):
            return call("consume",payload=payload.hex(),signature=signature.hex())["accepted"]
    ctx=b.Context(**context)
    check("HTTP_RAW_ISSUE_DENIED",reject("issue",context=context))
    remote=Remote()
    with loopback(boundary=b,expected=ctx,key=key,authority=remote) as client:
        q=client.get("/lab/denial/challenge")
        check("HTTP_CHALLENGE",q.status_code==200 and q.json()["rp_id"]==RP)
        ch=decode(q.json()["challenge"])
        def signed(**kw):
            return assertion(f,ch,origin=kw.pop("origin",ORIGIN),rp=kw.pop("rp",RP),
                             flags=kw.pop("flags",5),count=1,**kw)
        def post(proof,patient=ctx.patient):
            r=client.post("/lab/denial",json={"patient_id":patient,"credential":proof})
            require(r.json()["server_confirmed"] is False and r.json()["clinical_enabled"] is False,
                    "HTTP_INERT")
            return r.status_code
        check("HTTP_WRONG_ORIGIN",post(signed(origin="https://wrong.invalid"))==503)
        check("HTTP_WRONG_RP",post(signed(rp="wrong.invalid"))==503)
        check("HTTP_NO_UV",post(signed(flags=1))==503)
        check("HTTP_WRONG_CHALLENGE",post(signed(extra={"challenge":"YQ"}))==503)
        check("HTTP_WRONG_PATIENT",post(signed(),patient=ctx.patient+1)==503)
        check("HTTP_NO_FALSE_AUDIT",call("status")["audit_count"]==0)
        from scripts.ci_j5_02c_recovery_lab import fixture
        other=fixture()
        wrong_key=(f[0],f[1],other[2])
        check("SAME_SID_WRONG_SIGNER_DENIED",post(assertion(wrong_key,ch,origin=ORIGIN,rp=RP,flags=5,count=1))==503)
        proof=signed()
        if revoke is not None:
            invalid=revoke()
            invalid["signature"]="00"*64
            check("UNSIGNED_REVOCATION_DENIED",reject("revoke",envelope=invalid))
            check("BAD_REVOCATION_NO_EFFECT",call("status")["anchor_seq"]==0 and call("status")["revoked"] is False)
            check("HTTP_REVOKED_AFTER_ISSUE_503",post(proof)==503)
            observed=call("status")
            check("REVOKED_NO_CONSUMPTION",observed["audit_count"]==1 and observed["consumed"]==0 and observed["anchor_seq"]==2 and observed["revoked"] is True and observed["anchor_consistent"] is True)
            check("REVOCATION_REPLAY_DENIED",reject("revoke",envelope=revoke()))
            # Policy file has always remained the old signed active admission.
            shutil.copyfile(state/"audit.db",root/"latest-audit.db")
            shutil.copyfile(root/"anchor-state"/"anchor.db",root/"latest-anchor.db")
            shutil.copyfile(snapshot,state/"audit.db")
            rolled=call("status")
            check("REVOCATION_LEDGER_ROLLBACK_DETECTED",rolled["anchor_seq"]==2 and rolled["anchor_consistent"] is False and rolled["revoked"] is None)
            check("POLICY_ROLLBACK_LATCHED",call("consume",**remote.signed)=={"accepted":False})
            check("REVOKED_CHALLENGE_DENIED",client.get("/lab/denial/challenge").status_code==503)
            return remote.signed
        check("HTTP_SIGNED_DENIAL",post(proof)==403)
        check("HTTP_AUDIT_AND_CONSUMPTION",call("status")["audit_count"]==1 and
              call("status")["consumed"]==1)
        check("HTTP_REPLAY",post(proof)==503)
        check("HTTP_NO_NEW_CHALLENGE",client.get("/lab/denial/challenge").status_code==503)
    check("ANCHOR_CONSUMPTION_DURABLE",call("status")["anchor_seq"]==2 and call("status")["anchor_consistent"] is True)
    # Privileged test controller restores ONLY the encrypted ledger. Observer is untouched.
    shutil.copyfile(state/"audit.db",root/"latest-audit.db")
    shutil.copyfile(root/"anchor-state"/"anchor.db",root/"latest-anchor.db")
    shutil.copyfile(snapshot,state/"audit.db")
    rolled=call("status")
    check("ANCHOR_ROLLBACK_MISMATCH",rolled["consumed"]==0 and rolled["anchor_seq"]==2 and rolled["anchor_consistent"] is False)
    check("ANCHOR_REPLAY_AFTER_ROLLBACK",call("consume",**remote.signed)=={"accepted":False})
    print("B06_RED_SOFTWARE_AUTHENTICATOR_UV_REPRODUCED",flush=True)
    return remote.signed


def product_recovery(root,state,anchor_state,config,anchor_config,policy_path,session,key,pipe,call,check,admin):
    """Reuse the actual P3 backend and R9 cold-copy/observer recovery.

    Only synthetic same-host recovery; retain the independent checkpoint and
    DPAPI key material. Never restore a real patient database or clinical state.
    """
    import hashlib
    from contextlib import closing
    from sqlcipher3 import dbapi2 as cipher
    from backend.core.key_material import sqlcipher_passphrase

    backend=session.backend
    require(backend is not None and backend.lab.parent==backend.runner and
            root.parent==backend.runner,"SEC02_ISOLATED_ROOTS")
    db=backend.lab/"fresh-rehearsal.db"
    require(os.environ["DATABASE_URL"]==f"sqlite:///{db}","SEC02_DB_TARGET")
    files=(db,state/"audit.db",anchor_state/"anchor.db",policy_path)
    protected=(state/"authority.dpapi",state/"authority.pub",
               anchor_state/"anchor.dpapi",anchor_state/"anchor.pub")
    pinned=[p.read_bytes() for p in protected]
    snapshots=root/"product-recovery"
    snapshots.mkdir()
    acl(snapshots,[(admin,0x1f01ff),("S-1-5-18",0x1f01ff)])
    names=("product.db","audit.db","anchor.db","policy.json")
    def stop_pair():
        sc("stop",NAME)
        stopped()
        sc("stop",ANCHOR_NAME)
        stopped(ANCHOR_NAME)
    def start_pair():
        sc("start",ANCHOR_NAME)
        sc("start",NAME)
    def checkpoint():
        require(backend.process is None and db.is_file() and not db.is_symlink(),"SEC02_COLD_DB")
        passphrase=sqlcipher_passphrase().replace("'","''")
        with closing(cipher.connect(str(db))) as conn:
            conn.execute("PRAGMA key = '"+passphrase+"'")
            require(bool(conn.execute("PRAGMA cipher_version").fetchone()[0]),"SEC02_CIPHER")
            require(conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]==0,"SEC02_WAL_BUSY")
            require(conn.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"SEC02_DB_INTEGRITY")
            require(conn.execute("PRAGMA foreign_key_check").fetchall()==[],"SEC02_DB_FK")
        require(not pathlib.Path(str(db)+"-wal").exists() or
                pathlib.Path(str(db)+"-wal").stat().st_size==0,"SEC02_WAL_NOT_EMPTY")
        require(db.read_bytes()[:16]!=b"SQLite format 3\x00","SEC02_DB_ENCRYPTED")
    def save(label):
        checkpoint()
        folder=snapshots/label
        folder.mkdir()
        for src,name in zip(files,names):
            require(src.is_file() and not src.is_symlink(),"SEC02_SOURCE")
            shutil.copyfile(src,folder/name)
        manifest={name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in names}
        (folder/"manifest.json").write_text(json.dumps(manifest),encoding="ascii")
        return folder
    def restore(folder):
        require(backend.process is None and folder.parent==snapshots,"SEC02_RESTORE_SCOPE")
        manifest=json.loads((folder/"manifest.json").read_text(encoding="ascii"))
        require(set(manifest)==set(names),"SEC02_MANIFEST")
        require(all(hashlib.sha256((folder/name).read_bytes()).hexdigest()==manifest[name]
                    for name in names),"SEC02_SNAPSHOT_HASH")
        checkpoint()
        for dest,name in zip(files,names):
            shutil.copyfile(folder/name,dest)
        require(all(hashlib.sha256(dest.read_bytes()).hexdigest()==manifest[name]
                    for dest,name in zip(files,names)),"SEC02_RESTORE_HASH")
        checkpoint()
    # Resume is an explicit one-way transition; never recreate keys/state.
    config["startup"]="resume"
    anchor_config["startup"]="resume"
    (root/"config.json").write_text(json.dumps(config),encoding="utf-8")
    (root/"anchor.json").write_text(json.dumps(anchor_config),encoding="utf-8")
    initial=call("status")
    backend.stop()
    stop_pair()
    stale=save("before")
    start_pair()
    check("SEC02_RESUME_INITIAL",call("status")==initial and pinned==[p.read_bytes() for p in protected])
    backend.start(None)

    def recovery(proof,post,inert,challenge):
        # Add one synthetic marker through the real product API, so the two
        # product snapshots are observably different, not merely copied bytes.
        patient=session.owner.post("/api/patients/",json={"nom":"CI-SEC02","prenom":"Recovery",
                                    "date_naissance":"2000-01-01","sexe":"F"})
        require(patient.status_code in (200,201),"SEC02_CREATE_MARKER")
        marker=patient.json()
        require(marker["employer_id"]==session.context["tenant"],"SEC02_MARKER_TENANT")
        path="/api/patients/"+str(marker["id"])
        terminal=call("status")
        require(terminal["audit_count"]==terminal["consumed"]==1 and terminal["anchor_seq"]==2,
                "SEC02_TERMINAL")
        backend.stop()
        stop_pair()
        latest=save("latest")
        witness=anchor_state/"anchor.checkpoint"
        retained=witness.read_bytes()
        # Restore the obsolete coordinated set, but never roll back the
        # independent observer checkpoint or either service's protected keys.
        restore(stale)
        before=[p.read_bytes() for p in (state/"audit.db",anchor_state/"anchor.db",witness,*protected)]
        subprocess.run([str(SC),"start",ANCHOR_NAME],capture_output=True,timeout=30)
        stopped(ANCHOR_NAME)
        check("SEC02_STALE_PAIR_REFUSED",before==[p.read_bytes() for p in
              (state/"audit.db",anchor_state/"anchor.db",witness,*protected)])
        backend.bind(session.context,key,pipe)
        # The old DB is readable, but a missing marker and a closed acquisition
        # boundary show this is not a successful trusted restoration.
        check("SEC02_STALE_PRODUCT_MARKER_ABSENT",session.owner.get(path).status_code==404)
        check("SEC02_STALE_HTTP_FAIL_CLOSED",inert(session.owner.get(challenge),503))
        backend.stop()
        restore(latest)
        check("SEC02_RETAINED_CHECKPOINT",witness.read_bytes()==retained and
              pinned==[p.read_bytes() for p in protected])
        start_pair()
        check("SEC02_LATEST_NATIVE_STATE",call("status")==terminal)
        backend.bind(session.context,key,pipe)
        restored=session.owner.get(path)
        check("SEC02_LATEST_PRODUCT_MARKER",restored.status_code==200 and
              restored.json()["id"]==marker["id"] and restored.json()["nom"]==marker["nom"])
        check("SEC02_RESTORED_IAM",session.owner.get("/api/auth/me").status_code==200)
        check("SEC02_RESTORED_TENANT_DENIED",session.other.get(challenge).status_code==403)
        check("SEC02_RESTORED_REPLAY_DENIED",inert(post(proof),503))
        check("SEC02_RESTORED_CHALLENGE_DENIED",inert(session.owner.get(challenge),503))
        check("SEC02_RESTORED_STATE_UNCHANGED",call("status")==terminal)
        print("B06_SEC02_PRODUCT_RECOVERY_PASS same_host=true retained_checkpoint=true clinical=false",flush=True)

    return recovery


def main():
    require(os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true" and
            os.getenv("RUNNER_ENVIRONMENT")=="github-hosted","HOSTED_WINDOWS_ONLY")
    runner=pathlib.Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    bundle=pathlib.Path(sys.argv[1]).resolve(strict=True)
    exe=bundle/"dc-b06-authority.exe"
    require(bundle.is_relative_to(runner) and exe.is_file(),"BUNDLE_PATH")
    manager=win32service.OpenSCManager(None,None,win32service.SC_MANAGER_CONNECT)
    try:
        for name in (NAME,ANCHOR_NAME):
            try:existing=win32service.OpenService(manager,name,win32service.SERVICE_QUERY_STATUS)
            except pywintypes.error as exc:require(exc.winerror==1060,"PREFLIGHT")
            else:
                win32service.CloseServiceHandle(existing)
                raise RuntimeError("SERVICE_ALREADY_EXISTS")
    finally:win32service.CloseServiceHandle(manager)
    tok=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    try:admin=user_sid(tok)
    finally:tok.Close()
    names=["dcb06a"+secrets.token_hex(4),"dcb06b"+secrets.token_hex(4)]
    tokens=[]
    created=False
    anchor_created=False
    checks=[]
    evidence="--product-synthetic-evidence" in sys.argv[2:]
    product_http="--product-http" in sys.argv[2:] or evidence
    product_revocation="--product-revocation" in sys.argv[2:]
    product=product_http or product_revocation
    require(not (product_http and product_revocation),"PRODUCT_SCENARIO")
    revoked="--desktop-revocation" in sys.argv[2:] or product_revocation
    integrated="--desktop-http" in sys.argv[2:] or revoked or product
    if integrated:
        from scripts.ci_j5_02c_recovery_lab import fixture
        from scripts.lot06_b06_desktop_lab import encode,policy_bytes,POLICY_SOURCE,PROVENANCE,revocation_body,revocation_bytes
        f=fixture()
        policy_key=Ed25519PrivateKey.generate()
    def check(name,condition):
        require(condition,name)
        checks.append(name)
        print("B06_NATIVE_"+name+"_PASS",flush=True)
    b=load_boundary()
    with tempfile.TemporaryDirectory(prefix="dc-b06-native-",dir=runner) as tmp, ExitStack() as product_stack:
        root=pathlib.Path(tmp)
        state=root/"state"
        state.mkdir()
        try:
            process_credentials=None
            for index,name in enumerate(names):
                if product_http and index==0:
                    from scripts.ci_lot06_b06_product_backend import process_account
                    token,password=process_account(name)
                    tokens.append(token)
                    process_credentials=(name,password)
                    del password
                else:
                    tokens.append(account(name))
            client,other=map(user_sid,tokens)
            check("DISTINCT_USERS",client!=other and client!=admin and other!=admin)
            command='"'+str(exe)+'" --service "'+str(root/"config.json")+'"'
            sc("create",NAME,"binPath=",command,"start=","demand","obj=","NT AUTHORITY\\LocalService")
            created=True
            sc("sidtype",NAME,"unrestricted")
            service=sid_text(win32security.LookupAccountName(None,"NT SERVICE\\"+NAME)[0])
            full=0x1f01ff
            rx=0x1200a9
            root_acl=[(admin,full),("S-1-5-18",full),(service,rx)]
            if integrated:
                anchor_state=root/"anchor-state"
                anchor_state.mkdir()
                anchor_command='"'+str(exe)+'" --anchor-service "'+str(root/"anchor.json")+'"'
                sc("create",ANCHOR_NAME,"binPath=",anchor_command,"start=","demand","obj=","NT AUTHORITY\\LocalService")
                anchor_created=True
                sc("sidtype",ANCHOR_NAME,"unrestricted")
                anchor_sid=sid_text(win32security.LookupAccountName(None,"NT SERVICE\\"+ANCHOR_NAME)[0])
                check("ANCHOR_DISTINCT_SID",anchor_sid!=service and anchor_sid!=client)
                root_acl.append((anchor_sid,rx))
                acl(anchor_state,[(admin,full),("S-1-5-18",full),(anchor_sid,full)])
            acl(root,root_acl)
            acl(state,[(admin,full),("S-1-5-18",full),(service,full)])
            acl(bundle,root_acl)
            pipe=r"\\.\pipe\dc-b06-lab-"+secrets.token_hex(16)
            config={"mode":MODE,"client_sid":client,"service_sid":service,"pipe":pipe,"context":FIXTURE_CONTEXT}
            if integrated:
                if product:
                    from scripts.ci_lot06_b06_product import product_session
                    product_app=product_stack.enter_context(product_session(runner, tokens[0], admin, split=product_http, credentials=process_credentials, desktop=evidence))
                    context=product_app.context
                else:
                    context={"tenant":secrets.randbelow(1000)+100,"staff":secrets.randbelow(1000)+100,
                             "patient":secrets.randbelow(1000)+100,"station":"lab-"+secrets.token_hex(8),
                             "session_hash":secrets.token_hex(32),"nonce":secrets.token_hex(32),"route":"/lab/denial"}
                now=int(time.time())
                body={"source":POLICY_SOURCE,"provenance":PROVENANCE,"sid":client,
                    "context":context,"credential":{"cid":f[0],"cose":encode(f[1])},
                    "epoch":1,"active":True,"issued":now,"expires":now+240}
                policy_path=root/"desktop-policy.json"
                def publish_policy(value):
                    tmp=policy_path.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"body":value,"signature":policy_key.sign(policy_bytes(value)).hex()}),encoding="utf-8")
                    os.replace(tmp,policy_path)
                def revoke():
                    terminal=revocation_body(body)
                    return {"body":terminal,"signature":policy_key.sign(revocation_bytes(terminal)).hex()}
                publish_policy(body)
                if evidence:
                    from backend.services.imaging_acquisition_review_rebuild import fixture_png
                    from scripts.lot06_b06_native_rpc import capture_bytes
                    synthetic=fixture_png()
                    capture={"source":"SYNTHETIC_CONTROLLER","context":context,
                        "admission_digest":hashlib.sha256(policy_bytes(body)).hexdigest(),
                        "capture":secrets.token_hex(16),"sha256":hashlib.sha256(synthetic).hexdigest(),
                        "byte_size":len(synthetic)}
                    (root/"synthetic-capture.png").write_bytes(synthetic)
                    (root/"synthetic-capture.json").write_text(json.dumps({"body":capture,
                        "signature":policy_key.sign(capture_bytes(capture)).hex()}),encoding="utf-8")
                config.pop("context")
                config["policy"]={"public_key":policy_key.public_key().public_bytes(
                    serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()}
                anchor_pipe=r"\\.\pipe\dc-b06-anchor-lab-"+secrets.token_hex(16)
                anchor_config={"mode":ANCHOR_MODE,"service_sid":anchor_sid,
                    "authority_sid":service,"pipe":anchor_pipe,"startup":"initialize"}
                (root/"anchor.json").write_text(json.dumps(anchor_config),encoding="utf-8")
                sc("start",ANCHOR_NAME)
                end=time.monotonic()+10
                while not (anchor_state/"anchor.pub").is_file():
                    require(time.monotonic()<end,"ANCHOR_START_TIMEOUT")
                    time.sleep(.05)
                pin=(anchor_state/"anchor.pub").read_bytes()
                require(len(pin)==32,"ANCHOR_PIN")
                config["anchor"]={"pipe":anchor_pipe,"public_key":pin.hex()}
                if product:
                    from scripts.lot06_b06_native_rpc import EVIDENCE_PROFILE
                    config["policy"]["profile"]=EVIDENCE_PROFILE if evidence else "PRODUCT_REHEARSAL"
                config["startup"]="initialize"
            (root/"config.json").write_text(json.dumps(config),encoding="utf-8")
            sc("start",NAME)
            def call(op,**kw):
                response=request(tokens[0],pipe,op,kw)
                require(response["ok"],"REQUEST_"+op)
                return response["result"]
            def reject(op,**kw):
                return request(tokens[0],pipe,op,kw)["ok"] is False
            expected={"mode":MODE,"clinical_enabled":False,"audit_count":0,"consumed":0,
                      "independent_anchor":integrated}
            if integrated:
                expected.update(anchor_scope="OS_LAB_ONLY",anchor_seq=0,anchor_consistent=True,revoked=False)
            check("INITIAL_INERT",call("status")==expected)
            if integrated:
                check("ANCHOR_BACKEND_PIPE_DENIED",request(tokens[0],anchor_pipe,"read",{},denied=True) is None)
                win32security.ImpersonateLoggedOnUser(tokens[0])
                try:
                    try:h=win32file.CreateFile(str(policy_path),win32con.GENERIC_WRITE,0,None,win32con.OPEN_EXISTING,0,None)
                    except pywintypes.error as exc:check("POLICY_BACKEND_WRITE_DENIED",exc.winerror==5)
                    else:
                        h.Close()
                        raise RuntimeError("POLICY_BACKEND_WRITE_ALLOWED")
                finally:win32security.RevertToSelf()
            check("OTHER_SID_DENIED",request(tokens[1],pipe,"status",{},denied=True) is None)
            for access,label in ((win32con.GENERIC_READ,"READ"),(win32con.GENERIC_WRITE,"WRITE")):
                win32security.ImpersonateLoggedOnUser(tokens[0])
                try:
                    try:h=win32file.CreateFile(str(state/"audit.db"),access,0,None,win32con.OPEN_EXISTING,0,None)
                    except pywintypes.error as exc:check("DIRECT_DB_"+label+"_DENIED",exc.winerror==5)
                    else:
                        h.Close()
                        raise RuntimeError("DIRECT_DB_"+label+"_ALLOWED")
                finally:win32security.RevertToSelf()
            check("DB_ENCRYPTED_HEADER",(state/"audit.db").read_bytes()[:16]!=b"SQLite format 3\x00")
            bad={**FIXTURE_CONTEXT,"tenant":9}
            check("ARBITRARY_CONTEXT_DENIED",reject("issue",context=bad))
            check("ARBITRARY_AUDIT_DENIED",reject("audit",context=FIXTURE_CONTEXT))
            check("NO_FALSE_AUDIT",call("status")["audit_count"]==0)
            if evidence:
                check("OBSERVATION_BEFORE_PROOF_DENIED",reject("product_exchange",operation="observe_synthetic",
                    payload={"capture":capture["capture"],"sha256":capture["sha256"]}))
                check("OBSERVATION_BEFORE_PROOF_INERT",call("status")==expected)
            # Out-of-band pin from service-owned file, not from the untrusted request.
            key=Ed25519PublicKey.from_public_bytes((state/"authority.pub").read_bytes())
            ctx=b.Context(**FIXTURE_CONTEXT)
            if product:
                # The actual FastAPI app and real IAM supply the context; the separately
                # pinned SCM service and observer carry out issue and consume. No fake auth.
                recovery=None
                observation=None
                if product_http and not evidence:
                    recovery=product_recovery(root,state,anchor_state,config,anchor_config,policy_path,
                                              product_app,key,pipe,call,check,admin)
                if evidence:
                    from scripts.lot06_b06_native_rpc import verify_response,observation_bytes,observation_digest
                    def observation():
                        check("OBSERVATION_READ_BEFORE_OBSERVATION_DENIED",reject("product_exchange",
                            operation="read_synthetic_observation",payload={k:capture[k] for k in ("capture","sha256")}))
                        check("OBSERVATION_UNSIGNED_DENIED",reject("observe_synthetic",capture=capture["capture"],sha256=capture["sha256"]))
                        def frame(payload):
                            return {"operation":"observe_synthetic","payload":payload}
                        def checkpoint():
                            raw=(anchor_state/"anchor.checkpoint").read_bytes()
                            require(raw[64:].startswith(CHECKPOINT_DOMAIN),"OBSERVATION_CHECKPOINT_DOMAIN")
                            Ed25519PublicKey.from_public_bytes(pin).verify(raw[:64],raw[64:])
                            return json.loads(raw[64+len(CHECKPOINT_DOMAIN):])
                        wanted={"capture":capture["capture"],"sha256":capture["sha256"]}
                        for label,wrong in (("CAPTURE",{"capture":"0"*32,"sha256":wanted["sha256"]}),
                                            ("DIGEST",{"capture":wanted["capture"],"sha256":"0"*64})):
                            check("OBSERVATION_WRONG_"+label+"_DENIED",reject("product_exchange",**frame(wrong)))
                        # Tamper only with the disposable controller-owned image, then restore exact bytes.
                        image=root/"synthetic-capture.png"
                        try:
                            image.write_bytes(synthetic[:-1]+bytes([synthetic[-1]^1]))
                            check("OBSERVATION_TAMPER_DENIED",reject("product_exchange",**frame(wanted)))
                        finally:
                            image.write_bytes(synthetic)
                        before=checkpoint()
                        check("OBSERVATION_NEGATIVE_INERT",call("status")["anchor_seq"]==2 and before["seq"]==2)
                        shutil.copyfile(state/"audit.db",root/"before-observation.db")
                        req=frame(wanted)
                        # Existing LAB transport verifies the outer response request id.
                        # Verify the signed inner frame against that exact id and the original payload.
                        outer=request(tokens[0],pipe,"product_exchange",req)
                        require(outer["ok"],"OBSERVATION_RPC")
                        receipt=verify_response({"operation":"product_exchange","request_id":outer["request_id"],
                                                 "payload":req},outer["result"],key)
                        check("OBSERVATION_RPC_BINDING",True)
                        raw=bytes.fromhex(receipt["payload"]);key.verify(bytes.fromhex(receipt["signature"]),raw)
                        expected_anchor=b.next_anchor(before["anchor"],3,observation_digest(capture),1)
                        check("OBSERVATION_SIGNED_CAPTURE",raw==observation_bytes(capture,before["anchor"],expected_anchor))
                        check("OBSERVATION_INDEPENDENT_CHECKPOINT",checkpoint()=={"seq":3,"anchor":expected_anchor})
                        terminal=call("status")
                        check("OBSERVATION_DURABLE",terminal["anchor_seq"]==3 and terminal["anchor_consistent"] is True and
                              terminal["clinical_enabled"] is False and terminal["consumed"]==1)
                        check("OBSERVATION_REPLAY_DENIED",reject("product_exchange",**req))
                        config["startup"]="resume";anchor_config["startup"]="resume"
                        (root/"config.json").write_text(json.dumps(config),encoding="utf-8")
                        (root/"anchor.json").write_text(json.dumps(anchor_config),encoding="utf-8")
                        sc("stop",NAME);stopped();sc("stop",ANCHOR_NAME);stopped(ANCHOR_NAME)
                        sc("start",ANCHOR_NAME);sc("start",NAME)
                        check("OBSERVATION_RESTART_DURABLE",call("status")==terminal)
                        check("OBSERVATION_RESTART_REPLAY_DENIED",reject("product_exchange",**req))
                        sc("stop",NAME);stopped()
                        shutil.copyfile(state/"audit.db",root/"latest-observation.db")
                        shutil.copyfile(root/"before-observation.db",state/"audit.db")
                        stale=(state/"audit.db").read_bytes()
                        subprocess.run([str(SC),"start",NAME],capture_output=True,timeout=30)
                        stopped()
                        check("OBSERVATION_ROLLBACK_REFUSED", (state/"audit.db").read_bytes()==stale and
                              checkpoint()=={"seq":3,"anchor":expected_anchor})
                        shutil.copyfile(root/"latest-observation.db",state/"audit.db")
                        sc("start",NAME)
                        check("OBSERVATION_RESTORE_EXACT",call("status")==terminal)
                        check("OBSERVATION_READ_WRONG_DIGEST_DENIED",reject("product_exchange",
                            operation="read_synthetic_observation",payload={"capture":capture["capture"],"sha256":"0"*64}))
                        check("DESKTOP_NATIVE_SAME_SESSION",product_app.browser_binding())
                        from scripts.ci_lot06_b06_product import synthetic_observation_media
                        def outage(exercise):
                            sc("stop",NAME);stopped()
                            try:exercise()
                            finally:sc("start",NAME)
                            check("DESKTOP_NATIVE_OUTAGE_RECOVERED",call("status")==terminal)
                        after_revocation=synthetic_observation_media(product_app,key,receipt,capture,synthetic,
                            before["anchor"],checkpoint,call,check,pipe,outage=outage)
                        check("DESKTOP_MEDIA_SAME_SESSION",product_app.browser_binding())
                        ack=call("revoke",envelope=revoke())
                        check("OBSERVATION_REVOCATION",ack["anchor_seq"]==4 and call("status")["revoked"] is True)
                        check("OBSERVATION_REVOKED_DENIED",reject("product_exchange",**req))
                        after_revocation()
                        print("B06_NATIVE_SYNTHETIC_OBSERVATION_PASS clinical=false server_confirmed=false software_uv_only=true",flush=True)
                product_app.exercise(call,reject,key,check,f,revoke if revoked else None,pipe,
                                     recovery=recovery,observation=observation)
            elif integrated:
                # Controller closes the explicit provisioning phase outside the restored stores.
                config["startup"]="resume"
                anchor_config["startup"]="resume"
                (root/"config.json").write_text(json.dumps(config),encoding="utf-8")
                (root/"anchor.json").write_text(json.dumps(anchor_config),encoding="utf-8")
                preserved=(state/"authority.dpapi",state/"authority.pub",
                           anchor_state/"anchor.dpapi",anchor_state/"anchor.pub")
                pinned=[p.read_bytes() for p in preserved]
                sc("stop",NAME)
                stopped()
                sc("stop",ANCHOR_NAME)
                stopped(ANCHOR_NAME)
                sc("start",ANCHOR_NAME)
                sc("start",NAME)
                check("RESUME_ACTIVE_STATE",call("status")==expected)
                check("RESUME_ACTIVE_KEYS",pinned==[p.read_bytes() for p in preserved])
                signed=desktop_http_checks(call,reject,b,key,check,f,root,state,context,revoke if revoked else None)
                if revoked:
                    # Actual SCM stop/start after ledger-only rollback.
                    # The separate anchor remains live; no key/state reset allowed.
                    sc("stop",NAME)
                    stopped()
                    before=[p.read_bytes() for p in (state/"audit.db",state/"authority.pub",
                                                     anchor_state/"anchor.db")]
                    attempt=subprocess.run([str(SC),"start",NAME],capture_output=True,timeout=30)
                    # SCM may report failure immediately or briefly start before fail-closed.
                    stopped()
                    check("RESTART_STATE_UNCHANGED",before==[p.read_bytes() for p in
                          (state/"audit.db",state/"authority.pub",anchor_state/"anchor.db")])
                    win32security.ImpersonateLoggedOnUser(tokens[0])
                    try:
                        try:
                            h=win32file.CreateFile(pipe,win32con.GENERIC_READ,0,None,win32con.OPEN_EXISTING,0,None)
                        except pywintypes.error as exc:
                            check("RESTART_PIPE_NOT_PUBLISHED",exc.winerror==2)
                        else:
                            h.Close()
                            raise RuntimeError("RESTART_PIPE_PUBLISHED")
                    finally:win32security.RevertToSelf()
                    # Check observer service still alive, without granting its pipe to backend.
                    mgr=win32service.OpenSCManager(None,None,win32service.SC_MANAGER_CONNECT)
                    try:
                        observer=win32service.OpenService(mgr,ANCHOR_NAME,win32service.SERVICE_QUERY_STATUS)
                        try:check("RESTART_OBSERVER_STILL_RUNNING",win32service.QueryServiceStatus(observer)[1]==win32service.SERVICE_RUNNING)
                        finally:win32service.CloseServiceHandle(observer)
                    finally:win32service.CloseServiceHandle(mgr)
                require(len(checks)==(35 if revoked else 30),"EXPECTED_HTTP_CHECK_COUNT")
                # The existing rollback test left only the authority ledger stale.
                # Restore both exact latest DBs while the services are stopped; retain
                # their protected keys and the independently retained checkpoint.
                if not revoked:
                    sc("stop",NAME)
                    stopped()
                sc("stop",ANCHOR_NAME)
                stopped(ANCHOR_NAME)
                def restore(ledger,observed):
                    shutil.copyfile(root/ledger,state/"audit.db")
                    shutil.copyfile(root/observed,anchor_state/"anchor.db")
                def restart_pair():
                    sc("start",ANCHOR_NAME)
                    sc("start",NAME)
                def stop_pair():
                    sc("stop",NAME)
                    stopped()
                    sc("stop",ANCHOR_NAME)
                    stopped(ANCHOR_NAME)
                terminal={**expected,"audit_count":1,"consumed":0 if revoked else 1,
                          "anchor_seq":2,"revoked":revoked}
                restore("latest-audit.db","latest-anchor.db")
                restart_pair()
                check("RESTORE_LATEST_PAIR",call("status")==terminal)
                check("RESTORE_KEYS_UNCHANGED",pinned==[p.read_bytes() for p in preserved])
                check("RESTORE_REPLAY_REFUSED",call("consume",**signed)=={"accepted":False})
                check("RESTORE_NEW_CHALLENGE_REFUSED",reject("challenge"))
                stop_pair()
                restore("before-consumption.db","before-consumption-anchor.db")
                retained=(state/"audit.db",anchor_state/"anchor.db",anchor_state/"anchor.checkpoint",*preserved)
                before=[p.read_bytes() for p in retained]
                subprocess.run([str(SC),"start",ANCHOR_NAME],capture_output=True,timeout=30)
                stopped(ANCHOR_NAME)
                check("STALE_PAIR_REFUSED_NO_RESET",before==[p.read_bytes() for p in retained])
                restore("latest-audit.db","latest-anchor.db")
                restart_pair()
                check("RESTORE_AFTER_STALE_PAIR",call("status")==terminal)
                require(len(checks)==(41 if revoked else 36),"EXPECTED_RECOVERY_CHECK_COUNT")
            else:
                signed=call("issue",context=FIXTURE_CONTEXT)
                raw=bytes.fromhex(signed["payload"])
                sig=bytes.fromhex(signed["signature"])
                key.verify(sig,raw)
                check("REAL_SIGNED_DURABLE_AUDIT",call("status")["audit_count"]==1)
                check("SECOND_ISSUE_DENIED",reject("issue",context=FIXTURE_CONTEXT))
                check("FORGED_SIGNATURE_DENIED",call("consume",payload=raw.hex(),
                        signature=Ed25519PrivateKey.generate().sign(raw).hex())=={"accepted":False})
                def consume(r):
                    return call("consume",payload=b.canonical(r).hex(),signature=sig.hex())["accepted"]
                def status(expected=ctx,callback=consume):
                    return b.denial_status_lab(expected,raw,sig,public_key=key,now=int(time.time()),
                                verify_durable_and_consume=callback)
                check("WRONG_BINDING_DENIED",status(dataclasses.replace(ctx,staff=99))==503)
                check("NO_AUTHORITY_503",status(callback=None)==503)
                check("NATIVE_ACCEPT_ONCE",status()==403)
                check("REPLAY_503",status()==503)
                check("DURABLE_CONSUMED",call("status")["consumed"]==1)
                check("NO_CLINICAL_ENABLE",call("status")["clinical_enabled"] is False)
                require(len(checks)==18,"EXPECTED_CHECK_COUNT")
        finally:
            try:
                if created:
                    subprocess.run([str(SC),"stop",NAME],capture_output=True,timeout=30)
                    stopped()
                    sc("delete",NAME)
            finally:
                try:
                    if anchor_created:
                        subprocess.run([str(SC),"stop",ANCHOR_NAME],capture_output=True,timeout=30)
                        stopped(ANCHOR_NAME)
                        sc("delete",ANCHOR_NAME)
                        print("B06_NATIVE_ANCHOR_CLEANUP_PASS",flush=True)
                finally:
                    for token,name in zip(tokens,names):
                        token.Close()
                        win32net.NetUserDel(None,name)
    print("B06_NATIVE_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    main()
