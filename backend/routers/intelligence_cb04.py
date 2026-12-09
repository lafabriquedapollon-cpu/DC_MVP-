"""CB04 J2-A: read-only, independently disabled server route.
Uses existing desktop session, agenda permission and licence guards.
No caller-supplied date, owner, identity or clinical action.
"""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.routers.auth import require_elite_license, require_permission
from backend.services.bot.daily_briefing_cb04 import build_daily_briefing

router = APIRouter(dependencies=[Depends(require_elite_license)])


def cabinet_now() -> datetime:
    return datetime.now(timezone.utc).astimezone(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))


@router.get("/briefing-cb04")
def get_daily_briefing_cb04(
    request: Request,
    response: Response,
    current_user: models.User = Depends(require_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    # Explicit opt-in via server process environment; no shared settings change.
    if os.environ.get("CROWN_BOT_CB04_READONLY_ENABLED") != "1":
        raise HTTPException(status_code=404, detail="Not found")
    if request.query_params:
        raise HTTPException(status_code=422, detail="Aucun paramètre accepté.")
    employer_id = current_user.get_employer_id()
    if type(employer_id) is not int or employer_id <= 0:
        raise HTTPException(status_code=403, detail="Accès refusé.")
    try:
        result = build_daily_briefing(db, employer_id=employer_id, now=cabinet_now())
    except (SQLAlchemyError, ValueError, TypeError, ZoneInfoNotFoundError):
        raise HTTPException(status_code=503, detail="Briefing indisponible.") from None
    response.headers["Cache-Control"] = "no-store"
    return result
