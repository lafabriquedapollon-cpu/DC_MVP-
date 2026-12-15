"""LAB-only pure contract. Inputs designated trusted MUST be supplied by a future
authenticated server resolver; this module does not establish their authenticity.
No runtime imports, filesystem, DB, signature, network, or clinical authority.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import math
import re
from datetime import datetime, timezone
from backend.services.cephalo_steiner_geometry_v2 import steiner_angles_triplet_v2
from backend.services.cephalo_tweed_triplet_v2 import tweed_triplet_v2, DEFAULT, ALTERNATE

VERSION = "DC_LAB_CEPHALO_PROVENANCE_V2_1"
SCOPE = ("tenant", "patient", "study", "case", "revision")
METHODS = {"STEINER": ("S","N","A","B"), "TWEED": ("Po","Or","Me","L1_apex","L1_incisal")}
class Rejected(ValueError): pass
def require(ok, reason):
    if not ok: raise Rejected(reason)
def exact(value, fields, reason):
    require(type(value) is dict and set(value) == set(fields), reason)
def ident(v):
    return type(v) is str and 0 < len(v) <= 128 and re.fullmatch(r"[A-Za-z0-9_.:-]+", v) is not None
def positive(v):
    return type(v) is int and 0 < v <= 2**53-1
def sha(v):
    return type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None
def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",",":"), ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
def equalhash(a,b):
    return sha(a) and sha(b) and hmac.compare_digest(a,b)
def timestamp(v):
    require(type(v) is str and v.endswith("Z"),"RECEIPT_TIME")
    try: return datetime.fromisoformat(v[:-1]+"+00:00")
    except (ValueError,OverflowError): raise Rejected("RECEIPT_TIME")

def check_scope(v):
    exact(v,SCOPE,"SCOPE_SCHEMA")
    require(all(ident(v[k]) for k in SCOPE[:-1]) and positive(v["revision"]),"SCOPE_SCHEMA")

def resolve(request, snapshot, original_bytes, principal, now):
    """Resolve a synthetic authorized candidate; never accepts client values/coordinates.
    Snapshot/principal/bytes/now are separate simulated server arguments.
    """
    exact(request,("scope","method","plane","receipt_id"),"REQUEST_SCHEMA")
    check_scope(request["scope"])
    exact(snapshot,("scope","source","orientation","landmarks","current_refs","receipt"),"SNAPSHOT_SCHEMA")
    check_scope(snapshot["scope"])
    require(request["scope"]==snapshot["scope"],"STALE_OR_FOREIGN_SCOPE")
    scope=snapshot["scope"]
    exact(principal,("tenant","actor","role","active","cephalo_allowed","patient_allowed"),"PRINCIPAL_SCHEMA")
    require(ident(principal["actor"]) and principal["tenant"]==scope["tenant"] and principal["role"]=="DENTISTE" and principal["active"] is True and principal["cephalo_allowed"] is True and principal["patient_allowed"] is True,"ACTOR_DENIED")
    method=request["method"]; plane=request["plane"]
    require(type(method) is str and method in METHODS,"METHOD_UNKNOWN")
    require((method=="STEINER" and plane is None) or (method=="TWEED" and plane in (DEFAULT,ALTERNATE)),"PLANE_UNKNOWN")
    source=snapshot["source"]
    exact(source,("asset_id","source_ref","scope","sha256","byte_size","width","height","frame","isotropy"),"SOURCE_SCHEMA")
    require(source["scope"]==scope and ident(source["asset_id"]) and ident(source["source_ref"]),"SOURCE_SCOPE")
    require(type(original_bytes) is bytes and positive(source["byte_size"]) and len(original_bytes)==source["byte_size"] and equalhash(source["sha256"],hashlib.sha256(original_bytes).hexdigest()),"SOURCE_BYTES")
    require(positive(source["width"]) and positive(source["height"]) and source["frame"]=="ORIGINAL_PIXELS" and source["isotropy"]=="VERIFIED_ISOTROPIC","SOURCE_FRAME")
    orientation=snapshot["orientation"]
    exact(orientation,("ref","source_ref","source_sha256","scope","axes","mirrored","origin"),"ORIENTATION_SCHEMA")
    require(ident(orientation["ref"]) and orientation["source_ref"]==source["source_ref"] and equalhash(orientation["source_sha256"],source["sha256"]) and orientation["scope"]==scope and orientation["axes"]=="ANTERIOR_RIGHT_Y_DOWN" and orientation["mirrored"] is False and orientation["origin"]=="MANUAL_VERIFIED","ORIENTATION_UNVERIFIED")
    needed=METHODS[method]+(("TangentPosterior" if plane==DEFAULT else "Go",) if method=="TWEED" else ())
    rows=snapshot["landmarks"]; refs=snapshot["current_refs"]
    require(type(rows) is list and len(rows)<=128 and type(refs) is list and 0<len(refs)<=128,"LANDMARK_SCHEMA")
    require(all(ident(r) for r in refs) and len(refs)==len(set(refs)),"CURRENT_REFS")
    byref={}
    for row in rows:
        exact(row,("ref","id","source_ref","source_sha256","scope","xy","origin"),"LANDMARK_SCHEMA")
        require(ident(row["ref"]) and ident(row["id"]) and row["ref"] not in byref,"LANDMARK_DUPLICATE")
        byref[row["ref"]]=row
    require(all(r in byref for r in refs),"CURRENT_REFS")
    selected={}
    for ref in refs:
        row=byref[ref]
        require(row["id"] not in selected,"LANDMARK_DUPLICATE")
        require(row["scope"]==scope and row["source_ref"]==source["source_ref"] and equalhash(row["source_sha256"],source["sha256"]),"LANDMARK_SCOPE")
        xy=row["xy"]
        require(type(xy) is list and len(xy)==2 and all(type(v) in (int,float) and abs(v)<=2**53-1 and math.isfinite(v) for v in xy),"LANDMARK_COORDINATES")
        require(0<=xy[0]<source["width"] and 0<=xy[1]<source["height"],"LANDMARK_BOUNDS")
        require(row["origin"] in ("MANUAL","MANUAL_CORRECTED"),"LANDMARK_ORIGIN_UNQUALIFIED")
        selected[row["id"]]=row
    require(all(k in selected for k in needed),"LANDMARK_MISSING")
    if method=="TWEED" and plane==DEFAULT:
        require(selected["TangentPosterior"]["xy"]!=selected["Me"]["xy"],"TANGENT_DEGENERATE")
    # Binding digest includes all active rows, including currently unused ones, so
    # any active-landmark edit invalidates the receipt. No history is mutated.
    binding={"version":VERSION,"scope":scope,"source":source,"orientation":orientation,
             "active":[selected[k] for k in sorted(selected)],"method":method,"plane":plane}
    binding_sha=digest(binding)
    receipt=snapshot["receipt"]
    exact(receipt,("id","actor","scope","action","binding_sha256","validated_at","before_sha256","after_sha256","state"),"RECEIPT_SCHEMA")
    require(ident(request["receipt_id"]) and request["receipt_id"]==receipt["id"] and receipt["actor"]==principal["actor"] and receipt["scope"]==scope and receipt["action"]=="VALIDATE_LAB_GEOMETRY" and receipt["state"]=="ACTIVE","RECEIPT_DENIED")
    require(equalhash(receipt["binding_sha256"],binding_sha) and equalhash(receipt["after_sha256"],binding_sha) and sha(receipt["before_sha256"]),"RECEIPT_BINDING")
    require(type(now) is datetime and now.tzinfo is not None and now.utcoffset() is not None,"RECEIPT_TIME")
    when=timestamp(receipt["validated_at"])
    require(when<=now,"RECEIPT_TIME")
    points={k:selected[k]["xy"] for k in needed}
    if method=="STEINER": values=steiner_angles_triplet_v2(points)
    else:
        values=tweed_triplet_v2({"orientation":"ANTERIOR_RIGHT_Y_DOWN","source_confirmed":True,"tangent_confirmed":True,"plane":plane,"landmarks":points})
        if values is not None: values={k:v for k,v in values.items() if k!="plane"}
    require(values is not None,"GEOMETRY_UNAVAILABLE")
    return {"status":"LAB_ONLY","clinical_authority":False,"scope":dict(scope),"binding_sha256":binding_sha,"receipt_id":receipt["id"],"source_ref":source["source_ref"],"source_sha256":source["sha256"],"orientation_ref":orientation["ref"],"method":method,"plane":plane,
            "measurements":[{"method_id":"DC_LAB_"+method+"_"+k+"_V2","version":VERSION,"unit":"deg","value":values[k],"landmark_refs":[selected[j]["ref"] for j in needed]} for k in sorted(values)]}

def project_lab(request, snapshot, original_bytes, principal, now):
    try:
        return resolve(request,snapshot,original_bytes,principal,now)
    except Rejected as exc:
        return {"status":"BLOCKED","clinical_authority":False,"reason":str(exc),"measurements":[]}
    except (TypeError,ValueError,OverflowError,KeyError):
        return {"status":"BLOCKED","clinical_authority":False,"reason":"MALFORMED","measurements":[]}
