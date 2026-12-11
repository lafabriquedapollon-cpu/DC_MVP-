"""Read-only cabinet-wide snapshot of open prosthetic work.

No patient data, names, notes, materials or identifiers leave this service.
Deadline alerts deliberately unavailable: stored naive deadlines have not yet
been qualified against the UTC inputs and the two database engines.
"""
from datetime import datetime

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from backend import models as m


def build_daily_lab(db: Session, *, employer_id: int, now: datetime) -> dict:
    if type(employer_id) is not int or employer_id <= 0:
        raise ValueError("Invalid employer identifier")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Clinic-local offset-aware time required")

    job, patient, act, lab, practitioner = m.LabJob, m.Patient, m.Acte, m.Lab, m.User
    # A missing lab is legitimate; a selected lab without proven cabinet ownership is not.
    valid = and_(
        act.id.is_not(None), act.patient_id == patient.id,
        practitioner.id.is_not(None),
        or_(practitioner.id == employer_id, practitioner.employer_id == employer_id),
        or_(job.lab_id.is_(None), and_(lab.id.is_not(None), lab.employer_id == employer_id)),
    )
    # Acte.deleted_at concerns the accounting trash, not clinical deletion.
    # Do not silently remove active prosthetic work because its billing entry is hidden.
    statement = (
        select(job.status, func.count(job.id),
               func.sum(case((valid, 0), else_=1)),
               func.sum(case((job.lab_id.is_(None), 1), else_=0)),
               func.sum(case((job.is_remake.is_(True), 1), else_=0)))
        .select_from(job)
        .join(patient, patient.id == job.patient_id)
        .outerjoin(act, act.id == job.act_id)
        .outerjoin(practitioner, practitioner.id == act.praticien_id)
        .outerjoin(lab, lab.id == job.lab_id)
        .where(patient.employer_id == employer_id, patient.deleted_at.is_(None),
               job.status != m.LabJobStatus.DELIVERED)
        .group_by(job.status)
    )
    counts = {}
    unassigned = remakes = 0
    with db.no_autoflush:
        for status, count, invalid, missing_lab, remake_count in db.execute(statement):
            if invalid or not isinstance(status, m.LabJobStatus) or status == m.LabJobStatus.DELIVERED:
                raise ValueError("Inconsistent lab work")
            counts[status.value] = int(count)
            unassigned += int(missing_lab)
            remakes += int(remake_count)
    return {
        "date": now.date().isoformat(),
        "as_of": now.isoformat(),
        "source": "lab_jobs",
        "total_open_jobs": sum(counts.values()),
        "status_counts": dict(sorted(counts.items())),
        "unassigned_open_jobs": unassigned,
        "remake_open_jobs": remakes,
    }
