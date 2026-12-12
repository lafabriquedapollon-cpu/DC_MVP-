"""R14 synthetic-only real main:app HTTP restart + real R5 panel/axios.
Lifespan intentionally off: no seeds, schedulers, Firebase or clinical activation.
R13 remains unchanged. Separate freshly bootstrapped encrypted DB.
"""
import os,json,sqlite3,secrets,time,subprocess,sys,hashlib
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4
import httpx
import sqlalchemy as sa

root=Path(os.environ["DC_LAB_ROOT"]).resolve()
path=root/"r5-restart.db"
assert os.environ.get("GITHUB_ACTIONS")=="true" and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve()
assert root.name.startswith("dc-r5race.") and root.is_dir() and not path.exists()
assert os.environ["ENVIRONMENT"]=="test" and os.environ["DATABASE_URL"]=="sqlite:///"+str(path)
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed,DEV_BOOTSTRAP
assert assert_runtime_startup_allowed(settings)==DEV_BOOTSTRAP
from backend.main import app
from backend import database,models
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD,assert_database_at_current_head
from backend.security import create_access_token
from backend.services.signup_email_otp_rehearsal import desktop_claims
from backend.routers.workstation_mode import _token_hash,WORKSTATION_COOKIE

engine=database.engine
out=Path(os.environ["DC_EVIDENCE"])
report={"head":os.environ["GITHUB_SHA"],"scope":"real main:app middleware lifespan off; real R5 panel and service, synthetic context; SQLCipher process restart","checks":[],"processes":[],"browser":[]}
prefix="/api/workstation/r5-preferences"
origin="http://127.0.0.1:8005"
frontend="http://127.0.0.1:5198"
server=None
vite=None
def mark(name):
    report["checks"].append(name)
    print("R14_PASS",name,flush=True)
def user(db,suffix,owner=None,licensed=True,permissions=None):
    u=models.User(email="r14-"+suffix+"@example.invalid",hashed_password="SYNTHETIC-NOT-A-LOGIN",
      role=models.UserRole.DENTISTE,is_active=True,is_licensed=licensed,employer_id=owner,
      approval_status=models.ApprovalStatus.APPROVED.value,permissions=permissions or {})
    db.add(u);db.flush();return u
def station(db,owner,revoked=False):
    raw=secrets.token_hex(32)
    row=models.WorkstationMode(id=str(uuid4()),employer_id=owner,token_hash=_token_hash(raw),
        display_name="SYNTHETIC-R14",default_experience="cabinet",
        revoked_at=datetime.now(timezone.utc).replace(tzinfo=None) if revoked else None)
    db.add(row);db.flush();return row.id,raw
def session(db,u,st,patient):
    sid,raw=st
    return {"tenantId":str(u.get_employer_id()),"userId":str(u.id),"workstationId":sid,
        "patientId":patient,"token":create_access_token(desktop_claims(db,u)),
        "cookieName":WORKSTATION_COOKIE,"cookie":raw}
def snap(s):
    with database.SessionLocal() as db:
        row=db.query(models.R5DesktopPreference).filter_by(employer_id=int(s["tenantId"]),user_id=int(s["userId"]),workstation_id=s["workstationId"]).one_or_none()
        count=db.query(models.AuditLog).filter_by(user_id=int(s["userId"]),resource_id=s["workstationId"],resource_type="R5DesktopPreference").count()
        return {"revision":row.revision if row else 0,"record":row.payload if row else None,"previous":row.previous_payload if row else None,"audit":count}
def unrelated():
    with engine.connect() as c:
        return {name:hashlib.sha256(repr(sorted(map(repr,c.execute(sa.text('SELECT * FROM "'+name.replace('"','""')+'"')).fetchall()))).encode()).hexdigest()
          for name in sa.inspect(c).get_table_names() if name not in {models.AuditLog.__tablename__,models.R5DesktopPreference.__tablename__}}
def media():
    return {str(p.relative_to(root/"media")):("dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()) for p in (root/"media").rglob("*")}
def wait_http(proc,url):
    deadline=time.monotonic()+45
    while proc.poll() is None and time.monotonic()<deadline:
        try:
            if httpx.get(url,timeout=1,trust_env=False).status_code==200:return
        except httpx.HTTPError:pass
        time.sleep(.2)
    raise AssertionError("isolated process failed readiness")
def start():
    global server
    assert server is None
    engine.dispose()
    server=subprocess.Popen([sys.executable,"-B","-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8005","--lifespan","off","--no-access-log","--log-level","critical"],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    report["processes"].append({"pid":server.pid,"stopped":False})
    wait_http(server,origin+"/health")
def stop():
    global server
    if server is None:return
    server.terminate()
    try: rc=server.wait(timeout=15)
    except subprocess.TimeoutExpired:
        server.kill();server.wait(timeout=10);raise AssertionError("graceful stop failed")
    report["processes"][-1]["stopped"]=True
    report["processes"][-1]["exit_code"]=rc
    server=None
    engine.dispose()
def req(s,method="GET",url=prefix,body=None):
    cookies={"access_token":s["token"],s["cookieName"]:s["cookie"]} if s else {}
    with httpx.Client(base_url=origin,cookies=cookies,trust_env=False,timeout=10) as c:
        return c.request(method,url,json=body)
def check(s,rev,layout,ratio,previous,audit):
    q=snap(s)
    assert q["revision"]==rev and q["audit"]==audit
    assert q["record"]["layout"]["id"]==layout and q["record"]["layout"]["ratio"]==ratio
    assert (q["previous"]["layout"]["id"] if q["previous"] else None)==previous
    r=req(s)
    assert r.status_code==200 and r.json()=={"revision":rev,"record":q["record"],"canRollback":q["previous"] is not None}
    return q
def browser(phase,s):
    result=subprocess.run(["node","tests/lot07/j4c-restart.mjs",phase],cwd="frontend",input=json.dumps(s),text=True,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=100)
    # Keep the structured proof even on RED; the driver emits only synthetic
    # step names, screenshot hashes, status and sanitized external origins.
    data=json.loads(result.stdout)
    assert data["phase"]==phase
    report["browser"].append(data)
    assert result.returncode==0 and data["pass"] and not data["external"], "browser phase failed: "+phase
try:
    assert app is not None and engine.dialect.driver=="pysqlcipher" and Path(engine.url.database).resolve()==path
    register_operator_baseline_metadata(models.Base.metadata)
    with engine.begin() as c:
        assert c.execute(sa.text("PRAGMA cipher_version")).scalar()
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
    assert_database_at_current_head(engine)
    with sqlite3.connect(path) as c:
        try:c.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.DatabaseError:pass
        else:raise AssertionError("plaintext database")
    with database.SessionLocal() as db:
        owner=user(db,"owner")
        actor=user(db,"actor",owner.id,permissions={"patients":True,"clinical":True})
        denied=user(db,"denied",owner.id,permissions={"patients":False,"clinical":False})
        other=user(db,"other")
        unlicensed=user(db,"unlicensed",licensed=False)
        patient=models.Patient(nom="SYNTHETIC",prenom="R14",date_naissance=datetime(2000,1,1),sexe="M",employer_id=owner.id)
        db.add(patient);db.flush()
        st=station(db,owner.id)
        s=session(db,actor,st,patient.id)
        peer=session(db,denied,st,patient.id)
        alt=session(db,actor,station(db,owner.id),patient.id)
        foreign=session(db,other,station(db,other.id),patient.id)
        revoked=session(db,actor,station(db,owner.id,True),patient.id)
        locked=session(db,unlicensed,station(db,unlicensed.id),patient.id)
        db.commit()
    untouched=unrelated();media_before=media()
    assert all(v=="dir" for v in media_before.values())
    engine.dispose()
    vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--config","tests/lot07/j4c-restart.config.ts","--host","127.0.0.1","--port","5198","--strictPort"],cwd="frontend",stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    wait_http(vite,frontend+"/j4c-restart.html")
    start()
    assert req(s).json()=={"revision":0,"record":None,"canRollback":False}
    browser("save",s)
    q=check(s,2,"agenda-cabinet",57,"consultation",2)
    mark("REAL_PANEL_PREVIEW_CANCEL_SAVE_A_B")
    stop();start()
    assert report["processes"][0]["pid"]!=report["processes"][1]["pid"]
    assert snap(s)==q
    browser("restore-rollback",s)
    q=check(s,3,"consultation",43,"agenda-cabinet",3)
    mark("PROCESS_RESTART_RESTORE_B_ROLLBACK_A")
    stop();start()
    assert len({p["pid"] for p in report["processes"]})==3 and snap(s)==q
    browser("restore-conflict-offline",s)
    q=check(s,4,"agenda-cabinet",50,"consultation",4)
    mark("SECOND_PROCESS_RESTART_STALE_TAB_OFFLINE")
    browser("permission-denied",s)
    assert snap(s)==q
    mark("PERSISTED_LAYOUT_PERMISSION_RECHECK")
    for principal in (peer,alt,foreign):
        r=req(principal);assert r.status_code==200 and r.json()=={"revision":0,"record":None,"canRollback":False}
        assert snap(principal)["revision"]==0
    assert req(None).status_code==401
    assert req(revoked).status_code==423
    assert req(dict(s,cookie=foreign["cookie"])).status_code==423
    assert req(alt,"PUT",body={"record":q["record"],"expectedRevision":0}).status_code==403
    # License middleware blocks mutations independently of R5 route.
    assert req(locked,"PUT",body={"record":q["record"],"expectedRevision":0}).status_code==403
    assert req(locked,"PUT",body={"record":q["record"],"expectedRevision":0}).json()["detail"]=="NOT_LICENSED"
    assert req(s,url="/api/patients/"+str(s["patientId"])).status_code==200
    assert req(peer,url="/api/patients/"+str(s["patientId"])).status_code==403
    assert req(foreign,url="/api/patients/"+str(s["patientId"])).status_code in (403,404)
    mark("REAL_MIDDLEWARE_LICENSE_RBAC_TENANT_STATION")
    assert snap(s)==q and unrelated()==untouched and media()==media_before
    # D3 adds the real workstation bootstrap, whose only expected side effect
    # is its existing heartbeat (last_seen_at and updated_at on this exact station).
    def d3_unrelated():
        with engine.connect() as c:
            result={}
            for name in sa.inspect(c).get_table_names():
                if name in {models.AuditLog.__tablename__,models.R5DesktopPreference.__tablename__}:continue
                rows=[]
                for row in c.execute(sa.text('SELECT * FROM "'+name.replace('"','""')+'"')).mappings():
                    values=dict(row)
                    if name==models.WorkstationMode.__tablename__ and values["id"]==s["workstationId"]:
                        for field in ("last_seen_at","updated_at"):values.pop(field)
                    rows.append(repr(values))
                result[name]=hashlib.sha256(repr(sorted(rows)).encode()).hexdigest()
            return result
    d3_before=d3_unrelated()
    original=q["record"]
    def check_d3(rev,theme,density):
        q=snap(s)
        expected={**original,"version":2,"appearance":{"theme":theme,"density":density}}
        assert q["revision"]==rev and q["audit"]==rev and q["record"]==expected
        v2=req(s,url=prefix+"?contractVersion=2")
        assert v2.status_code==200 and v2.json()=={"revision":rev,"record":expected,"canRollback":True}
        v1=req(s)
        assert v1.status_code==200 and v1.json()["record"]==original
        return q
    browser("d3-save",s);q=check_d3(5,"dark","compact")
    mark("D3_REAL_UI_MATRIX_AND_SAVE")
    stop();start();assert snap(s)==q
    browser("d3-restore-rollback",s);q=check_d3(6,"elite","comfortable")
    mark("D3_PROCESS_RESTART_AND_ROLLBACK")
    stop();start();assert snap(s)==q
    browser("d3-restore-conflict-offline",s);q=check_d3(7,"rose","compact")
    assert len({p["pid"] for p in report["processes"]})==5
    mark("D3_SECOND_RESTART_CONFLICT_OFFLINE_SCOPE_EXIT")
    assert d3_unrelated()==d3_before and media()==media_before
    mark("D3_UNRELATED_DATA_EXCEPT_EXACT_STATION_HEARTBEAT")
    with engine.connect() as c:
        assert c.execute(sa.text("PRAGMA cipher_version")).scalar()
        assert c.execute(sa.text("PRAGMA integrity_check")).scalar()=="ok"
        assert not c.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
    mark("SQLCIPHER_AND_UNRELATED_DATA_INTEGRITY")
    report["pass"]=True
finally:
    stop()
    if vite:
        vite.terminate()
        try:vite.wait(timeout=15)
        except subprocess.TimeoutExpired:vite.kill();vite.wait(timeout=10)
    engine.dispose()
    report["all_processes_stopped"]=all(p["stopped"] for p in report["processes"]) and (vite is None or vite.poll() is not None)
    (out/"r14-restart.json").write_text(json.dumps(report,indent=2))
assert report.get("pass") and report["all_processes_stopped"]
