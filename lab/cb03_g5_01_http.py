"""Synthetic CI-only CB03 distinct-slot competition, no route overrides."""
import os, json, secrets, socket, subprocess, threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="7fabccad0eb5c75313664a1b912374055e66a833"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"lab/cb03_g5_01_http.py",".github/workflows/cb03-g5-01-http.yml",".github/workflows/cb03-g5-01.yml","frontend/cb03-g5-01-mainlayout-lab.html","frontend/scripts/cb03-g5-01.mjs","frontend/src/components/CrownBot/CB03G501MainLayoutLab.tsx","frontend/src/components/CrownBot/CrownBotGuidedConversationG5.tsx","backend/routers/bot_cb03_safe_actions.py","frontend/src/components/Layout/MainLayout.tsx"}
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
def seed_user(db,label,role,owner=None,permissions=None):
    u=models.User(email=f"cb03-{label}@example.test",hashed_password=get_password_hash(password),role=role,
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
    db.commit()
flags=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
       "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED","CROWN_BOT_CB03_CONFIRMATION_ENABLED")
assert all(getattr(settings,n) is False for n in flags)
report={"harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,"checks":[]}
def need(ok,label):
    report["checks"].append({"label":label,"pass":bool(ok)})
    if not ok:raise AssertionError(label)
    print("G501_HTTP_PASS",kind,label,flush=True)
def connect(client,label):
    login=client.post("/api/auth/login",data={"username":f"cb03-{label}@example.test","password":password})
    need(login.status_code==200,"LOGIN_"+label)
    client.headers["Authorization"]="Bearer "+login.json()["access_token"]
    enroll=client.post("/api/workstation/enroll",json={"accountPassword":password})
    if label in ("owner","foreign"):
        need(enroll.status_code==200 and bool(client.cookies.get("dc_workstation")),"ENROLL_"+label)
    else:
        need(enroll.status_code==403 and not client.cookies.get("dc_workstation"),"ENROLL_OWNER_ONLY_"+label)
def counts():
    with database.SessionLocal() as db:
        return (db.query(models.Appointment).count(),db.query(models.BotPendingAction).count(),
            db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED").count())
try:
    for n in flags:setattr(settings,n,True)
    with server() as primary:
        from contextlib import ExitStack
        with ExitStack() as stack:
            clients={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45)) for label in ("owner","secretary","denied","foreign")}
            for label,client in clients.items():connect(client,label)
            for label in ("secretary","denied"):
                clients[label].cookies.set("dc_workstation",clients["owner"].cookies.get("dc_workstation"))
            for label in ("owner","secretary","denied","foreign"):
                r=clients[label].get("/api/bot/guided/practitioners")
                if label=="denied":need(r.status_code==403,"DIRECTORY_DENIED")
                else:
                    expected=foreign_id if label=="foreign" else owner_id
                    need(r.status_code==200 and [x["id"] for x in r.json()]==[expected],"DIRECTORY_TENANT_"+label)
            day=(datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))+timedelta(days=22)).date()
            while day.weekday()!=0:day+=timedelta(days=1)
            def payload(date):return {"utterance":f"Prépare un RDV le {date.isoformat()} à 10h pour Mme Benali contrôle","duration_minutes":30}
            sec=clients["secretary"]; before=counts()
            r=sec.post("/api/bot/guided/prepare-appointment",json=payload(day))
            need(r.status_code==422 and counts()==before,"SECRETARY_NO_PRACTITIONER_FAIL_CLOSED")
            r=sec.post("/api/bot/guided/prepare-appointment",json={**payload(day),"praticien_id":foreign_id})
            need(r.status_code==403 and counts()==before,"FOREIGN_PRACTITIONER_DENIED")
            r=clients["denied"].post("/api/bot/guided/prepare-appointment",json={**payload(day),"praticien_id":owner_id})
            need(r.status_code==403 and counts()==before,"MISSING_PATIENTS_RIGHT_DENIED")
            r=sec.post("/api/bot/guided/prepare-appointment",json={**payload(day),"praticien_id":owner_id})
            need(r.status_code==200,"SECRETARY_EXPLICIT_PRACTITIONER")
            j=r.json();a=j["preparation_id"]
            need(j["status"]=="prepared" and j["executable"] is False and j["summary"]["praticien_id"]==owner_id and j["summary"]["resource_id"] is None,"SERVER_SUMMARY")
            need(counts()==(before[0],before[1]+1,before[2]),"NO_CLINICAL_WRITE_PREPARE")
            r=clients["foreign"].post("/api/bot/guided/confirm",json={"preparation_id":a,"confirm":True})
            need(r.status_code==404,"CROSS_TENANT_CONFIRM_DENIED")
            r=sec.post("/api/bot/guided/confirm",json={"preparation_id":a,"confirm":True})
            need(r.status_code==200 and r.json()["result"]["status"]=="CREATED","SECRETARY_CONFIRM")
            appt=r.json()["result"]["appointment_id"]
            after=counts()
            need(after==(before[0]+1,before[1]+1,before[2]+1),"ONE_APPOINTMENT_ONE_AUDIT")
            r=sec.get("/api/bot/guided/actions/"+a)
            need(r.status_code==200 and r.json()["result"]["appointment_id"]==appt and counts()==after,"READ_ONLY_RECEIPT")
            r=sec.post("/api/bot/guided/prepare-status",json={"selected_appointment_id":appt,"utterance":"Prépare le statut du RDV en salle d'attente"})
            need(r.status_code==200 and r.json()["status"]=="prepared","SECRETARY_STATUS_PREPARE")
            j=r.json();a=j["preparation_id"]
            need(j["summary"]["appointment_id"]==appt and isinstance(j["summary"]["expected_revision"],int),"STATUS_REVISION")
            r=sec.post("/api/bot/guided/confirm",json={"preparation_id":a,"confirm":True})
            need(r.status_code==200 and r.json()["result"]["status"]=="EN_SALLE_ATTENTE","SECRETARY_STATUS_CONFIRM")
            r=sec.get("/api/bot/guided/actions/"+a)
            need(r.status_code==200 and r.json()["result"]["status"]=="EN_SALLE_ATTENTE","STATUS_RECEIPT")
            with database.SessionLocal() as db:
                row=db.get(models.Appointment,appt)
                need(row.status==models.AppointmentStatus.EN_SALLE_ATTENTE and row.clinical_revision>j["summary"]["expected_revision"],"STATUS_PERSISTED_REVISION")
            need(counts()==(after[0],after[1]+1,after[2]+1),"STATUS_ONE_AUDIT_NO_NEW_RDV")
    report["verdict"]="GREEN"
finally:
    for n in flags:setattr(settings,n,False)
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags)
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
