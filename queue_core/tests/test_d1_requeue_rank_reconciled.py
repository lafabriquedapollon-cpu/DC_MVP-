from datetime import timedelta
import pytest
from sqlalchemy import insert, update
from queue_core.domain import QueueVisit, VisitKind, VisitStatus, QueueDomainError, rank_waiting_visits
from queue_core.tests.test_d1_staff_arrival_candidate import db, arrive, state, NOW, V
from queue_core.tests.test_d1_staff_call_candidate import R, VR, cmd
from queue_core.tests.test_d1_staff_lifecycle_candidate import life


def make_visit(vid, kind, arrival, admitted, seq, scheduled=None, **kw):
    return QueueVisit(visit_id=vid,tenant_id=kw.pop('tenant_id','T'),queue_id='Q',kind=kind,status=VisitStatus.WAITING,
        scheduled_at=scheduled,arrival_confirmed_at=NOW+timedelta(minutes=arrival),waiting_since=NOW+timedelta(minutes=admitted),
        queue_sequence=seq,resource_ids=frozenset(kw.pop('resources',{'R'})),**kw)


def rank(*visits):
    return [r.visit.visit_id for r in rank_waiting_visits(visits,tenant_id='T',queue_id='Q',resource_id='R',
        available_resource_ids=frozenset({'R'}),evaluated_at=NOW+timedelta(minutes=10),tenant_timezone='Africa/Casablanca')]


def test_same_slot_return_uses_new_admission():
    a=make_visit('A',VisitKind.APPOINTMENT,0,3,3,NOW,requeued=True)
    b=make_visit('B',VisitKind.APPOINTMENT,1,1,2,NOW)
    assert rank(a,b)==['B','A']


def test_due_appointment_class_and_scheduled_time_remain_primary():
    a=make_visit('A',VisitKind.APPOINTMENT,0,5,4,NOW,requeued=True)
    b=make_visit('B',VisitKind.APPOINTMENT,1,1,2,NOW+timedelta(minutes=1))
    w=make_visit('W',VisitKind.WALK_IN,0,0,1)
    f=make_visit('F',VisitKind.APPOINTMENT,0,0,5,NOW+timedelta(minutes=11))
    assert rank(w,b,a,f)==['A','B','W']


def test_walkin_ties_use_new_sequence_and_filter_scope():
    a=make_visit('A',VisitKind.WALK_IN,0,3,4,requeued=True)
    b=make_visit('B',VisitKind.WALK_IN,1,3,3,requeued=True)
    x=make_visit('X',VisitKind.WALK_IN,0,0,1,tenant_id='OTHER')
    y=make_visit('Y',VisitKind.WALK_IN,0,0,2,resources={'S'})
    f=make_visit('F',VisitKind.WALK_IN,0,11,5)
    assert rank(a,b,x,y,f)==['B','A']

@pytest.mark.parametrize('walkin',[True,False])
def test_transactional_requeue_preserves_arrival_and_refuses_old_rank(db,walkin):
    with db.begin() as c:
        if walkin: c.execute(update(V).where(V.c.id.in_(['A','B'])).values(visit_kind='WALK_IN',scheduled_at_utc=None))
        c.execute(insert(R).values(id='R',tenant_id='T',resource_key='R',resource_kind='CHAIR',is_active=True))
        c.execute(insert(VR),[dict(tenant_id='T',visit_id=v,resource_id='R') for v in ('A','B')])
    arrive(db); arrive(db,visit_id='B',at=NOW+timedelta(minutes=1))
    cmd(db,at=NOW+timedelta(minutes=2))
    v=life(db,'return_to_waiting',at=NOW+timedelta(minutes=3),reason_code='REQUEUE_AFTER_CALL')
    assert v.arrival_confirmed_at==NOW and v.waiting_since==NOW+timedelta(minutes=3) and v.queue_sequence==3
    before=state(db)
    with pytest.raises(QueueDomainError,match='QUEUE_OVERRIDE_REQUIRED'):
        cmd(db,expected_version=v.version,at=NOW+timedelta(minutes=4))
    assert state(db)==before
    assert cmd(db,visit_id='B',at=NOW+timedelta(minutes=4)).visit_id=='B'
    assert cmd(db,expected_version=v.version,at=NOW+timedelta(minutes=5)).visit_id=='A'
    assert [e['event_type'] for e in state(db)[1]].count('ARRIVED')==1
