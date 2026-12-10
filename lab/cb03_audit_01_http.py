"""Targeted CB03 audit qualification: synthetic, isolated, real HTTP and DB."""
import os, json, secrets, socket, subprocess, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="3164feb05ad82fc3ceb8bbb8c65d76256c66cfe4"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
if os.getenv("DC_R33_INT01_GUARD")=="1":
    parent="51e5c93f1ac098b7d2062c395d8427f6cf3ca889"
    assert subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()==parent
    assert subprocess.check_output(["git","rev-parse",parent+"^{tree}"],text=True).strip()=="6d67cde204ecde7337aa9bb02275cdc41a67bdc2"
    assert set(subprocess.check_output(["git","diff","--name-only",parent,"HEAD"],text=True).splitlines())=={".github/workflows/r33-int01-cb02-j6a-http.yml",".github/workflows/r33-int01-cb02-j6b-browser.yml",".github/workflows/r33-int01-cb03-audit-01.yml",".github/workflows/r33-int01-cb03-g5-01-http.yml",".github/workflows/r33-int01-cb03-g5-01.yml",".github/workflows/r33-int01-lot05-r33-fue-g.yml","lab/cb03_audit_01_http.py","lab/cb03_g5_01_http.py"}
    assert len(subprocess.check_output(["git","diff","--diff-filter=M","--name-only",parent,"HEAD"],text=True).splitlines())==8
    print("R33_INT01_INTERNAL_SCOPE_PASS",flush=True)
else:
    assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
    assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"backend/routers/bot_cb03_confirm_g2.py","lab/cb03_audit_01_http.py",".github/workflows/cb03-audit-01.yml"}
root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
kind=os.environ["DC_DB_KIND"]
target=os.environ["DATABASE_URL"]
assert kind in {"postgresql","sqlcipher"}
if kind=="postgresql":
    u=urlsplit(target)
    assert (u.scheme,u.hostname,u.port,u.username,u.path)==("postgresql","127.0.0.1",5432,"cb03_lab","/cb03_race_lab")
    assert not u.query and not u.fragment
else:
    assert target=="sqlite:///"+str(root/"race.db") and not (root/"race.db").exists()
assert Path(os.environ["MEDIA_ROOT"]).resolve()==root/"rehearsal-media"
import httpx
import sqlalchemy as sa
from backend import database,models
from backend.config import settings
from backend.main import app
from backend.security import get_password_hash
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.models_document_provenance_p3 import install_document_provenance_p3
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD,assert_database_at_current_head
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.postgresql_alembic_baseline import bootstrap_empty_postgresql_to_head
# Reuse only the public loopback transport helper, not unrelated LOT04 fixtures.
from contextlib import contextmanager
import time
import uvicorn
class RestartableServer:
    """One dedicated API process, same loopback endpoint and disposable DB."""
    def __init__(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            self.port=sock.getsockname()[1]
        self.process=None
    def start(self, flags_on=True):
        assert self.process is None
        child="""
import os, sys, uvicorn
from backend import models
from backend.config import settings
from backend.main import app
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
register_operator_baseline_metadata(models.Base.metadata)
assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"]=="1"
# Lab-only SQL observer: no exception, SQL or response injection.
from pathlib import Path
from sqlalchemy import event
from backend.database import engine
lab=Path(os.environ["DC_LAB_ROOT"])
@event.listens_for(engine,"after_cursor_execute")
def observe_claim(conn,cursor,statement,parameters,context,executemany):
    if not (lab/"audit-claim-arm").exists():
        return
    sql=" ".join(statement.lower().split())
    if sql.startswith("update bot_pending_actions set status") and cursor.rowcount==1:
        # The stale revision path cannot reach the terminal UPDATE.
        # Record exactly the successful CAS, never query values.
        (lab/"audit-claim-seen").write_text("1")
uvicorn.run(app,host="127.0.0.1",port=int(sys.argv[1]),lifespan="off",
            access_log=False,log_level="warning",proxy_headers=False,workers=1)
"""
        env=os.environ.copy()
        env.update({n:"true" if flags_on else "false" for n in flags})
        self.process=subprocess.Popen([os.environ["DC_PYTHON"],"-B","-c",child,str(self.port)],env=env)
        try:
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                assert self.process.poll() is None,"API process exited"
                try:
                    with socket.create_connection(("127.0.0.1",self.port),timeout=.5):
                        return
                except OSError:time.sleep(.2)
            raise AssertionError("API start timeout")
        except BaseException:
            self.stop()
            raise
    def stop(self):
        if self.process is None:return
        proc=self.process
        if proc.poll() is None:proc.kill()
        proc.wait(timeout=15)
        self.process=None
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex(("127.0.0.1",self.port))!=0,"API listener survived stop"
        return proc.pid,proc.returncode
@contextmanager
def server():
    service=RestartableServer()
    # Close the bootstrap/seed pool before opening the separate API process.
    engine.dispose()
    service.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{service.port}",trust_env=False,timeout=30) as client:
            yield client,service
    finally:
        service.stop()
        report["apiStopped"]=service.process is None

engine=database.engine
assert engine.dialect.name==("postgresql" if kind=="postgresql" else "sqlite")
install_document_provenance_p3()
register_operator_baseline_metadata(models.Base.metadata)
with engine.begin() as c:
    assert not sa.inspect(c).get_table_names()
    if kind=="postgresql":
        assert c.exec_driver_sql("SELECT current_database()").scalar()=="cb03_race_lab"
        assert bootstrap_empty_postgresql_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
        version=c.exec_driver_sql("SHOW server_version").scalar()
    else:
        assert engine.url.drivername=="sqlite+pysqlcipher"
        version=c.exec_driver_sql("PRAGMA cipher_version").scalar()
        assert version
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
assert_database_at_current_head(engine)
if kind=="sqlcipher":assert (root/"race.db").read_bytes()[:16]!=b"SQLite format 3\x00"
print("AUDIT_DB_READY",kind,CURRENT_ALEMBIC_HEAD,flush=True)

password=secrets.token_urlsafe(28)
# Reserved documentation domain accepted by EmailStr. Namespace has loopback only;
# no email delivery or external DNS.
from pydantic import TypeAdapter, EmailStr
for label in ("owner","secretary","denied","foreign"):
    email=f"cb03-{label}@example.com"
    assert TypeAdapter(EmailStr).validate_python(email)==email
def seed_user(db,label,role,owner=None,permissions=None):
    u=models.User(email=f"cb03-{label}@example.com",hashed_password=get_password_hash(password),role=role,
        employer_id=owner,nom_complet="Synthetic "+label,is_active=True,is_licensed=True,
        approval_status=models.ApprovalStatus.APPROVED.value)
    if permissions is not None:u.permissions=permissions
    db.add(u);db.flush();return u.id
with database.SessionLocal() as db:
    assert db.query(models.User).count()==db.query(models.Patient).count()==0
    owner_id=seed_user(db,"owner",models.UserRole.DENTISTE)
    secretary_id=seed_user(db,"secretary",models.UserRole.SECRETAIRE,owner_id,{"agenda":True,"patients":True})
    denied_id=seed_user(db,"denied",models.UserRole.SECRETAIRE,owner_id,{"agenda":True,"patients":False})
    foreign_id=seed_user(db,"foreign",models.UserRole.DENTISTE)
    db.add(models.Patient(numero_dossier="G501-1",nom="BENALI",prenom="SYNTHETIC",sexe="F",
               date_naissance=datetime(1990,1,1),employer_id=owner_id))
    db.add(models.CabinetConfig(owner_id=owner_id,nom_cabinet="Synthetic G501",nom_praticien="Synthetic owner",is_initialized=True))
    db.commit()
flags=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
       "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED","CROWN_BOT_CB03_CONFIRMATION_ENABLED")
assert all(getattr(settings,n) is False for n in flags)
report={"harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,"checks":[]}
def need(ok,label):
    report["checks"].append({"label":label,"pass":bool(ok)})
    if not ok:raise AssertionError(label)
    print("CB03_AUDIT_PASS",kind,label,flush=True)
def connect(client,label):
    login=client.post("/api/auth/login",data={"username":f"cb03-{label}@example.com","password":password})
    need(login.status_code==200,"LOGIN_"+label)
    client.headers["Authorization"]="Bearer "+login.json()["access_token"]
    enroll=client.post("/api/workstation/enroll",json={"accountPassword":password})
    if label in ("owner","foreign"):
        need(enroll.status_code==200 and bool(client.cookies.get("dc_workstation")),"ENROLL_"+label)
    else:
        need(enroll.status_code==403 and not client.cookies.get("dc_workstation"),"ENROLL_OWNER_ONLY_"+label)
@contextmanager
def oracle_session():
    # Independent observer must not reuse a pre-fork/pre-write SQLCipher
    # connection across transactions in a different process. Never retry a
    # failing assertion or mutate product DB settings to obtain a green result.
    if kind=="sqlcipher":
        engine.dispose()
    try:
        with database.SessionLocal() as db:
            if kind=="sqlcipher":
                conn=db.connection()
                dbfile=next(row[2] for row in conn.exec_driver_sql("PRAGMA database_list") if row[1]=="main")
                assert Path(dbfile).resolve()==root/"race.db","Oracle target mismatch"
            yield db
    finally:
        if kind=="sqlcipher":
            engine.dispose()

def counts():
    with oracle_session() as db:
        return (db.query(models.Appointment).count(),db.query(models.BotPendingAction).count(),
            db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED").count())
def document_oracle():
    # Count and hash complete rows, not just document counts; never export row
    # contents. All tables belong to the already-attested synthetic lab DB.
    with oracle_session() as db:
        connection=db.connection()
        names=sa.inspect(connection).get_table_names()
        selected=[n for n in names if any(k in n.lower() for k in ("document","prescription","devis","quote","invoice","payment","honorair","accounting","patient","appointment","bot_pending","bot_session","audit_log"))]
        assert "bot_pending_actions" in selected and any("document" in n for n in selected)
        metadata=sa.MetaData()
        out={}
        for name in sorted(selected):
            table=sa.Table(name,metadata,autoload_with=connection)
            rows=sorted(json.dumps(dict(row._mapping),sort_keys=True,default=str,ensure_ascii=False) for row in connection.execute(sa.select(table)))
            out[name]=(len(rows),hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest())
        return out

from contextlib import ExitStack

def audits():
    with oracle_session() as db:
        q=db.query(models.AuditLog).filter(models.AuditLog.action.in_(("CB03_ACTION_REFUSED","CB03_ACTION_EXPIRED")))
        return [(r.id,r.user_id,r.employer_id,r.action,r.resource_id,r.details) for r in q.order_by(models.AuditLog.id)]

def business():
    return {k:v for k,v in document_oracle().items() if "audit" not in k}

def assert_audit(before, actor, tenant, action, resource, reason, label):
    after=audits()
    need(len(after)==len(before)+1 and after[:-1]==before,label+"_EXACT_ONE")
    need(after[-1][1:]==(actor,tenant,action,resource,reason),label+"_SCOPE")

def audit_fault(on):
    # Actual disposable DB trigger: deny only the dedicated audit INSERT.
    # No product route/SQL override, no synthetic clinical state change.
    with engine.begin() as c:
        if kind=="postgresql":
            if on:
                c.exec_driver_sql("""CREATE FUNCTION cb03_lab_reject_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.action IN ('CB03_ACTION_REFUSED','CB03_ACTION_EXPIRED') THEN RAISE EXCEPTION 'synthetic audit fault'; END IF; RETURN NEW; END; $$""")
                c.exec_driver_sql("CREATE TRIGGER cb03_lab_reject_audit BEFORE INSERT ON audit_logs FOR EACH ROW EXECUTE FUNCTION cb03_lab_reject_audit()")
            else:
                c.exec_driver_sql("DROP TRIGGER cb03_lab_reject_audit ON audit_logs")
                c.exec_driver_sql("DROP FUNCTION cb03_lab_reject_audit()")
        elif on:
            c.exec_driver_sql("""CREATE TRIGGER cb03_lab_reject_audit BEFORE INSERT ON audit_logs WHEN NEW.action IN ('CB03_ACTION_REFUSED','CB03_ACTION_EXPIRED') BEGIN SELECT RAISE(ABORT, 'synthetic audit fault'); END""")
        else:
            c.exec_driver_sql("DROP TRIGGER cb03_lab_reject_audit")
    engine.dispose()

report["verdict"]="RED"
try:
    with server() as (primary,service):
        with ExitStack() as stack:
            clients={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45)) for label in ("owner","secretary","denied","foreign")}
            for label,client in clients.items():connect(client,label)
            for label in ("secretary","denied"):
                clients[label].cookies.set("dc_workstation",clients["owner"].cookies.get("dc_workstation"))
            owner,sec,denied,foreign=(clients[x] for x in ("owner","secretary","denied","foreign"))
            day=(datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))+timedelta(days=22)).date()
            while day.weekday()!=0:day+=timedelta(days=1)
            def prepare(client,offset):
                payload={"utterance":f"Prépare un RDV le {(day+timedelta(days=offset)).isoformat()} à 10h pour Mme Benali contrôle","duration_minutes":30}
                if client is sec:payload["praticien_id"]=owner_id
                r=client.post("/api/bot/guided/prepare-appointment",json=payload)
                need(r.status_code==200 and r.json()["status"]=="prepared","PREPARE_"+str(offset))
                return r.json()["preparation_id"]
            def confirm(client,aid,consent=True):
                return client.post("/api/bot/guided/confirm",json={"preparation_id":aid,"confirm":consent})
            def cancel(client,aid):
                return client.post("/api/bot/guided/actions/"+aid+"/cancel")
            def refusal(client,aid,op,code,actor,tenant,resource,consent=True,label=""):
                prev=audits(); state=business()
                response=confirm(client,aid,consent) if op=="CONFIRM" else cancel(client,aid)
                need(response.status_code==code,label+"_HTTP")
                assert_audit(prev,actor,tenant,"CB03_ACTION_EXPIRED" if code==410 else "CB03_ACTION_REFUSED",resource,f"{op}_HTTP_{code}",label)
                need(business()==state,label+"_NO_BUSINESS_WRITE")
            aid=prepare(owner,0)
            refusal(owner,aid,"CONFIRM",422,owner_id,owner_id,None,False,"CONSENT_FALSE")
            refusal(foreign,aid,"CONFIRM",404,foreign_id,foreign_id,None,label="FOREIGN_CONFIRM")
            refusal(sec,aid,"CANCEL",404,secretary_id,owner_id,None,label="SAME_TENANT_OTHER_ACTOR")
            # Authorized ownership is preserved when permissions are later revoked.
            own_sec=prepare(sec,7)
            with oracle_session() as db:
                u=db.get(models.User,secretary_id)
                u.permissions={"agenda":True,"patients":False}
                db.commit()
            refusal(sec,own_sec,"CONFIRM",403,secretary_id,owner_id,own_sec,label="REVOKED_PERMISSION")
            with oracle_session() as db:
                u=db.get(models.User,secretary_id)
                u.permissions={"agenda":True,"patients":True}
                db.commit()
            # TTL fixture ages only its timestamp, then uses real server clock.
            exp=prepare(owner,14)
            with oracle_session() as db:
                row=db.get(models.BotPendingAction,exp)
                row.expires_at=datetime.utcnow()-timedelta(seconds=1)
                db.commit()
            prev=audits(); state=business()
            r=owner.get("/api/bot/guided/actions/"+exp)
            need(r.status_code==200 and r.json()["status"]=="expired" and r.json()["result"] is None,"EXPIRED_GET")
            need(audits()==prev and business()==state,"GET_READ_ONLY")
            refusal(owner,exp,"CONFIRM",410,owner_id,owner_id,exp,label="EXPIRED_CONFIRM")
            refusal(owner,exp,"CANCEL",410,owner_id,owner_id,exp,label="EXPIRED_CANCEL")
            # Normal confirmation remains atomic; replay is a separate refusal.
            pre=counts()
            r=confirm(owner,aid)
            need(r.status_code==200 and r.json()["result"]["status"]=="CREATED","CONFIRM_POSITIVE")
            need(counts()==(pre[0]+1,pre[1],pre[2]+1),"CONFIRM_ATOMIC")
            refusal(owner,aid,"CONFIRM",409,owner_id,owner_id,aid,label="REPLAY_DENIED")
            # Failure of audit itself is explicit 503, no mutation and no fake success.
            prev=audits(); state=business()
            audit_fault(True)
            try:
                need(confirm(owner,exp).status_code==503,"AUDIT_INSERT_FAILURE_503")
                need(audits()==prev and business()==state,"AUDIT_FAILURE_NO_MUTATION")
            finally:
                audit_fault(False)
            refusal(owner,exp,"CONFIRM",410,owner_id,owner_id,exp,label="AUDIT_RECOVERY")
            # Two real HTTP requests, only one business terminal outcome.
            race=prepare(owner,21); prev=audits(); pre=counts()
            gate=threading.Barrier(2,timeout=10)
            def compete(op):
                with httpx.Client(base_url=primary.base_url,headers={"Authorization":owner.headers["Authorization"]},cookies={"dc_workstation":owner.cookies.get("dc_workstation")},trust_env=False,timeout=45) as http:
                    gate.wait()
                    return confirm(http,race) if op=="CONFIRM" else cancel(http,race)
            with ThreadPoolExecutor(max_workers=2) as pool:
                fs=[pool.submit(compete,x) for x in ("CONFIRM","CANCEL")]
                responses=[f.result(timeout=55) for f in fs]
            codes=[r.status_code for r in responses]
            need(sorted(codes)==[200,409],"RACE_ONE_WINNER")
            winner=codes.index(200)
            assert_audit(prev,owner_id,owner_id,"CB03_ACTION_REFUSED",race,("CANCEL" if winner==0 else "CONFIRM")+"_HTTP_409","RACE_LOSER")
            with oracle_session() as db:
                row=db.get(models.BotPendingAction,race)
                need(row.status==("executed" if winner==0 else "cancelled") and ("_cb03_receipt" in row.params_json)==(winner==0),"RACE_TERMINAL")
                need(db.query(models.AuditLog).filter(models.AuditLog.resource_id==race,models.AuditLog.action.in_(["CB03_ACTION_CONFIRMED","CB03_ACTION_CANCELLED"])).count()==1,"RACE_ONE_TERMINAL_AUDIT")
            need(counts()==(pre[0]+int(winner==0),pre[1],pre[2]+int(winner==0)),"RACE_ATOMIC")
            # Real stale revision: the G2 claim is acquired BEFORE the live
            # status/revision check. No route monkeypatch, no fake HTTP error.
            # R1 already covers the pre-claim refusal and ordinary audit fault.
            stale_source=prepare(owner,28)
            created=confirm(owner,stale_source)
            need(created.status_code==200,"POSTCLAIM_FIXTURE_CREATED")
            appt=created.json()["result"]["appointment_id"]
            payload={"selected_appointment_id":appt,"utterance":"Prépare le statut du RDV en salle d'attente"}
            candidates=[]
            for label,client in (("winner",owner),("loser",sec)):
                r=client.post("/api/bot/guided/prepare-status",json=payload)
                need(r.status_code==200 and r.json()["status"]=="prepared","POSTCLAIM_STATUS_PREPARE_"+label)
                candidates.append(r.json())
            first,second=candidates
            stale=second["preparation_id"]
            need(first["preparation_id"]!=stale and first["summary"]["expected_revision"]==second["summary"]["expected_revision"],"POSTCLAIM_SHARED_REVISION")
            win=confirm(owner,first["preparation_id"])
            need(win.status_code==200 and win.json()["result"]["status"]=="EN_SALLE_ATTENTE","POSTCLAIM_WINNER")
            # SQLAlchemy after_cursor_execute in the actual API process records
            # a successful UPDATE prepared -> executing and no row contents.
            # Arm only for this specific synthetic request; observe without
            # changing DB SQL or behavior.
            claim_arm=root/"audit-claim-arm"
            claim_seen=root/"audit-claim-seen"
            def stale_attempt(fault,label):
                prev=audits(); state=business(); pre=counts()
                claim_seen.unlink(missing_ok=True)
                claim_arm.touch(exist_ok=False)
                try:
                    if fault:audit_fault(True)
                    result=confirm(sec,stale)
                    need(result.status_code==(503 if fault else 409),label+"_HTTP")
                    need(claim_seen.exists() and claim_seen.read_text()=="1",label+"_CLAIM_ACQUIRED")
                    if fault:
                        need(audits()==prev,label+"_NO_FAKE_AUDIT")
                    else:
                        need(result.json().get("detail")=="Rendez-vous modifié : nouvelle préparation requise.",label+"_LIVE_REVISION_REFUSAL")
                        assert_audit(prev,secretary_id,owner_id,"CB03_ACTION_REFUSED",stale,"CONFIRM_HTTP_409",label)
                    need(business()==state and counts()==pre,label+"_ROLLBACK_ALL")
                    with oracle_session() as db:
                        row=db.get(models.BotPendingAction,stale)
                        need(row.status=="prepared" and "_cb03_receipt" not in row.params_json,label+"_PREPARED_NO_RECEIPT")
                        need(db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=stale).count()==0,label+"_NO_SUCCESS_AUDIT")
                    before_get=audits()
                    read=sec.get("/api/bot/guided/actions/"+stale)
                    need(read.status_code==200 and read.json()["status"]=="prepared" and read.json()["safe_to_retry_automatically"] is False,label+"_GET_NO_REPLAY")
                    need(audits()==before_get and business()==state,label+"_GET_READ_ONLY")
                finally:
                    if fault:audit_fault(False)
                    claim_arm.unlink(missing_ok=True)
                    claim_seen.unlink(missing_ok=True)
            stale_attempt(False,"POSTCLAIM_REFUSAL")
            stale_attempt(True,"POSTCLAIM_AUDIT_FAULT")
            stale_attempt(False,"POSTCLAIM_AUDIT_RECOVERY")
            # Restart process, verify durable rows from an independent DB session.
            prev=audits(); state=business()
            pid=service.process.pid
            service.stop(); service.start()
            need(service.process.pid!=pid and audits()==prev,"RESTART_AUDIT_PERSISTENCE")
            need(owner.get("/api/bot/guided/actions/"+exp).json()["status"]=="expired" and business()==state and audits()==prev,"RESTART_GET_READ_ONLY")
            service.stop(); service.start(flags_on=False)
            prev=audits(); state=business()
            need(confirm(owner,exp).status_code==404 and cancel(owner,exp).status_code==404 and owner.get("/api/bot/guided/actions/"+exp).status_code==404,"DEFAULT_FLAGS_OFF")
            need(audits()==prev and business()==state,"FLAGS_OFF_NO_MUTATION")
    report["verdict"]="GREEN"
finally:
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags)
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
