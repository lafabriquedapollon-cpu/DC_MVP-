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
