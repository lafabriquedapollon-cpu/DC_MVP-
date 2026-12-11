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


# J2-B: additive endpoint; the agenda contract above is unchanged.
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from backend.services.bot.daily_debts_cb04 import build_daily_debts


class DailyDebtsCB04Response(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    date: str
    as_of: str
    source: Literal["active_acts_visible_payments"]
    eligible_patients: int = Field(ge=0)
    patients_with_debt: int = Field(ge=0)
    patients_without_billing_basis: int = Field(ge=0)
    total_known_due: float = Field(ge=0)

    @model_validator(mode="after")
    def check_counts(self):
        if self.patients_with_debt + self.patients_without_billing_basis > self.eligible_patients:
            raise ValueError("Inconsistent patient counts")
        if (self.patients_with_debt == 0) != (self.total_known_due == 0):
            raise ValueError("Inconsistent known balance")
        return self


@router.get(
    "/briefing-cb04-debts",
    response_model=DailyDebtsCB04Response,
    dependencies=[Depends(require_permission("accounting")), Depends(require_permission("patients"))],
)
def get_daily_debts_cb04(
    request: Request,
    response: Response,
    current_user: models.User = Depends(require_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    # Both exact opt-ins are required. No client can activate either flag.
    if (os.environ.get("CROWN_BOT_CB04_READONLY_ENABLED") != "1"
            or os.environ.get("CROWN_BOT_CB04_DEBTS_READONLY_ENABLED") != "1"):
        raise HTTPException(status_code=404, detail="Not found")
    if request.query_params:
        raise HTTPException(status_code=422, detail="Aucun paramètre accepté.")
    employer_id = current_user.get_employer_id()
    if type(employer_id) is not int or employer_id <= 0:
        raise HTTPException(status_code=403, detail="Accès refusé.")
    try:
        result = DailyDebtsCB04Response.model_validate(
            build_daily_debts(db, employer_id=employer_id, now=cabinet_now())
        )
    except (SQLAlchemyError, ValueError, TypeError, ZoneInfoNotFoundError, ValidationError):
        raise HTTPException(status_code=503, detail="Briefing indisponible.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


# J2-C: additive read-only aggregate, independent opt-in; no deadline claims.
from backend.services.bot.daily_lab_cb04 import build_daily_lab


class DailyLabCB04Response(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    date: str
    as_of: str
    source: Literal["lab_jobs"]
    total_open_jobs: int = Field(ge=0)
    status_counts: dict[Literal["PRESCRIPTION", "SENT", "IN_PROGRESS", "TRY_IN", "READY"], int]
    unassigned_open_jobs: int = Field(ge=0)
    remake_open_jobs: int = Field(ge=0)

    @model_validator(mode="after")
    def check_counts(self):
        if any(n <= 0 for n in self.status_counts.values()):
            raise ValueError("Invalid status count")
        if sum(self.status_counts.values()) != self.total_open_jobs:
            raise ValueError("Inconsistent status counts")
        if max(self.unassigned_open_jobs, self.remake_open_jobs) > self.total_open_jobs:
            raise ValueError("Inconsistent subset counts")
        return self


@router.get(
    "/briefing-cb04-lab",
    response_model=DailyLabCB04Response,
    dependencies=[Depends(require_permission("patients"))],
)
def get_daily_lab_cb04(
    request: Request,
    response: Response,
    current_user: models.User = Depends(require_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    if (os.environ.get("CROWN_BOT_CB04_READONLY_ENABLED") != "1"
            or os.environ.get("CROWN_BOT_CB04_LAB_READONLY_ENABLED") != "1"):
        raise HTTPException(status_code=404, detail="Not found")
    if request.query_params:
        raise HTTPException(status_code=422, detail="Aucun paramètre accepté.")
    employer_id = current_user.get_employer_id()
    if type(employer_id) is not int or employer_id <= 0:
        raise HTTPException(status_code=403, detail="Accès refusé.")
    try:
        now = cabinet_now()
        result = DailyLabCB04Response.model_validate(
            build_daily_lab(db, employer_id=employer_id, now=now)
        )
        if result.date != now.date().isoformat() or result.as_of != now.isoformat():
            raise ValueError("Inconsistent snapshot clock")
    except (SQLAlchemyError, ValueError, TypeError, ZoneInfoNotFoundError, ValidationError):
        raise HTTPException(status_code=503, detail="Briefing indisponible.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


# J2-C deadline candidate: new strict endpoint, legacy J2-C contract unchanged.
from backend.services.bot import daily_lab_deadlines_cb04 as deadlines


class DailyLabDeadlinesCB04Response(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    date: str
    as_of: str
    source: Literal["lab_deadlines_verified_v1"]
    total_open_jobs: int = Field(ge=0)
    deadline_counts: dict[Literal["unverified", "not_applicable", "overdue", "due_today", "upcoming"], int]

    @model_validator(mode="after")
    def check_counts(self):
        if set(self.deadline_counts) != set(deadlines.STATES):
            raise ValueError("Incomplete deadline counts")
        if any(n < 0 for n in self.deadline_counts.values()):
            raise ValueError("Invalid deadline count")
        if sum(self.deadline_counts.values()) != self.total_open_jobs:
            raise ValueError("Inconsistent deadline counts")
        return self


@router.get("/briefing-cb04-lab-deadlines",
            response_model=DailyLabDeadlinesCB04Response,
            dependencies=[Depends(require_permission("patients"))])
def get_daily_lab_deadlines_cb04(
    request: Request,
    response: Response,
    current_user: models.User = Depends(require_permission("agenda")),
    db: Session = Depends(database.get_db),
):
    if (os.environ.get("CROWN_BOT_CB04_READONLY_ENABLED") != "1"
            or os.environ.get("CROWN_BOT_CB04_LAB_READONLY_ENABLED") != "1"
            or not deadlines.enabled()):
        raise HTTPException(status_code=404, detail="Not found")
    if request.query_params:
        raise HTTPException(status_code=422, detail="Aucun paramètre accepté.")
    owner = current_user.get_employer_id()
    if type(owner) is not int or owner <= 0:
        raise HTTPException(status_code=403, detail="Accès refusé.")
    try:
        now = cabinet_now()
        result = DailyLabDeadlinesCB04Response.model_validate(
            deadlines.build_deadline_snapshot(db, employer_id=owner, now=now,
                cabinet_zone=ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)))
        if result.date != now.date().isoformat() or result.as_of != now.isoformat():
            raise ValueError("Inconsistent snapshot clock")
    except (SQLAlchemyError, ValueError, TypeError, ZoneInfoNotFoundError, ValidationError):
        raise HTTPException(status_code=503, detail="Briefing indisponible.") from None
    response.headers["Cache-Control"] = "no-store"
    return result
