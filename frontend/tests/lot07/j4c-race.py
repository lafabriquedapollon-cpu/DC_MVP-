"""Synthetic-only R5 qualification; real router/auth/ORM/SQLCipher.
A test-only rendezvous wraps _record to observe identical pre-write revisions.
No database or HTTP result is mocked; no product source is modified.
This is a mounted router LAB, not the full main.py middleware or release.
"""
import os
import json
import secrets
import sqlite3
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

root = Path(os.environ["DC_LAB_ROOT"]).resolve()
path = root / "r5-fresh.db"
assert os.environ.get("GITHUB_ACTIONS") == "true"
assert root.parent == Path(os.environ["RUNNER_TEMP"]).resolve()
assert root.name.startswith("dc-r5race.") and root.is_dir()
assert os.environ["ENVIRONMENT"] == "test"
assert os.environ["DATABASE_URL"] == "sqlite:///" + str(path)
assert not path.exists() and not path.is_symlink()

import sqlalchemy as sa
import httpx
import uvicorn
from fastapi import FastAPI
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed, DEV_BOOTSTRAP
assert assert_runtime_startup_allowed(settings)==DEV_BOOTSTRAP
# Exact registry and operator metadata used by ci_fresh_backend_rehearsal.
# Import only: do not run the full application's lifespan or activate workers.
from backend.main import app as registry_app
from backend import database, models
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.core.print_audit_ddl import PROTECTED_PRINT_AUDITS
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
from backend.security import create_access_token
from backend.routers import r5_preferences as route
from backend.routers.workstation_mode import _token_hash, WORKSTATION_COOKIE
from backend.services.signup_email_otp_rehearsal import desktop_claims

report = {"head": os.environ["GITHUB_SHA"], "scope": "real R5 router mounted in isolated FastAPI; real JWT dependency and SQLCipher; test-only synchronization", "checks": [], "races": []}
out = Path(os.environ["DC_EVIDENCE"]) / "r5-race.json"
engine = database.engine
app = FastAPI()
app.include_router(route.router, prefix="/api/workstation/r5-preferences")
prefix = "/api/workstation/r5-preferences"

def mark(name):
    report["checks"].append(name)
    print("R5_LAB_PASS", name, flush=True)

def user(db, suffix, employer=None):
    row = models.User(email="r5-" + suffix + "@example.invalid", hashed_password="SYNTHETIC-NOT-A-LOGIN",
        role=models.UserRole.DENTISTE, is_active=True, is_licensed=True,
        approval_status=models.ApprovalStatus.APPROVED.value, employer_id=employer)
    db.add(row)
    db.flush()
    return row

def station(db, employer, mode="cabinet", revoked=False):
    raw = secrets.token_hex(32)
    row = models.WorkstationMode(id=str(uuid4()), employer_id=employer, token_hash=_token_hash(raw),
        display_name="R5-SYNTHETIC", default_experience=mode,
        revoked_at=datetime.now(timezone.utc).replace(tzinfo=None) if revoked else None)
    db.add(row)
    db.flush()
    return row.id, raw

def headers(db, actor, raw):
    return {"Authorization": "Bearer " + create_access_token(desktop_claims(db, actor)),
            "Cookie": WORKSTATION_COOKIE + "=" + raw}

def record(tenant, actor, station_id, signature="core", ratio=50):
    return {"version":1,"tenantId":str(tenant),"userId":str(actor),"workstationId":station_id,
        "signature":signature,"layout":{"version":1,"userId":str(actor),"workstationId":station_id,
        "id":"consultation","geometry":"two-columns","slots":[{"id":"slot-1","module":"dossier"},
        {"id":"slot-2","module":"agenda"}],"ratio":ratio}}

def req(method, h=None, body=None, suffix=""):
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as c:
        return c.request(method,prefix+suffix,headers=h,json=body)

def put(h, r, rev):
    return req("PUT",h,{"record":r,"expectedRevision":rev})

def undo(h, rev):
    return req("POST",h,{"expectedRevision":rev},"/rollback")

def expect(response, code):
    assert response.status_code == code, (response.request.method, response.status_code, code)
    return response.json()

def snapshot(actor, station_id):
    with database.SessionLocal() as db:
        row = db.query(models.R5DesktopPreference).filter_by(user_id=actor,workstation_id=station_id).one_or_none()
        count = db.query(models.AuditLog).filter_by(user_id=actor,resource_id=station_id,resource_type="R5DesktopPreference").count()
        return {"revision":row.revision if row else 0, "record":row.payload if row else None,
                "previous":row.previous_payload if row else None, "audit":count}

def clinical_snapshot():
    # All tables except the exact two allowed mutation targets; compare row contents, not just counts.
    import hashlib
    with engine.connect() as c:
        hashes={}
        for name in sorted(sa.inspect(c).get_table_names()):
            if name in {models.R5DesktopPreference.__tablename__,models.AuditLog.__tablename__}: continue
            rows=c.execute(sa.text('SELECT * FROM "'+name.replace('"','""')+'"')).fetchall()
            hashes[name]=hashlib.sha256(repr(sorted(map(repr,rows))).encode()).hexdigest()
        return hashes

def race(name, actor, sid, h, r1, r2, rev, operations):
    before=snapshot(actor,sid)
    assert before["revision"]==rev
    barrier=threading.Barrier(2,timeout=15)
    lock=threading.Lock()
    seen=[]
    original=route._record
    def observed(db,user,station):
        row=original(db,user,station)
        with lock:
            seen.append({"revision":row.revision if row else 0,"connection":id(db.connection().connection.driver_connection)})
        barrier.wait()
        return row
    def perform(op, rec):
        return put(h,rec,rev) if op=="save" else undo(h,rev)
    route._record=observed
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(perform,operations[0],r1)
            b=pool.submit(perform,operations[1],r2)
            responses=[a.result(timeout=35),b.result(timeout=35)]
    finally:
        route._record=original
    after=snapshot(actor,sid)
    codes=[r.status_code for r in responses]
    proven=len(seen)==2 and all(x["revision"]==rev for x in seen) and len({x["connection"] for x in seen})==2
    winner=codes.index(200) if codes.count(200)==1 else None
    expected=(r1 if winner==0 else r2) if winner is not None and operations[winner]=="save" else before["previous"]
    payload_ok=winner is not None and after["record"]==expected and after["previous"]==before["record"]
    response_ok=winner is not None and responses[winner].json().get("revision")==rev+1 and responses[winner].json().get("record")==expected
    conflict_ok=codes.count(409)==1 and responses[codes.index(409)].json().get("detail")=="REVISION_CONFLICT"
    passed=proven and sorted(codes)==[200,409] and after["revision"]==rev+1 and after["audit"]==before["audit"]+1 and payload_ok and response_ok and conflict_ok
    report["races"].append({"name":name,"observed_same_revision_distinct_connections":proven,
        "statuses":codes,"before_revision":rev,"after_revision":after["revision"],
        "audit_delta":after["audit"]-before["audit"],"payload_consistent":payload_ok,"pass":passed})
    print("R5_RACE",name,"same_revision",proven,"statuses",codes,"revision",after["revision"],"audit_delta",after["audit"]-before["audit"],"pass",passed,flush=True)

server=None
thread=None
sock=None
try:
    assert assert_runtime_startup_allowed(settings)==DEV_BOOTSTRAP
    assert engine.dialect.driver=="pysqlcipher"
    assert Path(engine.url.database).resolve()==path
    assert registry_app is not None
    register_operator_baseline_metadata(models.Base.metadata)
    assert set(PROTECTED_PRINT_AUDITS)<=set(models.Base.metadata.tables)
    mark("OPERATOR_BASELINE_METADATA")
    with engine.begin() as c:
        assert c.execute(sa.text("PRAGMA cipher_version")).scalar()
        assert c.execute(sa.text("PRAGMA foreign_keys")).scalar()==1
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
    assert_database_at_current_head(engine)
    with engine.connect() as c:
        assert set(models.Base.metadata.tables)<=set(sa.inspect(c).get_table_names())
        expected_guards={f"dc_immutable_{t}_{op}" for t in PROTECTED_PRINT_AUDITS for op in ("update","delete")}
        assert expected_guards<=set(c.execute(sa.text("SELECT name FROM sqlite_master WHERE type='trigger'")).scalars())
        for t in (models.User.__tablename__,models.Patient.__tablename__,models.R5DesktopPreference.__tablename__):
            assert c.execute(sa.text('SELECT COUNT(*) FROM "'+t+'"')).scalar()==0
    mark("FULL_BASELINE_SCHEMA_AND_GUARDS")
    with sqlite3.connect(path) as plain:
        try: plain.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.DatabaseError: pass
        else: raise AssertionError("unencrypted database")
    mark("SQLCIPHER_FRESH_BASELINE")
    with database.SessionLocal() as db:
        owner=user(db,"a")
        colleague=user(db,"colleague",owner.id)
        other=user(db,"b")
        tenant,actor,peer,foreign=owner.id,owner.id,colleague.id,other.id
        sid,raw=station(db,tenant)
        sid2,raw2=station(db,tenant)
        foreign_sid,foreign_raw=station(db,foreign)
        revsid,revraw=station(db,tenant,revoked=True)
        stsid,straw=station(db,tenant,mode="station")
        scenarios=[station(db,tenant) for _ in range(4)]
        h=headers(db,owner,raw)
        h2=headers(db,owner,raw2)
        hp=headers(db,colleague,raw)
        hf=headers(db,other,foreign_raw)
        hbad=headers(db,other,raw)
        hr=headers(db,owner,revraw)
        hs=headers(db,owner,straw)
        cases=[(i,headers(db,owner,t)) for i,t in scenarios]
        db.commit()
    unchanged=clinical_snapshot()
    import hashlib
    def media_snapshot():
        return {str(p.relative_to(root/"media")):("directory" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
                for p in (root/"media").rglob("*")}
    media_before=media_snapshot()
    assert all(v=="directory" for v in media_before.values())
    sock=socket.socket()
    sock.bind(("127.0.0.1",0))
    sock.listen(128)
    base="http://127.0.0.1:"+str(sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(app,log_level="critical",access_log=False,lifespan="off"))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    deadline=time.monotonic()+15
    while not server.started and thread.is_alive() and time.monotonic()<deadline: time.sleep(.05)
    assert server.started
    empty={"record":None,"revision":0,"canRollback":False}
    assert expect(req("GET",h),200)==empty
    expect(req("GET"),401)
    expect(req("GET",hbad),423)
    expect(req("GET",hr),423)
    expect(req("GET",hs),423)
    mark("AUTH_STATION_SCOPE")
    a,b=record(tenant,actor,sid),record(tenant,actor,sid,"iconic",55)
    assert expect(put(h,a,0),200)["record"]==a
    assert expect(put(h,b,1),200)["record"]==b
    assert expect(put(h,a,1),409)["detail"]=="REVISION_CONFLICT"
    assert expect(undo(h,2),200)["record"]==a
    assert expect(req("GET",h),200)["revision"]==3
    engine.dispose()
    assert snapshot(actor,sid)=={"revision":3,"record":a,"previous":b,"audit":3}
    mark("SEQUENTIAL_SAVE_ROLLBACK_READBACK")
    for other_h in (h2,hp,hf):
        assert expect(req("GET",other_h),200)==empty
    expect(put(h2,a,0),403)
    bad=dict(a,patientId=123)
    expect(put(h,bad,3),422)
    assert snapshot(actor,sid)=={"revision":3,"record":a,"previous":b,"audit":3}
    mark("ISOLATION_AND_REJECT_NO_WRITE")
    for (name,ops),(case_sid,case_h) in zip([
        ("FIRST_INSERT",("save","save")),("SAVE_SAVE",("save","save")),
        ("SAVE_ROLLBACK",("save","rollback")),("ROLLBACK_ROLLBACK",("rollback","rollback"))],cases):
        ra=record(tenant,actor,case_sid)
        rb=record(tenant,actor,case_sid,"iconic",55)
        rev=0
        if name!="FIRST_INSERT":
            expect(put(case_h,ra,0),200)
            expect(put(case_h,rb,1),200)
            rev=2
        race(name,actor,case_sid,case_h,record(tenant,actor,case_sid,"core",46),
             record(tenant,actor,case_sid,"iconic",58),rev,ops)
    # Real SQLCipher audit failure: abort the INSERT via a temporary LAB trigger.
    # Do not mock route, DB write or transaction; verify the preference also rolls back.
    audit_table=models.AuditLog.__table__.name
    assert audit_table.isidentifier()
    before_failure=snapshot(actor,sid)
    empty_before=snapshot(actor,sid2)
    trigger="lot07_lab_reject_r5_audit"
    with engine.begin() as c:
        c.execute(sa.text(f'CREATE TRIGGER "{trigger}" BEFORE INSERT ON "{audit_table}" '
                          "WHEN NEW.resource_type='R5DesktopPreference' "
                          "BEGIN SELECT RAISE(ABORT, 'LOT07_AUDIT_FAILURE'); END"))
    try:
        assert put(h,b,3).status_code==500
        assert snapshot(actor,sid)==before_failure
        assert undo(h,3).status_code==500
        assert snapshot(actor,sid)==before_failure
        assert put(h2,record(tenant,actor,sid2),0).status_code==500
        assert snapshot(actor,sid2)==empty_before
        mark("ATOMIC_AUDIT_FAILURE_ROLLS_BACK_ALL_THREE_MUTATIONS")
    finally:
        with engine.begin() as c:
            c.execute(sa.text(f'DROP TRIGGER "{trigger}"'))
    assert expect(undo(h,2),409)["detail"]=="REVISION_CONFLICT"
    assert snapshot(actor,sid)==before_failure
    assert expect(put(h,b,3),200)=={"revision":4,"record":b,"canRollback":True}
    assert snapshot(actor,sid)=={"revision":4,"record":b,"previous":a,"audit":4}
    mark("STALE_ROLLBACK_AND_RETRY_AFTER_AUDIT_FAILURE")
    # D3: same real route, authenticated scope and SQLCipher; no new schema.
    def get2(h):
        return expect(req("GET",h,suffix="?contractVersion=2"),200)
    def put2(h,r,rev):
        return req("PUT",h,{"record":r,"expectedRevision":rev},"?contractVersion=2")
    def undo2(h,rev):
        return req("POST",h,{"expectedRevision":rev},"/rollback?contractVersion=2")
    defaults={"theme":"elite","density":"comfortable"}
    dark={"theme":"dark","density":"compact"}
    assert get2(h)=={"revision":4,"record":{**b,"version":2,"appearance":defaults},"canRollback":True}
    assert snapshot(actor,sid)=={"revision":4,"record":b,"previous":a,"audit":4}
    mark("D3_V1_READ_PROJECTION_NO_WRITE")
    d3={**b,"version":2,"appearance":dark}
    assert expect(put2(h,d3,4),200)=={"revision":5,"record":d3,"canRollback":True}
    assert expect(req("GET",h),200)=={"revision":5,"record":b,"canRollback":False}
    before=snapshot(actor,sid)
    assert expect(undo(h,5),409)["detail"]=="APPEARANCE_REQUIRES_V2"
    for bad in ({**d3,"appearance":{"theme":"nope","density":"compact"}},
                {**d3,"appearance":{"theme":"dark","density":"small"}},
                {**d3,"appearance":{**dark,"patientId":1}},
                {**d3,"appearance":None}):
        expect(put2(h,bad,5),422)
    expect(put(h,d3,5),422)
    expect(put2(h,b,5),422)
    expect(req("GET",h,suffix="?contractVersion=3"),422)
    expect(put2(h2,d3,0),403)
    assert snapshot(actor,sid)==before
    mark("D3_LEGACY_ROLLBACK_AND_INVALID_MUTATIONS_REFUSED")
    # Legacy writer keeps the hidden v2 fields and receives only its v1 view.
    assert expect(put(h,a,5),200)=={"revision":6,"record":a,"canRollback":True}
    assert get2(h)["record"]=={**a,"version":2,"appearance":dark}
    assert expect(undo(h,6),200)["record"]==b
    assert get2(h)["record"]==d3
    assert snapshot(actor,sid)["audit"]==7
    mark("D3_LEGACY_SAVE_ROLLBACK_PRESERVES_APPEARANCE")
    # Change appearance only, then rollback restores full previous v2 snapshot.
    rose={**d3,"appearance":{"theme":"rose","density":"comfortable"}}
    assert expect(put2(h,rose,7),200)["record"]==rose
    assert expect(undo2(h,8),200)["record"]==d3
    assert expect(put2(h,rose,8),409)["detail"]=="REVISION_CONFLICT"
    engine.dispose()
    assert get2(h)=={"revision":9,"record":d3,"canRollback":True}
    assert snapshot(actor,sid)=={"revision":9,"record":d3,"previous":rose,"audit":9}
    mark("D3_V2_ROLLBACK_CAS_AND_DB_REOPEN")
    # Upgrade a legacy v1 snapshot and restore its default appearance via v2.
    legacy=record(tenant,actor,sid2)
    assert expect(put(h2,legacy,0),200)["record"]==legacy
    upgraded={**legacy,"version":2,"appearance":dark}
    assert expect(put2(h2,upgraded,1),200)["record"]==upgraded
    assert expect(undo2(h2,2),200)["record"]=={**legacy,"version":2,"appearance":defaults}
    assert get2(hp)==empty and get2(hf)==empty
    mark("D3_V1_SNAPSHOT_ROLLBACK_AND_SCOPE")
    # Mixed-version CAS: force both clients to read the same persisted revision,
    # then let the real SQLCipher transaction choose the only successful writer.
    before=snapshot(actor,sid2)
    legacy_new=record(tenant,actor,sid2,"iconic",55)
    v2_new={**legacy,"version":2,"appearance":dark}
    barrier=threading.Barrier(2,timeout=15);seen=[];lock=threading.Lock()
    original_record=route._record
    def mixed_observed(db,user,station):
        row=original_record(db,user,station)
        with lock:seen.append((row.revision,id(db.connection().connection.driver_connection)))
        barrier.wait()
        return row
    route._record=mixed_observed
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1=pool.submit(put,h2,legacy_new,3)
            f2=pool.submit(put2,h2,v2_new,3)
            results=[f1.result(timeout=35),f2.result(timeout=35)]
    finally:
        route._record=original_record
    codes=[r.status_code for r in results]
    assert sorted(codes)==[200,409] and len(seen)==2 and all(x[0]==3 for x in seen) and len({x[1] for x in seen})==2
    winner=codes.index(200)
    after=snapshot(actor,sid2)
    expected={**legacy_new,"version":2,"appearance":defaults} if winner==0 else v2_new
    assert after=={"revision":4,"record":expected,"previous":before["record"],"audit":before["audit"]+1}
    assert results[winner].json()["record"]==(legacy_new if winner==0 else v2_new)
    assert results[1-winner].json()["detail"]=="REVISION_CONFLICT"
    mark("D3_MIXED_VERSION_CAS_200_409")
    assert clinical_snapshot()==unchanged
    assert media_snapshot()==media_before
    with engine.connect() as c:
        assert c.execute(sa.text("PRAGMA integrity_check")).scalar()=="ok"
        assert not c.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
    mark("UNRELATED_TABLES_MEDIA_INTEGRITY")
    report["pass"]=len(report["races"])==4 and all(r["pass"] for r in report["races"])
finally:
    if server: server.should_exit=True
    if thread: thread.join(15)
    if sock: sock.close()
    engine.dispose()
    report["server_stopped"]=not thread or not thread.is_alive()
    out.write_text(json.dumps(report,indent=2))
assert report.get("pass") and report["server_stopped"], "R5 concurrent admission gate failed"
