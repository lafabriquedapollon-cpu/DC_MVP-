"""Disposable hosted Windows B06 authority fixture. NOT a clinical issuer.
Uses the existing commissioning pipe primitives without changing that service.
The fixed synthetic policy is provisioned outside the untrusted client.
No physical TPM, human-presence proof, production installation or restart recovery.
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

from scripts.lot06_b06_desktop_lab import DesktopProof,SignedDesktopPolicy
from scripts.lot06_b06_anchor_lab import Client as AnchorClient,Service as AnchorService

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
    require(set(c) in ({"mode","client_sid","service_sid","pipe","context"}, {"mode","client_sid","service_sid","pipe","policy","anchor"}) and c["mode"]==MODE,"CONFIG_SCHEMA")
    if "policy" in c:
        require(type(c["policy"]) is dict and set(c["policy"])=={"public_key"} and type(c["anchor"]) is dict,"INTEGRATED_CONFIG")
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
    Ephemeral keys are never returned, logged or persisted.
    """
    def __init__(self,root,context=None,anchor=None,policy_config=None,client_sid=None):
        self.b=load_boundary()
        self.policy=SignedDesktopPolicy(root.parent/"desktop-policy.json",policy_config["public_key"],client_sid,self.b) if policy_config is not None else None
        self.expected=self.policy.context if self.policy is not None else self.b.Context(**context)
        self.desktop=DesktopProof(self.expected,self.policy.credential) if self.policy is not None else None
        self.anchor=AnchorClient(anchor,self.b) if anchor is not None else None
        require((self.desktop is None)==(self.anchor is None),"ANCHOR_REQUIRED")
        if self.anchor is not None:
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
        self.path=root/"audit.db"
        self.pub=root/"authority.pub"
        require(not self.path.exists() and not self.pub.exists(),"FRESH_FIXTURE_REQUIRED")
        self.key=secrets.token_hex(32)
        self.signer=Ed25519PrivateKey.generate()
        with closing(self.connect()) as db:
            db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY, payload BLOB NOT NULL, digest TEXT NOT NULL, anchor TEXT NOT NULL, epoch INTEGER NOT NULL, used INTEGER NOT NULL CHECK(used IN(0,1)))")
            db.commit()
        self.pub.write_bytes(self.signer.public_key().public_bytes(
            serialization.Encoding.Raw,serialization.PublicFormat.Raw))

    def connect(self):
        db=cipher.connect(str(self.path))
        db.execute("PRAGMA key = \"x'%s'\"" % self.key)
        ver=db.execute("PRAGMA cipher_version").fetchone()
        require(ver is not None and bool(ver[0]),"SQLCIPHER_REQUIRED")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def status(self):
        with closing(self.connect()) as db:
            total,used=db.execute("SELECT COUNT(*),COALESCE(SUM(used),0) FROM audit").fetchone()
        result={"mode":MODE,"clinical_enabled":False,"audit_count":total,"consumed":used,
                "independent_anchor":self.anchor is not None}
        if self.anchor is not None:
            seq=self.anchor.current()["seq"]
            result.update(anchor_scope="OS_LAB_ONLY",anchor_seq=seq,
                anchor_consistent=(seq==total+used))
        return result

    def issue(self,context):
        if self.policy is not None:
            self.policy.require_active()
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
        if self.policy is not None:
            self.policy.require_active()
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
        if self.policy is not None:
            self.policy.require_active()
        return True

    def dispatch(self,operation,payload):
        require(type(payload) is dict,"PAYLOAD")
        if operation=="status" and not payload:
            return self.status()
        if operation=="challenge" and not payload and self.desktop is not None:
            self.policy.require_active()
            return self.desktop.challenge()
        if operation=="issue_desktop" and set(payload)=={"patient_id","credential"} and self.desktop is not None:
            self.policy.require_active()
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
        store=FixtureAuthority(root,c.get("context"),c.get("anchor"),c.get("policy"),c["client_sid"])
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
                        result={"ok":True,"request_id":req["request_id"],
                                "result":store.dispatch(req["operation"],req["payload"])}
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
