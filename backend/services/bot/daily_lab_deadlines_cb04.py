"""CB04 J2 deadlines candidate, expressly isolated rehearsal only.

No runtime DDL, no automatic migration, no inference of historical time zones.
The nullable provenance column and invalidation guard must be installed by a
separately qualified schema operator before enabling this feature.
"""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend import models as m
from backend.core.runtime_safety import is_explicitly_isolated
from backend.services.bot.lab_deadline_contract_cb04 import (
    UTC_ORIGIN, classify_deadline, normalize_explicit_deadline,
)

FLAG = "CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED"
COLUMN = "deadline_utc_v1"
STATES = ("unverified", "not_applicable", "overdue", "due_today", "upcoming")


def enabled() -> bool:
    return (
        os.environ.get(FLAG) == "1"
        and os.environ.get("ENVIRONMENT") == "rehearsal"
        and is_explicitly_isolated(os.environ.get("DATABASE_URL", ""))
    )


def verified_column():
    return sa.literal_column("lab_jobs." + COLUMN, type_=sa.DateTime())


def prepare_deadline(db: Session, *, employer_id: int, patient_id: int,
                     act_id: int, lab_id: int | None, value: str) -> datetime:
    """Validate relations and explicit time before any new row is inserted."""
    if not enabled() or type(employer_id) is not int or employer_id <= 0:
        raise ValueError("Invalid deadline scope")
    deadline = normalize_explicit_deadline(value)
    P, A, U, L = m.Patient, m.Acte, m.User, m.Lab
    valid = db.execute(sa.select(P.id).join(A, A.patient_id == P.id)
        .join(U, U.id == A.praticien_id)
        .where(P.id == patient_id, P.employer_id == employer_id,
               P.deleted_at.is_(None), A.id == act_id,
               sa.or_(U.id == employer_id, U.employer_id == employer_id))).scalar_one_or_none()
    if valid is None:
        raise ValueError("Invalid lab relationship")
    if lab_id is not None and db.execute(sa.select(L.id).where(
        L.id == lab_id, L.employer_id == employer_id)).scalar_one_or_none() is None:
        raise ValueError("Invalid lab relationship")
    return deadline


def persist_provenance(db: Session, *, job_id: int, deadline: datetime) -> None:
    """Caller owns transaction; missing schema is an error, never silent fallback."""
    if not enabled() or deadline.tzinfo is not None:
        raise ValueError("Invalid deadline provenance")
    result = db.execute(sa.text(
        "UPDATE lab_jobs SET deadline_utc_v1=:v WHERE id=:i AND deadline=:v"
    ).bindparams(sa.bindparam("v", type_=sa.DateTime()),
                 sa.bindparam("i", type_=sa.Integer())),
        {"v": deadline, "i": job_id})
    if result.rowcount != 1:
        raise ValueError("Deadline provenance write failed")


def build_deadline_snapshot(db: Session, *, employer_id: int,
                            now: datetime, cabinet_zone: ZoneInfo) -> dict:
    if type(employer_id) is not int or employer_id <= 0 or not enabled():
        raise ValueError("Invalid deadline scope")
    if now.tzinfo is None or now.utcoffset() is None or not isinstance(cabinet_zone, ZoneInfo):
        raise ValueError("Invalid snapshot clock")
    J, P, A, L, U = m.LabJob, m.Patient, m.Acte, m.Lab, m.User
    S = m.LabJobStatus
    valid = sa.and_(A.id.is_not(None), A.patient_id == P.id, U.id.is_not(None),
        sa.or_(U.id == employer_id, U.employer_id == employer_id),
        sa.or_(J.lab_id.is_(None), sa.and_(L.id.is_not(None), L.employer_id == employer_id)))
    statement = (sa.select(J.deadline, verified_column(), J.status,
                           sa.case((valid, 0), else_=1).label("invalid"))
        .select_from(J).join(P, P.id == J.patient_id).outerjoin(A, A.id == J.act_id)
        .outerjoin(U, U.id == A.praticien_id).outerjoin(L, L.id == J.lab_id)
        .where(P.employer_id == employer_id, P.deleted_at.is_(None), J.status != S.DELIVERED))
    counts = dict.fromkeys(STATES, 0)
    with db.no_autoflush:
        for stored, proof, status, invalid in db.execute(statement):
            if invalid or not isinstance(status, S) or status == S.DELIVERED:
                raise ValueError("Inconsistent lab work")
            origin = UTC_ORIGIN if proof is not None and stored == proof else None
            counts[classify_deadline(stored=stored, origin=origin, status=status.value,
                                    now=now, cabinet_zone=cabinet_zone)] += 1
    return {"date": now.date().isoformat(), "as_of": now.isoformat(),
            "source": "lab_deadlines_verified_v1",
            "total_open_jobs": sum(counts.values()), "deadline_counts": counts}
