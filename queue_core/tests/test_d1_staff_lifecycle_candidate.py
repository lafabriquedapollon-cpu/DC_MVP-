from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from sqlalchemy import select,update
from sqlalchemy.exc import IntegrityError
from queue_core.domain import QueueDomainError, VisitStatus
from queue_core.service.staff_call import staff_move_to_chair
from queue_core.service.staff_lifecycle import staff_lifecycle
from queue_core.service.sequence import counter
from queue_core.tests.test_d1_staff_arrival_candidate import db,arrive,state,NOW,V,Q
from queue_core.tests.test_d1_staff_call_candidate import ready,cmd


def life(db, action, **kw):
    args=dict(tenant_id='T',queue_id='Q',visit_id='A',expected_version=3,actor_ref='STAFF',at=NOW,
        action=action,authorize=lambda a,t,q,r,op:(a,t,q)==('STAFF','T','Q') and r in (None,'R'))
    args.update(kw)
    return staff_lifecycle(db,**args)

def chair(db):
    cmd(db);return cmd(db,staff_move_to_chair,expected_version=3)

def test_recall_and_unlocated_remain_called(ready):
    cmd(ready)
    for i in range(5): assert life(ready,'recall',expected_version=3+i).status is VisitStatus.CALLED
    for i,reason in enumerate(('CALL_UNANSWERED','PATIENT_NOT_PRESENT')):
        assert life(ready,'unlocated',expected_version=8+i,reason_code=reason).status is VisitStatus.CALLED
    row,ev=state(ready)
    assert row['closed_at_utc'] is None and row['version']==10
    assert [e['event_type'] for e in ev][-7:]==['RECALLED']*5+['UNLOCATED_AFTER_CALL']*2
    assert all(e['actor_kind']=='HUMAN' for e in ev)

def test_return_from_called_new_sequence(ready):
    cmd(ready)
    v=life(ready,'return_to_waiting',reason_code='REQUEUE_AFTER_CALL',at=NOW+timedelta(minutes=1))
    assert v.status is VisitStatus.WAITING and v.queue_sequence==3 and v.waiting_since==NOW+timedelta(minutes=1)
    assert state(ready)[1][-1]['event_type']=='RETURNED_TO_WAITING'

def test_return_from_chair_releases_and_audits(ready):
    chair(ready)
    v=life(ready,'return_to_waiting',expected_version=5,reason_code='CHAIR_RELEASE_REQUEST')
    assert v.status is VisitStatus.WAITING and v.held_resource_id is None and v.queue_sequence==3
    assert [(e['event_type'],e['resource_id']) for e in state(ready)[1][-2:]]==[('RESOURCE_RELEASED','R'),('RETURNED_TO_WAITING',None)]

def test_done_releases_and_closes(ready):
    chair(ready)
    v=life(ready,'done',expected_version=5)
    row,ev=state(ready)
    assert v.status is VisitStatus.DONE and row['held_resource_id'] is None and row['closed_at_utc']==NOW.replace(tzinfo=None)
    assert [e['event_type'] for e in ev[-2:]]==['RESOURCE_RELEASED','DONE']
    assert cmd(ready,visit_id='B').status is VisitStatus.CALLED

@pytest.mark.parametrize('phase', ['PLANNED','WAITING','CALLED'])
@pytest.mark.parametrize('reason',['PATIENT_REQUEST','SCHEDULING_ERROR','DUPLICATE_VISIT'])
def test_cancel_allowed(db,phase,reason):
    # no resource required for cancel; initialize real arrivals when necessary
    if phase=='WAITING': arrive(db)
    if phase=='CALLED':
        # reuse a valid arrived aggregate and prepare called via real service
        from sqlalchemy import insert
        from queue_core.tests.test_d1_staff_call_candidate import R,VR
        with db.begin() as c:
            c.execute(insert(R).values(id='R',tenant_id='T',resource_key='R',resource_kind='CHAIR',is_active=True))
            c.execute(insert(VR).values(tenant_id='T',visit_id='A',resource_id='R'))
        arrive(db);cmd(db)
    ver={'PLANNED':0,'WAITING':2,'CALLED':3}[phase]
    assert life(db,'cancel',expected_version=ver,reason_code=reason).status is VisitStatus.CANCELLED
    row,ev=state(db);assert row['closed_at_utc'] is not None and ev[-1]['reason_code']==reason

@pytest.mark.parametrize('phase',['PLANNED','EN_ROUTE'])
def test_no_show_human_reentry(db,phase):
    if phase=='EN_ROUTE':
        with db.begin() as c:c.execute(update(V).where(V.c.id=='A').values(status=phase))
    v=life(db,'no_show',expected_version=0,reason_code='ABSENT')
    assert v.status is VisitStatus.NO_SHOW and state(db)[0]['closed_at_utc'] is not None
    assert state(db)[1][-1]['actor_kind']=='HUMAN'
    with pytest.raises(QueueDomainError,match='NO_SHOW_REENTRY_REASON_REQUIRED'):arrive(db,expected_version=1)
    v=arrive(db,expected_version=1,reentry_reason='ARRIVED_LATER',at=NOW+timedelta(minutes=1))
    assert v.status is VisitStatus.WAITING and state(db)[0]['closed_at_utc'] is None
    assert [e['event_type'] for e in state(db)[1]]==['NO_SHOW','ARRIVED','WAITING_ENTERED']

@pytest.mark.parametrize('action,reason,code', [('recall',None,'RECALL_STATE_CONFLICT'),('unlocated','CALL_UNANSWERED','UNLOCATED_STATE_CONFLICT'),('return_to_waiting','PATIENT_RETURNED','RETURN_TO_WAITING_STATE_CONFLICT'),('done',None,'DONE_STATE_CONFLICT'),('no_show','ABSENT','NO_SHOW_STATE_CONFLICT')])
def test_waiting_refusals(ready,action,reason,code):
    before=state(ready)
    with pytest.raises(QueueDomainError,match=code):life(ready,action,expected_version=2,reason_code=reason)
    assert state(ready)==before

@pytest.mark.parametrize('action,reason',[('cancel','PATIENT_REQUEST'),('no_show','ABSENT')])
def test_chair_cannot_cancel_or_no_show(ready,action,reason):
    chair(ready);before=state(ready)
    with pytest.raises(QueueDomainError,match='STATE_CONFLICT'):life(ready,action,expected_version=5,reason_code=reason)
    assert state(ready)==before

@pytest.mark.parametrize('action,reason',[('done',None),('return_to_waiting','CHAIR_RELEASE_REQUEST')])
def test_chair_grant_before_version(ready,action,reason):
    chair(ready);before=state(ready)
    with pytest.raises(QueueDomainError,match='QUEUE_RESOURCE_FORBIDDEN'):
        life(ready,action,expected_version=0,reason_code=reason,authorize=lambda a,t,q,r,op:r is None)
    assert state(ready)==before

@pytest.mark.parametrize('kw,code',[({'authorize':lambda *a:False},'QUEUE_ACTION_FORBIDDEN'),({'visit_id':'C'},'VISIT_NOT_FOUND'),({'expected_version':2},'VISIT_VERSION_CONFLICT'),({'at':NOW-timedelta(seconds=1)},'EVENT_TIME_REGRESSION'),({'reason_code':'SENSITIVE_CODE'},'AUDIT_REASON_CODE_UNEXPECTED')])
def test_recall_negative(ready,kw,code):
    cmd(ready);before=state(ready)
    with pytest.raises(QueueDomainError,match=code):life(ready,'recall',**kw)
    assert state(ready)==before

@pytest.mark.parametrize('action,reason',[('unlocated','ABSENT'),('return_to_waiting','PATIENT_REQUEST'),('cancel','SENSITIVE_CODE'),('no_show','CALL_UNANSWERED'),('cancel',None)])
def test_closed_reason_catalog(ready,action,reason):
    cmd(ready);before=state(ready)
    with pytest.raises(QueueDomainError,match='AUDIT_REASON_CODE_INVALID'):life(ready,action,reason_code=reason)
    assert state(ready)==before

def test_no_show_future_and_walkin(db):
    with db.begin() as c:c.execute(update(V).where(V.c.id=='A').values(scheduled_at_utc=NOW+timedelta(hours=1)))
    with pytest.raises(QueueDomainError,match='NO_SHOW_BEFORE_APPOINTMENT_FORBIDDEN'):life(db,'no_show',expected_version=0,reason_code='ABSENT')
    with db.begin() as c:c.execute(update(V).where(V.c.id=='A').values(visit_kind='WALK_IN',scheduled_at_utc=None))
    with pytest.raises(QueueDomainError,match='NO_SHOW_STATE_CONFLICT'):life(db,'no_show',expected_version=0,reason_code='ABSENT')
    assert not state(db)[1]

@pytest.mark.parametrize('action,reason,event_type',[('done',None,'DONE'),('return_to_waiting','CHAIR_RELEASE_REQUEST','RETURNED_TO_WAITING')])
def test_atomic_release_rollback(ready,action,reason,event_type):
    chair(ready);before=state(ready)
    with ready.begin() as c:c.exec_driver_sql(f"CREATE TRIGGER abort_lifecycle BEFORE INSERT ON queue_event_log WHEN NEW.event_type='{event_type}' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    with pytest.raises(IntegrityError):life(ready,action,expected_version=5,reason_code=reason)
    assert state(ready)==before
    with ready.connect() as c:assert c.execute(select(counter.c.last_sequence)).scalar_one()==2

def test_concurrent_done_vs_return(ready):
    chair(ready)
    def run(action):
        try: life(ready,action,expected_version=5,reason_code='CHAIR_RELEASE_REQUEST' if action=='return_to_waiting' else None);return 'PASS'
        except QueueDomainError as e:return e.code
    with ThreadPoolExecutor(max_workers=2) as ex: assert sorted(ex.map(run,['done','return_to_waiting']))==['PASS','VISIT_VERSION_CONFLICT']
    row,ev=state(ready);assert row['held_resource_id'] is None and len([e for e in ev if e['event_type']=='RESOURCE_RELEASED'])==1

def test_reentry_time_and_reason(db):
    life(db,'no_show',expected_version=0,reason_code='ABSENT')
    for kw,code in [({'reentry_reason':'SENSITIVE_CODE'},'AUDIT_REASON_CODE_INVALID'),({'reentry_reason':'ARRIVED_LATER','at':NOW-timedelta(seconds=1)},'EVENT_TIME_REGRESSION')]:
        with pytest.raises(QueueDomainError,match=code):arrive(db,expected_version=1,**kw)
    assert state(db)[0]['status']=='NO_SHOW' and len(state(db)[1])==1
