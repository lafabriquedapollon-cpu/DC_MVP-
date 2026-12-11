"""Native hosted Windows CI fixture, using the existing J5 SCM utilities."""
import dataclasses
import json
import os
import pathlib
import secrets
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
from scripts.ci_j5_04c_native_broker import sc,acl,account,request,SC
from scripts.j5_owner_broker import require,user_sid,sid_text
from scripts.lot06_b06_native_authority import NAME,MODE,FIXTURE_CONTEXT,load_boundary


def stopped():
    manager=win32service.OpenSCManager(None,None,win32service.SC_MANAGER_CONNECT)
    try:
        service=win32service.OpenService(manager,NAME,win32service.SERVICE_QUERY_STATUS)
        try:
            for _ in range(100):
                if win32service.QueryServiceStatus(service)[1]==win32service.SERVICE_STOPPED:
                    return
                time.sleep(.2)
            raise RuntimeError("SERVICE_STOP_TIMEOUT")
        finally:win32service.CloseServiceHandle(service)
    finally:win32service.CloseServiceHandle(manager)


def main():
    require(os.name=="nt" and os.getenv("GITHUB_ACTIONS")=="true" and
            os.getenv("RUNNER_ENVIRONMENT")=="github-hosted","HOSTED_WINDOWS_ONLY")
    runner=pathlib.Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    bundle=pathlib.Path(sys.argv[1]).resolve(strict=True)
    exe=bundle/"dc-b06-authority.exe"
    require(bundle.is_relative_to(runner) and exe.is_file(),"BUNDLE_PATH")
    manager=win32service.OpenSCManager(None,None,win32service.SC_MANAGER_CONNECT)
    try:
        try:existing=win32service.OpenService(manager,NAME,win32service.SERVICE_QUERY_STATUS)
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
    checks=[]
    def check(name,condition):
        require(condition,name)
        checks.append(name)
        print("B06_NATIVE_"+name+"_PASS",flush=True)
    b=load_boundary()
    with tempfile.TemporaryDirectory(prefix="dc-b06-native-",dir=runner) as tmp:
        root=pathlib.Path(tmp)
        state=root/"state"
        state.mkdir()
        try:
            for name in names:tokens.append(account(name))
            client,other=map(user_sid,tokens)
            check("DISTINCT_USERS",client!=other and client!=admin and other!=admin)
            command='"'+str(exe)+'" --service "'+str(root/"config.json")+'"'
            sc("create",NAME,"binPath=",command,"start=","demand","obj=","NT AUTHORITY\\LocalService")
            created=True
            sc("sidtype",NAME,"unrestricted")
            service=sid_text(win32security.LookupAccountName(None,"NT SERVICE\\"+NAME)[0])
            full=0x1f01ff
            rx=0x1200a9
            acl(root,[(admin,full),("S-1-5-18",full),(service,rx)])
            acl(state,[(admin,full),("S-1-5-18",full),(service,full)])
            acl(bundle,[(admin,full),("S-1-5-18",full),(service,rx)])
            pipe=r"\\.\pipe\dc-b06-lab-"+secrets.token_hex(16)
            (root/"config.json").write_text(json.dumps({"mode":MODE,"client_sid":client,
                "service_sid":service,"pipe":pipe,"context":FIXTURE_CONTEXT}),encoding="utf-8")
            sc("start",NAME)
            def call(op,**kw):
                response=request(tokens[0],pipe,op,kw)
                require(response["ok"],"REQUEST_"+op)
                return response["result"]
            def reject(op,**kw):
                return request(tokens[0],pipe,op,kw)["ok"] is False
            check("INITIAL_INERT",call("status")=={"mode":MODE,"clinical_enabled":False,
                    "audit_count":0,"consumed":0,"independent_anchor":False})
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
            if created:
                subprocess.run([str(SC),"stop",NAME],capture_output=True,timeout=30)
                stopped()
                sc("delete",NAME)
            for token,name in zip(tokens,names):
                token.Close()
                win32net.NetUserDel(None,name)
    print("B06_NATIVE_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    main()
