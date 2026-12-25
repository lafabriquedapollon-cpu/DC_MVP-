"""Real Desktop auth, real ORM/SQLite and actual Queue HTTP, synthetic only.
Router package isolation matches the product's targeted CI pattern; no auth or
DB override. Run with a fresh file DATABASE_URL and explicit test environment.
"""
import os
import sys
import types
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import delete, event, insert, select, update

import backend
# Only the package's unrelated eager imports are bypassed, not the routers.
if 'backend.routers' not in sys.modules:
    pkg = types.ModuleType('backend.routers')
    pkg.__path__ = [str(Path(backend.__file__).parent / 'routers')]
    sys.modules['backend.routers'] = pkg
from backend import database, models, security
from backend.routers import auth, workstation_mode
from queue_core.api.staff import ROLE_ACTIONS
from queue_core.integration.desktop_lease import create_desktop_queue_router, grant_metadata, tenants, grants
from queue_core.tests.test_d1_staff_arrival_candidate import db, state, NOW
from queue_core.tests.test_d1_staff_call_candidate import R, VR

ROOT = Path(os.environ['QUEUE_TEST_ROOT'])
PASSWORD = 'synthetic-queue-only'


@pytest.fixture(scope='module')
def iam_schema():
    assert database.ENVIRONMENT == 'test'
    assert Path(database.engine.url.database).resolve().is_relative_to(ROOT.resolve())
    models.Base.metadata.create_all(database.engine)
    grant_metadata.create_all(database.engine)
    with database.SessionLocal() as s:
        pw = security.get_password_hash(PASSWORD)
        s.add_all([models.User(id=i, email=f'u{i}@example.com', hashed_password=pw,
                    role=models.UserRole.DENTISTE if i in (1, 5) else models.UserRole.ADMIN if i == 4 else models.UserRole.SECRETAIRE,
                    employer_id=None if i in (1, 5) else 5 if i == 6 else 1)
                   for i in range(1, 7)])
        s.commit()
    yield
    database.engine.dispose()


def binding(uid, owner, role, queue='Q', resource='R'):
    ops = sorted(ROLE_ACTIONS[role])
    return dict(user_id=uid, owner_id=owner, actor_ref=f'actor-{uid}', role=role,
                queue_grants=[[queue, op] for op in ops], resource_grants=[[queue, resource, op] for op in ops] if resource else [])


@pytest.fixture
def host(db, iam_schema):
    with database.engine.begin() as c:
        c.execute(delete(grants)); c.execute(delete(tenants))
        c.execute(update(models.User).values(is_active=True, is_suspended=False, is_archived=False, approval_status='approved'))
        c.execute(delete(models.WorkstationMode))
        c.execute(insert(tenants), [dict(owner_id=1, tenant_id='T'), dict(owner_id=5, tenant_id='OTHER')])
        c.execute(insert(grants), [binding(2, 1, 'RECEPTION', resource=None), binding(3, 1, 'STAFF'), binding(6, 5, 'RECEPTION', 'Q2', None)])
    with db.begin() as c:
        c.execute(insert(R), [dict(id='R', tenant_id='T', resource_key='R', resource_kind='CHAIR', is_active=True), dict(id='X', tenant_id='OTHER', resource_key='X', resource_kind='CHAIR', is_active=True)])
        c.execute(insert(VR), [dict(tenant_id='T', visit_id=v, resource_id='R') for v in ('A','B')])
    app = FastAPI()
    app.include_router(auth.router, prefix='/api/auth')
    app.include_router(create_desktop_queue_router(db, synthetic_root=ROOT, enabled=True, clock=lambda: NOW))
    assert not app.dependency_overrides
    with TestClient(app) as client:
        yield client, db


def token(uid=2, **kw):
    return security.create_access_token({'sub':f'u{uid}@example.com'}, **kw)


def headers(t):
    return {'Authorization': 'Bearer '+t} if t else {}


def post(host, t, action='arrival', version=0, visit='A', queue='Q', **body):
    return host[0].post(f'/v1/queues/{queue}/visits/{visit}/commands', headers=headers(t),
                        json=dict(action=action, expected_version=version, **body))


def untouched(host, visit='A'):
    row, events = state(host[1], visit)
    assert row['version'] == 0 and not events


def test_real_login_and_full_cycle(host):
    r = host[0].post('/api/auth/login', data={'username':'u2@example.com','password':PASSWORD})
    assert r.status_code == 200, r.text
    reception = r.json()['access_token']; host[0].cookies.clear()
    staff = token(3)
    for action, t, v, expected, body in [('arrival',reception,0,'WAITING',{}), ('call',staff,2,'CALLED',{'resource_id':'R'}), ('chair',staff,3,'CHAIR',{'resource_id':'R'}), ('done',staff,5,'DONE',{})]:
        r=post(host,t,action,v,**body); assert r.status_code==200,r.text; assert r.json()['status']==expected
    row, ev=state(host[1]); assert row['held_resource_id'] is None
    assert [e['actor_ref'] for e in ev]==['actor-2']*2+['actor-3']*5
    with database.SessionLocal() as s:
        assert s.query(models.User).count()==6
        assert s.query(models.Appointment).count()==0


@pytest.mark.parametrize('uid,code',[(1,403),(3,403),(4,403),(5,403),(6,403),(999,401)])
def test_no_implicit_or_cross_tenant_grants(host,uid,code):
    assert post(host,token(uid)).status_code==code
    untouched(host)


@pytest.mark.parametrize('kind',['missing','expired','refresh','forged','no_jti','no_exp'])
def test_invalid_session(host,kind):
    if kind=='missing':t=None
    elif kind=='expired':t=token(expires_delta=timedelta(seconds=-20))
    elif kind=='refresh':t=security.create_refresh_token({'sub':'u2@example.com'})
    elif kind=='forged':t=jwt.encode({'sub':'u2@example.com','type':'access','jti':'forged','exp':datetime.now(timezone.utc)+timedelta(minutes=1)},'wrong-synthetic-key',algorithm=security.ALGORITHM)
    elif kind=='no_jti':t=jwt.encode({'sub':'u2@example.com','type':'access','exp':datetime.now(timezone.utc)+timedelta(minutes=1)},security.SECRET_KEY,algorithm=security.ALGORITHM)
    else:t=jwt.encode({'sub':'u2@example.com','type':'access','jti':'synthetic-no-exp'},security.SECRET_KEY,algorithm=security.ALGORITHM)
    assert post(host,t).status_code==401
    untouched(host)


def test_cookie_blocked_and_injection(host):
    t=token();host[0].cookies.set('access_token',t)
    assert post(host,t).status_code==403
    host[0].cookies.clear()
    assert post(host,t,actor_ref='forged').status_code==422
    untouched(host)


@pytest.mark.parametrize('uid,field,value',[(2,'is_suspended',True),(2,'is_active',False),(2,'is_archived',True),(2,'approval_status','pending'),(1,'is_active',False),(1,'is_suspended',True)])
def test_eligibility(host,uid,field,value):
    with database.engine.begin() as c:c.execute(update(models.User).where(models.User.id==uid).values({field:value}))
    assert post(host,token()).status_code in (401,403)
    untouched(host)


def test_explicit_tenant_and_chair(host):
    assert post(host,token(6),visit='C',queue='Q2').status_code==200
    assert post(host,token(),visit='C').status_code==404
    assert post(host,token()).status_code==200
    assert post(host,token(3),'call',2,resource_id='X').status_code==403
    with database.engine.begin() as c:c.execute(update(grants).where(grants.c.user_id==3).values(resource_grants=[]))
    assert post(host,token(3),'call',2,resource_id='R').status_code==403
    assert state(host[1])[0]['version']==2


def test_station_real(host):
    raw='synthetic-station-token'
    with database.SessionLocal() as s:
        s.add(models.WorkstationMode(employer_id=1,token_hash=workstation_mode._token_hash(raw),default_experience='station'));s.commit()
    assert post(host,token()).status_code==423
    host[0].cookies.set('dc_workstation',raw)
    assert post(host,token()).status_code==423
    with database.engine.begin() as c:c.execute(update(models.WorkstationMode).values(default_experience='cabinet'))
    assert post(host,token()).status_code==200


def test_logout_then_command(host):
    t=token(); r=host[0].post('/api/auth/logout',headers=headers(t),json={'refresh_token':security.create_refresh_token({'sub':'u2@example.com'})});assert r.status_code==204,r.text
    assert post(host,t).status_code==401
    jti=jwt.decode(t,security.SECRET_KEY,algorithms=[security.ALGORITHM])['jti']
    with database.SessionLocal() as s:assert security.TokenBlacklist().is_revoked(jti,s)
    untouched(host)


@pytest.mark.parametrize('field,value',[('queue_grants',[['Q','queue:override']]),('queue_grants',[['Q','queue:staff_arrival']]*2),('resource_grants',[['Q','R','queue:done']])])
def test_corrupt_grants_fail_closed(host,field,value):
    with database.engine.begin() as c:c.execute(update(grants).where(grants.c.user_id==2).values({field:value}))
    assert post(host,token()).status_code==403
    untouched(host)


def test_queue_failure_rollback(host):
    with host[1].begin() as c:c.exec_driver_sql("CREATE TRIGGER fail_event BEFORE INSERT ON queue_event_log WHEN NEW.event_type='WAITING_ENTERED' BEGIN SELECT RAISE(ABORT, 'test'); END")
    assert post(host,token()).status_code==503
    untouched(host)


def pause_at_event(engine):
    entered=threading.Event(); release=threading.Event()
    def pause(conn,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith('INSERT INTO QUEUE_EVENT_LOG') and not entered.is_set():
            entered.set()
            assert release.wait(8),'test barrier timed out'
    event.listen(engine,'after_cursor_execute',pause)
    return entered,release,pause


@pytest.mark.parametrize('mutation',['logout','grant','account','station'])
def test_command_holds_authority_until_commit(host,mutation):
    t=token(); entered,release,pause=pause_at_event(host[1]); started=threading.Event(); completed=threading.Event(); order=[]
    def committed(conn):order.append('queue_commit')
    event.listen(host[1],'commit',committed)
    def change():
        started.set()
        if mutation=='logout':
            r=host[0].post('/api/auth/logout',headers=headers(t),json={'refresh_token':security.create_refresh_token({'sub':'u2@example.com'})});assert r.status_code==204,r.text
        else:
            with database.engine.begin() as c:
                if mutation=='grant':c.execute(delete(grants).where(grants.c.user_id==2))
                elif mutation=='account':c.execute(update(models.User).where(models.User.id==2).values(is_active=False))
                else:c.execute(insert(models.WorkstationMode).values(employer_id=1,token_hash=workstation_mode._token_hash('synthetic-new-station'),default_experience='station'))
        order.append('mutation_done');completed.set()
    try:
        with ThreadPoolExecutor(max_workers=2) as ex:
            command=ex.submit(post,host,t); assert entered.wait(5)
            mutation_future=ex.submit(change);assert started.wait(2)
            try:assert not completed.wait(.15)
            finally:release.set()
            assert command.result(8).status_code==200
            mutation_future.result(8)
        assert order==['queue_commit','mutation_done']
        assert post(host,t,visit='B').status_code in (401,403,423)
        untouched(host,'B')
    finally:
        release.set();event.remove(host[1],'after_cursor_execute',pause);event.remove(host[1],'commit',committed)


def test_expiry_at_commit_rolls_back(host):
    t=token(expires_delta=timedelta(seconds=2))
    exp=jwt.decode(t,security.SECRET_KEY,algorithms=[security.ALGORITHM])['exp']
    entered,release,pause=pause_at_event(host[1])
    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(post,host,t); assert entered.wait(3)
            time.sleep(max(0,exp+1.1-time.time()));release.set()
            assert f.result(6).status_code==401
        untouched(host)
    finally:release.set();event.remove(host[1],'after_cursor_execute',pause)


def test_dev_guards(host):
    with pytest.raises(ValueError,match='QUEUE_DEV_ONLY'):create_desktop_queue_router(host[1],synthetic_root=ROOT)
    from sqlalchemy import create_engine
    alias = create_engine(f'sqlite:///{database.engine.url.database}')
    try:
        with pytest.raises(ValueError,match='QUEUE_DATABASE_MUST_BE_SEPARATE'):
            create_desktop_queue_router(alias,synthetic_root=ROOT,enabled=True)
    finally:
        alias.dispose()
    if database.engine.dialect.driver == 'pysqlcipher':
        with pytest.raises(ValueError,match='QUEUE_DEV_FILE_SQLITE_REQUIRED'):
            create_desktop_queue_router(database.engine,synthetic_root=ROOT,enabled=True)


def test_revocation_persistence_failure_denies_in_process(host):
    t=token()
    with database.engine.begin() as c:
        c.exec_driver_sql("CREATE TRIGGER fail_test_revoke BEFORE INSERT ON revoked_tokens BEGIN SELECT RAISE(ABORT, 'test'); END")
    try:
        with database.SessionLocal() as s:
            with pytest.raises(RuntimeError,match='Token revocation persistence unavailable'):
                security.token_blacklist.revoke(t,s)
        assert post(host,t).status_code==401
        untouched(host)
    finally:
        with database.engine.begin() as c:c.exec_driver_sql('DROP TRIGGER fail_test_revoke')


def test_revoke_first_then_waiting_command(host):
    t=token(); entered=threading.Event(); release=threading.Event(); started=threading.Event()
    def pause(conn,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith('INSERT INTO REVOKED_TOKENS') and not entered.is_set():
            entered.set();assert release.wait(5)
    event.listen(database.engine,'after_cursor_execute',pause)
    def revoke():
        with database.SessionLocal() as s:security.token_blacklist.revoke(t,s)
    def command():
        started.set();return post(host,t)
    try:
        with ThreadPoolExecutor(max_workers=2) as ex:
            a=ex.submit(revoke); assert entered.wait(3)
            b=ex.submit(command); assert started.wait(2)
            release.set();a.result(5);assert b.result(5).status_code==401
        untouched(host)
    finally:
        release.set();event.remove(database.engine,'after_cursor_execute',pause)


def test_unavailable_grant_store_fail_closed(host):
    with database.engine.begin() as c:c.exec_driver_sql('ALTER TABLE queue_dev_actor_grant RENAME TO queue_dev_actor_grant_unavailable')
    try:
        assert post(host,token()).status_code==503
        untouched(host)
    finally:
        with database.engine.begin() as c:c.exec_driver_sql('ALTER TABLE queue_dev_actor_grant_unavailable RENAME TO queue_dev_actor_grant')
    assert post(host,token()).status_code==200


def test_owner_mismatch_fail_closed(host):
    with database.engine.begin() as c:c.execute(update(grants).where(grants.c.user_id==2).values(owner_id=5))
    assert post(host,token()).status_code==403
    untouched(host)


def test_real_refresh_rotates_token(host):
    refresh=security.create_refresh_token({'sub':'u2@example.com'})
    r=host[0].post('/api/auth/refresh',json={'refresh_token':refresh}); assert r.status_code==200,r.text
    new_access=r.json()['access_token'];host[0].cookies.clear()
    assert host[0].post('/api/auth/refresh',json={'refresh_token':refresh}).status_code==401
    assert post(host,new_access).status_code==200


def test_physical_iam_reservation_blocks_independent_sqlite_writer(host):
    import sqlite3
    from contextlib import closing
    if database.engine.dialect.driver == 'pysqlcipher':
        from sqlcipher3 import dbapi2 as raw_dbapi
    else:
        raw_dbapi = sqlite3

    def connect_independent():
        # This is the isolated fixture DB only. For SQLCipher use a separate
        # native connection with the synthetic lab key; do not log the key.
        assert Path(database.engine.url.database).resolve().is_relative_to(ROOT.resolve())
        conn = raw_dbapi.connect(database.engine.url.database, timeout=0)
        if database.engine.dialect.driver == 'pysqlcipher':
            key = database.engine.url.password.replace("'", "''")
            conn.execute(f"PRAGMA key = '{key}'")
            assert conn.execute('PRAGMA cipher_version').fetchone()[0]
        conn.execute('SELECT count(*) FROM sqlite_master').fetchone()
        return conn

    entered,release,pause=pause_at_event(host[1])
    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(post,host,token());assert entered.wait(3)
            try:
                # A separate raw DB connection, no Python lock or ORM in this
                # writer, proves the real SQLite reservation is still held.
                with closing(connect_independent()) as independent:
                    with pytest.raises(raw_dbapi.OperationalError,match='database is locked'):
                        independent.execute('DELETE FROM queue_dev_actor_grant WHERE user_id=2')
            finally:release.set()
            assert f.result(6).status_code==200
        with closing(connect_independent()) as independent:
            independent.execute('DELETE FROM queue_dev_actor_grant WHERE user_id=2')
            independent.commit()
        assert post(host,token(),visit='B').status_code==403
        untouched(host,'B')
    finally:
        release.set();event.remove(host[1],'after_cursor_execute',pause)
