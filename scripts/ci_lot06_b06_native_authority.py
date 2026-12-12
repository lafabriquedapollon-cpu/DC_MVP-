"""Native hosted Windows CI fixture, using the existing J5 SCM utilities."""
import dataclasses
from contextlib import ExitStack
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
from scripts.lot06_b06_anchor_lab import NAME as ANCHOR_NAME,MODE as ANCHOR_MODE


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
    product_http="--product-http" in sys.argv[2:]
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
                    product_app=product_stack.enter_context(product_session(runner, tokens[0], admin, split=product_http, credentials=process_credentials))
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
                    config["policy"]["profile"]="PRODUCT_REHEARSAL"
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
            # Out-of-band pin from service-owned file, not from the untrusted request.
            key=Ed25519PublicKey.from_public_bytes((state/"authority.pub").read_bytes())
            ctx=b.Context(**FIXTURE_CONTEXT)
            if product:
                # The actual FastAPI app and real IAM supply the context; the separately
                # pinned SCM service and observer carry out issue and consume. No fake auth.
                product_app.exercise(call,reject,key,check,f,revoke if revoked else None,pipe)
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
