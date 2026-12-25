"""D1 candidate: transactional staff arrival over existing Queue models.

No clinical writes, HTTP, identity provider, key management or database creation.
The host must supply its trusted authorization callback and dedicated Queue engine.
SQLite-family transaction semantics only; native SQLCipher qualification pending.
"""
from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import insert, select, update, func
from sqlalchemy.engine import Engine

from queue_core.service.sequence import next_sequence

from queue_core.domain import (
    CheckInMethod, QueueDomainError, QueueVisit, VisitKind, VisitStatus,
    check_in, as_utc,
)
from queue_core.persistence.models import (
    QueueEventRecord, QueueLine, QueueVisitRecord, QueueVisitResource,
)


def _stored_utc(value):
    # SQLite's DateTime adapter returns naive timestamps; schema stores UTC.
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def staff_arrival(engine: Engine, *, tenant_id: str, queue_id: str, visit_id: str,
                  expected_version: int, actor_ref: str, at: datetime,
                  authorize: Callable[[str, str, str, str], bool],
                  reentry_reason: str | None = None,
                  before_commit: Callable[[], None] | None = None) -> QueueVisit:
    """Authorize a staff arrival, lock before reading, persist both events and state.

    authorize is a trusted server adapter, not a client-supplied boolean.
    Sequence allocation uses a durable counter in the same transaction.
    """
    if not all(isinstance(x, str) and x.strip() for x in (tenant_id, queue_id, visit_id, actor_ref)):
        raise QueueDomainError("ARRIVAL_SCOPE_REQUIRED")
    if len(actor_ref) > 64:
        raise QueueDomainError("ARRIVAL_AUDIT_VALUE_TOO_LONG")
    if reentry_reason is not None and reentry_reason != "ARRIVED_LATER":
        raise QueueDomainError("AUDIT_REASON_CODE_INVALID")
    at = as_utc(at)
    if type(expected_version) is not int or expected_version < 0:
        raise QueueDomainError("VERSION_INVALID")
    if authorize(actor_ref, tenant_id, queue_id, "queue:staff_arrival") is not True:
        raise QueueDomainError("CHECK_IN_FORBIDDEN")
    if engine.dialect.name != "sqlite":
        raise QueueDomainError("QUEUE_ENGINE_NOT_QUALIFIED")
    v, q, vr, e = (c.__table__ for c in (QueueVisitRecord, QueueLine, QueueVisitResource, QueueEventRecord))
    with engine.connect() as conn:
        try:
            if conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
                raise QueueDomainError("QUEUE_FOREIGN_KEYS_REQUIRED")
            # SQLAlchemy autobegin above does not start a physical SQLite write transaction.
            # Explicit reservation serializes sequence allocation and event/state writes.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            if not conn.execute(select(q.c.id).where(q.c.tenant_id == tenant_id, q.c.id == queue_id, q.c.is_active.is_(True))).scalar_one_or_none():
                raise QueueDomainError("QUEUE_NOT_AVAILABLE")
            scope = (v.c.tenant_id == tenant_id, v.c.queue_id == queue_id, v.c.id == visit_id)
            row = conn.execute(select(v).where(*scope)).mappings().one_or_none()
            if row is None:
                raise QueueDomainError("VISIT_NOT_FOUND")
            if row["version"] != expected_version:
                raise QueueDomainError("VISIT_VERSION_CONFLICT")
            resources = frozenset(conn.execute(select(vr.c.resource_id).where(vr.c.tenant_id == tenant_id, vr.c.visit_id == visit_id)).scalars())
            current = QueueVisit(visit_id=visit_id, tenant_id=tenant_id, queue_id=queue_id,
                                 kind=VisitKind(row["visit_kind"]), status=VisitStatus(row["status"]),
                                 scheduled_at=_stored_utc(row["scheduled_at_utc"]),
                                 arrival_confirmed_at=_stored_utc(row["arrival_confirmed_at_utc"]),
                                 waiting_since=_stored_utc(row["waiting_since_utc"]),
                                 queue_sequence=row["queue_sequence"], resource_ids=resources,
                                 held_resource_id=row["held_resource_id"], version=row["version"])
            if reentry_reason is not None and current.status is not VisitStatus.NO_SHOW:
                raise QueueDomainError("AUDIT_REASON_CODE_UNEXPECTED")
            last = conn.execute(select(func.max(e.c.occurred_at_utc)).where(e.c.tenant_id == tenant_id, e.c.visit_ref == visit_id)).scalar_one()
            if last is not None and at < _stored_utc(last):
                raise QueueDomainError("EVENT_TIME_REGRESSION")
            sequence = next_sequence(conn, tenant_id, queue_id)
            plan = check_in(current, at=at, actor_ref=actor_ref, method=CheckInMethod.STAFF,
                            queue_sequence=sequence, authorized=True, reentry_reason=reentry_reason)
            next_visit = plan.visit
            changed = conn.execute(update(v).where(*scope, v.c.version == expected_version).values(
                status=next_visit.status.value, arrival_confirmed_at_utc=next_visit.arrival_confirmed_at,
                waiting_since_utc=next_visit.waiting_since, queue_sequence=next_visit.queue_sequence,
                held_resource_id=next_visit.held_resource_id, version=next_visit.version, closed_at_utc=None))
            if changed.rowcount != 1:
                raise QueueDomainError("VISIT_VERSION_CONFLICT")
            for ev in plan.events:
                conn.execute(insert(e).values(id=str(uuid4()), tenant_id=ev.tenant_id, visit_ref=ev.visit_id,
                    aggregate_version=ev.aggregate_version, event_type=ev.event_type.value,
                    state_before=ev.state_before.value, state_after=ev.state_after.value,
                    occurred_at_utc=ev.occurred_at, actor_kind=ev.actor_kind.value, actor_ref=ev.actor_ref,
                    reason_code=ev.reason_code, method=ev.method.value if ev.method else None,
                    resource_id=ev.resource_id))
            if before_commit is not None:
                before_commit()
            conn.commit()
            return next_visit
        except BaseException:
            conn.rollback()
            raise
