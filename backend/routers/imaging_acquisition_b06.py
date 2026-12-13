"""B06 product IAM ingress. Development/rehearsal only, never a clinical grant.

The R9 receipt verifier is reused, but an independently provisioned native
authority is not installed by this module. Until one is bound by trusted
server startup, every authorized request remains unavailable (503).
No caller-supplied tenant, staff, station, session, nonce or trust key.
"""
from dataclasses import dataclass
import hashlib
import json
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.core.runtime_safety import DEV_ENVIRONMENTS, is_explicitly_isolated
from backend.routers.auth import get_current_user, has_permission
from backend.routers.workstation_mode import _find_workstation
from backend.routers.imaging_acquisition_unassigned_v15 import MAX_BODY, _unique
from backend.services import imaging_acquisition_denial_proof_v15 as boundary
from backend.utils.access_control import assert_patient_access

router = APIRouter()
ROUTE = "/api/imaging/acquisition/denial"


def development_allowed():
    return (
        str(settings.ENVIRONMENT).strip().lower()
        in DEV_ENVIRONMENTS | {"e2e_install_rehearsal"}
        and is_explicitly_isolated(settings.DATABASE_URL)
    )


@dataclass(frozen=True)
class R9Binding:
    """Server-side binding only; this is not an authority or a provisioning API."""
    expected: boundary.Context
    public_key: Ed25519PublicKey
    authority: object

    @classmethod
    def from_native_rehearsal(cls, expected, public_key, pipe):
        """Explicit server-side binding; never infer trust from HTTP."""
        from backend.services.imaging_acquisition_native_client_v15 import NativeAuthority
        if not development_allowed() or not boundary._context_valid(expected) or expected.route != ROUTE:
            raise ValueError("B06_NATIVE_REHEARSAL_SCOPE")
        return cls(expected, public_key, NativeAuthority(pipe, public_key))


def _answer(status):
    return JSONResponse(
        {"status": "DEV_DENIAL" if status == 403 else "B06_AUTHORITY_UNAVAILABLE",
         "server_confirmed": False, "clinical_enabled": False},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def _resolve(request, db, user, patient_id):
    if not development_allowed():
        raise HTTPException(404, "B06_UNAVAILABLE")
    if not has_permission(user, "patients") or not has_permission(user, ["cephalo", "panoramic"]):
        raise HTTPException(403, "B06_PERMISSION_REQUIRED")
    tenant = int(user.get_employer_id())
    station = _find_workstation(request, db, tenant)
    if station is None or station.default_experience != "cabinet":
        raise HTTPException(423, "B06_CABINET_WORKSTATION_REQUIRED")
    jti = getattr(request.state, "authenticated_access_jti", None)
    if not isinstance(jti, str) or not jti:
        raise HTTPException(401, "B06_SESSION_REQUIRED")
    assert_patient_access(patient_id, user, db)
    binding = getattr(request.app.state, "b06_denial_authority", None)
    if type(binding) is not R9Binding or not boundary._context_valid(binding.expected):
        return None
    # The nonce belongs to the independently pinned admission; all identity
    # fields and the external route are recomputed from the authenticated request.
    expected = boundary.Context(
        tenant=tenant, staff=int(user.id), patient=patient_id,
        station=str(station.id),
        session_hash=hashlib.sha256(b"DC/B06/IAM/ACCESS-JTI/v1\x00" + jti.encode("utf-8")).hexdigest(),
        nonce=binding.expected.nonce, route=ROUTE,
    )
    if (not boundary._context_valid(expected) or expected != binding.expected
            or not isinstance(binding.public_key, Ed25519PublicKey)):
        return None
    return binding


@router.get("/denial/challenge")
def challenge(request: Request, patient_id: int = Query(gt=0, lt=2**63),
              db: Session = Depends(database.get_db),
              user: models.User = Depends(get_current_user)):
    binding = _resolve(request, db, user, patient_id)
    if binding is None:
        return _answer(503)
    try:
        return JSONResponse(binding.authority.challenge(), headers={"Cache-Control": "no-store"})
    except Exception:
        return _answer(503)


@router.post("/denial")
async def denial(request: Request, db: Session = Depends(database.get_db),
                 user: models.User = Depends(get_current_user)):
    if not development_allowed():
        raise HTTPException(404, "B06_UNAVAILABLE")
    try:
        if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
            raise ValueError("CONTENT_TYPE")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise ValueError("SIZE")
            body.extend(chunk)
        parsed = json.loads(bytes(body), object_pairs_hook=_unique)
        if (type(parsed) is not dict or set(parsed) != {"patient_id", "credential"}
                or type(parsed["patient_id"]) is not int
                or not 0 < parsed["patient_id"] < 2**63
                or type(parsed["credential"]) is not dict):
            raise ValueError("SCHEMA")
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HTTPException(422, "B06_INVALID_REQUEST") from None
    binding = _resolve(request, db, user, parsed["patient_id"])
    if binding is None:
        return _answer(503)
    try:
        proof = binding.authority.issue_desktop(parsed["patient_id"], parsed["credential"])
        if (type(proof) is not dict or set(proof) != {"payload", "signature"}
                or type(proof["payload"]) is not str or len(proof["payload"]) > 2 * boundary.MAX_RECEIPT
                or type(proof["signature"]) is not str or len(proof["signature"]) != 128):
            return _answer(503)
        payload, signature = bytes.fromhex(proof["payload"]), bytes.fromhex(proof["signature"])
        # Check IAM scope again before consumption. Native policy/receipt
        # validity and durable one-time consumption remain authority duties.
        db.expire_all()
        # Re-resolve the current account through the same real auth dependency,
        # including blacklist, active state and workstation gate.
        from backend.routers.auth import oauth2_scheme
        current = await get_current_user(request, await oauth2_scheme(request), db)
        if _resolve(request, db, current, parsed["patient_id"]) is not binding:
            return _answer(503)
        return _answer(boundary.denial_status_lab(
            binding.expected, payload, signature, public_key=binding.public_key,
            now=int(time.time()),
            verify_durable_and_consume=lambda receipt: binding.authority.consume(payload, signature),
        ))
    except Exception:
        return _answer(503)
