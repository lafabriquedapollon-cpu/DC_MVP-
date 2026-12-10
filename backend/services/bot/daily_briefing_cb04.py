"""Read-only aggregate of the existing local appointment model.

Authorization and clinic-local clock selection belong to the caller. This
service is not a route and must receive an authorized employer identifier.
"""
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from backend import models


def build_daily_briefing(db: Session, *, employer_id: int, now: datetime) -> dict:
    """Count non-deleted appointments in the supplied clinic-local civil day."""
    if type(employer_id) is not int or employer_id <= 0:
        raise ValueError("Invalid employer identifier")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("An offset-aware clinic-local timestamp is required")

    start = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    end = start + timedelta(days=1)
    appointment = models.Appointment
    patient = models.Patient
    statement = (
        select(appointment.status, func.count(appointment.id))
        .outerjoin(patient, patient.id == appointment.patient_id)
        .where(
            appointment.employer_id == employer_id,
            appointment.deleted_at.is_(None),
            appointment.datetime_start >= start,
            appointment.datetime_start < end,
            or_(
                appointment.patient_id.is_(None),
                and_(patient.employer_id == employer_id, patient.deleted_at.is_(None)),
            ),
        )
        .group_by(appointment.status)
    )
    counts = {}
    # No implicit flush of caller-owned pending ORM changes.
    with db.no_autoflush:
        for status, count in db.execute(statement):
            if not isinstance(status, models.AppointmentStatus):
                raise ValueError("Unknown appointment status")
            counts[status.value] = int(count)
    return {
        "date": now.date().isoformat(),
        "as_of": now.isoformat(),
        "source": "appointments",
        "total_appointments": sum(counts.values()),
        "status_counts": dict(sorted(counts.items())),
    }
