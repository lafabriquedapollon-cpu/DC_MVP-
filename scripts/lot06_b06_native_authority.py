"""Disposable hosted Windows B06 authority fixture. NOT a clinical issuer.
Uses the existing commissioning pipe primitives without changing that service.
The fixed synthetic policy is provisioned outside the untrusted client.
No physical TPM, human-presence proof or production installation. Same-host LAB recovery only.
"""
import dataclasses
import hashlib
import importlib.util
import json
import pathlib
import re
import secrets
import sys
import time
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from sqlcipher3 import dbapi2 as cipher
import win32api
import win32con
import win32file
import win32pipe
import win32security
import win32service
import win32serviceutil
import servicemanager
import pywintypes
from scripts.j5_owner_broker import (
    MAX,FIRST,REJECT_REMOTE,pipe_acl,read,write,encode,sid,sid_text,user_sid,require,unique
)

from scripts.lot06_b06_desktop_lab import (DesktopProof,SignedDesktopPolicy,verify_revocation,
    LAB_ROUTE,PRODUCT_REHEARSAL_ROUTE)
from scripts.lot06_b06_anchor_lab import (Client as AnchorClient,Service as AnchorService,
    protected_create,protected_read,raw_public,raw_private,durable_write)

from scripts.lot06_b06_native_rpc import (OPERATIONS,signed_response,EVIDENCE_PROFILE,
    verify_capture_manifest,observation_digest,observation_bytes,capture_bytes)

NAME="DigitalCrownB06AuthorityLab"
MODE="B06_SYNTHETIC_ONLY"
FIXTURE_CONTEXT={"tenant":1,"staff":2,"patient":3,"station":"lab-station",
                 "session_hash":"a"*64,"nonce":"b"*64,"route":"/lab/denial"}


def load_boundary():
    base=pathlib.Path(sys._MEIPASS) if getattr(sys,"frozen",False) else pathlib.Path(__file__).resolve().parents[1]/"backend/services"
    spec=importlib.util.spec_from_file_location("b06_native_boundary",base/"imaging_acquisition_denial_proof_v15.py")
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module


def config(path):
    p=pathlib.Path(path)
    require(p.is_absolute() and p.is_file() and not p.is_symlink(),"CONFIG_PATH")
    c=json.loads(p.read_text(encoding="utf-8"),object_pairs_hook=unique)
    require(set(c) in ({"mode","client_sid","service_sid","pipe","context"}, {"mode","client_sid","service_sid","pipe","policy","anchor","startup"}) and c["mode"]==MODE,"CONFIG_SCHEMA")
    if "policy" in c:
        require(type(c["policy"]) is dict and (set(c["policy"])=={"public_key"} or
                (set(c["policy"])=={"public_key","profile"} and c["policy"]["profile"] in ("PRODUCT_REHEARSAL",EVIDENCE_PROFILE)))
                and type(c["anchor"]) is dict and c["startup"] in ("initialize","resume"),"INTEGRATED_CONFIG")
    else:
        require(c["context"]==FIXTURE_CONTEXT,"FIXTURE_ONLY")
    require(re.fullmatch(r"\\\\\.\\pipe\\dc-b06-lab-[a-f0-9]{32}",c["pipe"]) is not None,"PIPE_NAME")
    require(sid_text(sid(c["client_sid"]))==c["client_sid"] and
            sid_text(sid(c["service_sid"]))==c["service_sid"] and
            c["client_sid"]!=c["service_sid"],"DISTINCT_PRINCIPAL")
    return c,p.parent/"state"


class FixtureAuthority:
    """A single trusted process owns a fresh, encrypted audit fixture.
    Legacy fixture shares the ledger rollback domain; integrated mode uses a
    separate OS-protected observer, not hardware or complete recovery proof.
    Integrated LAB keys are DPAPI-sealed under the existing service ACL.
    Legacy keys remain ephemeral. No key bytes are returned or logged.
    """
    def __init__(self,root,context=None,anchor=None,policy_config=None,client_sid=None,startup="initialize",service_sid=None):
        self.b=load_boundary()
        # Profile is selected by the isolated SCM controller, never by an HTTP/pipe caller.
        self.evidence=policy_config is not None and policy_config.get("profile")==EVIDENCE_PROFILE
        route=PRODUCT_REHEARSAL_ROUTE if policy_config is not None and policy_config.get("profile") in ("PRODUCT_REHEARSAL",EVIDENCE_PROFILE) else LAB_ROUTE
        self.product=route==PRODUCT_REHEARSAL_ROUTE
        self.policy=SignedDesktopPolicy(root.parent/"desktop-policy.json",policy_config["public_key"],client_sid,self.b,expected_route=route) if policy_config is not None else None
        self.expected=self.policy.context if self.policy is not None else self.b.Context(**context)
        self.desktop=DesktopProof(self.expected,self.policy.credential) if self.policy is not None else None
        self.anchor=AnchorClient(anchor,self.b) if anchor is not None else None
        require((self.desktop is None)==(self.anchor is None),"ANCHOR_REQUIRED")
        if self.anchor is not None:
            if startup=="initialize":
                require(self.anchor.current()=={"seq":0,"anchor":"0"*64},"ANCHOR_GENESIS")
            # Prove this service cannot directly read the observer state.
            try:
                with (root.parent/"anchor-state"/"anchor.db").open("rb") as f:
                    f.read(1)
            except PermissionError:
                pass
            else:
                raise ValueError("ANCHOR_DIRECT_ACCESS")
        require(root.is_dir() and not root.is_symlink(),"STATE_PATH")
        self.capture_root=root.parent if self.evidence else None
        self.path=root/"audit.db"
        self.pub=root/"authority.pub"
        sealed=root/"authority.dpapi"
        require(startup in ("initialize","resume"),"AUTHORITY_STARTUP")
        if self.policy is not None:
            from scripts.lot06_b06_desktop_lab import policy_bytes
            self.admission_digest=hashlib.sha256(policy_bytes(self.policy.baseline)).hexdigest()
            scope=("DC/B06/authority/LAB/"+service_sid+"/"+client_sid+"/"+anchor["public_key"]+"/"+
                   self.admission_digest).encode("ascii")
            if self.evidence:
                self.capture_manifest=self.read_capture()
                scope+=b"/"+EVIDENCE_PROFILE.encode("ascii")+b"/"+hashlib.sha256(capture_bytes(self.capture_manifest)).hexdigest().encode("ascii")
        if startup=="resume":
            require(self.anchor is not None and all(p.is_file() and not p.is_symlink()
                    for p in (self.path,self.pub,sealed)),"AUTHORITY_RESUME_FILES")
            require(not any(root.glob("*.pending")),"AUTHORITY_PENDING")
            raw=protected_read(sealed,scope,64)
            self.key=raw[:32].hex()
            self.signer=Ed25519PrivateKey.from_private_bytes(raw[32:])
            require(self.pub.read_bytes()==raw_public(self.signer),"AUTHORITY_KEY_CHANGED")
            with closing(self.connect()) as db:
                require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"AUTHORITY_DB_INTEGRITY")
            recovered=self.checked_state()
            self.desktop.used=recovered["total"]!=0
            if recovered["revoked"]:
                self.desktop.revoke()
        else:
            require(not any(root.iterdir()),"FRESH_FIXTURE_REQUIRED")
            self.key=secrets.token_hex(32)
            self.signer=Ed25519PrivateKey.generate()
            if self.anchor is not None:
                protected_create(sealed,scope,bytes.fromhex(self.key)+raw_private(self.signer))
            with closing(self.connect()) as db:
                db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY, payload BLOB NOT NULL, digest TEXT NOT NULL, anchor TEXT NOT NULL, epoch INTEGER NOT NULL, used INTEGER NOT NULL CHECK(used IN(0,1)))")
                db.execute("CREATE TABLE revocation(id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER NOT NULL, envelope BLOB NOT NULL, digest TEXT NOT NULL, anchor TEXT NOT NULL)")
                if self.evidence:
                    db.execute("CREATE TABLE observation(id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB NOT NULL, digest TEXT NOT NULL, anchor TEXT NOT NULL)")
                db.commit()
            if self.anchor is not None:
                self.checked_state()
            durable_write(self.pub,raw_public(self.signer))

    def connect(self):
        db=cipher.connect(str(self.path))
        db.execute("PRAGMA key = \"x'%s'\"" % self.key)
        ver=db.execute("PRAGMA cipher_version").fetchone()
        require(ver is not None and bool(ver[0]),"SQLCIPHER_REQUIRED")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def read_capture(self):
        manifest=self.capture_root/"synthetic-capture.json"
        image=self.capture_root/"synthetic-capture.png"
        require(all(p.is_file() and not p.is_symlink() for p in (manifest,image)),"CAPTURE_FILES")
        with manifest.open("rb") as f:
            raw=f.read(8193)
        require(len(raw)<=8192,"CAPTURE_MANIFEST_SIZE")
        body=verify_capture_manifest(json.loads(raw,object_pairs_hook=unique),self.policy.pin,
                                     dataclasses.asdict(self.expected),self.admission_digest)
        with image.open("rb") as f:
            content=f.read(65537)
        require(content.startswith(b"\x89PNG\r\n\x1a\n") and len(content)==body["byte_size"] and
                hashlib.sha256(content).hexdigest()==body["sha256"],"CAPTURE_BYTES")
        return body

    def ledger_state(self):
        """Recompute the entire bounded fixture chain, not just counters."""
        b=self.b
        with closing(self.connect()) as db:
            rows=db.execute("SELECT seq,payload,digest,anchor,epoch,used FROM audit").fetchall()
            revs=db.execute("SELECT id,seq,envelope,digest,anchor FROM revocation").fetchall()
            observations=db.execute("SELECT id,payload,digest,anchor FROM observation").fetchall() if self.evidence else []
        require(len(rows)<=1 and len(revs)<=1,"LEDGER_CARDINALITY")
        seq,head,total,used=0,"0"*64,len(rows),0
        if rows:
            n,payload,digest,stored,epoch,used=rows[0]
            r=b.decode(payload)
            event=json.dumps(["B06_LAB_ACCESS_DENIED",dataclasses.asdict(self.expected),1],
                             sort_keys=True,separators=(",",":")).encode("ascii")
            require(n==1 and epoch==1 and used in (0,1) and r.context==self.expected and
                    r.sequence==1 and r.policy_epoch==1 and r.previous_anchor=="0"*64 and
                    r.ledger_digest==digest==hashlib.sha256(event).hexdigest() and
                    stored==r.anchor==b.next_anchor(head,1,digest,1),"LEDGER_DENIAL_INTEGRITY")
            seq,head=1,stored
            if used:
                seq=2
                head=b.next_anchor(head,seq,hashlib.sha256(b"DC/B06/CONSUMED/LAB/v1\x00"+payload).hexdigest(),1)
        require(len(observations)<=1,"OBSERVATION_CARDINALITY")
        if observations:
            ident,payload,digest,stored=observations[0]
            manifest=self.read_capture()
            require(manifest==self.capture_manifest and ident==1 and seq==2 and used==1 and
                    digest==observation_digest(manifest) and stored==b.next_anchor(head,3,digest,1) and
                    payload==observation_bytes(manifest,head,stored),"OBSERVATION_LEDGER_INTEGRITY")
            seq,head=3,stored
        if revs:
            require(self.policy is not None,"REVOCATION_POLICY")
            ident,n,raw,digest,stored=revs[0]
            verified,expected=verify_revocation(self.policy,json.loads(raw),submission=False)
            require(ident==1 and n==seq+1 and raw==verified and digest==expected and
                    stored==b.next_anchor(head,n,digest,1),"REVOCATION_INTEGRITY")
            seq,head=n,stored
        return {"seq":seq,"anchor":head,"total":total,"used":used,"revoked":bool(revs)}

    def checked_state(self):
        state=self.ledger_state()
        if self.anchor is not None:
            require(self.anchor.current()=={"seq":state["seq"],"anchor":state["anchor"]},
                    "ANCHOR_DIVERGENCE")
        return state

    def require_active(self):
        if self.policy is not None:
            self.policy.require_active()
            require(not self.checked_state()["revoked"],"POLICY_DURABLY_REVOKED")

    def status(self):
        with closing(self.connect()) as db:
            total,used=db.execute("SELECT COUNT(*),COALESCE(SUM(used),0) FROM audit").fetchone()
        result={"mode":MODE,"clinical_enabled":False,"audit_count":total,"consumed":used,
                "independent_anchor":self.anchor is not None}
        if self.anchor is not None:
            observed=self.anchor.current()
            try:
                state=self.ledger_state()
                consistent=observed=={"seq":state["seq"],"anchor":state["anchor"]}
                revoked=state["revoked"]
            except Exception:
                consistent=False
                revoked=True
            result.update(anchor_scope="OS_LAB_ONLY",anchor_seq=observed["seq"],
                anchor_consistent=consistent,revoked=revoked if consistent else None)
        return result

    def revoke(self,envelope):
        require(self.policy is not None and self.anchor is not None,"REVOCATION_LAB_ONLY")
        raw,digest=verify_revocation(self.policy,envelope)
        state=self.checked_state()
        require(not state["revoked"],"REVOCATION_ALREADY_COMMITTED")
        seq=state["seq"]+1
        previous=state["anchor"]
        head=self.b.next_anchor(previous,seq,digest,1)
        # Single SCM request loop serializes challenge, issue, consume and revoke.
        # A failed commit/extend leaves no successful ACK; divergence fails closed.
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO revocation VALUES(1,?,?,?,?)",(seq,raw,digest,head))
            db.commit()
        require(self.ledger_state()["anchor"]==head,"REVOCATION_LEDGER_READBACK")
        self.anchor.extend(seq,previous,digest,1)
        observed=self.checked_state()
        require(observed["revoked"] and observed["anchor"]==head,"REVOCATION_DURABLE_READBACK")
        self.desktop.revoke()
        return {"revoked":True,"anchor_seq":seq,"anchor":head}

    def issue(self,context):
        self.require_active()
        b=self.b
        require(type(context) is dict,"CONTEXT_SCHEMA")
        ctx=b.Context(**context)
        require(b._context_valid(ctx) and ctx==self.expected,"POLICY_DENIED")
        if self.anchor is not None:
            require(self.anchor.current()=={"seq":0,"anchor":"0"*64},"ANCHOR_NOT_FRESH")
        now=int(time.time())
        event=json.dumps(["B06_LAB_ACCESS_DENIED",dataclasses.asdict(self.expected),1],
                         sort_keys=True,separators=(",",":")).encode("ascii")
        digest=hashlib.sha256(event).hexdigest()
        anchor=b.next_anchor("0"*64,1,digest,1)
        receipt=b.Receipt(ctx,1,1,now,now+30,digest,"0"*64,anchor)
        payload=b.canonical(receipt)
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            require(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0]==0,"ALREADY_ISSUED")
            db.execute("INSERT INTO audit VALUES(1,?,?,?,?,0)",(payload,digest,anchor,1))
            db.commit()
        with closing(self.connect()) as db:
            row=db.execute("SELECT payload,digest,anchor,epoch,used FROM audit WHERE seq=1").fetchone()
        require(row==(payload,digest,anchor,1,0),"AUDIT_READBACK")
        if self.anchor is not None:
            require(self.anchor.extend(1,"0"*64,digest,1)=={"seq":1,"anchor":anchor},
                    "ISSUE_ANCHOR")
        # Sign only after commit, independent connection readback and LAB observer extension.
        return {"payload":payload.hex(),"signature":self.signer.sign(payload).hex()}

    def accept(self,r):
        self.require_active()
        b=self.b
        payload=b.canonical(r)
        if self.anchor is not None and self.anchor.current()!={"seq":r.sequence,"anchor":r.anchor}:
            return False
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT seq,payload,digest,anchor,epoch,used FROM audit WHERE seq=1").fetchone()
            if not row or row[1]!=payload or row[5]!=0 or not b.checkpoint_matches(
                    r,ledger_sequence=row[0],ledger_digest=row[2],
                    observed_anchor=row[3],policy_epoch=row[4]):
                return False
            cursor=db.execute("UPDATE audit SET used=1 WHERE seq=1 AND used=0")
            require(cursor.rowcount==1,"NONCE_CAS")
            db.commit()
        with closing(self.connect()) as db:
            if db.execute("SELECT used FROM audit WHERE seq=1").fetchone()!=(1,):
                return False
        if self.anchor is not None:
            digest=hashlib.sha256(b"DC/B06/CONSUMED/LAB/v1\x00"+payload).hexdigest()
            self.anchor.extend(2,r.anchor,digest,1)
        self.require_active()
        return True

    def observe_capture(self,payload):
        # Separate LAB evidence only; the earlier denial never grants access.
        require(self.evidence and set(payload)=={"capture","sha256"},"OBSERVATION_PROFILE")
        self.require_active()
        manifest=self.read_capture()
        require(manifest==self.capture_manifest and payload=={k:manifest[k] for k in ("capture","sha256")},
                "OBSERVATION_CAPTURE_BINDING")
        state=self.checked_state()
        require(state["seq"]==2 and state["used"]==1,"OBSERVATION_ONE_SHOT")
        digest=observation_digest(manifest)
        head=self.b.next_anchor(state["anchor"],3,digest,1)
        raw=observation_bytes(manifest,state["anchor"],head)
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO observation VALUES(1,?,?,?)",(raw,digest,head))
            db.commit()
        require(self.ledger_state()["anchor"]==head,"OBSERVATION_READBACK")
        require(self.anchor.extend(3,state["anchor"],digest,1)=={"seq":3,"anchor":head},"OBSERVATION_ANCHOR")
        self.require_active()
        return {"payload":raw.hex(),"signature":self.signer.sign(raw).hex()}

    def dispatch(self,operation,payload):
        require(type(payload) is dict,"PAYLOAD")
        if operation=="read_synthetic_observation" and self.evidence:
            self.require_active()
            manifest=self.read_capture()
            require(manifest==self.capture_manifest and payload=={k:manifest[k] for k in ("capture","sha256")},
                    "OBSERVATION_READ_BINDING")
            state=self.checked_state()
            require(state["seq"]==3 and state["used"]==1,"OBSERVATION_READ_STATE")
            with closing(self.connect()) as db:
                row=db.execute("SELECT payload,anchor FROM observation WHERE id=1").fetchone()
            require(row is not None and row[1]==state["anchor"],"OBSERVATION_READBACK")
            self.require_active()
            return {"payload":row[0].hex(),"signature":self.signer.sign(row[0]).hex()}
        if operation=="observe_synthetic" and self.evidence:
            return self.observe_capture(payload)
        if operation=="status" and not payload:
            return self.status()
        if operation=="revoke" and set(payload)=={"envelope"} and self.desktop is not None:
            return self.revoke(payload["envelope"])
        if operation=="challenge" and not payload and self.desktop is not None:
            self.require_active()
            return self.desktop.challenge()
        if operation=="issue_desktop" and set(payload)=={"patient_id","credential"} and self.desktop is not None:
            self.require_active()
            return self.desktop.authorize_and_issue(payload["patient_id"],payload["credential"],
                lambda ctx:self.issue(dataclasses.asdict(ctx)))
        if operation=="issue" and set(payload)=={"context"} and self.desktop is None:
            return self.issue(payload["context"])
        if operation=="consume" and set(payload)=={"payload","signature"}:
            require(type(payload["payload"]) is str and len(payload["payload"])<=2*self.b.MAX_RECEIPT and
                    type(payload["signature"]) is str and len(payload["signature"])==128,"PROOF_FRAME")
            raw=bytes.fromhex(payload["payload"])
            signature=bytes.fromhex(payload["signature"])
            status=self.b.denial_status_lab(self.expected,raw,signature,
                public_key=self.signer.public_key(),now=int(time.time()),
                verify_durable_and_consume=self.accept)
            return {"accepted":status==403}
        raise ValueError("OPERATION_DENIED")


class Service(win32serviceutil.ServiceFramework):
    _svc_name_=NAME
    _svc_display_name_="Digital Crown B06 isolated LAB authority (NOT CLINICAL)"
    def __init__(self,args):
        super().__init__(args)
        self.stopping=False
    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.stopping=True
    def SvcDoRun(self):
        c,root=config(sys.argv[2])
        token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
        try:
            require(user_sid(token)=="S-1-5-19","LOCAL_SERVICE_REQUIRED")
            groups={sid_text(s):flags for s,flags in win32security.GetTokenInformation(token,win32security.TokenGroups)}
            require(groups.get(c["service_sid"],0)&4,"SERVICE_SID_REQUIRED")
        finally:
            token.Close()
        store=FixtureAuthority(root,c.get("context"),c.get("anchor"),c.get("policy"),c["client_sid"],
                               c.get("startup","initialize"),c["service_sid"])
        h=win32pipe.CreateNamedPipe(c["pipe"],win32pipe.PIPE_ACCESS_DUPLEX|FIRST,
            win32pipe.PIPE_TYPE_MESSAGE|win32pipe.PIPE_READMODE_MESSAGE|win32pipe.PIPE_NOWAIT|REJECT_REMOTE,
            1,MAX,MAX,0,pipe_acl(c["client_sid"],c["service_sid"]))
        try:
            while not self.stopping:
                try:
                    rc=win32pipe.ConnectNamedPipe(h,None)
                    if rc in (231,536):
                        time.sleep(.025)
                        continue
                except pywintypes.error as exc:
                    if exc.winerror in (231,536):
                        time.sleep(.025)
                        continue
                    if exc.winerror!=535:
                        raise
                try:
                    raw=read(h,lambda:self.stopping)
                    win32security.ImpersonateNamedPipeClient(h)
                    try:
                        peer=win32security.OpenThreadToken(win32api.GetCurrentThread(),win32con.TOKEN_QUERY,True)
                        try: actual=user_sid(peer)
                        finally: peer.Close()
                    finally:
                        win32security.RevertToSelf()
                    require(actual==c["client_sid"],"PEER_DENIED")
                    req=json.loads(raw,object_pairs_hook=unique)
                    require(type(req) is dict and set(req)=={"operation","request_id","payload"} and
                        type(req["request_id"]) is str and re.fullmatch("[a-f0-9]{32}",req["request_id"]),
                        "REQUEST_SCHEMA")
                    try:
                        if req["operation"]=="product_exchange":
                            inner=req["payload"]
                            require(store.product and type(inner) is dict and set(inner)=={"operation","payload"}
                                    and (inner["operation"] in OPERATIONS or
                                         (store.evidence and inner["operation"] in ("observe_synthetic","read_synthetic_observation"))),"PRODUCT_EXCHANGE_SCOPE")
                            outcome=signed_response(req,store.dispatch(inner["operation"],inner["payload"]),store.signer)
                        else:
                            require(not store.product or req["operation"] in ("status","revoke"),"PRODUCT_SIGNED_EXCHANGE_REQUIRED")
                            outcome=store.dispatch(req["operation"],req["payload"])
                        result={"ok":True,"request_id":req["request_id"],"result":outcome}
                    except Exception:
                        result={"ok":False,"request_id":req["request_id"],"error":"DENIED"}
                    write(h,encode(result))
                    require(read(h,lambda:self.stopping)==b"ACK","ACK")
                except Exception:
                    # Do not log request data or keys.
                    pass
                finally:
                    try: win32pipe.DisconnectNamedPipe(h)
                    except pywintypes.error: pass
        finally:
            h.Close()


def main():
    if len(sys.argv)!=3 or sys.argv[1] not in ("--service","--anchor-service") or not getattr(sys,"frozen",False):
        raise SystemExit("FROZEN_SYNTHETIC_SERVICE_ONLY")
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(AnchorService if sys.argv[1]=="--anchor-service" else Service)
    servicemanager.StartServiceCtrlDispatcher()


if __name__=="__main__":
    main()
