"""B4-A LAB only; never mounted by backend.main."""
from hmac import compare_digest
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from backend import database, models
from backend.routers.auth import require_permission, get_current_user
from backend.routers.workstation_mode import WORKSTATION_COOKIE, ESCAPE_COOKIE
from backend.schemas.odontogram_bridges import BridgeUpdateV1
from backend.services import odontogram_bridges_lab as bridges

PREFIX="/api/patients/bridge-lab"

def boundary(request):
    bridges.guard()
    if request.client is None or request.client.host!="127.0.0.1":
        raise HTTPException(503,"LAB boundary rejected")
    headers=request.headers.getlist("authorization")
    if len(headers)!=1 or not headers[0].startswith("Bearer ") or not headers[0][7:]:
        raise HTTPException(401,"Explicit bearer required")
    names=[part.split("=",1)[0].strip() for field in request.headers.getlist("cookie") for part in field.split(";") if "=" in part]
    if any(names.count(name)>1 for name in ("access_token",WORKSTATION_COOKIE,ESCAPE_COOKIE)):
        raise HTTPException(401,"Ambiguous LAB credentials")
    token=headers[0][7:]
    cookie=request.cookies.get("access_token")
    origins=request.headers.getlist("origin")
    if cookie is not None or "access_token" in names:
        if not cookie or not compare_digest(cookie.encode(),token.encode()):
            raise HTTPException(401,"Ambiguous LAB credentials")
        if origins!=["http://127.0.0.1:5173"]:
            raise HTTPException(403,"LAB browser origin required")
    elif origins not in ([],["http://127.0.0.1:5173"]):
        raise HTTPException(403,"LAB browser origin rejected")
    return token

def result(value):
    return JSONResponse(value,headers={"Cache-Control":"no-store, private","Pragma":"no-cache"})

def make_router():
    bridges.guard()
    router=APIRouter(prefix=PREFIX,include_in_schema=False)
    @router.get("/{patient_id}")
    def read(patient_id:int,request:Request,actor=Depends(require_permission("clinical"))):
        boundary(request)
        return result(bridges.read(actor.id,patient_id))
    @router.put("/{patient_id}")
    async def write(patient_id:int,payload:BridgeUpdateV1,request:Request,actor=Depends(require_permission("clinical"))):
        token=boundary(request)
        with database.SessionLocal() as db:
            try:
                value=bridges._stage(db,actor.id,patient_id,payload)
                confirmed=await get_current_user(request,token_header=token,db=db)
                if confirmed.id!=actor.id:
                    raise HTTPException(401,"Session changed")
                db.add(models.AuditLog(user_id=confirmed.id,employer_id=confirmed.get_employer_id(),action="BRIDGE_SNAPSHOT_WRITE",resource_type="PatientOdontogramBridge",resource_id=str(patient_id),details="revision="+str(value["revision"])))
                db.flush()
                db.commit()
            except HTTPException:
                db.rollback()
                raise
            except SQLAlchemyError:
                db.rollback()
                raise HTTPException(503,"Bridge persistence unavailable")
        return result(value)
    return router
