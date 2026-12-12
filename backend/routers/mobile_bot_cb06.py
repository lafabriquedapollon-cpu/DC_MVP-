"""CB06 Pocket read-only preview; off by default, never invokes a mutation."""
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.routers import mobile_legacy as legacy
from backend.routers.auth import is_superadmin_user, require_elite_license
from backend.routers.bot_guided_nlu_cb02 import _lookup_cb02_name_candidates
from backend.services.bot.daily_briefing_cb04 import build_daily_briefing
from backend.services.bot.patient_selector import lookup_patient_candidates
from backend.services.bot.pocket_read_preview_cb06 import preview_read_request
from backend.services.pocket_capabilities import staff_read_capabilities
from backend.services.zka_crypto import encrypt_payload

router = APIRouter(tags=["CB06 Pocket read-only"])
NO_STORE = {"Cache-Control": "no-store"}


def deny(status: int, detail: str):
    raise HTTPException(status_code=status, detail=detail, headers=NO_STORE)


def principal(authorization: str | None = Header(default=None),
              db: Session = Depends(database.get_db)):
    if os.environ.get("CROWN_BOT_CB06_READONLY_ENABLED") != "1":
        deny(404, "Not found")
    if not authorization:
        deny(401, "Session mobile requise.")
    # Resolve the canonical decoder dynamically: the installed biometric gate
    # must not be bypassed by saving a pre-install function reference.
    try:
        user, tenant, token = legacy._decode_mobile_identity(authorization, db)
        if is_superadmin_user(user) or type(tenant) is not int or tenant <= 0:
            deny(403, "Accès refusé.")
        role = user.role.value if hasattr(user.role, "value") else str(user.role)
        if role not in {"DENTISTE", "SECRETAIRE", "ADMIN"}:
            deny(403, "Accès refusé.")
        require_elite_license(current_user=user, db=db)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, exc.detail,
                            headers={**(exc.headers or {}), **NO_STORE}) from None
    return user, tenant, str(token["device_id"])


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    utterance: str = Field(min_length=1, max_length=160)


async def request_body(request: Request, _identity=Depends(principal)):
    if request.query_params:
        deny(422, "Paramètres non autorisés.")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        deny(415, "JSON requis.")
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > 2048:
            deny(413, "Demande trop volumineuse.")
        chunks.extend(chunk)
    try:
        return PreviewRequest.model_validate_json(bytes(chunks))
    except (ValidationError, ValueError):
        deny(422, "Demande invalide.")


@router.post("/bot/workflows/preview")
def mobile_read_preview(response: Response,
                        req: PreviewRequest = Depends(request_body),
                        identity=Depends(principal),
                        db: Session = Depends(database.get_db)):
    user, tenant, device = identity
    response.headers.update(NO_STORE)
    grants = {key: item["allowed"] for key, item in
              staff_read_capabilities(user)["capabilities"].items()}
    try:
        now = datetime.now(timezone.utc).astimezone(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))
        decision = preview_read_request(req.utterance, cabinet_today=now.date(),
                                        principal_scope=f"{tenant}:{user.id}:{device}", grants=grants)
        if decision.status == "forbidden":
            deny(403, "Accès refusé.")
        result = {"status": decision.status, "intent": decision.intent, "executable": False}
        if decision.status == "refused":
            return encrypt_payload(result)
        if decision.status == "clarification":
            return encrypt_payload(result)
        if decision.status != "requires_scoped_read":
            deny(503, "Assistant indisponible.")
        with db.no_autoflush:
            if decision.intent == "AGENDA_READ":
                # Reuse CB04's tenant, deleted-row and patient-integrity filters.
                # Target civil day differs from the actual consultation timestamp.
                target = date.fromisoformat(decision.day)
                briefing = build_daily_briefing(db, employer_id=tenant,
                    now=datetime.combine(target, datetime.min.time(), tzinfo=now.tzinfo))
                result.update(status="read", agenda={
                    "date": briefing["date"], "as_of": now.isoformat(),
                    "total_appointments": briefing["total_appointments"],
                    "status_counts": briefing["status_counts"],
                })
            elif decision.intent == "PATIENT_LOOKUP":
                selector = decision.patient_selector
                if selector.startswith("name:"):
                    matches, overflow = _lookup_cb02_name_candidates(
                        db, employer_id=tenant, name=selector[5:])
                else:
                    matches, overflow = lookup_patient_candidates(
                        db, employer_id=tenant, selector=selector)
                if not matches:
                    deny(404, "Patient introuvable.")
                if overflow or len(matches) != 1:
                    result.update(status="clarification")
                else:
                    patient = matches[0]
                    result.update(status="read", patient={"id": patient.id,
                        "nom": patient.nom, "prenom": patient.prenom,
                        "numero_dossier": patient.numero_dossier})
            else:
                deny(503, "Assistant indisponible.")
        return encrypt_payload(result)
    except (SQLAlchemyError, ValueError, TypeError, KeyError):
        deny(503, "Assistant indisponible.")
