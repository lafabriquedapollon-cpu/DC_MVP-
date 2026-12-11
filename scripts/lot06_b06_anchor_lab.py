"""B06 Windows observer: separate SCM SID and protected fixture state.
No hardware root; privileged rollback of both stores is outside this LAB proof.
Only the dedicated authority service SID can read/extend via the pipe.
"""
import json
import os
import win32crypt
import pathlib
import re
import secrets
import sqlite3
import time
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
import win32api
import win32con
import win32file
import win32pipe
import win32security
import win32service
import win32serviceutil
import pywintypes
from scripts.j5_owner_broker import (
    MAX,FIRST,REJECT_REMOTE,DATA_RIGHTS,SQOS,pipe_acl,read,write,encode,
    sid,sid_text,user_sid,require,unique
)

NAME="DigitalCrownB06AnchorLab"
MODE="B06_ANCHOR_SYNTHETIC_ONLY"
DOMAIN=b"DC/B06/ANCHOR/OS-LAB/v1\x00"
ZERO="0"*64
CHECKPOINT_DOMAIN=b"DC/B06/OBSERVER-CHECKPOINT/LAB/v1\x00"


def protected_read(path,scope,size):
    require(path.is_file() and not path.is_symlink(),"PROTECTED_STATE_MISSING")
    with path.open("rb") as f:
        blob=f.read(16385)
    require(0<len(blob)<=16384,"PROTECTED_STATE_SIZE")
    _,raw=win32crypt.CryptUnprotectData(blob,scope,None,None,1)
    require(len(raw)==size,"PROTECTED_STATE_FORMAT")
    return raw


def durable_write(path,data,*,replace=False):
    # Explicitly provisioned ACL-private directory, no automatic repair.
    tmp=path.with_name(path.name+".pending")
    require(not tmp.exists() and not tmp.is_symlink(),"PENDING_STATE")
    require(not path.is_symlink() and (replace or not path.exists()),"STATE_EXISTS")
    with tmp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)


def protected_create(path,scope,raw):
    blob=win32crypt.CryptProtectData(raw,"DC B06 LAB",scope,None,None,1)
    durable_write(path,blob)
    require(protected_read(path,scope,len(raw))==raw,"PROTECTED_STATE_READBACK")


def raw_public(signer):
    return signer.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)


def raw_private(signer):
    return signer.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,
                                serialization.NoEncryption())



def canonical(value):
    return DOMAIN+json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def pipe_valid(value):
    return type(value) is str and re.fullmatch(r"\\\\\.\\pipe\\dc-b06-anchor-lab-[a-f0-9]{32}",value) is not None


def service_token(token,expected):
    groups={sid_text(s):flags for s,flags in win32security.GetTokenInformation(token,win32security.TokenGroups)}
    return user_sid(token)=="S-1-5-19" and bool(groups.get(expected,0)&4)


class Store:
    def __init__(self,root,boundary,startup,scope):
        self.b=boundary
        self.path=root/"anchor.db"
        self.pub=root/"anchor.pub"
        self.sealed=root/"anchor.dpapi"
        self.witness=root/"anchor.checkpoint"
        require(root.is_dir() and not root.is_symlink(),"ANCHOR_STATE_PATH")
        require(startup in ("initialize","resume"),"ANCHOR_STARTUP")
        if startup=="initialize":
            require(not any(root.iterdir()),"ANCHOR_FRESH_FIXTURE")
            self.signer=Ed25519PrivateKey.generate()
            protected_create(self.sealed,scope,raw_private(self.signer))
            with closing(self.connect()) as db:
                db.execute("CREATE TABLE anchor(id INTEGER PRIMARY KEY CHECK(id=1),seq INTEGER NOT NULL,digest TEXT NOT NULL)")
                db.execute("INSERT INTO anchor VALUES(1,0,?)",(ZERO,))
                db.commit()
            self.write_checkpoint({"seq":0,"anchor":ZERO},replace=False)
            durable_write(self.pub,raw_public(self.signer))
        else:
            require(all(p.is_file() and not p.is_symlink() for p in
                        (self.path,self.pub,self.sealed,self.witness)),"ANCHOR_RESUME_FILES")
            require(not any(root.glob("*.pending")),"ANCHOR_PENDING")
            self.signer=Ed25519PrivateKey.from_private_bytes(protected_read(self.sealed,scope,32))
            require(self.pub.read_bytes()==raw_public(self.signer),"ANCHOR_KEY_CHANGED")
            with closing(self.connect()) as db:
                require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"ANCHOR_DB_INTEGRITY")
        self.current()

    def write_checkpoint(self,state,*,replace=True):
        body=CHECKPOINT_DOMAIN+json.dumps(state,sort_keys=True,separators=(",",":")).encode("ascii")
        durable_write(self.witness,self.signer.sign(body)+body,replace=replace)

    def checkpoint(self):
        require(self.witness.is_file() and not self.witness.is_symlink(),"ANCHOR_CHECKPOINT_MISSING")
        with self.witness.open("rb") as stream:
            raw=stream.read(1025)
        require(64<len(raw)<=1024 and raw[64:].startswith(CHECKPOINT_DOMAIN),"ANCHOR_CHECKPOINT_FORMAT")
        self.signer.public_key().verify(raw[:64],raw[64:])
        return json.loads(raw[64+len(CHECKPOINT_DOMAIN):],object_pairs_hook=unique)

    def connect(self):
        db=sqlite3.connect(self.path)
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def db_state(self):
        with closing(self.connect()) as db:
            row=db.execute("SELECT seq,digest FROM anchor WHERE id=1").fetchone()
        require(row is not None and type(row[0]) is int and row[0]>=0 and self.b._digest(row[1]),"ANCHOR_STATE")
        return {"seq":row[0],"anchor":row[1]}

    def current(self):
        state=self.db_state()
        require(self.checkpoint()==state,"ANCHOR_CHECKPOINT_DIVERGENCE")
        return state

    def dispatch(self,operation,payload):
        require(type(payload) is dict,"ANCHOR_PAYLOAD")
        if operation=="read" and not payload:
            return self.current()
        require(operation=="extend" and set(payload)=={"sequence","previous","ledger_digest","epoch"},"ANCHOR_OP")
        seq,prev,digest,epoch=(payload[k] for k in ("sequence","previous","ledger_digest","epoch"))
        require(type(epoch) is int and epoch==1,"ANCHOR_EPOCH")
        next_value=self.b.next_anchor(prev,seq,digest,epoch)
        require(self.current()=={"seq":seq-1,"anchor":prev},"ANCHOR_CHECKPOINT_CAS")
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT seq,digest FROM anchor WHERE id=1").fetchone()
            require(row is not None and row==(seq-1,prev),"ANCHOR_CAS")
            cur=db.execute("UPDATE anchor SET seq=?,digest=? WHERE id=1 AND seq=? AND digest=?",
                           (seq,next_value,seq-1,prev))
            require(cur.rowcount==1,"ANCHOR_CAS")
            db.commit()
        expected={"seq":seq,"anchor":next_value}
        require(self.db_state()==expected,"ANCHOR_DB_READBACK")
        self.write_checkpoint(expected)
        result=self.current()
        require(result==expected,"ANCHOR_DURABLE_READBACK")
        return result


class Client:
    def __init__(self,config,boundary):
        require(type(config) is dict and set(config)=={"pipe","public_key"} and pipe_valid(config["pipe"]),
                "ANCHOR_CLIENT_CONFIG")
        raw=config["public_key"]
        require(type(raw) is str and re.fullmatch("[0-9a-f]{64}",raw) is not None,"ANCHOR_PIN")
        self.key=Ed25519PublicKey.from_public_bytes(bytes.fromhex(raw))
        self.pipe=config["pipe"]
        self.b=boundary

    def request(self,operation,payload):
        req={"operation":operation,"request_id":secrets.token_hex(16),"payload":payload}
        deadline=time.monotonic()+8
        while True:
            try:
                h=win32file.CreateFile(self.pipe,DATA_RIGHTS,0,None,win32con.OPEN_EXISTING,SQOS,None)
                break
            except pywintypes.error as exc:
                if exc.winerror not in (2,231) or time.monotonic()>=deadline:
                    raise
                time.sleep(.05)
        try:
            write(h,encode(req))
            while time.monotonic()<deadline:
                try:
                    _,available,_=win32pipe.PeekNamedPipe(h,0)
                    if available:
                        require(available<=MAX,"ANCHOR_RESPONSE_SIZE")
                        rc,raw=win32file.ReadFile(h,available)
                        if rc==0 and raw:
                            break
                except pywintypes.error as exc:
                    if exc.winerror not in (232,233):
                        raise
                time.sleep(.025)
            else:
                raise TimeoutError("ANCHOR_RESPONSE")
            write(h,b"ACK")
            response=json.loads(raw,object_pairs_hook=unique)
            require(type(response) is dict and set(response)=={"request","result","signature"}
                    and response["request"]==req,"ANCHOR_RESPONSE_BINDING")
            sig=response["signature"]
            require(type(sig) is str and re.fullmatch("[0-9a-f]{128}",sig) is not None,"ANCHOR_SIGNATURE")
            self.key.verify(bytes.fromhex(sig),canonical({"request":req,"result":response["result"]}))
            result=response["result"]
            require(type(result) is dict and set(result)=={"seq","anchor"}
                    and type(result["seq"]) is int and result["seq"]>=0
                    and self.b._digest(result["anchor"]),"ANCHOR_RESULT")
            return result
        finally:
            h.Close()

    def current(self):
        return self.request("read",{})

    def extend(self,sequence,previous,ledger_digest,epoch):
        result=self.request("extend",{"sequence":sequence,"previous":previous,
            "ledger_digest":ledger_digest,"epoch":epoch})
        expected={"seq":sequence,"anchor":self.b.next_anchor(previous,sequence,ledger_digest,epoch)}
        require(result==expected and self.current()==expected,"ANCHOR_EXTEND_READBACK")
        return expected


class Service(win32serviceutil.ServiceFramework):
    _svc_name_=NAME
    _svc_display_name_="Digital Crown B06 independent LAB observer (NOT CLINICAL)"
    def __init__(self,args):
        super().__init__(args)
        self.stopping=False
    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.stopping=True
    def SvcDoRun(self):
        import sys
        from scripts.lot06_b06_native_authority import load_boundary
        p=pathlib.Path(sys.argv[2])
        require(p.is_absolute() and p.is_file() and not p.is_symlink(),"ANCHOR_CONFIG")
        c=json.loads(p.read_text(encoding="utf-8"),object_pairs_hook=unique)
        require(set(c)=={"mode","service_sid","authority_sid","pipe","startup"} and c["mode"]==MODE
            and pipe_valid(c["pipe"]) and c["service_sid"]!=c["authority_sid"],"ANCHOR_CONFIG")
        for principal in (c["service_sid"],c["authority_sid"]):
            require(sid_text(sid(principal))==principal,"ANCHOR_SID")
        token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
        try:
            require(service_token(token,c["service_sid"]),"ANCHOR_SERVICE_TOKEN")
        finally:
            token.Close()
        scope=("DC/B06/observer/LAB/"+c["service_sid"]+"/"+c["authority_sid"]+"/"+c["pipe"]).encode("ascii")
        store=Store(p.parent/"anchor-state",load_boundary(),c["startup"],scope)
        h=win32pipe.CreateNamedPipe(c["pipe"],win32pipe.PIPE_ACCESS_DUPLEX|FIRST,
            win32pipe.PIPE_TYPE_MESSAGE|win32pipe.PIPE_READMODE_MESSAGE|win32pipe.PIPE_NOWAIT|REJECT_REMOTE,
            1,MAX,MAX,0,pipe_acl(c["authority_sid"],c["service_sid"]))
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
                        try:
                            allowed=service_token(peer,c["authority_sid"])
                        finally:
                            peer.Close()
                    finally:
                        win32security.RevertToSelf()
                    require(allowed,"ANCHOR_PEER_DENIED")
                    req=json.loads(raw,object_pairs_hook=unique)
                    require(type(req) is dict and set(req)=={"operation","request_id","payload"}
                        and type(req["request_id"]) is str and re.fullmatch("[0-9a-f]{32}",req["request_id"]),
                        "ANCHOR_REQUEST")
                    result=store.dispatch(req["operation"],req["payload"])
                    body={"request":req,"result":result}
                    write(h,encode({**body,"signature":store.signer.sign(canonical(body)).hex()}))
                    require(read(h,lambda:self.stopping)==b"ACK","ANCHOR_ACK")
                except Exception:
                    pass
                finally:
                    try:win32pipe.DisconnectNamedPipe(h)
                    except pywintypes.error:pass
        finally:
            h.Close()
