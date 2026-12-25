"""ASGI/SQLite contract tests. Identity lease below is synthetic, NOT real IAM."""
from contextlib import contextmanager
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import insert, update
from queue_core.api.staff import Authority, create_staff_router, ROLE_ACTIONS
from queue_core.tests.test_d1_staff_arrival_candidate import db, state, NOW, V
from queue_core.tests.test_d1_staff_call_candidate import R, VR


def identity(role, actor, tenant='T', queue='Q', resources=('R',)):
    ops=ROLE_ACTIONS.get(role, frozenset())
    return Authority(actor,tenant,role,frozenset((queue,op) for op in ops),frozenset((queue,r,op) for r in resources for op in ops))

@pytest.fixture
def api(db):
    with db.begin() as c:
        c.execute(insert(R),[dict(id=r,tenant_id=t,resource_key=r,resource_kind='CHAIR',is_active=True) for r,t in [('R','T'),('X','OTHER')]])
        c.execute(insert(VR),[dict(tenant_id='T',visit_id=v,resource_id='R') for v in ('A','B')])
    ids={'reception':identity('RECEPTION','RECEPTION-1'), 'staff':identity('STAFF','STAFF-1'), 'other':identity('RECEPTION','OTHER-1','OTHER','Q2'), 'limited':identity('STAFF','STAFF-2',resources=()), 'admin':Authority('ADMIN-1','T','ADMIN',frozenset(('Q',op) for ops in ROLE_ACTIONS.values() for op in ops),frozenset(('Q','R',op) for ops in ROLE_ACTIONS.values() for op in ops))}
    @contextmanager
    def lease(request):
        key=request.headers.get('Authorization','').removeprefix('Bearer ')
        if key not in ids: raise HTTPException(401,'QUEUE_AUTH_REQUIRED')
        yield ids[key]
    app=FastAPI();app.include_router(create_staff_router(db,authority_lease=lease,clock=lambda:NOW))
    with TestClient(app) as client: yield client,ids,db


def post(api,action,version=0,token='reception',visit='A',queue='Q',**body):
    return api[0].post(f'/v1/queues/{queue}/visits/{visit}/commands',headers={'Authorization':f'Bearer {token}'},json={'action':action,'expected_version':version,**body})


def test_full_http_cycle(api):
    for action,token,status,version,body in [('arrival','reception','WAITING',0,{}),('call','staff','CALLED',2,{'resource_id':'R'}),('chair','staff','CHAIR',3,{'resource_id':'R'}),('done','staff','DONE',5,{})]:
        r=post(api,action,version,token,**body);assert r.status_code==200,r.text;assert r.json()['status']==status
    row,events=state(api[2]); assert row['status']=='DONE' and row['held_resource_id'] is None
    assert [e['actor_ref'] for e in events]==['RECEPTION-1']*2+['STAFF-1']*5
    assert set(r.json())=={'visit_id','status','version','queue_sequence','held_resource_id'}

@pytest.mark.parametrize('token,code',[('missing',401),('admin',403),('staff',403),('other',403)])
def test_unauthorized_arrival(api,token,code):
    assert post(api,'arrival',token=token).status_code==code
    assert state(api[2])[0]['version']==0 and not state(api[2])[1]

@pytest.mark.parametrize('body',[{'actor_ref':'FAKE'},{'tenant_id':'OTHER'},{'at':'2026-01-01'},{'authorized':True},{'reason_code':'PRIVATE_FREE_TEXT'},{'resource_id':'R'},{'expected_version':True}])
def test_reject_and_redact_injection(api,body):
    payload={'action':'arrival','expected_version':0,**body}
    r=api[0].post('/v1/queues/Q/visits/A/commands',headers={'Authorization':'Bearer reception'},json=payload)
    assert r.status_code==422 and r.json()=={'detail':'QUEUE_COMMAND_INVALID'}
    assert not state(api[2])[1]


def test_server_scope_and_version(api):
    assert post(api,'arrival',visit='C').status_code==404
    assert post(api,'arrival',version=1).status_code==409
    assert post(api,'arrival').status_code==200
    assert post(api,'arrival').status_code==409
    assert len(state(api[2])[1])==2


def test_resource_scope(api):
    assert post(api,'arrival').status_code==200
    assert post(api,'call',2,'limited',resource_id='R').status_code==403
    assert post(api,'call',2,'staff',resource_id='X').status_code==403
    assert post(api,'call',2,'staff',resource_id='R').status_code==200
    assert post(api,'chair',3,'staff',resource_id='R').status_code==200
    assert post(api,'done',5,'limited').status_code==403
    assert state(api[2])[0]['status']=='CHAIR'


def test_authoritative_order(api):
    assert post(api,'arrival').status_code==200
    assert post(api,'arrival',visit='B').status_code==200
    assert post(api,'call',2,'staff',visit='B',resource_id='R').status_code==409
    assert state(api[2],'B')[0]['status']=='WAITING'


def test_revoke_between_requests(api):
    assert post(api,'arrival').status_code==200
    del api[1]['staff']
    assert post(api,'call',2,'staff',resource_id='R').status_code==401
    assert state(api[2])[0]['status']=='WAITING'


def test_no_show_human_due(api):
    assert post(api,'no_show',token='staff',reason_code='ABSENT').status_code==403
    r=post(api,'no_show',reason_code='ABSENT');assert r.status_code==200 and r.json()['status']=='NO_SHOW'
    assert post(api,'arrival',1,reason_code='ARRIVED_LATER').status_code==200


def test_concurrent_same_visit(api):
    with ThreadPoolExecutor(max_workers=2) as ex:
        results=list(ex.map(lambda _:post(api,'arrival').status_code,range(2)))
    assert sorted(results)==[200,409]
    assert len(state(api[2])[1])==2


def test_storage_failure_no_leak(api):
    with api[2].begin() as c:c.exec_driver_sql("CREATE TRIGGER r4_fail BEFORE INSERT ON queue_event_log WHEN NEW.event_type='WAITING_ENTERED' BEGIN SELECT RAISE(ABORT,'synthetic internal'); END")
    r=post(api,'arrival');assert r.status_code==503 and r.json()=={'detail':'QUEUE_STORAGE_UNAVAILABLE'}
    assert not state(api[2])[1] and state(api[2])[0]['version']==0


def test_mount_requires_explicit_lease(db):
    with pytest.raises(TypeError,match='QUEUE_AUTHORITY_LEASE_REQUIRED'):create_staff_router(db,authority_lease=None)
