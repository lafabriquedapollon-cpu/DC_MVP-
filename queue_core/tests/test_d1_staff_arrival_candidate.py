from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.exc import IntegrityError

from queue_core.domain import QueueDomainError, VisitStatus
from queue_core.persistence.base import QueueBase
from queue_core.persistence.models import QueueEventRecord, QueueLine, QueueTenant, QueueVisitRecord
from queue_core.service.staff_arrival import staff_arrival
from queue_core.service.sequence import counter

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
V, E, Q = (m.__table__ for m in (QueueVisitRecord, QueueEventRecord, QueueLine))

@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue-synthetic.sqlite'}")
    @event.listens_for(engine, 'connect')
    def fk(conn, _):
        conn.execute('PRAGMA foreign_keys=ON')
    QueueBase.metadata.create_all(engine)
    counter.create(engine)
    with engine.begin() as c:
        c.execute(insert(QueueTenant.__table__), [dict(id=t, timezone_name='Africa/Casablanca', created_at_utc=NOW) for t in ('T', 'OTHER')])
        c.execute(insert(Q), [dict(id=q, tenant_id=t, queue_key=q, is_active=True) for q,t in [('Q','T'),('Q2','OTHER')]])
        c.execute(insert(V), [dict(id=x, tenant_id=t, queue_id=q, visit_kind='APPOINTMENT', status='PLANNED', scheduled_at_utc=NOW, version=0) for x,t,q in [('A','T','Q'),('B','T','Q'),('C','OTHER','Q2')]])
    yield engine
    engine.dispose()

def arrive(db, **kw):
    args = dict(tenant_id='T', queue_id='Q', visit_id='A', expected_version=0, actor_ref='STAFF', at=NOW,
                authorize=lambda actor, tenant, queue, action: (actor,tenant,queue,action)==('STAFF','T','Q','queue:staff_arrival'))
    args.update(kw)
    return staff_arrival(db, **args)

def state(db, visit='A'):
    with db.connect() as c:
        r = c.execute(select(V).where(V.c.id==visit)).mappings().one()
        ev = c.execute(select(E).where(E.c.visit_ref==visit).order_by(E.c.aggregate_version)).mappings().all()
        return r, ev

def test_atomic_arrival(db):
    result = arrive(db)
    assert result.status is VisitStatus.WAITING and result.version == 2
    r, ev = state(db)
    assert (r['status'],r['version'],r['queue_sequence'])==('WAITING',2,1)
    assert [(x['event_type'],x['aggregate_version']) for x in ev]==[('ARRIVED',1),('WAITING_ENTERED',2)]
    assert all(x['actor_ref']=='STAFF' and x['tenant_id']=='T' for x in ev)

@pytest.mark.parametrize('changes,code', [({'authorize':lambda *a: False},'CHECK_IN_FORBIDDEN'),({'visit_id':'C'},'VISIT_NOT_FOUND'),({'expected_version':3},'VISIT_VERSION_CONFLICT'),({'tenant_id':'OTHER','queue_id':'Q2','visit_id':'C'},'CHECK_IN_FORBIDDEN'),({'actor_ref':'X'},'CHECK_IN_FORBIDDEN')])
def test_refusals_no_write(db,changes,code):
    with pytest.raises(QueueDomainError,match=code): arrive(db,**changes)
    for i in ('A','B','C'):
        r,ev=state(db,i); assert r['status']=='PLANNED' and r['version']==0 and not ev

def test_stale_retry_no_duplicate(db):
    arrive(db)
    with pytest.raises(QueueDomainError,match='VISIT_VERSION_CONFLICT'): arrive(db)
    assert len(state(db)[1])==2

def test_event_failure_rolls_back_state_and_first_event(db):
    # Inject failure on second event; first insert and update must disappear.
    with db.begin() as c:
        c.exec_driver_sql("CREATE TRIGGER test_abort_second BEFORE INSERT ON queue_event_log WHEN NEW.event_type='WAITING_ENTERED' BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")
    with pytest.raises(IntegrityError): arrive(db)
    r,ev=state(db); assert r['status']=='PLANNED' and r['version']==0 and not ev

def test_concurrent_arrivals_unique_sequence(db):
    with ThreadPoolExecutor(max_workers=2) as ex:
        a,b = list(ex.map(lambda i: arrive(db,visit_id=i), ('A','B')))
    assert {a.queue_sequence,b.queue_sequence}=={1,2}
    assert len(state(db,'A')[1])==len(state(db,'B')[1])==2

def test_concurrent_same_visit_one_winner(db):
    def run(_):
        try: arrive(db); return 'PASS'
        except QueueDomainError as e: return e.code
    with ThreadPoolExecutor(max_workers=2) as ex: result=list(ex.map(run,range(2)))
    assert sorted(result)==['PASS','VISIT_VERSION_CONFLICT']
    assert len(state(db)[1])==2

def test_inactive_queue_refused(db):
    with db.begin() as c: c.execute(update(Q).where(Q.c.id=='Q').values(is_active=False))
    with pytest.raises(QueueDomainError,match='QUEUE_NOT_AVAILABLE'): arrive(db)
    assert not state(db)[1]

def test_missing_foreign_keys_fails_closed():
    engine=create_engine('sqlite:///:memory:')
    try:
        with pytest.raises(QueueDomainError,match='QUEUE_FOREIGN_KEYS_REQUIRED'): arrive(engine)
    finally: engine.dispose()
