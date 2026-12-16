"""ALT03 LAB-only authenticated lease experiment; never mounted by product main.
Server-owned process handle is a synthetic supervisor anchor, NOT a browser
window or Windows admission proof. No lease/projection sent to child."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import httpx
from backend import database, models
from backend.config import settings
from backend.routers.auth import get_current_user
from backend.routers.ortho_presenter_authority import presenter_authority

router = APIRouter()
TTL = 2.0
MAX = 64
HEX = re.compile(r"^[a-f0-9]{64}$")

def deny():
    raise HTTPException(409, "R6_LEASE_DENIED")

def no_store(value):
    return JSONResponse(value, headers={"Cache-Control":"no-store, max-age=0",
                                        "Referrer-Policy":"no-referrer"})

@dataclass(frozen=True)
class Binding:
    jti: str
    actor: str
    tenant: str
    station: str
    patient: int
    case: int
    pair: tuple
    digest: str
    generation: int

@dataclass
class Pending:
    binding: Binding
    peer: subprocess.Popen
    expires: float

class Book:
    def __init__(self):
        self.lock = threading.RLock()
        self.challenges = {}
        self.leases = {}
        self.generation = 0

    def prune(self):
        now=time.monotonic()
        for store in (self.challenges,self.leases):
            for key, entry in tuple(store.items()):
                if entry.expires<=now or entry.peer.poll() is not None:
                    store.pop(key,None)

    def register(self,peer):
        # Internal LAB supervisor registration only; never a public endpoint.
        with self.lock:
            self.prune()
            if peer.poll() is not None or len(self.challenges)+len(self.leases)>=MAX:
                deny()
            key=secrets.token_hex(32)
            self.challenges[key]=Pending(None,peer,time.monotonic()+10)
            return key

    def invalidate(self):
        # Explicit context generation boundary. Production event source is not
        # implemented by this lab, and a silent ABA between samples is unproven.
        with self.lock:
            self.generation+=1
            self.challenges.clear()
            self.leases.clear()

    def issue(self,challenge,binding):
        with self.lock:
            self.prune()
            entry=self.challenges.pop(challenge,None)
            if entry is None or binding.generation!=self.generation:
                deny()
            key=secrets.token_hex(32)
            self.leases[key]=Pending(binding,entry.peer,time.monotonic()+TTL)
            return key

    def consume(self,key,binding):
        # Atomic burn before comparison; mismatches cannot be retried.
        with self.lock:
            self.prune()
            entry=self.leases.pop(key,None)
            if (entry is None or entry.binding!=binding or
                    binding.generation!=self.generation or entry.peer.poll() is not None):
                deny()

book=Book()

class LeaseRequest(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    challenge: str = Field(min_length=64,max_length=64)
    from_ordinal: int
    to_ordinal: int

def binding(request,actor,db,patient_id,case_id,body):
    if str(settings.ENVIRONMENT).lower()!="test" or os.environ.get("DC_D5_ALT03")!="1":
        raise HTTPException(404,"LAB unavailable")
    jti=getattr(request.state,"authenticated_access_jti",None)
    if not isinstance(jti,str) or not jti or len(jti)>128:
        raise HTTPException(401,"SESSION_REQUIRED")
    # Capture generation BEFORE fresh authorization, so a concurrent
    # invalidate cannot resurrect an in-flight check.
    with book.lock:
        generation=book.generation
    r=presenter_authority(patient_id,case_id,body.from_ordinal,body.to_ordinal,
                          request,db,actor)
    value=json.loads(r.body)
    scope=value["scope"]
    digest=hashlib.sha256(json.dumps(value["projection"],sort_keys=True,
                                    separators=(",",":")).encode()).hexdigest()
    return Binding(jti,scope["actorId"],scope["tenantId"],scope["workstationId"],
                   patient_id,case_id,(body.from_ordinal,body.to_ordinal),digest,generation)

@router.post("/presenter-lease/issue/{patient_id}/{case_id}",include_in_schema=False)
def issue(patient_id:int,case_id:int,body:LeaseRequest,request:Request,
          db=Depends(database.get_db),actor=Depends(get_current_user)):
    if not HEX.fullmatch(body.challenge):
        deny()
    b=binding(request,actor,db,patient_id,case_id,body)
    key=book.issue(body.challenge,b)
    return no_store({"lease":key,"expiresInMs":2000})

@router.post("/presenter-lease/consume/{patient_id}/{case_id}",include_in_schema=False)
def consume(patient_id:int,case_id:int,body:LeaseRequest,request:Request,
            db=Depends(database.get_db),actor=Depends(get_current_user)):
    if not HEX.fullmatch(body.challenge):
        deny()
    b=binding(request,actor,db,patient_id,case_id,body)
    book.consume(body.challenge,b)
    return no_store({"accepted":True})

def run_lease_tests(base,h,hdr,t,raw,raw2,ft,fraw,lt,p,cid,p2,cid2,
                    aid,sid,login_password,token,clinical_digest,original_digest):
    results={}
    peers=[]
    out=Path(os.environ["DC_EVIDENCE"])/"d5-alt03.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    def check(name,ok):
        results[name]=bool(ok)
        print("D5_ALT03_"+name+"="+("PASS" if ok else "FAIL"),flush=True)
        assert ok,name
    def peer():
        # No payload, token, credentials, or secret inherited by the child.
        q=subprocess.Popen([sys.executable,"-I","-c","import sys;sys.stdin.buffer.read()"],
                           stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,close_fds=True,env={"PATH":os.environ["PATH"]})
        peers.append(q)
        return q,book.register(q)
    def stop(q):
        if q.stdin and not q.stdin.closed:q.stdin.close()
        try:q.wait(timeout=3)
        except subprocess.TimeoutExpired:q.kill();q.wait(timeout=3)
    def post(op,key,headers=h,patient=p,case=cid,pair=(0,1),extra=None):
        body={"challenge":key,"from_ordinal":pair[0],"to_ordinal":pair[1]}
        if extra:body.update(extra)
        with httpx.Client(base_url=base,timeout=10,trust_env=False) as c:
            return c.post(f"/api/ortho/presenter-lease/{op}/{patient}/{case}",
                          headers=headers,json=body)
    def new():
        q,c=peer()
        r=post("issue",c)
        assert r.status_code==200
        v=r.json()
        assert set(v)=={"lease","expiresInMs"} and v["expiresInMs"]==2000
        assert HEX.fullmatch(v["lease"]) and "no-store" in r.headers["cache-control"]
        return q,c,v["lease"]
    try:
        q,c,k=new()
        check("MINIMAL_AND_ONE_USE",post("consume",k).json()=={"accepted":True}
              and post("consume",k).status_code==409 and post("issue",c).status_code==409)
        check("UNREGISTERED_CHALLENGE",post("issue",secrets.token_hex(32)).status_code==409)
        _,c=peer()
        check("UNAUTHENTICATED",post("issue",c,headers={}).status_code==401)
        check("CLINICAL_DENIED",post("issue",c,headers=hdr(lt,raw)).status_code==403)
        check("FOREIGN_TENANT_DENIED",post("issue",c,headers=hdr(ft,fraw)).status_code==403)
        check("CALLER_JTI_REJECTED",post("issue",c,extra={"jti":"fake"}).status_code==422)
        _,_,k=new()
        check("WORKSTATION_SWITCH_BURNS",post("consume",k,headers=hdr(t,raw2)).status_code==409
              and post("consume",k).status_code==409)
        _,_,k=new()
        check("CONTEXT_SWITCH_BURNS",post("consume",k,patient=p2,case=cid2).status_code==409
              and post("consume",k).status_code==409)
        _,_,k=new()
        check("PAIR_SWITCH_BURNS",post("consume",k,pair=(1,2)).status_code==409
              and post("consume",k).status_code==409)
        with database.SessionLocal() as db:
            t2=token(db,db.get(models.User,aid))
        _,_,k=new()
        check("NEW_JTI_BURNS",post("consume",k,headers=hdr(t2,raw)).status_code==409
              and post("consume",k).status_code==409)
        q,_,k=new();stop(q)
        check("SUPERVISOR_EXIT",post("consume",k).status_code==409)
        _,_,k=new();time.sleep(TTL+.1)
        check("EXPIRED",post("consume",k).status_code==409)
        _,_,k=new();book.invalidate()
        check("GENERATION_ABA",post("consume",k).status_code==409)
        # Actual DB permission change, rechecked through existing R6 route.
        _,_,k=new()
        with database.SessionLocal() as db:
            u=db.get(models.User,aid);saved=u.permissions.copy()
            u.permissions={"patients":True,"clinical":False};db.commit()
        try:
            check("LIVE_RBAC_RECHECK",post("consume",k).status_code==403)
        finally:
            book.invalidate()
            with database.SessionLocal() as db:
                db.get(models.User,aid).permissions=saved;db.commit()
        # Real logout on a separate login token; existing auth rejects replay.
        with httpx.Client(base_url=base,timeout=10,trust_env=False) as client:
            login=client.post("/api/auth/login",data={"username":"d5-actor@example.com",
                                                    "password":login_password})
            assert login.status_code==200
            tokens=login.json()
            hh=hdr(tokens["access_token"],raw)
            _,c=peer();r=post("issue",c,headers=hh)
            assert r.status_code==200
            k=r.json()["lease"]
            logout=client.post("/api/auth/logout",headers=hh,
                               json={"refresh_token":tokens["refresh_token"]})
            check("REAL_LOGOUT_REPLAY",logout.status_code==204 and
                  post("consume",k,headers=hh).status_code==401)
        check("CLINICAL_DIGEST_UNCHANGED",clinical_digest()==original_digest)
        check("PROCESS_UID_NONROOT",os.geteuid()!=0)
        assert len(results)==17
    finally:
        book.invalidate()
        for q in peers:stop(q)
        report={"head":os.environ["GITHUB_SHA"],"scope":"LINUX_REAL_R6_HTTP_LEASE_LAB",
                "results":results,"peerCleanup":all(q.poll() is not None for q in peers),
                "windowsRestrictedToken":False,"browserBinding":False,
                "nativePayload":False,"physical":False}
        out.write_text(json.dumps(report,indent=2))
        print("D5_ALT03_REPORT",json.dumps(report,sort_keys=True),flush=True)


def run_native_binding(base,raw,password,p,cid,aid,clinical_digest,before):
    """R3 actual R6 HTTP login -> one-use lease on owned Windows IPC child.
    Real headful browser HWND from its private process tree, not page input.
    No clinical payload, no physical display certification, no production route."""
    import ctypes
    import psutil
    from playwright.sync_api import sync_playwright
    from backend.routers.workstation_mode import WORKSTATION_COOKIE
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from lot07_d5_native_target import NativeWindows,PractitionerAnchor
    from lot07_d5_native_ipc import Inbox,send
    assert os.name=="nt" and os.environ.get("DC_D5_R3")=="1"
    n=NativeWindows(); results={}; peers=[]; anchor=None
    standard_required=bool(os.environ.get("DC_D5_STANDARD_SID"))
    installed=bool(getattr(sys,"frozen",False))
    assert installed==(os.environ.get("DC_D5_INSTALLED")=="1")
    owner=psutil.Process().username().casefold()
    if standard_required:assert not ctypes.windll.shell32.IsUserAnAdmin()
    report={"head":os.environ["GITHUB_SHA"],"scope":"R3_WINDOWS_REAL_HTTP_NATIVE_HIDDEN","checks":results,
            "physical":False,"visiblePatientRendering":False,"clinicalPayload":False,"standardUser":not bool(ctypes.windll.shell32.IsUserAnAdmin()),"installedRuntime":installed}
    out=Path(os.environ["DC_EVIDENCE"])/"d5-r3.json"
    def check(name,ok):
        results[name]=bool(ok)
        print("D5_R3_"+name+"="+("PASS" if ok else "FAIL"),flush=True)
        assert ok,name
    from contextlib import contextmanager, ExitStack
    @contextmanager
    def external_dll_search():
        if not installed:
            yield
            return
        kernel=ctypes.windll.kernel32
        setdir=kernel.SetDllDirectoryW
        setdir.argtypes=[ctypes.c_wchar_p];setdir.restype=ctypes.c_int
        assert setdir(None),"D5_R8_EXTERNAL_DLL_RESET"
        try:yield
        finally:assert setdir(str(Path(sys._MEIPASS))),"D5_R8_INTERNAL_DLL_RESTORE"
    def spawn(mode="bound"):
        assert mode in ("bound","bound-logical-fixture")
        if mode!="bound":assert installed and standard_required and report.get("monitorCount")==1
        keep={"SYSTEMROOT","WINDIR","PATH","TEMP","TMP","SYSTEMDRIVE","COMSPEC"}
        # The Windows venv python.exe is a redirector: Popen may identify
        # that launcher rather than the process which owns the Win32 HWND.
        # The IPC child requires only the standard library. Launch the exact
        # qualified base CPython directly; never accept a self-reported alternate PID.
        if installed:
            interpreter=Path(os.environ["DC_D5_BASE_PYTHON"]).resolve(strict=True)
            assert interpreter.name.lower()=="python.exe"
            assert hashlib.sha256(interpreter.read_bytes()).hexdigest()==os.environ["DC_D5_BASE_PYTHON_SHA256"]
        else:
            interpreter=(Path(sys.base_prefix)/"python.exe").resolve(strict=True)
            assert interpreter==Path(sys._base_executable).resolve(strict=True)
        assert sys.version_info[:3]==(3,12,10)
        with external_dll_search():
            q=subprocess.Popen([str(interpreter),"-E","-s","-B",str(Path(__file__).with_name("lot07_d5_native_ipc.py")),"--child",mode],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
                env={k:v for k,v in os.environ.items() if k.upper() in keep})
        peers.append(q)
        box=Inbox(q.stdout); hello=box.get(5)
        valid_schema=set(hello)=={"event","pid","nonce","mode"} and hello.get("event")=="hello" and hello.get("mode")==mode
        pid_match=type(hello.get("pid")) is int and hello["pid"]==q.pid
        nonce_valid=isinstance(hello.get("nonce"),str) and HEX.fullmatch(hello["nonce"]) is not None
        executable_match=Path(psutil.Process(q.pid).exe()).resolve()==interpreter
        # Diagnostics contain booleans only; never log the IPC nonce.
        print("D5_R3_IPC_HELLO_CHECK "+json.dumps({"schema":valid_schema,"pid":pid_match,"nonce":nonce_valid,"executable":executable_match}),flush=True)
        assert valid_schema and pid_match and nonce_valid and executable_match,"IPC_HELLO_IDENTITY"
        check("NATIVE_PEER_EXACT_PROCESS",q.poll() is None)
        if standard_required:check("NATIVE_PEER_SAME_STANDARD_ACCOUNT",psutil.Process(q.pid).username().casefold()==owner)
        return q,box,hello["nonce"]
    def stop(q):
        if q.stdin and not q.stdin.closed:q.stdin.close()
        try:q.wait(timeout=5)
        except subprocess.TimeoutExpired:q.kill();q.wait(timeout=5)
        if q.stdout and not q.stdout.closed:q.stdout.close()
    def arm(q,nonce,hwnd,pid):
        send(q.stdin,{"v":2,"nonce":nonce,"seq":1,"op":"arm","hwnd":hwnd,"pid":pid})
    try:
        with ExitStack() as stack:
            with external_dll_search():pw=stack.enter_context(sync_playwright())
            parent=psutil.Process()
            prior={x.pid for x in parent.children(recursive=True)}
            exe=Path(pw.chromium.executable_path).resolve()
            browser_env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","SYSTEMDRIVE","USERPROFILE","HOME","APPDATA","LOCALAPPDATA","TEMP","TMP","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PUBLIC"}}
            browser=pw.chromium.launch(headless=False,chromium_sandbox=True,env=browser_env,
              # Explicit Chromium policy: do not let Playwright translate the bypass list.
              # Remove implicit loopback bypass, then allow only the exact synthetic origin.
              args=["--proxy-server=http://127.0.0.1:1",
                    "--proxy-bypass-list=<-loopback>;"+base.removeprefix("http://"),
                    "--disable-background-networking","--disable-sync","--disable-quic",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                    "--window-position=40,40","--window-size=800,600"])
            try:
                ctx=browser.new_context(no_viewport=True,service_workers="block")
                # The browser route guard remains independent of the native proxy policy.
                ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(base+"/") else route.abort())
                ctx.add_cookies([{"name":WORKSTATION_COOKIE,"value":raw,"url":base,"httpOnly":True}])
                login=ctx.request.post(base+"/api/auth/login",form={"username":"d5-actor@example.com","password":password})
                check("REAL_BROWSER_LOGIN",login.status==200 and ctx.request.get(base+"/api/auth/me").json()["id"]==aid)
                page=ctx.new_page()
                if installed:
                    manifest=ctx.request.get(base+"/build-manifest.json")
                    check("INSTALLED_FRONTEND_HEAD",manifest.status==200 and manifest.json()["commit"]==os.environ["GITHUB_SHA"] and manifest.json()["mode"]=="rehearsal")
                    response=page.goto(base+"/login",wait_until="domcontentloaded")
                    page.locator("#root").wait_for(state="attached",timeout=15000)
                    page.wait_for_function("()=>document.querySelector('#root')?.childElementCount>0",timeout=15000)
                    check("INSTALLED_PRODUCT_SHELL",response is not None and response.ok and page.url.startswith(base+"/"))
                page.goto(base+"/health")
                check("PAGE_AUTHENTICATED_SAME_CONTEXT",page.evaluate("async()=>{const r=await fetch('/api/auth/me',{cache:'no-store'});return r.ok?(await r.json()).id:null}")==aid)
                title="DC-D5-SYNTHETIC-"+secrets.token_hex(16)
                page.evaluate("(value)=>document.title=value",title)
                def locate():
                    ct,wt=n.ct,n.wt
                    cb=ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
                    n._sig(n.u,"EnumWindows",[cb,wt.LPARAM],wt.BOOL)
                    n._sig(n.u,"GetWindowTextW",[wt.HWND,wt.LPWSTR,ct.c_int],ct.c_int)
                    pids=set()
                    for proc in parent.children(recursive=True):
                        try:
                            if proc.pid not in prior and Path(proc.exe()).resolve()==exe and not any(x.startswith("--type=") for x in proc.cmdline()):
                                pids.add(proc.pid)
                        except (psutil.NoSuchProcess,psutil.AccessDenied):continue
                    matches=[]
                    @cb
                    def collect(hwnd,_):
                        pid=wt.DWORD();n.u.GetWindowThreadProcessId(hwnd,ct.byref(pid))
                        text=ct.create_unicode_buffer(512);n.u.GetWindowTextW(hwnd,text,512)
                        if pid.value in pids and n.u.IsWindowVisible(hwnd) and text.value.startswith(title):
                            matches.append((int(hwnd),pid.value))
                        return True
                    if not n.u.EnumWindows(collect,0):raise RuntimeError("ENUM_WINDOWS_FAILED")
                    return matches
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    matches=locate()
                    if len(matches)==1:break
                    page.wait_for_timeout(100)
                check("UNIQUE_OWNED_BROWSER_HWND",len(matches)==1)
                hwnd,pid=matches[0]
                if standard_required:check("BROWSER_SAME_STANDARD_ACCOUNT",psutil.Process(pid).username().casefold()==owner)
                anchor=PractitionerAnchor(n,hwnd,pid)
                state=anchor.state()
                check("KERNEL_PID_HWND_SESSION",state.pid==pid and state.hwnd==hwnd)
                report["monitorCount"]=len(n.monitors())
                def post(op,key,client=ctx.request):
                    return client.post(base+f"/api/ortho/presenter-lease/{op}/{p}/{cid}",data={"challenge":key,"from_ordinal":0,"to_ordinal":1})
                q,box,nonce=spawn()
                key=book.register(q)
                unauth=pw.request.new_context()
                try:check("UNAUTHENTICATED_LEASE_DENIED",post("issue",key,unauth).status==401)
                finally:unauth.dispose()
                issued=post("issue",key)
                check("OWNED_NATIVE_PEER_LEASE",issued.status==200 and set(issued.json())=={"lease","expiresInMs"})
                lease=issued.json()["lease"]
                consumed=post("consume",lease)
                check("LEASE_CONSUMED_BEFORE_ARM",consumed.status==200 and consumed.json()=={"accepted":True})
                assert anchor.state()==state
                arm(q,nonce,hwnd,pid)
                result=box.get(5)
                if report["monitorCount"]==1:
                    check("MONO_NATIVE_DENIED",result=={"event":"terminal","reason":"TARGET_DENIED","staged":False,"cleanup":True,"failure":False})
                elif result.get("event")=="armed":
                    send(q.stdin,{"v":2,"nonce":nonce,"seq":2,"op":"revoke"})
                    terminal=box.get(5)
                    check("DUAL_HIDDEN_REVOKE",terminal["event"]=="terminal" and terminal["reason"] in ("REVOKED","TARGET_OR_LEASE_LOST") and terminal["cleanup"] and not terminal["failure"])
                else:
                    check("AMBIGUOUS_TARGET_DENIED",result["event"]=="terminal" and not result["staged"] and result["cleanup"] and not result["failure"])
                stop(q)
                check("LEASE_REPLAY_DENIED",post("consume",lease).status==409)
                if installed and standard_required and report["monitorCount"]==1:
                    # R11: positive logical topology, same real HTTP/session,
                    # installed PE, private IPC and actual hidden Win32 readback.
                    # Never substitute this for native recipient attestation.
                    report["logicalFixtureDual"]=True
                    report["nativeDualVerified"]=False
                    def logical_roundtrip(action,reason):
                        peer,inbox,nonce=spawn("bound-logical-fixture")
                        issued=post("issue",book.register(peer))
                        assert issued.status==200
                        ticket=issued.json()["lease"]
                        consumed=post("consume",ticket)
                        assert consumed.status==200 and consumed.json()=={"accepted":True}
                        assert anchor.state()==state
                        arm(peer,nonce,hwnd,pid)
                        assert inbox.get(5)=={"event":"armed","seq":1}
                        if action is not None:
                            send(peer.stdin,{"v":2,"nonce":nonce,"seq":2,"op":action})
                        terminal=inbox.get(5)
                        assert terminal=={"event":"terminal","reason":reason,"staged":True,
                                          "cleanup":True,"failure":False,"logicalFixture":True,
                                          "markerReadback":True,"clearReadback":True},terminal
                        assert peer.wait(timeout=5)==0
                        stop(peer)
                        assert post("consume",ticket).status==409
                        return True
                    check("LOGICAL_DUAL_LEASE_STAGE_REVOKE_CLEAR",logical_roundtrip("revoke","REVOKED"))
                    check("LOGICAL_DUAL_LEASE_EXPIRY_CLEAR",logical_roundtrip(None,"TARGET_OR_LEASE_LOST"))
                    check("LOGICAL_DUAL_REAL_MOVE_CLEAR",logical_roundtrip("move-hidden","REAL_NATIVE_CHANGE"))
                    # The native branch must still reject, including after fixture success.
                    peer,inbox,nonce=spawn()
                    issued=post("issue",book.register(peer));assert issued.status==200
                    consumed=post("consume",issued.json()["lease"]);assert consumed.status==200
                    arm(peer,nonce,hwnd,pid)
                    check("NATIVE_MONO_STILL_DENIED_AFTER_LOGICAL_DUAL",inbox.get(5)=={"event":"terminal","reason":"TARGET_DENIED","staged":False,"cleanup":True,"failure":False})
                    stop(peer)
                q,box,nonce=spawn()
                # A genuine kernel HWND paired with the wrong PID must fail closed.
                arm(q,nonce,hwnd,q.pid)
                bad=box.get(5)
                check("WRONG_PRACTITIONER_PID_DENIED",bad=={"event":"terminal","reason":"ANCHOR_OR_TARGET_DENIED","staged":False,"cleanup":True,"failure":False})
                stop(q)
                q,box,nonce=spawn()
                issued=post("issue",book.register(q))
                assert issued.status==200
                logout=ctx.request.post(base+"/api/auth/logout",data={"refresh_token":login.json()["refresh_token"]})
                check("REAL_LOGOUT_DENIES_NATIVE_LEASE",logout.status==204 and post("consume",issued.json()["lease"]).status==401)
                q.stdin.close()
                check("NO_ARM_WITHOUT_LEASE",box.get(5)=={"event":"terminal","reason":"NO_VALID_ARM","staged":False,"cleanup":True,"failure":False})
                stop(q)
                ctx.close()
            finally:browser.close()
        check("CLINICAL_DIGEST_UNCHANGED",clinical_digest()==before)
    finally:
        if anchor:anchor.close()
        book.invalidate()
        for q in peers:stop(q)
        report["peerCleanup"]=all(q.poll() is not None for q in peers)
        out.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print("D5_R3_REPORT",json.dumps(report,sort_keys=True),flush=True)
