"""B06 inert synthetic HTTP gateway. No production router or startup wiring."""
import json
from fastapi import APIRouter,Request
from fastapi.responses import JSONResponse

MAX_BODY=16384
MODE="B06_SYNTHETIC_ONLY"


def _unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:
            raise ValueError("B06_DUPLICATE")
        out[key]=value
    return out


def make_lab_router(*,mode,boundary,expected,key,authority,clock):
    if mode!=MODE or not boundary._context_valid(expected) or expected.route!="/lab/denial":
        raise ValueError("B06_LAB_ONLY")
    router=APIRouter()
    def answer(status):
        return JSONResponse({"status":"LAB_DENIAL" if status==403 else "LAB_UNAVAILABLE",
            "server_confirmed":False,"clinical_enabled":False},
            status_code=status,headers={"Cache-Control":"no-store"})

    @router.get("/lab/denial/challenge")
    def challenge():
        try:
            return JSONResponse(authority.challenge(),headers={"Cache-Control":"no-store"})
        except Exception:
            return answer(503)

    @router.post("/lab/denial")
    async def denial(request:Request):
        try:
            if request.headers.get("content-type","").split(";")[0].lower()!="application/json":
                return answer(503)
            body=bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>MAX_BODY:
                    return answer(503)
                body.extend(chunk)
            parsed=json.loads(bytes(body),object_pairs_hook=_unique)
            if type(parsed) is not dict or set(parsed)!={"patient_id","credential"}:
                return answer(503)
            if type(parsed["patient_id"]) is not int or parsed["patient_id"]!=expected.patient:
                return answer(503)
            proof=authority.issue_desktop(parsed["patient_id"],parsed["credential"])
            if type(proof) is not dict or set(proof)!={"payload","signature"}:
                return answer(503)
            if (type(proof["payload"]) is not str or len(proof["payload"])>2*boundary.MAX_RECEIPT or
                type(proof["signature"]) is not str or len(proof["signature"])!=128):
                return answer(503)
            payload=bytes.fromhex(proof["payload"])
            signature=bytes.fromhex(proof["signature"])
            # Context is pinned by the trusted fixture, not copied from client headers/body.
            status=boundary.denial_status_lab(expected,payload,signature,
                public_key=key,now=int(clock()),
                verify_durable_and_consume=lambda r:authority.consume(payload,signature))
            return answer(status)
        except Exception:
            return answer(503)
    return router
