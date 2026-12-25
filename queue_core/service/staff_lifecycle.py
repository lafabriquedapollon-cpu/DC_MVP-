"""R3 candidate: remaining human Queue transitions. No clinical writes.
The host must authenticate a human and supply a trusted authorization callback.
None resource means queue-level grant; held resources require a second grant.
"""
from collections.abc import Callable
from datetime import datetime
from uuid import uuid4
from sqlalchemy import select, update, insert, func
from sqlalchemy.engine import Engine
from queue_core.domain import (ActorKind, QueueDomainError, QueueVisit, VisitStatus, as_utc,
    recall_visit, record_unlocated_after_call, return_to_waiting, complete_visit, cancel_visit, mark_no_show)
from queue_core.service.staff_call import Q, V, VR, E, _visit, _requeued_visits
from queue_core.service.staff_arrival import _stored_utc
from queue_core.service.sequence import next_sequence

# Eight historical R07 codes; ABSENT is the historical NO_SHOW test code.
REASONS = {
    'unlocated': frozenset({'PATIENT_NOT_PRESENT','CALL_UNANSWERED'}),
    'return_to_waiting': frozenset({'PATIENT_RETURNED','REQUEUE_AFTER_CALL','CHAIR_RELEASE_REQUEST'}),
    'cancel': frozenset({'PATIENT_REQUEST','SCHEDULING_ERROR','DUPLICATE_VISIT'}),
    'no_show': frozenset({'ABSENT'}),
}
ACTIONS = frozenset(REASONS) | {'recall','done'}
TERMINAL = frozenset({VisitStatus.DONE, VisitStatus.CANCELLED, VisitStatus.NO_SHOW})
Authorize = Callable[[str,str,str,str|None,str],bool]


def staff_lifecycle(engine: Engine, *, tenant_id: str, queue_id: str, visit_id: str,
                    expected_version: int, actor_ref: str, at: datetime,
                    action: str, authorize: Authorize, reason_code: str|None=None,
                    before_commit: Callable[[],None]|None=None) -> QueueVisit:
    if not isinstance(action,str) or action not in ACTIONS:
        raise QueueDomainError('QUEUE_ACTION_INVALID')
    if not all(isinstance(x,str) and x.strip() for x in (tenant_id,queue_id,visit_id,actor_ref)) or len(actor_ref)>64:
        raise QueueDomainError('QUEUE_SCOPE_REQUIRED')
    if type(expected_version) is not int or expected_version<0:
        raise QueueDomainError('VERSION_INVALID')
    op = 'queue:'+action
    if authorize(actor_ref,tenant_id,queue_id,None,op) is not True:
        raise QueueDomainError('QUEUE_ACTION_FORBIDDEN')
    if action in REASONS:
        if not isinstance(reason_code,str) or reason_code not in REASONS[action]:
            raise QueueDomainError('AUDIT_REASON_CODE_INVALID')
    elif reason_code is not None:
        raise QueueDomainError('AUDIT_REASON_CODE_UNEXPECTED')
    at=as_utc(at)
    if engine.dialect.name!='sqlite':
        raise QueueDomainError('QUEUE_ENGINE_NOT_QUALIFIED')
    with engine.connect() as c:
        try:
            if c.exec_driver_sql('PRAGMA foreign_keys').scalar_one()!=1:
                raise QueueDomainError('QUEUE_FOREIGN_KEYS_REQUIRED')
            c.exec_driver_sql('BEGIN IMMEDIATE')
            if c.execute(select(Q.c.id).where(Q.c.tenant_id==tenant_id,Q.c.id==queue_id,Q.c.is_active.is_(True))).scalar_one_or_none() is None:
                raise QueueDomainError('QUEUE_NOT_AVAILABLE')
            scope=(V.c.tenant_id==tenant_id,V.c.queue_id==queue_id,V.c.id==visit_id)
            row=c.execute(select(V).where(*scope)).mappings().one_or_none()
            if row is None: raise QueueDomainError('VISIT_NOT_FOUND')
            # Do not disclose the current version to staff lacking the chair grant.
            held=row['held_resource_id']
            if held is not None and authorize(actor_ref,tenant_id,queue_id,held,op) is not True:
                raise QueueDomainError('QUEUE_RESOURCE_FORBIDDEN')
            if row['version']!=expected_version: raise QueueDomainError('VISIT_VERSION_CONFLICT')
            resources=c.execute(select(VR.c.resource_id).where(VR.c.tenant_id==tenant_id,VR.c.visit_id==visit_id)).scalars()
            current=_visit(row,resources,visit_id in _requeued_visits(c,tenant_id,[row]))
            last=c.execute(select(func.max(E.c.occurred_at_utc)).where(E.c.tenant_id==tenant_id,E.c.visit_ref==visit_id)).scalar_one()
            if last is not None and at<_stored_utc(last): raise QueueDomainError('EVENT_TIME_REGRESSION')
            common=dict(at=at,actor_ref=actor_ref,authorized=True)
            if action=='recall': plan=recall_visit(current,**common)
            elif action=='unlocated': plan=record_unlocated_after_call(current,reason_code=reason_code,**common)
            elif action=='return_to_waiting':
                plan=return_to_waiting(current,reason_code=reason_code,queue_sequence=next_sequence(c,tenant_id,queue_id),**common)
            elif action=='done': plan=complete_visit(current,**common)
            elif action=='cancel': plan=cancel_visit(current,reason_code=reason_code,**common)
            else: plan=mark_no_show(current,actor_kind=ActorKind.HUMAN,reason_code=reason_code,**common)
            new=plan.visit
            if c.execute(update(V).where(*scope,V.c.version==expected_version).values(
                status=new.status.value,held_resource_id=new.held_resource_id,version=new.version,
                waiting_since_utc=new.waiting_since,queue_sequence=new.queue_sequence,
                closed_at_utc=at if new.status in TERMINAL else None)).rowcount!=1:
                raise QueueDomainError('VISIT_VERSION_CONFLICT')
            for ev in plan.events:
                c.execute(insert(E).values(id=str(uuid4()),tenant_id=ev.tenant_id,visit_ref=ev.visit_id,
                    aggregate_version=ev.aggregate_version,event_type=ev.event_type.value,state_before=ev.state_before.value,
                    state_after=ev.state_after.value,occurred_at_utc=ev.occurred_at,actor_kind=ev.actor_kind.value,
                    actor_ref=ev.actor_ref,reason_code=ev.reason_code,method=None,resource_id=ev.resource_id))
            if before_commit is not None:
                before_commit()
            c.commit()
            return new
        except BaseException:
            c.rollback()
            raise
