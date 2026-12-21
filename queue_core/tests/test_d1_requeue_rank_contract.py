"""Open policy conflict: G1 arrival precedence vs later no-old-priority wording.
This test deliberately records the latter interpretation; not a closed oracle.
"""
from datetime import timedelta
from sqlalchemy import insert, update
from queue_core.tests.test_d1_staff_arrival_candidate import db, arrive, NOW, V
from queue_core.tests.test_d1_staff_call_candidate import R, VR, cmd
from queue_core.tests.test_d1_staff_lifecycle_candidate import life


def test_requeue_does_not_restore_old_walkin_rank(db):
    with db.begin() as c:
        c.execute(update(V).where(V.c.id.in_(['A','B'])).values(visit_kind='WALK_IN',scheduled_at_utc=None))
        c.execute(insert(R).values(id='R',tenant_id='T',resource_key='R',resource_kind='CHAIR',is_active=True))
        c.execute(insert(VR),[dict(tenant_id='T',visit_id=v,resource_id='R') for v in ('A','B')])
    arrive(db)
    arrive(db,visit_id='B',at=NOW+timedelta(minutes=1))
    cmd(db,at=NOW+timedelta(minutes=2))
    v=life(db,'return_to_waiting',at=NOW+timedelta(minutes=3),reason_code='REQUEUE_AFTER_CALL')
    assert v.queue_sequence==3
    # New position interpretation: B should be callable without an override.
    assert cmd(db,visit_id='B',at=NOW+timedelta(minutes=4)).visit_id=='B'
