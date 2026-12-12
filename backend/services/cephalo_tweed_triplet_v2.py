"""Isolated synthetic Tweed V2; flags are not clinical attestations."""
import math
DEFAULT="LOWER_BORDER_TANGENT_ME_V2"
ALTERNATE="DC_GO_ME_V1"
EPS=1e-12
def point(p):
    if type(p) not in (tuple,list) or len(p)!=2 or any(type(x) not in (int,float) for x in p):return None
    try:x,y=map(float,p)
    except (OverflowError,ValueError):return None
    return (x,y) if math.isfinite(x) and math.isfinite(y) else None
def unit(p,q):
    x,y=q[0]-p[0],q[1]-p[1]
    h=math.hypot(x,y)
    return (x/h,y/h) if math.isfinite(h) and h>0 else None
def cross(u,v):return u[0]*v[1]-u[1]*v[0]
def dot(u,v):return u[0]*v[0]+u[1]*v[1]
def angle(u,v):return math.degrees(math.atan2(abs(cross(u,v)),dot(u,v)))
def tweed_triplet_v2(d):
    if type(d) is not dict or not set(d)<={"orientation","source_confirmed","plane","tangent_confirmed","landmarks"}:return None
    if d.get("orientation")!="ANTERIOR_RIGHT_Y_DOWN" or d.get("source_confirmed") is not True:return None
    plane=d.get("plane",DEFAULT)
    if plane not in (DEFAULT,ALTERNATE):return None
    anchor="TangentPosterior" if plane==DEFAULT else "Go"
    if plane==DEFAULT and d.get("tangent_confirmed") is not True:return None
    raw=d.get("landmarks")
    if type(raw) is not dict or not set(raw)<={"Po","Or","Me","Go","TangentPosterior","L1_apex","L1_incisal"}:return None
    p={k:point(raw.get(k)) for k in ("Po","Or","Me",anchor,"L1_apex","L1_incisal")}
    if any(v is None for v in p.values()):return None
    fh,mp,inc=unit(p["Po"],p["Or"]),unit(p[anchor],p["Me"]),unit(p["L1_apex"],p["L1_incisal"])
    if any(v is None for v in (fh,mp,inc)):return None
    if fh[0]<=EPS or cross(fh,mp)<=EPS or cross(fh,inc)>=-EPS or dot(fh,mp)<=EPS or dot(fh,inc)<=EPS or cross(mp,inc)>=-EPS:return None
    fma,impa,fmia=angle(fh,mp),180-angle(mp,inc),angle(fh,inc)
    if not all(math.isfinite(x) and 0<x<180 for x in (fma,impa,fmia)) or abs(fma+impa+fmia-180)>1e-9:return None
    return {"plane":plane,"FMA":fma,"IMPA":impa,"FMIA":fmia}
