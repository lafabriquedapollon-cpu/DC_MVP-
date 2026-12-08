"""Synthetic CI-only CB03 distinct-slot competition, no route overrides."""
import os, json, secrets, socket, subprocess, threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="c5d8ecfa2be37b0753d0b894640d69af9c6a5c0d"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"lab/cb03_distinct_slot_race.py",".github/workflows/cb03-distinct-slot-race.yml"}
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
@contextmanager
def server():
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    sock.bind(("127.0.0.1",0))
    sock.listen(128)
    port=sock.getsockname()[1]
    instance=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,lifespan="off",
                    access_log=False,log_level="warning",proxy_headers=False))
    worker=threading.Thread(target=instance.run,kwargs={"sockets":[sock]},daemon=True)
    worker.start()
    try:
        deadline=time.monotonic()+20
        while not instance.started and worker.is_alive() and time.monotonic()<deadline:
            time.sleep(.05)
        assert instance.started and worker.is_alive(),"HTTP start failed"
        with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=30) as client:
            yield client
    finally:
        instance.should_exit=True
        worker.join(20)
        sock.close()
        assert not worker.is_alive(),"HTTP shutdown failed"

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
print("RACE_DB_READY",kind,CURRENT_ALEMBIC_HEAD,flush=True)
password=secrets.token_urlsafe(28)
email="cb03-race-owner@example.test"
with database.SessionLocal() as db:
    assert db.query(models.User).count()==db.query(models.Patient).count()==0
    owner=models.User(email=email,hashed_password=get_password_hash(password),role=models.UserRole.DENTISTE,
        nom_complet="Synthetic race owner",is_active=True,is_licensed=True,approval_status=models.ApprovalStatus.APPROVED.value)
    db.add(owner);db.flush();owner_id=owner.id
    for i,name in enumerate(("BENALI","AMRANI")):
        db.add(models.Patient(numero_dossier=f"RACE-{i}",nom=name,prenom="SYNTHETIC",sexe="F",
               date_naissance=datetime(1990,1,1),employer_id=owner_id))
    db.commit()
flags=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
       "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_CONFIRMATION_ENABLED")
assert all(getattr(settings,n) is False for n in flags)
assert settings.CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED is False
report={"source":BASE,"harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        "database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,"cases":[]}
def need(ok,label):
    if not ok:raise AssertionError(label)
def snapshot(ids,start):
    engine.dispose()
    with database.SessionLocal() as db:
        rows=db.query(models.BotPendingAction).filter(models.BotPendingAction.id.in_(ids)).all()
        appts=db.query(models.Appointment).filter_by(employer_id=owner_id,datetime_start=start).all()
        audits=db.query(models.AuditLog).filter(models.AuditLog.action=="CB03_ACTION_CONFIRMED",
                    models.AuditLog.resource_id.in_(ids)).all()
        return {"actions":{a.id:{"status":a.status,"receipt":a.params_json.get("_cb03_receipt"),
                "patient":a.params_json["patient_id"]} for a in rows},
                "appointments":[{"id":a.id,"patient":a.patient_id} for a in appts],
                "auditActions":[a.resource_id for a in audits]}
try:
    for n in flags:setattr(settings,n,True)
    with server() as primary, httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45) as left, httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45) as right:
        for c in (left,right):
            login=c.post("/api/auth/login",data={"username":email,"password":password})
            need(login.status_code==200,"LOGIN")
            c.headers["Authorization"]="Bearer "+login.json()["access_token"]
            enroll=c.post("/api/workstation/enroll",json={"accountPassword":password})
            need(enroll.status_code==200 and bool(c.cookies.get("dc_workstation")),"ENROLL")
        day=(datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))+timedelta(days=22)).date()
        while day.weekday()!=0:day+=timedelta(days=1)
        for trial in range(3):
            date=day+timedelta(days=7*trial)
            start=datetime.combine(date,datetime.min.time()).replace(hour=10)
            ids=[]
            for c,name in ((left,"Benali"),(right,"Amrani")):
                r=c.post("/api/bot/guided/prepare-appointment",json={
                    "utterance":f"Prépare un RDV le {date.isoformat()} à 10h pour Mme {name} contrôle","duration_minutes":30})
                need(r.status_code==200,"PREPARE_HTTP")
                j=r.json()
                need(j["status"]=="prepared" and j["executable"] is False,"NONEXECUTABLE")
                ids.append(j["preparation_id"])
            need(len(set(ids))==2,"DISTINCT_PREPARATIONS")
            before=snapshot(ids,start)
            need(set(before["actions"])==set(ids) and not before["appointments"] and not before["auditActions"],"ZERO_BEFORE")
            need(all(x["status"]=="prepared" and x["receipt"] is None for x in before["actions"].values()),"PREPARED_BEFORE")
            need(len({x["patient"] for x in before["actions"].values()})==2,"DISTINCT_PATIENTS")
            gate=threading.Barrier(2,timeout=15)
            mutex=threading.Lock()
            connections=set()
            def align(conn,cursor,statement,params,context,executemany):
                # Align the first real conditional SQL updates on different connections.
                sql=statement.strip().lower()
                if not sql.startswith("update bot_pending_actions") or "expires_at" not in sql:return
                physical=id(conn.connection.driver_connection)
                with mutex:
                    if physical in connections:return
                    connections.add(physical)
                gate.wait()
            sa.event.listen(engine,"before_cursor_execute",align)
            try:
                def confirm(c,a):
                    return c.post("/api/bot/guided/confirm",json={"preparation_id":a,"confirm":True}).status_code
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fs=[pool.submit(confirm,c,a) for c,a in zip((left,right),ids)]
                    codes=[f.result(timeout=60) for f in fs]
            finally:sa.event.remove(engine,"before_cursor_execute",align)
            need(len(connections)==2,"TWO_DB_CONNECTIONS")
            need(sorted(codes)==[200,409],f"CONFIRM_CODES_{codes}")
            winner,loser=ids[codes.index(200)],ids[codes.index(409)]
            after=snapshot(ids,start)
            need(len(after["appointments"])==1 and after["auditActions"]==[winner],"ONE_RDV_ONE_AUDIT")
            w,l=after["actions"][winner],after["actions"][loser]
            need(w["status"]=="executed" and l["status"]=="prepared" and l["receipt"] is None,"WINNER_LOSER")
            need(w["receipt"]=={"appointment_id":after["appointments"][0]["id"],"status":"CREATED"} and w["patient"]==after["appointments"][0]["patient"],"RECEIPT_MATCH")
            for c,a in zip((left,right),ids):
                r=c.get("/api/bot/guided/actions/"+a)
                need(r.status_code==200,"GET_HTTP")
                j=r.json()
                need(j["safe_to_retry_automatically"] is False and j["status"]==("executed" if a==winner else "prepared"),"GET_STATE")
                need(j["result"]==(w["receipt"] if a==winner else None),"GET_RECEIPT")
            need(snapshot(ids,start)==after,"GET_NO_MUTATION")
            report["cases"].append({"trial":trial+1,"codes":codes,"distinctDbConnections":2,
                 "distinctPreparations":2,"distinctPatients":2,"appointments":1,"executedActions":1,
                 "confirmationAudits":1,"loserPreparedWithoutReceipt":True,"readOnlyReconciliations":2})
            print("RACE_PASS",kind,trial+1,codes,flush=True)
    report["verdict"]="GREEN"
finally:
    for n in flags:setattr(settings,n,False)
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags)
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
need(report.get("verdict")=="GREEN" and len(report["cases"])==3,"ALL_TRIALS")
print("CB03_DISTINCT_SLOT_RACE_GREEN",kind,flush=True)
