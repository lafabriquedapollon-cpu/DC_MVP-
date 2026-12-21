from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from sqlalchemy import insert, update, delete, select
from sqlalchemy.exc import IntegrityError
from queue_core.domain import QueueDomainError, VisitStatus
from queue_core.persistence.models import QueueResource,QueueVisitResource
from queue_core.service.staff_call import staff_call,staff_move_to_chair
from queue_core.service.sequence import counter
from queue_core.tests.test_d1_staff_arrival_candidate import db, arrive, state, NOW, V, Q, E

R,VR=QueueResource.__table__,QueueVisitResource.__table__
@pytest.fixture
def ready(db):
    with db.begin() as c:
        c.execute(insert(R),[dict(id=r,tenant_id=t,resource_key=r,resource_kind='CHAIR',is_active=True) for r,t in [('R','T'),('S','T'),('X','OTHER')]])
        c.execute(insert(VR),[dict(tenant_id='T',visit_id=v,resource_id='R') for v in ['A','B']])
    arrive(db,visit_id='A'); arrive(db,visit_id='B')
    return db

def cmd(db, action=staff_call, **changes):
    args=dict(tenant_id='T',queue_id='Q',visit_id='A',resource_id='R',expected_version=2,actor_ref='STAFF',at=NOW,
              authorize=lambda a,t,q,r,op: (a,t,q,r)==('STAFF','T','Q','R') and op in ('queue:call','queue:chair'))
    args.update(changes)
    return action(db,**args)

def test_authoritative_order(ready):
    with pytest.raises(QueueDomainError,match='QUEUE_OVERRIDE_REQUIRED'): cmd(ready,visit_id='B')
    assert state(ready,'B')[0]['status']=='WAITING'
    v=cmd(ready); assert v.status is VisitStatus.CALLED and v.held_resource_id is None
    assert [e['event_type'] for e in state(ready)[1]]==['ARRIVED','WAITING_ENTERED','CALLED']
    assert cmd(ready,visit_id='B').status is VisitStatus.CALLED

def test_override_audited(ready):
    v=cmd(ready,visit_id='B',out_of_order_reason='STAFF_EXCEPTION',authorize=lambda *a:True)
    assert v.version==4
    assert [(e['event_type'],e['reason_code']) for e in state(ready,'B')[1][-2:]]==[('ORDER_OVERRIDE','STAFF_EXCEPTION'),('CALLED','STAFF_EXCEPTION')]

@pytest.mark.parametrize('changes,code',[
    ({'authorize':lambda *a:False},'CALL_FORBIDDEN'),({'visit_id':'C'},'VISIT_NOT_FOUND'),
    ({'expected_version':0},'VISIT_VERSION_CONFLICT'),({'resource_id':'X','authorize':lambda *a:True},'CALL_NOT_ELIGIBLE_OR_STALE'),
    ({'resource_id':'S','authorize':lambda *a:True},'CALL_NOT_ELIGIBLE_OR_STALE'),
    ({'visit_id':'B','out_of_order_reason':'STAFF_EXCEPTION'},'QUEUE_OVERRIDE_REQUIRED'),
    ({'out_of_order_reason':'free text'},'AUDIT_REASON_CODE_INVALID'),
    ({'out_of_order_reason':'STAFF_EXCEPTION','authorize':lambda *a:True},'QUEUE_OVERRIDE_NOT_REQUIRED'),
    ({'at':NOW-timedelta(seconds=1)},'EVENT_TIME_REGRESSION')])
def test_call_refusals(ready,changes,code):
    with pytest.raises(QueueDomainError,match=code):cmd(ready,**changes)
    for v in ['A','B']: assert state(ready,v)[0]['status']=='WAITING' and len(state(ready,v)[1])==2

def test_due_appointment_before_walkin(ready):
    with ready.begin() as c: c.execute(update(V).where(V.c.id=='A').values(visit_kind='WALK_IN',scheduled_at_utc=None))
    with pytest.raises(QueueDomainError,match='QUEUE_OVERRIDE_REQUIRED'):cmd(ready)
    assert cmd(ready,visit_id='B').status is VisitStatus.CALLED

def test_future_and_inactive_resource(ready):
    with ready.begin() as c: c.execute(update(V).where(V.c.id=='A').values(scheduled_at_utc=NOW+timedelta(hours=1)))
    with pytest.raises(QueueDomainError,match='CALL_NOT_ELIGIBLE_OR_STALE'):cmd(ready)
    with ready.begin() as c:c.execute(update(R).where(R.c.id=='R').values(is_active=False))
    with pytest.raises(QueueDomainError,match='CALL_NOT_ELIGIBLE_OR_STALE'):cmd(ready,visit_id='B')

def test_same_visit_concurrent(ready):
    def run(_):
        try:cmd(ready);return 'PASS'
        except QueueDomainError as e:return e.code
    with ThreadPoolExecutor(max_workers=2) as ex: assert sorted(ex.map(run,range(2)))==['PASS','VISIT_VERSION_CONFLICT']
    assert len(state(ready)[1])==3

def test_chair_claim_and_occupancy(ready):
    cmd(ready)
    v=cmd(ready,staff_move_to_chair,expected_version=3)
    assert v.status is VisitStatus.CHAIR and v.held_resource_id=='R'
    assert [(e['event_type'],e['resource_id']) for e in state(ready)[1][-2:]]==[('RESOURCE_CLAIMED','R'),('CHAIR',None)]
    with pytest.raises(QueueDomainError,match='CALL_NOT_ELIGIBLE_OR_STALE'):cmd(ready,visit_id='B')

def test_concurrent_chair_one_winner(ready):
    cmd(ready);cmd(ready,visit_id='B')
    def run(v):
        try:cmd(ready,staff_move_to_chair,visit_id=v,expected_version=3);return 'PASS'
        except QueueDomainError as e:return e.code
    with ThreadPoolExecutor(max_workers=2) as ex:assert sorted(ex.map(run,['A','B']))==['PASS','RESOURCE_NOT_AVAILABLE']
    assert {state(ready,v)[0]['status'] for v in ['A','B']}=={'CALLED','CHAIR'}

def test_chair_permission(ready):
    cmd(ready)
    with pytest.raises(QueueDomainError,match='CHAIR_FORBIDDEN'):cmd(ready,staff_move_to_chair,expected_version=3,authorize=lambda *a:False)
    assert state(ready)[0]['status']=='CALLED'

@pytest.mark.parametrize('action,event_type,version,precall',[(staff_call,'CALLED',2,False),(staff_move_to_chair,'CHAIR',3,True)])
def test_rollback(ready,action,event_type,version,precall):
    if precall:cmd(ready)
    before=state(ready)
    with ready.begin() as c:c.exec_driver_sql(f"CREATE TRIGGER test_abort BEFORE INSERT ON queue_event_log WHEN NEW.event_type='{event_type}' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    with pytest.raises(IntegrityError):cmd(ready,action,expected_version=version)
    assert state(ready)==before

def test_counter_survives_purge(db):
    assert arrive(db).queue_sequence==1
    with db.begin() as c:c.execute(delete(V).where(V.c.id=='A'))
    assert arrive(db,visit_id='B').queue_sequence==2
    with db.connect() as c:assert c.execute(select(counter.c.last_sequence)).scalar_one()==2

def test_counter_rollback(db):
    with db.begin() as c:c.exec_driver_sql("CREATE TRIGGER abort_arrival BEFORE INSERT ON queue_event_log BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    with pytest.raises(IntegrityError):arrive(db)
    with db.connect() as c:assert c.execute(select(counter)).all()==[]
    with db.begin() as c:c.exec_driver_sql('DROP TRIGGER abort_arrival')
    assert arrive(db).queue_sequence==1
