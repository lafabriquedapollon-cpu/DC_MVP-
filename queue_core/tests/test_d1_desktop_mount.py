"""R4B.3 mount hook and actual IAM/Queue HTTP, synthetic only."""
import ast
import sqlite3
from pathlib import Path
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete
from queue_core.tests.test_d1_desktop_lease_integration import (
    ROOT, PASSWORD, db, iam_schema, host, token, state, untouched,
)
from backend import database, models, security
from backend.routers import auth, workstation_mode
from queue_core.integration.desktop_lease import grants
from queue_core.integration.desktop_mount import (
    FLAG, ROOT as ROOT_ENV, ORIGIN, QUEUE_FILENAME, mount_desktop_queue_dev,
)
LOCAL='http://127.0.0.1:8005'
PATH='/api/v1/queues/Q/visits/A/commands'

@pytest.fixture
def prepared(host, monkeypatch):
    dest=ROOT/QUEUE_FILENAME
    source=sqlite3.connect(host[1].url.database); target=sqlite3.connect(dest)
    try: source.backup(target)
    finally: source.close(); target.close()
    monkeypatch.setenv(FLAG,'true'); monkeypatch.setenv(ROOT_ENV,str(ROOT)); monkeypatch.setenv(ORIGIN,LOCAL)
    try: yield dest
    finally: dest.unlink(missing_ok=True)

@pytest.fixture
def mounted(prepared):
    app=FastAPI(); app.include_router(auth.router,prefix='/api/auth')
    assert mount_desktop_queue_dev(app)
    assert not app.dependency_overrides
    try:
        with TestClient(app,base_url=LOCAL) as client: yield client, app.state.queue_dev_engine
    finally: app.state.queue_dev_engine.dispose()

def command(client,headers=None):
    return client.post(PATH,headers=headers or {},json={'action':'arrival','expected_version':0})
def cookie(t=None):
    return {'Cookie':'access_token='+(t if t is not None else token()),'Origin':LOCAL,'Sec-Fetch-Site':'same-origin'}

def test_real_login_http_only_cookie(mounted):
    c,engine=mounted
    r=c.post('/api/auth/login',data={'username':'u2@example.com','password':PASSWORD})
    assert r.status_code==200,r.status_code
    assert any('access_token=' in v and 'HttpOnly' in v for v in r.headers.get_list('set-cookie'))
    r=command(c,{'Origin':LOCAL,'Sec-Fetch-Site':'same-origin'})
    assert r.status_code==200,r.text
    assert state(engine)[0]['version']==2

@pytest.mark.parametrize('changes',[
 {'Origin':None},{'Origin':'null'},{'Origin':'https://evil.example'},
 {'Origin':'http://localhost:8005'},{'Origin':'http://127.0.0.1:5173'},
 {'Origin':LOCAL+'/'},{'Sec-Fetch-Site':'cross-site'},{'Sec-Fetch-Site':'same-site'},
 {'Host':'evil.example'},{'Host':'evil.example','Origin':'http://evil.example'},
 {'Host':'evil.example','X-Forwarded-Host':'127.0.0.1:8005'},
 {'Authorization':'Bearer other'},{'Authorization':'Basic other'},
])
def test_cookie_csrf_refusals(mounted,changes):
    h=cookie()
    for k,v in changes.items():
        if v is None: h.pop(k,None)
        else: h[k]=v
    assert command(mounted[0],h).status_code==403
    untouched(mounted)

@pytest.mark.parametrize('name',['access_token','dc_workstation','dc_station_escape'])
def test_duplicate_sensitive_cookie(mounted,name):
    h=cookie();h['Cookie']+=f'; {name}=one; {name}=two'
    assert command(mounted[0],h).status_code==403
    untouched(mounted)

def test_duplicate_cookie_lines(mounted):
    assert command(mounted[0],list(cookie().items())+[('Cookie','access_token='+token())]).status_code==403
    untouched(mounted)

@pytest.mark.parametrize('header,value',[('Origin',LOCAL),('Sec-Fetch-Site','same-origin'),('Host','127.0.0.1:8005')])
def test_duplicate_security_header(mounted,header,value):
    h=list(cookie().items())
    if header=='Host':h.append((header,value))
    h.append((header,value))
    assert command(mounted[0],h).status_code==403
    untouched(mounted)

def test_duplicate_authorization(mounted):
    h=[('Authorization','Bearer '+token()),('Authorization','Bearer '+token())]
    assert command(mounted[0],h).status_code==403
    untouched(mounted)

def test_bearer_native(mounted):
    assert command(mounted[0],{'Authorization':'Bearer '+token()}).status_code==200
    assert state(mounted[1])[0]['version']==2

def test_bearer_cross_origin(mounted):
    assert command(mounted[0],{'Authorization':'Bearer '+token(),'Origin':'https://evil.example'}).status_code==403
    untouched(mounted)

@pytest.mark.parametrize('value',['','invalid'])
def test_bad_cookie(mounted,value):
    assert command(mounted[0],cookie(value)).status_code==401
    untouched(mounted)

def test_cookie_revoked(mounted):
    t=token()
    with database.SessionLocal() as s:security.token_blacklist.revoke(t,s)
    assert command(mounted[0],cookie(t)).status_code==401
    untouched(mounted)

def test_cookie_explicit_grants(mounted):
    assert command(mounted[0],cookie(token(1))).status_code==403
    with database.engine.begin() as c:c.execute(delete(grants).where(grants.c.user_id==2))
    assert command(mounted[0],cookie()).status_code==403
    untouched(mounted)

def test_cookie_station(mounted):
    raw='synthetic-station-cookie'
    with database.SessionLocal() as s:
        s.add(models.WorkstationMode(employer_id=1,token_hash=workstation_mode._token_hash(raw),default_experience='station'));s.commit()
    h=cookie();h['Cookie']+='; dc_workstation='+raw
    assert command(mounted[0],h).status_code==423
    untouched(mounted)

def test_default_off(monkeypatch):
    monkeypatch.delenv(FLAG,raising=False)
    app=FastAPI(); assert mount_desktop_queue_dev(app) is False
    assert TestClient(app).post(PATH,json={}).status_code==404

@pytest.mark.parametrize('var,value,code',[(ORIGIN,'https://evil.example','QUEUE_DEV_ORIGIN_REQUIRED'),(ROOT_ENV,'relative','QUEUE_DEV_ROOT_REQUIRED')])
def test_invalid_mount_configuration(prepared,monkeypatch,var,value,code):
    monkeypatch.setenv(var,value)
    with pytest.raises(ValueError,match=code):mount_desktop_queue_dev(FastAPI())

def test_non_test_environment(prepared,monkeypatch):
    monkeypatch.setattr(database,'ENVIRONMENT','cabinet')
    with pytest.raises(ValueError,match='QUEUE_DEV_ONLY'):mount_desktop_queue_dev(FastAPI())

def test_missing_db_no_creation(prepared):
    prepared.unlink()
    with pytest.raises(ValueError,match='QUEUE_DEV_PREPROVISIONED_FILE_REQUIRED'):mount_desktop_queue_dev(FastAPI())
    assert not prepared.exists()

def test_missing_queue_schema_no_migration(prepared):
    with sqlite3.connect(prepared) as c:c.execute('DROP TABLE queue_sequence_counter')
    with pytest.raises(ValueError,match='QUEUE_DEV_SCHEMA_NOT_PROVISIONED'):mount_desktop_queue_dev(FastAPI())
    with sqlite3.connect(prepared) as c:assert not c.execute("SELECT name FROM sqlite_master WHERE name='queue_sequence_counter'").fetchall()

def test_same_db_denied(prepared):
    prepared.unlink();prepared.hardlink_to(Path(database.engine.url.database))
    with pytest.raises(ValueError,match='QUEUE_DEV_PREPROVISIONED_FILE_REQUIRED'):mount_desktop_queue_dev(FastAPI())

def test_mount_hook_present_in_main():
    tree=ast.parse((Path(__file__).resolve().parents[2]/'backend/main.py').read_text())
    hooks=[n for n in tree.body if isinstance(n,ast.If) and any(isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=='mount_desktop_queue_dev' for x in ast.walk(n))]
    assert len(hooks)==1 and 'DC_LOT08_QUEUE_SYNTHETIC_DEV' in ast.unparse(hooks[0].test)


def test_missing_grants_no_creation(prepared):
    from queue_core.integration.desktop_lease import grant_metadata
    # Delete only the synthetic grant table, then recreate it for subsequent fixtures.
    with database.engine.connect() as c:
        c.exec_driver_sql('BEGIN IMMEDIATE')
        c.exec_driver_sql('DROP TABLE queue_dev_actor_grant')
        c.commit()
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_GRANTS_NOT_PROVISIONED'):mount_desktop_queue_dev(FastAPI())
        from sqlalchemy import inspect
        assert 'queue_dev_actor_grant' not in inspect(database.engine).get_table_names()
    finally:
        grant_metadata.create_all(database.engine)


def test_duplicate_mount(prepared):
    app=FastAPI();assert mount_desktop_queue_dev(app)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_ALREADY_MOUNTED'):mount_desktop_queue_dev(app)
    finally:app.state.queue_dev_engine.dispose()


def test_https_origin(prepared,monkeypatch):
    https=LOCAL.replace('http:','https:');monkeypatch.setenv(ORIGIN,https)
    app=FastAPI();assert mount_desktop_queue_dev(app)
    try:
        with TestClient(app,base_url=https) as client:
            assert command(client,cookie()).status_code==403
            h=cookie();h['Origin']=https
            assert command(client,h).status_code==200
    finally:app.state.queue_dev_engine.dispose()


def test_cookie_logout_then_command(mounted):
    c,_=mounted;t=token()
    r=c.post('/api/auth/logout',headers=cookie(t),json={'refresh_token':security.create_refresh_token({'sub':'u2@example.com'})})
    assert r.status_code==204,r.status_code
    assert command(c,cookie(t)).status_code==401
    untouched(mounted)


def test_cookie_logout_waits_for_commit(mounted):
    from queue_core.tests.test_d1_desktop_lease_integration import pause_at_event
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import event
    import threading
    c,engine=mounted;t=token();entered,release,pause=pause_at_event(engine)
    started=threading.Event();finished=threading.Event();order=[]
    def on_commit(conn):order.append('queue_commit')
    event.listen(engine,'commit',on_commit)
    def logout():
        started.set()
        r=c.post('/api/auth/logout',headers=cookie(t),json={'refresh_token':security.create_refresh_token({'sub':'u2@example.com'})})
        order.append('logout_done');finished.set();return r.status_code
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            q=pool.submit(command,c,cookie(t))
            try:
                assert entered.wait(8)
                l=pool.submit(logout);assert started.wait(5);assert not finished.wait(.2)
            finally:release.set()
            assert q.result(timeout=10).status_code==200
            assert l.result(timeout=10)==204
        assert order==['queue_commit','logout_done']
        assert command(c,cookie(t)).status_code==401
        assert state(engine)[0]['version']==2
    finally:
        event.remove(engine,'after_cursor_execute',pause);event.remove(engine,'commit',on_commit)


# R4B.4: real encrypted IAM only, while Queue remains a separate plain
# synthetic fixture DB. Native-only checks do not count in a plaintext run.
def _cipher_iam():
    assert database.ENVIRONMENT == 'test'
    if database.engine.dialect.driver != 'pysqlcipher':
        pytest.skip('requires native SQLCipher fixture')
    path = Path(database.engine.url.database)
    assert path.is_relative_to(ROOT)
    assert path.read_bytes()[:16] != b'SQLite format 3\x00'
    return path


def test_r4b4_cipher_iam_plain_reader_denied(mounted):
    path = _cipher_iam()
    with sqlite3.connect(path) as raw:
        with pytest.raises(sqlite3.DatabaseError):
            raw.execute('SELECT count(*) FROM sqlite_master').fetchone()
    assert mounted[1].dialect.driver == 'pysqlite'
    assert mounted[1].url.database != database.engine.url.database
    assert command(mounted[0],cookie()).status_code==200


def test_r4b4_wrong_cipher_key_refused(prepared,monkeypatch):
    from sqlalchemy import create_engine,event
    from sqlalchemy.pool import QueuePool
    _cipher_iam()
    bad=create_engine(database.engine.url.set(password='synthetic-wrong-key'),poolclass=QueuePool)
    @event.listens_for(bad,'connect')
    def fk(conn,_):conn.execute('PRAGMA foreign_keys=ON')
    monkeypatch.setattr(database,'engine',bad)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_IAM_CONNECTION_UNAVAILABLE'):
            mount_desktop_queue_dev(FastAPI())
    finally:bad.dispose()


def test_r4b4_missing_foreign_keys_refused(prepared,monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import QueuePool
    _cipher_iam()
    bad=create_engine(database.engine.url,poolclass=QueuePool)
    monkeypatch.setattr(database,'engine',bad)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_IAM_FOREIGN_KEYS_REQUIRED'):
            mount_desktop_queue_dev(FastAPI())
    finally:bad.dispose()


def test_r4b4_wrong_iam_pool_refused(prepared,monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    _cipher_iam()
    bad=create_engine(database.engine.url,poolclass=StaticPool)
    monkeypatch.setattr(database,'engine',bad)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_FILE_SQLITE_REQUIRED'):
            mount_desktop_queue_dev(FastAPI())
    finally:bad.dispose()


def test_r4b4_cipher_driver_not_allowed_for_queue(prepared):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import QueuePool
    from queue_core.integration.desktop_lease import create_desktop_queue_router
    _cipher_iam()
    bad=create_engine(database.engine.url.set(database=str(prepared)),poolclass=QueuePool)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_FILE_SQLITE_REQUIRED'):
            create_desktop_queue_router(bad,synthetic_root=ROOT,enabled=True)
    finally:bad.dispose()


def test_r4b4_attached_database_refused(prepared,monkeypatch):
    from sqlalchemy import create_engine,event
    from sqlalchemy.pool import QueuePool
    _cipher_iam()
    bad=create_engine(database.engine.url,poolclass=QueuePool)
    @event.listens_for(bad,'connect')
    def fk_attach(conn,_):
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute("ATTACH DATABASE ':memory:' AS rogue")
    monkeypatch.setattr(database,'engine',bad)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_IAM_CONNECTION_SCOPE_INVALID'):
            mount_desktop_queue_dev(FastAPI())
    finally:bad.dispose()


def test_r4b4_queue_hardlink_alias_refused(prepared):
    alias=ROOT/'queue-hardlink-alias.sqlite'
    alias.hardlink_to(prepared)
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_FILE_SCOPE_INVALID'):
            mount_desktop_queue_dev(FastAPI())
    finally:alias.unlink()


def test_r4b4_root_symlink_refused(prepared,monkeypatch):
    alias=ROOT/'root-alias'
    alias.symlink_to(ROOT,target_is_directory=True)
    monkeypatch.setenv(ROOT_ENV,str(alias))
    try:
        with pytest.raises(ValueError,match='QUEUE_DEV_ROOT_REQUIRED'):
            mount_desktop_queue_dev(FastAPI())
    finally:alias.unlink()


def test_r4b4_queue_replacement_after_mount_refused(mounted):
    import shutil
    c,engine=mounted
    path=Path(engine.url.database)
    original=ROOT/'queue-original-for-test.sqlite'
    path.rename(original)
    try:
        shutil.copyfile(original,path)
        assert command(c,cookie()).status_code==503
    finally:
        path.unlink()
        original.rename(path)
    untouched(mounted)
