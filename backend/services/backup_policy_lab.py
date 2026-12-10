"""R32 LAB policy primitives. No key export, deletion, rotation or live wiring.
A preflight is advisory until revalidated under the R33 exclusive transaction.
"""
import os
import re
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES=(1<<63)-1

def bounded_bytes(value):
    if type(value) is not int or not 0<=value<=MAX_BYTES:
        raise ValueError("R32_BYTES")
    return value

def private_candidate(path):
    # Reject traversal, symlinks and Windows reparse points on every component.
    p=Path(path)
    if not p.is_absolute() or ".." in p.parts:
        raise ValueError("R32_PATH")
    for q in reversed((p,*p.parents)):
        info=q.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise ValueError("R32_ALIAS")
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("R32_NOT_DIRECTORY")
    if p.resolve(strict=True)!=p:
        raise ValueError("R32_ALIAS")
    return p

def overlaps(a,b):
    return a==b or a in b.parents or b in a.parents

@dataclass(frozen=True)
class Destination:
    path: Path
    dev: int
    ino: int

def destination(path,authorized_root,source_roots):
    root=private_candidate(authorized_root)
    p=private_candidate(path)
    if p!=root and root not in p.parents:
        raise ValueError("R32_DESTINATION_SCOPE")
    for source in source_roots:
        if overlaps(p,private_candidate(source)):
            raise ValueError("R32_SOURCE_OVERLAP")
    if not os.access(p,os.R_OK|os.W_OK|os.X_OK):
        raise PermissionError("R32_DESTINATION_ACCESS")
    info=p.stat()
    return Destination(p,info.st_dev,info.st_ino)

def revalidate(binding,authorized_root,source_roots):
    if destination(binding.path,authorized_root,source_roots)!=binding:
        raise ValueError("R32_DESTINATION_CHANGED")

@dataclass(frozen=True)
class Capacity:
    required: int
    free: int
    reserve: int

def capacity(binding,*,snapshot_bytes,media_bytes,workspace_bytes,publication_bytes,reserve_bytes):
    # All supplied terms are upper-bound estimates, not measured engine guarantees.
    terms=[bounded_bytes(v) for v in (snapshot_bytes,media_bytes,workspace_bytes,publication_bytes,reserve_bytes)]
    required=bounded_bytes(sum(terms))
    if private_candidate(binding.path).stat().st_dev!=binding.dev or binding.path.stat().st_ino!=binding.ino:
        raise ValueError("R32_DESTINATION_CHANGED")
    free=bounded_bytes(shutil.disk_usage(binding.path).free)
    if required>free:
        raise OSError("R32_INSUFFICIENT_CAPACITY")
    return Capacity(required,free,reserve_bytes)

def validate_identity(expected_cabinet,actual_cabinet,expected_pair,actual_pair,expected_key_id,actual_key_id):
    # Opaque nonsecret identifiers only. Actual cryptographic admission is R33.
    for v in (expected_cabinet,actual_cabinet,expected_pair,actual_pair,expected_key_id,actual_key_id):
        if not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",v):
            raise ValueError("R32_IDENTITY_FORMAT")
    if (expected_cabinet,expected_pair,expected_key_id)!=(actual_cabinet,actual_pair,actual_key_id):
        raise ValueError("R32_IDENTITY_MISMATCH")

@dataclass(frozen=True)
class Generation:
    pair_id: str
    created_ns: int
    verification: str  # RECOVERABLE only after external independent verification.

def retention_dry_run(generations,*,keep):
    if type(keep) is not int or keep<1:
        raise ValueError("R32_KEEP")
    rows=tuple(generations)
    if any(not isinstance(g,Generation) or not isinstance(g.pair_id,str)
           or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",g.pair_id)
           or type(g.created_ns) is not int or g.created_ns<0
           or g.verification not in ("RECOVERABLE","UNKNOWN","FAILED") for g in rows):
        raise ValueError("R32_GENERATION")
    if len({g.pair_id for g in rows})!=len(rows):
        raise ValueError("R32_GENERATION_DUPLICATE")
    good=sorted((g for g in rows if g.verification=="RECOVERABLE"),key=lambda g:(g.created_ns,g.pair_id),reverse=True)
    if not good:
        return {"status":"HOLD_NO_RECOVERABLE","preserve":tuple(sorted(g.pair_id for g in rows)),"candidates":()}
    candidates=tuple(g.pair_id for g in good[keep:])
    return {"status":"DRY_RUN_ONLY","preserve":tuple(sorted(g.pair_id for g in rows if g.pair_id not in candidates)),"candidates":candidates}

def observation(*,point_ns,incident_ns,started_ns,verified_ns):
    # Wall-clock recovery point and incident timestamps; monotonic recovery duration.
    if any(type(v) is not int or v<0 for v in (point_ns,incident_ns,started_ns,verified_ns)) or incident_ns<point_ns or verified_ns<started_ns:
        raise ValueError("R32_OBSERVATION")
    return {"rpo_ns":incident_ns-point_ns,"rto_ns":verified_ns-started_ns}
