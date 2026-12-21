"""Synthetic localhost-ASGI rehearsal, derived from verified LOT08 Linux FUE.
No fixture or private profile ships in the product. Not a browser or clinical FUE.
"""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

def prepare(root, fixture_password):
    from sqlalchemy import create_engine, event, insert
    from backend import database, models, security
    from queue_core.api.staff import ROLE_ACTIONS
    from queue_core.integration.desktop_lease import grant_metadata, tenants, grants
    from queue_core.persistence.base import QueueBase
    from queue_core.persistence.models import QueueEventRecord, QueueLine, QueueTenant, QueueVisitRecord
    from queue_core.service.sequence import counter
    assert database.engine.dialect.driver == 'pysqlcipher'
    models.Base.metadata.create_all(database.engine)
    grant_metadata.create_all(database.engine)
    password = fixture_password
    with database.SessionLocal() as s:
        for uid, owner in [(7101,None),(7102,7101),(7103,None),(7104,7103)]:
            s.add(models.User(id=uid,email=f'synthetic-{uid}@example.com',
                        hashed_password=security.get_password_hash(password),employer_id=owner,
                        role=models.UserRole.DENTISTE if owner is None else models.UserRole.SECRETAIRE,
                        approval_status='approved',is_active=True,is_licensed=True))
        s.commit()
    with database.engine.begin() as c:
        c.execute(insert(tenants),[dict(owner_id=7101,tenant_id='T'),dict(owner_id=7103,tenant_id='OTHER')])
        c.execute(insert(grants),[dict(user_id=7102,owner_id=7101,actor_ref='synthetic-actor',role='RECEPTION',queue_grants=[['Q',op] for op in sorted(ROLE_ACTIONS['RECEPTION'])],resource_grants=[])])
    q = create_engine(f'sqlite:///{root / "queue-synthetic.sqlite"}')
    @event.listens_for(q,'connect')
    def fk(conn,_):
        conn.execute('PRAGMA foreign_keys=ON')
    QueueBase.metadata.create_all(q)
    counter.create(q,checkfirst=True)
    now=datetime.now(timezone.utc)
    V,E,Q=(x.__table__ for x in (QueueVisitRecord,QueueEventRecord,QueueLine))
    with q.begin() as c:
        c.execute(insert(QueueTenant.__table__),[dict(id=t,timezone_name='Africa/Casablanca',created_at_utc=now) for t in ('T','OTHER')])
        c.execute(insert(Q),[dict(id=k,tenant_id=t,queue_key=k,is_active=True) for k,t in [('Q','T'),('Q2','OTHER')]])
        c.execute(insert(V),[dict(id=v,tenant_id=t,queue_id=k,visit_kind='APPOINTMENT',status='PLANNED',scheduled_at_utc=now,version=0) for v,t,k in [('A','T','Q'),('B','T','Q'),('C','OTHER','Q2')]])
    q.dispose()

def case_on(root, password):
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from backend import database, models
    from queue_core.persistence.models import QueueEventRecord, QueueVisitRecord
    V,E=(x.__table__ for x in (QueueVisitRecord,QueueEventRecord))
    from backend.main import app
    assert not app.dependency_overrides
    assert Path(app.state.queue_dev_engine.url.database).resolve() == root/'queue-synthetic.sqlite'
    BASE='http://127.0.0.1:8005'
    HEADERS={'Origin':BASE,'Sec-Fetch-Site':'same-origin'}
    def command(client,visit='A',queue='Q',headers=None,version=0):
        return client.post(f'/api/v1/queues/{queue}/visits/{visit}/commands',headers=HEADERS if headers is None else headers,json={'action':'arrival','expected_version':version})
    def check(response, expected, label):
        print('FUE',label,response.status_code,flush=True)
        assert response.status_code == expected, (label,response.status_code,response.json().get('detail') if response.status_code>=400 else None)
    def state(visit):
        with app.state.queue_dev_engine.connect() as c:
            r=c.execute(select(V).where(V.c.id==visit)).mappings().one()
            events=c.execute(select(E).where(E.c.visit_ref==visit).order_by(E.c.aggregate_version)).mappings().all()
            return r,events
    def unchanged(visit):
        r,e=state(visit)
        assert (r['status'],r['version'],len(e))==('PLANNED',0,0)
    def login(client,uid):
        r=client.post('/api/auth/login',data={'username':f'synthetic-{uid}@example.com','password':password})
        check(r,200,'login')
        assert any('access_token=' in v and 'HttpOnly' in v for v in r.headers.get_list('set-cookie'))
        return r.json()
    with TestClient(app,base_url=BASE) as client:
        check(client.get('/health'),200,'health')
        check(client.get('/api/health'),200,'api_health')
        check(command(client),401,'anonymous')
        unchanged('A')
        login(client,7104)
        check(command(client),403,'no_grant')
        unchanged('A')
        client.cookies.clear()
        session=login(client,7102)
        check(command(client,headers={**HEADERS,'Authorization':'Bearer '+session['access_token']}),403,'mixed_credentials')
        check(command(client,headers={**HEADERS,'Origin':'https://untrusted.example'}),403,'wrong_origin')
        check(command(client,visit='C'),404,'cross_tenant_visit')
        unchanged('A'); unchanged('C')
        check(command(client),200,'authorized_arrival')
        row,events=state('A')
        assert (row['status'],row['version'],row['queue_sequence'])==('WAITING',2,1)
        assert [(e['event_type'],e['aggregate_version'],e['actor_ref'],e['tenant_id']) for e in events]==[('ARRIVED',1,'synthetic-actor','T'),('WAITING_ENTERED',2,'synthetic-actor','T')]
        check(command(client),409,'stale_replay')
        assert len(state('A')[1])==2
        check(client.post('/api/auth/logout',headers=HEADERS,json={'refresh_token':session['refresh_token']}),204,'logout')
        check(command(client,visit='B',headers={**HEADERS,'Cookie':'access_token='+session['access_token']}),401,'revoked_cookie')
        unchanged('B'); unchanged('C')
        with database.SessionLocal() as s:
            assert s.query(models.Appointment).count()==0
        print('FUE durable_queue_events=2 clinical_appointments=0',flush=True)
        # Check independent plaintext reader cannot read IAM; verify separate DBs.
        with closing(sqlite3.connect(database.engine.url.database)) as raw:
            try: raw.execute('SELECT count(*) FROM sqlite_master').fetchone()
            except sqlite3.DatabaseError: pass
            else: raise AssertionError('IAM plaintext readable')
        assert not os.path.samefile(database.engine.url.database,app.state.queue_dev_engine.url.database)
    print('FUE lifespan_shutdown OK',flush=True)
    app.state.queue_dev_engine.dispose()
    database.engine.dispose()
    print('FULL_BACKEND_SYNTHETIC_FUE PASS',flush=True)

def case_off(root):
    from backend.main import app
    from backend import database
    from fastapi.testclient import TestClient
    assert database.engine.dialect.driver == "pysqlcipher"
    assert not any("/api/v1/queues" in getattr(r,"path","") for r in app.routes)
    with TestClient(app,base_url="http://127.0.0.1:8005") as client:
        assert client.get("/health").status_code==200
        assert client.get("/api/v1/queues").status_code==404
    assert not (root/"queue-synthetic.sqlite").exists()
    print("LAB_FUE_OFF_PASS",flush=True)

def case_restart(root):
    from backend.main import app
    from backend import database, models
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from queue_core.persistence.models import QueueEventRecord, QueueVisitRecord
    assert database.engine.dialect.driver == "pysqlcipher"
    with TestClient(app,base_url="http://127.0.0.1:8005") as client:
        assert client.get("/health").status_code==200
        v,e=(x.__table__ for x in (QueueVisitRecord,QueueEventRecord))
        with app.state.queue_dev_engine.connect() as conn:
            row=conn.execute(select(v.c.status,v.c.version).where(v.c.id=="A")).one()
            events=conn.execute(select(e.c.event_type).where(e.c.visit_ref=="A").order_by(e.c.aggregate_version)).scalars().all()
            assert tuple(row)==("WAITING",2)
            assert events==["ARRIVED","WAITING_ENTERED"]
        with database.SessionLocal() as s:
            assert s.query(models.Appointment).count()==0
    print("LAB_FUE_RESTART_PASS",flush=True)
