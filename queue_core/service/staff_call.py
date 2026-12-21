"""Candidate authoritative call / chair transitions, using historic domain.
CALLED does not occupy a chair; only CHAIR claims the resource. The host
must bind a trusted human actor and resource-aware authorization callback.
No HTTP, clinical writes or implicit schema setup.
"""
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
import re
from uuid import uuid4
from sqlalchemy import select, update, insert, func
from sqlalchemy.engine import Engine
from queue_core.domain import QueueVisit, VisitKind, VisitStatus, QueueDomainError, call_visit, move_to_chair, as_utc
from queue_core.persistence.models import QueueTenant, QueueLine, QueueResource, QueueVisitRecord, QueueVisitResource, QueueEventRecord
from queue_core.service.staff_arrival import _stored_utc

T,Q,R,V,VR,E = (m.__table__ for m in (QueueTenant, QueueLine, QueueResource, QueueVisitRecord, QueueVisitResource, QueueEventRecord))
ResourceAuthorize = Callable[[str,str,str,str,str],bool]


def _visit(row, resources, requeued=False):
    return QueueVisit(visit_id=row['id'],tenant_id=row['tenant_id'],queue_id=row['queue_id'],
        kind=VisitKind(row['visit_kind']),status=VisitStatus(row['status']),
        scheduled_at=_stored_utc(row['scheduled_at_utc']),arrival_confirmed_at=_stored_utc(row['arrival_confirmed_at_utc']),
        waiting_since=_stored_utc(row['waiting_since_utc']),queue_sequence=row['queue_sequence'],
        held_resource_id=row['held_resource_id'],resource_ids=frozenset(resources),version=row['version'],requeued=requeued)


def _requeued_visits(c, tenant, rows):
    # Server audit is the source of truth; the client cannot set the marker.
    # Match the current waiting entry, including version, to avoid stale events.
    by_id = {r['id']: r for r in rows}
    if not by_id:
        return set()
    returned = set()
    for vid, at, version in c.execute(select(E.c.visit_ref,E.c.occurred_at_utc,E.c.aggregate_version).where(
            E.c.tenant_id==tenant,E.c.visit_ref.in_(by_id),E.c.event_type=='RETURNED_TO_WAITING')):
        row=by_id[vid]
        if version<=row['version'] and _stored_utc(at)==_stored_utc(row['waiting_since_utc']):
            returned.add(vid)
    return returned


def staff_call(engine:Engine, *, tenant_id:str,queue_id:str,visit_id:str,resource_id:str,
               expected_version:int,actor_ref:str,at:datetime,authorize:ResourceAuthorize,
               out_of_order_reason:str|None=None, before_commit:Callable[[],None]|None=None)->QueueVisit:
    return _transition(engine,tenant_id,queue_id,visit_id,resource_id,expected_version,actor_ref,at,authorize,'call',out_of_order_reason,before_commit)


def staff_move_to_chair(engine:Engine, *, tenant_id:str,queue_id:str,visit_id:str,resource_id:str,
                        expected_version:int,actor_ref:str,at:datetime,authorize:ResourceAuthorize,
                        before_commit:Callable[[],None]|None=None)->QueueVisit:
    return _transition(engine,tenant_id,queue_id,visit_id,resource_id,expected_version,actor_ref,at,authorize,'chair',None,before_commit)


def _transition(engine,tenant,queue,visit_id,resource,version,actor,at,authorize,action,reason,before_commit):
    if not all(isinstance(x,str) and x.strip() for x in (tenant,queue,visit_id,resource,actor)) or len(actor)>64:
        raise QueueDomainError('CALL_SCOPE_REQUIRED')
    if type(version) is not int or version<0: raise QueueDomainError('VERSION_INVALID')
    if reason is not None and (not isinstance(reason,str) or re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}',reason) is None):
        raise QueueDomainError('AUDIT_REASON_CODE_INVALID')
    at=as_utc(at)
    if authorize(actor,tenant,queue,resource,'queue:'+action) is not True:
        raise QueueDomainError(action.upper()+'_FORBIDDEN')
    if engine.dialect.name!='sqlite': raise QueueDomainError('QUEUE_ENGINE_NOT_QUALIFIED')
    with engine.connect() as c:
        try:
            if c.exec_driver_sql('PRAGMA foreign_keys').scalar_one()!=1: raise QueueDomainError('QUEUE_FOREIGN_KEYS_REQUIRED')
            c.exec_driver_sql('BEGIN IMMEDIATE')
            if c.execute(select(Q.c.id).where(Q.c.tenant_id==tenant,Q.c.id==queue,Q.c.is_active.is_(True))).scalar_one_or_none() is None:
                raise QueueDomainError('QUEUE_NOT_AVAILABLE')
            scope=(V.c.tenant_id==tenant,V.c.queue_id==queue,V.c.id==visit_id)
            row=c.execute(select(V).where(*scope)).mappings().one_or_none()
            if row is None: raise QueueDomainError('VISIT_NOT_FOUND')
            if row['version']!=version: raise QueueDomainError('VISIT_VERSION_CONFLICT')
            # Occupancy is global to the tenant, not just this queue.
            active=c.execute(select(R.c.id).where(R.c.tenant_id==tenant,R.c.id==resource,R.c.is_active.is_(True))).scalar_one_or_none()
            occupied=c.execute(select(V.c.id).where(V.c.tenant_id==tenant,V.c.held_resource_id==resource)).scalar_one_or_none()
            available=active is not None and occupied is None
            # Full WAITING set and resource assignments read under the same lock.
            rows=c.execute(select(V).where(V.c.tenant_id==tenant,V.c.queue_id==queue,V.c.status=='WAITING')).mappings().all() if action=='call' else []
            ids={r['id'] for r in rows}|{visit_id}
            resources=defaultdict(set)
            for vid,rid in c.execute(select(VR.c.visit_id,VR.c.resource_id).where(VR.c.tenant_id==tenant,VR.c.visit_id.in_(ids))):
                resources[vid].add(rid)
            requeued=_requeued_visits(c,tenant,[*rows,row])
            current=_visit(row,resources[visit_id],visit_id in requeued)
            last=c.execute(select(func.max(E.c.occurred_at_utc)).where(E.c.tenant_id==tenant,E.c.visit_ref==visit_id)).scalar_one()
            if last is not None and at<_stored_utc(last): raise QueueDomainError('EVENT_TIME_REGRESSION')
            if action=='call':
                timezone=c.execute(select(T.c.timezone_name).where(T.c.id==tenant)).scalar_one()
                plan=call_visit(current,at=at,actor_ref=actor,authorized=True,
                    candidates=[_visit(r,resources[r['id']],r['id'] in requeued) for r in rows],resource_id=resource,
                    available_resource_ids=frozenset({resource}) if available else frozenset(),tenant_timezone=timezone,
                    out_of_order_reason=reason,can_override=reason is not None and authorize(actor,tenant,queue,resource,'queue:override') is True)
            else:
                plan=move_to_chair(current,at=at,actor_ref=actor,resource_id=resource,resource_available=available,authorized=True)
            new=plan.visit
            if c.execute(update(V).where(*scope,V.c.version==version).values(status=new.status.value,held_resource_id=new.held_resource_id,version=new.version)).rowcount!=1:
                raise QueueDomainError('VISIT_VERSION_CONFLICT')
            for ev in plan.events:
                c.execute(insert(E).values(id=str(uuid4()),tenant_id=ev.tenant_id,visit_ref=ev.visit_id,aggregate_version=ev.aggregate_version,
                    event_type=ev.event_type.value,state_before=ev.state_before.value,state_after=ev.state_after.value,occurred_at_utc=ev.occurred_at,
                    actor_kind=ev.actor_kind.value,actor_ref=ev.actor_ref,reason_code=ev.reason_code,method=None,resource_id=ev.resource_id))
            if before_commit is not None:
                before_commit()
            c.commit()
            return new
        except BaseException:
            c.rollback()
            raise
