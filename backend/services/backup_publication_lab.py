"""R33-I: authenticated, immutable publication commit for explicit offline LAB.

A visible pair without a verified commit is UNKNOWN, never automatically purged.
A commit binds the pair and optional encrypted recovery envelope. Windows file
flush/readback is not a guarantee of directory durability after power loss.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

FLAG="DC_R33_PUBLICATION_LAB"
MAX_RECORD=16384
MAX_ENVELOPE=65536

def need(ok,reason):
    if not ok:
        raise ValueError("R33_"+reason)

def directory(root):
    root=Path(root)
    need(os.environ.get(FLAG)=="1" and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal" and not getattr(sys,"frozen",False)
         and root==Path(os.environ["DC_LAB_ROOT"]) and root.resolve(strict=True)==root
         and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.name.startswith(("dc-j41-r22-r28-r30-c-final-","dc-j41-win-r22-r28-r30-c-final-")),"PUBLICATION_GUARD")
    dest=root/"data"/"backups"
    need(dest.resolve(strict=True)==dest and dest.is_dir(),"PUBLICATION_ROOT")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        need(all(stat.S_IMODE(p.stat().st_mode)==0o700 for p in (root,root/"data",dest)),"PUBLICATION_PRIVATE")
    return dest

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def sha(path):
    from backend.services.backup_pair_lab import _regular
    _regular(path)
    need(path.resolve(strict=True)==path,"PUBLICATION_PATH")
    h=hashlib.sha256()
    with path.open("rb") as f:
        before=os.fstat(f.fileno())
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
        after=os.fstat(f.fileno())
    need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==
         (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),"PUBLICATION_CHANGED")
    return h.hexdigest()

def read(path,limit):
    from backend.services.backup_pair_lab import _regular
    _regular(path)
    need(path.resolve(strict=True)==path and 0<path.stat().st_size<=limit,"PUBLICATION_SIZE")
    with path.open("rb") as f:
        data=f.read(limit+1)
    need(0<len(data)<=limit,"PUBLICATION_SIZE")
    return data

def flush_dir(path):
    if os.name!="nt":
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

def publish_bytes(dest,name,payload):
    target=dest/name
    stage=dest/(".r33-pending-"+uuid4().hex)
    try:
        with os.fdopen(os.open(stage,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_BINARY",0),0o600),"wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.link(stage,target)
        stage.unlink()
        need(read(target,len(payload))==payload,"PUBLICATION_READBACK")
        flush_dir(dest)
    finally:
        if stage.exists():
            stage.unlink()
    return target

def inspect_point(dest,pair_id,cipher):
    from backend.services.backup_pair_lab import _identity
    pair_id=_identity(pair_id)
    receipt=dest/("commit-"+pair_id+".enc")
    raw=cipher.decrypt(read(receipt,MAX_RECORD))
    record=json.loads(raw)
    need(raw==canonical(record) and set(record)=={"format","pair","cabinet","pair_sha256","envelope_sha256","status"}
         and record["format"]=="R33-LAB-COMMIT-1" and record["pair"]==pair_id
         and record["status"]=="LAB_PRESERVATION_VERIFIED","PUBLICATION_RECORD")
    _identity(record["cabinet"])
    for field in ("pair_sha256","envelope_sha256"):
        value=record[field]
        need((field=="envelope_sha256" and value is None) or
             (isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None),"PUBLICATION_HASH")
    need(sha(dest/("pair-"+pair_id+".zip"))==record["pair_sha256"],"PUBLICATION_PAIR_HASH")
    envelope=dest/("envelope-"+pair_id+".json")
    if record["envelope_sha256"] is None:
        need(not os.path.lexists(envelope),"PUBLICATION_UNEXPECTED_ENVELOPE")
    else:
        need(sha(envelope)==record["envelope_sha256"],"PUBLICATION_ENVELOPE_HASH")
    return record

def reconcile(root):
    from backend.services.backup_service import BackupService
    dest=directory(root)
    cipher=BackupService._load_existing_key()
    ids=set()
    unknown=[]
    for p in sorted(dest.iterdir()):
        m=re.fullmatch(r"(?:pair-|commit-|envelope-)([0-9a-f-]{36})\.(?:zip|enc|json)",p.name)
        if m:
            ids.add(m.group(1))
        else:
            unknown.append(p.name)
    committed={}
    for point in sorted(ids):
        try:
            committed[point]=inspect_point(dest,point,cipher)
        except Exception:
            unknown.append(point)
    # Read-only; authenticated publication is not a fresh restore validation.
    residue=sorted(name for name in ("cabinet.db","media")
                   if os.path.lexists(dest.parent/name))
    return {"committed":committed,"unknown":sorted(unknown),"staging_residue":residue,
            "capture_blocked":bool(residue),"cabinet_backup_verified":False}

def commit(root,*,cabinet,pair_id,pair_hash,envelope_path=None):
    from backend.services.backup_runtime_boundary_lab import require_capture_owner
    from backend.services.backup_service import BackupService
    from backend.services.backup_pair_lab import _identity
    require_capture_owner()
    dest=directory(root)
    cabinet,pair_id=_identity(cabinet),_identity(pair_id)
    need(sha(dest/("pair-"+pair_id+".zip"))==pair_hash,"PUBLICATION_PAIR_HASH")
    envelope_hash=None
    if envelope_path is not None:
        raw=read(envelope_path,MAX_ENVELOPE)
        envelope_hash=hashlib.sha256(raw).hexdigest()
        publish_bytes(dest,"envelope-"+pair_id+".json",raw)
    record={"format":"R33-LAB-COMMIT-1","pair":pair_id,"cabinet":cabinet,
            "pair_sha256":pair_hash,"envelope_sha256":envelope_hash,"status":"LAB_PRESERVATION_VERIFIED"}
    cipher=BackupService._load_existing_key()
    token=cipher.encrypt(canonical(record))
    need(cipher.decrypt(token)==canonical(record),"PUBLICATION_PREVERIFY")
    publish_bytes(dest,"commit-"+pair_id+".enc",token)
    need(inspect_point(dest,pair_id,cipher)==record,"PUBLICATION_COMMIT_VERIFY")
    return record
