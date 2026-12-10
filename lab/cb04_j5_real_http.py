"""CB04 J5 certification harness derived from exact J3/J4 f6b23f67; preserves historical proof before real four-source checks. Disposable rehearsal only; not a versioned migration."""
import os, json, secrets, socket, subprocess, threading, hashlib, faulthandler
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="f27116c8606514f864cc75967710ce4de36d12bd"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
R3="d0512fa07c079e896918b1291db5375a66e2ea57"
def exact_delta(start, end, expected):
    actual=set(subprocess.check_output(["git","diff","--name-only",start,end],text=True).splitlines())
    assert actual==expected, "CB04_SCOPE_MISMATCH missing="+repr(sorted(expected-actual))+" unexpected="+repr(sorted(actual-expected))
assert subprocess.run(["git","merge-base","--is-ancestor",R3,"HEAD"],check=False).returncode==0
exact_delta(BASE,R3,{"lab/cb04_j3_desktop_http.py",".github/workflows/cb04-j3-desktop-http.yml","frontend/cb04-j3-real-http-lab.html","frontend/src/components/CrownBot/CB04J3RealHttpLab.tsx"})
R5="2d4a6ecb839481f7d48d047d00be0aa52010297a"
assert subprocess.run(["git","merge-base","--is-ancestor",R5,"HEAD"],check=False).returncode==0
exact_delta(R3,R5,{"frontend/src/components/CrownBot/CrownBotDailyBriefingCB04.tsx","frontend/scripts/cb04-j3-browser.mjs",".github/workflows/cb04-j3-native.yml",".github/workflows/cb04-j3-desktop-http.yml","lab/cb04_j3_desktop_http.py","frontend/src/components/CrownBot/CrownBotChat.tsx","frontend/scripts/cb04-j3-native.mjs"})
exact_delta(R5,"606b88f94ba02e7a01cb313154e661f1f39e2307",{"frontend/src/components/CrownBot/cb04Notifications.ts","frontend/scripts/cb04-j4.test.ts","frontend/scripts/cb04-j4-vitest.config.ts",".github/workflows/cb04-j4-contract.yml","frontend/src/components/CrownBot/CrownBotDailyBriefingCB04.tsx","frontend/scripts/cb04-j4-ui.test.tsx",".github/workflows/cb04-j3-native.yml",".github/workflows/cb04-j3-desktop-http.yml","lab/cb04_j3_desktop_http.py","frontend/src/components/CrownBot/cb04BriefingProjection.ts","frontend/scripts/cb04-j4-browser.mjs",".github/workflows/cb04-j4-browser.yml","frontend/scripts/cb04-j3-native.mjs"})
exact_delta("606b88f94ba02e7a01cb313154e661f1f39e2307","e5fd6338f546678bc41d039edc4e3068ce9e97a3",{".github/workflows/cb04-d3-deadline-provenance.yml",".github/workflows/cb04-j2-deadlines-real-http.yml",".github/workflows/cb04-j2b-contract.yml","backend/routers/intelligence_cb04.py","backend/routers/lab_jobs.py","backend/services/bot/daily_lab_deadlines_cb04.py","backend/services/bot/lab_deadline_contract_cb04.py","lab/cb04_d3_deadline_provenance.py","lab/cb04_j2_deadlines_real_http.py","lab/cb04_j3_desktop_http.py","lab/test_cb04_lab_deadline_contract.py"})
exact_delta("e5fd6338f546678bc41d039edc4e3068ce9e97a3","f6b23f67ff40e8d7204d48ea51b76ccb186668d1",{"frontend/src/components/CrownBot/cb04BriefingProjection.ts","frontend/src/components/CrownBot/cb04Notifications.ts","frontend/src/components/CrownBot/CrownBotDailyBriefingCB04.tsx","frontend/scripts/cb04-j4.test.ts","frontend/scripts/cb04-j4-ui.test.tsx","frontend/scripts/cb04-j4-browser.mjs",".github/workflows/cb04-j4-contract.yml",".github/workflows/cb04-j4-browser.yml",".github/workflows/cb04-j3-native.yml",".github/workflows/cb04-j3-desktop-http.yml","lab/cb04_j3_desktop_http.py"})
exact_delta("f6b23f67ff40e8d7204d48ea51b76ccb186668d1","HEAD",{"lab/cb04_j5_real_http.py",".github/workflows/cb04-j5-real-http.yml"})
print("CB04_SCOPE_EXACT PASS",flush=True)
root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
kind=os.environ["DC_DB_KIND"]
target=os.environ["DATABASE_URL"]
assert kind in {"postgresql","sqlcipher"}
if kind=="postgresql":
    u=urlsplit(target)
    assert (u.scheme,u.hostname,u.port,u.username,u.path)==("postgresql","127.0.0.1",5432,"cb04_lab","/cb04_read_lab")
    assert not u.query and not u.fragment
else:
    assert target=="sqlite:///"+str(root/"race.db") and not (root/"race.db").exists()
assert Path(os.environ["MEDIA_ROOT"]).resolve()==root/"rehearsal-media"
import httpx
from fastapi import HTTPException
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
    def start(self, flags_on=True, debts_on=True, lab_on=True, deadlines_on=False):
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
uvicorn.run(app,host="127.0.0.1",port=int(sys.argv[1]),lifespan="off",
            access_log=False,log_level="warning",proxy_headers=False,workers=1)
"""
        env=os.environ.copy()
        env.pop("CROWN_BOT_CB04_READONLY_ENABLED",None)
        env.pop("CROWN_BOT_CB04_DEBTS_READONLY_ENABLED",None)
        env.pop("CROWN_BOT_CB04_LAB_READONLY_ENABLED",None)
        env.pop("CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED",None)
        if deadlines_on:env["CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED"]="1"
        if lab_on:env["CROWN_BOT_CB04_LAB_READONLY_ENABLED"]="1"
        if flags_on:env["CROWN_BOT_CB04_READONLY_ENABLED"]="1"
        if debts_on:env["CROWN_BOT_CB04_DEBTS_READONLY_ENABLED"]="1"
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
        assert c.exec_driver_sql("SELECT current_database()").scalar()=="cb04_read_lab"
        assert bootstrap_empty_postgresql_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
        version=c.exec_driver_sql("SHOW server_version").scalar()
    else:
        assert engine.url.drivername=="sqlite+pysqlcipher"
        version=c.exec_driver_sql("PRAGMA cipher_version").scalar()
        assert version
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
assert_database_at_current_head(engine)
if kind=="sqlcipher":assert (root/"race.db").read_bytes()[:16]!=b"SQLite format 3\x00"
print("CB04_DB_READY",kind,CURRENT_ALEMBIC_HEAD,flush=True)
# Preserve a non-secret RED checkpoint if synthetic fixture preparation fails.
(root/"report.json").write_text(json.dumps({
    "harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
    "database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,
    "checks":[],"verdict":"RED","stage":"fixture_preparation"
},indent=2)+"\n")

password=secrets.token_urlsafe(28)
# Reserved documentation domain accepted by EmailStr. Namespace has loopback only;
# no email delivery or external DNS.
from pydantic import TypeAdapter, EmailStr
for label in ("owner","secretary","denied","foreign"):
    email=f"cb04-{label}@example.com"
    assert TypeAdapter(EmailStr).validate_python(email)==email
def seed_user(db,label,role,owner=None,permissions=None):
    u=models.User(email=f"cb04-{label}@example.com",hashed_password=get_password_hash(password),role=role,
        employer_id=owner,nom_complet="Synthetic "+label,is_active=True,is_licensed=True,
        approval_status=models.ApprovalStatus.APPROVED.value)
    if permissions is not None:u.permissions=permissions
    db.add(u);db.flush();return u.id
with database.SessionLocal() as db:
    assert db.query(models.User).count()==db.query(models.Patient).count()==0
    owner_id=seed_user(db,"owner",models.UserRole.DENTISTE)
    secretary_id=seed_user(db,"secretary",models.UserRole.SECRETAIRE,owner_id,{"agenda":True,"patients":False})
    denied_id=seed_user(db,"denied",models.UserRole.SECRETAIRE,owner_id,{"agenda":False,"patients":True,"accounting":True})
    foreign_id=seed_user(db,"foreign",models.UserRole.DENTISTE)
    day=datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)).date()
    start=datetime.combine(day,datetime.min.time())
    def patient(owner,n,deleted=False):
        row=models.Patient(numero_dossier="CB04-"+n,nom="SYNTHETIC_PRIVATE",prenom=n,sexe="F",
                           date_naissance=datetime(1990,1,1),employer_id=owner,
                           deleted_at=start if deleted else None)
        db.add(row);db.flush();return row.id
    pa=patient(owner_id,"A");pb=patient(foreign_id,"B");pd=patient(owner_id,"DELETED",True)
    st=models.AppointmentStatus
    def ap(owner,p,status,when,deleted=False):
        db.add(models.Appointment(employer_id=owner,patient_id=p,status=status,
            datetime_start=when,patient_name="SYNTHETIC_PRIVATE" if p is None else None,
            motif="SYNTHETIC_PRIVATE",notes="SYNTHETIC_PRIVATE",deleted_at=start if deleted else None))
    ap(owner_id,pa,st.PREVU,start)
    ap(owner_id,pa,st.EN_SALLE_ATTENTE,start+timedelta(hours=10))
    ap(owner_id,pa,st.ANNULE,start+timedelta(hours=11))
    ap(owner_id,None,st.PREVU,start+timedelta(hours=12))
    ap(owner_id,pb,st.PREVU,start+timedelta(hours=13))
    ap(owner_id,pd,st.PREVU,start+timedelta(hours=14))
    ap(owner_id,pa,st.PREVU,start+timedelta(hours=15),True)
    ap(owner_id,pa,st.PREVU,start-timedelta(microseconds=1))
    ap(owner_id,pa,st.PREVU,start+timedelta(days=1))
    ap(foreign_id,pb,st.PREVU,start+timedelta(hours=10))
    ap(foreign_id,pa,st.PREVU,start+timedelta(hours=11))
    # Extra financial fixtures; all values synthetic and independent of the service.
    pu=patient(owner_id,"UNKNOWN");pc=patient(owner_id,"CANCELLED");po=patient(owner_id,"CREDIT")
    ap(owner_id,pu,st.PREVU,start+timedelta(hours=9))
    ap(owner_id,po,st.PREVU,start+timedelta(hours=9))
    ap(owner_id,pc,st.ANNULE,start+timedelta(hours=9))
    def act(p,owner,amount,deleted=False):
        row=models.Acte(patient_id=p,praticien_id=owner,montant=amount,
            type_acte=models.ActeType.SOIN,libelle="SYNTHETIC_PRIVATE",
            deleted_at=start if deleted else None)
        db.add(row);db.flush();return row.id
    aa=act(pa,owner_id,1000);trash=act(pa,owner_id,500,True)
    over=act(po,owner_id,100);ab=act(pb,foreign_id,250)
    act(pc,owner_id,900);ad=act(pd,owner_id,800)
    def pay(p,amount,acte=None,notes=None,installment=None):
        db.add(models.Payment(patient_id=p,amount=amount,acte_id=acte,
            notes=notes,installment_id=installment))
    pay(pa,200,aa);pay(pa,100,trash,"manual")
    pay(pa,50,trash,"Lien Doc ID: 1")
    pay(pa,60,aa,"ANNULÉ — Lien Doc ID: 2")
    pay(pa,70,None,"CORBEILLE — Lien Doc ID: 3")
    pay(po,150,over);pay(pu,20)
    plan=models.InstallmentPlan(patient_id=pa,acte_id=aa,title="SYNTHETIC_PRIVATE",total_amount=25)
    db.add(plan);db.flush()
    installment=models.Installment(plan_id=plan.id,label="SYNTHETIC_PRIVATE",amount=25,due_date=start)
    db.add(installment);db.flush();installment_id=installment.id
    # Canonical new-payment binding: an installment alone, not both targets.
    pay(pa,25,installment=installment_id)
    # Explicit FK-valid synthetic rows in the already attested fresh lab DB.
    def seed_lab(owner,label):
        return db.execute(models.Lab.__table__.insert().values(
            employer_id=owner,name="Synthetic "+label)).inserted_primary_key[0]
    la=seed_lab(owner_id,"A");lb=seed_lab(foreign_id,"B")
    S=models.LabJobStatus
    def job(p,a,l,state,remake=False):
        return db.execute(models.LabJob.__table__.insert().values(
            patient_id=p,act_id=a,lab_id=l,status=state,is_remake=remake,
            deadline=start-timedelta(days=2),type="SYNTHETIC_PRIVATE",
            material="SYNTHETIC_PRIVATE",notes="SYNTHETIC_PRIVATE")).inserted_primary_key[0]
    job(pa,aa,None,S.PRESCRIPTION)
    bad_job=job(pa,aa,la,S.SENT,True)
    job(pa,trash,la,S.IN_PROGRESS)
    job(pa,aa,la,S.TRY_IN,True)
    job(pa,aa,la,S.READY)
    job(pa,aa,la,S.DELIVERED,True)
    job(pd,ad,la,S.SENT,True)
    job(pb,ab,lb,S.READY)
    for owner in (owner_id,foreign_id):
        db.add(models.CabinetConfig(owner_id=owner,nom_cabinet="Synthetic CB04",nom_praticien="Synthetic owner",is_initialized=True))
    db.commit()

flags=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
       "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED","CROWN_BOT_CB03_CONFIRMATION_ENABLED")
assert all(getattr(settings,n) is False for n in flags)
report={"harnessHead":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"database":kind,"version":version,"schemaHead":CURRENT_ALEMBIC_HEAD,"checks":[]}
def checkpoint():
    temp=root/"report.next.json"
    temp.write_text(json.dumps(report,indent=2)+"\n")
    temp.replace(root/"report.json")
def stage(label):
    report["stage"]=label
    checkpoint()
    print("CB04_FUE_STAGE",kind,label,flush=True)
def need(ok,label):
    report["checks"].append({"label":label,"pass":bool(ok)})
    checkpoint()
    if not ok:raise AssertionError(label)
    print("CB04_REAL_PASS",kind,label,flush=True)
def connect(client,label):
    login=client.post("/api/auth/login",data={"username":f"cb04-{label}@example.com","password":password})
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


# Independent readback: complete row hashes of clinical/financial/bot/audit tables.
# No row values, token, credentials or media content leave the lab.
def snapshot():
    with oracle_session() as db:
        conn=db.connection()
        names=sa.inspect(conn).get_table_names()
        selected=[n for n in names if any(k in n.lower() for k in
          ("patient","appointment","acte","payment","accounting","invoice","document","prescription","bot_","audit_log","lab_job","installment","labs"))]
        assert {"patients","appointments","audit_logs","actes","payments","installment_plans","installments","labs","lab_jobs"} <= set(selected)
        out={}
        meta=sa.MetaData()
        for name in sorted(selected):
            table=sa.Table(name,meta,autoload_with=conn)
            rows=sorted(json.dumps(dict(r._mapping),sort_keys=True,default=str,ensure_ascii=False)
                        for r in conn.execute(sa.select(table)))
            out[name]=(len(rows),hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest())
        return out

PATH="/api/intelligence/briefing-cb04"
FIELDS={"date","as_of","source","total_appointments","status_counts"}
def check_payload(r,counts,label):
    need(r.status_code==200,label+"_HTTP")
    p=r.json()
    need(set(p)==FIELDS and p["source"]=="appointments" and p["date"]==day.isoformat()
        and datetime.fromisoformat(p["as_of"]).astimezone(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)).date()==day
        and p["status_counts"]==counts and p["total_appointments"]==sum(counts.values())
        and "SYNTHETIC_PRIVATE" not in r.text and r.headers.get("cache-control")=="no-store",label+"_PAYLOAD")
    return p

DEBTS="/api/intelligence/briefing-cb04-debts"
DEBT_FIELDS={"date","as_of","source","eligible_patients","patients_with_debt",
             "patients_without_billing_basis","total_known_due"}
def check_debts(r,eligible,debtors,unknown,due,label):
    need(r.status_code==200,"DEBT_"+label+"_HTTP")
    p=r.json()
    need(set(p)==DEBT_FIELDS and p["source"]=="active_acts_visible_payments"
        and p["date"]==day.isoformat()
        and datetime.fromisoformat(p["as_of"]).astimezone(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)).date()==day
        and all(type(p[k]) is int for k in ("eligible_patients","patients_with_debt","patients_without_billing_basis"))
        and (p["eligible_patients"],p["patients_with_debt"],p["patients_without_billing_basis"],p["total_known_due"])==(eligible,debtors,unknown,due)
        and "SYNTHETIC_PRIVATE" not in r.text and r.headers.get("cache-control")=="no-store",
        "DEBT_"+label+"_PAYLOAD")

LAB="/api/intelligence/briefing-cb04-lab"
LAB_FIELDS={"date","as_of","source","total_open_jobs","status_counts",
            "unassigned_open_jobs","remake_open_jobs"}
LAB_A={"PRESCRIPTION":1,"SENT":1,"IN_PROGRESS":1,"TRY_IN":1,"READY":1}
def check_lab(r,counts,unassigned,remakes,label):
    need(r.status_code==200,"LAB_"+label+"_HTTP")
    p=r.json()
    need(set(p)==LAB_FIELDS and p["source"]=="lab_jobs"
        and p["date"]==day.isoformat()
        and datetime.fromisoformat(p["as_of"]).astimezone(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)).date()==day
        and all(type(p[k]) is int for k in ("total_open_jobs","unassigned_open_jobs","remake_open_jobs"))
        and all(type(v) is int for v in p["status_counts"].values())
        and (p["total_open_jobs"],p["status_counts"],p["unassigned_open_jobs"],p["remake_open_jobs"])
            ==(sum(counts.values()),counts,unassigned,remakes)
        and "SYNTHETIC_PRIVATE" not in r.text and r.headers.get("cache-control")=="no-store",
        "LAB_"+label+"_PAYLOAD")


from contextlib import ExitStack
from playwright.sync_api import sync_playwright, expect
report["verdict"]="RED"
report["browser"]={"notificationScenarios":[],"scope":"J4 ON; Actual MainLayout and CrownBotChat; genuine login and workstation enrollment via HTTP, browser auth/me, real briefing responses. No full LoginPage or ProtectedRoute; headless Chrome, lifespan off. External requests and unrelated writes blocked, no response mocks.","scenarios":[],"screenshots":[]}
evidence=root/"browser-evidence"
evidence.mkdir()
front="http://127.0.0.1:5173"
expected={"PRÉVU":4,"EN_S_ATTENTE":1,"ANNULÉ":2}
owner_values={
    PATH:{"Rendez-vous (tous statuts)":"7","Prévus":"4","En salle d’attente":"1","Annulés":"2"},
    DEBTS:{"Patients concernés":"3","Patients avec impayé":"1","Sans base de facturation":"1","Solde connu":"675"},
    LAB:{"Travaux ouverts":"5","Prescrits":"1","Envoyés":"1","En cours":"1","Essayage":"1","Prêts":"1","Sans laboratoire affecté":"1","Reprises":"2"},
}
foreign_values={
    PATH:{"Rendez-vous (tous statuts)":"1","Prévus":"1"},
    DEBTS:{"Patients concernés":"1","Patients avec impayé":"1","Sans base de facturation":"0","Solde connu":"250"},
    LAB:{"Travaux ouverts":"1","Prêts":"1","Sans laboratoire affecté":"0","Reprises":"0"},
}
titles={PATH:"Agenda",DEBTS:"Impayés du jour",LAB:"Laboratoire"}
actors={"owner":(owner_id,owner_id,"DENTISTE"),"secretary":(secretary_id,owner_id,"SECRETAIRE"),"denied":(denied_id,owner_id,"SECRETAIRE"),"foreign":(foreign_id,foreign_id,"DENTISTE")}
def shot(page,label):
    file=label+".png"
    page.screenshot(path=str(evidence/file),animations="disabled")
    report["browser"]["screenshots"].append({"file":file,"sha256":hashlib.sha256((evidence/file).read_bytes()).hexdigest()})
def native_response(res):
    # Adapter for the unchanged J2-C exact payload checks, not a simulated response.
    class Actual:
        status_code=res.status
        headers=res.headers
        text=res.text()
        def json(self):return res.json()
    return Actual()
def open_browser(browser,base,clients,label,proof_tag=""):
    actor,tenant,role=actors[label]
    client=clients[label]
    token=client.headers["Authorization"].removeprefix("Bearer ")
    assert token and client.headers["Authorization"].startswith("Bearer ")
    ws_client=clients["foreign" if label=="foreign" else "owner"]
    cookie=next(c for c in ws_client.cookies.jar if c.name=="dc_workstation")
    assert cookie.value and cookie.has_nonstandard_attr("HttpOnly")
    stage(label+"_CONTEXT_START")
    ctx=browser.new_context(viewport={"width":1280,"height":900},service_workers="block",reduced_motion="reduce")
    ctx.set_default_timeout(20000)
    ctx.set_default_navigation_timeout(45000)
    stage(label+"_CONTEXT_READY")
    try:
        stage(label+"_COOKIE_START")
        ctx.add_cookies([{"name":"dc_workstation","value":cookie.value,"url":base,"httpOnly":True,"secure":cookie.secure}])
        assert len([c for c in ctx.cookies(base) if c["name"]=="dc_workstation" and c["httpOnly"]])==1
        ctx.add_init_script("localStorage.setItem('token',"+json.dumps(token)+");")
        calls=[];responses=[];writes=[];errors=[]
        def guard(route):
            req=route.request;u=urlsplit(req.url)
            if f"{u.scheme}://{u.netloc}" not in (base,front):return route.abort()
            if req.method not in ("GET","HEAD","OPTIONS"):
                writes.append((req.method,u.path));return route.abort()
            return route.continue_()
        stage(label+"_ROUTE_GUARD")
        ctx.route("**/*",guard)
        # R2 stack traces proved a deadlock in synchronous WebSocketRoute.close.
        # LAB-only browser CSP denies ws/wss before network access, no Python WS callback.
        # Ordinary HTTP stays real and protected by the origin guard and loopback netns.
        stage(label+"_NEW_PAGE")
        page=ctx.new_page()
        page.on("pageerror",lambda e:errors.append(type(e).__name__))
        def observe(req):
            u=urlsplit(req.url)
            if u.path in titles and req.method!="OPTIONS":
                calls.append((req.method,u.path,u.query,f"{u.scheme}://{u.netloc}"))
        def response(res):
            u=urlsplit(res.url)
            if u.path in titles and res.request.method!="OPTIONS":responses.append(res)
        page.on("request",observe);page.on("response",response)
        stage(label+"_NAVIGATE")
        with page.expect_response(lambda r:urlsplit(r.url).path=="/api/auth/me" and r.request.method=="GET",timeout=45000) as profile:
            page.goto(front+"/cb04-j3-real-http-lab.html?actor="+label,wait_until="load",timeout=60000)
        res=profile.value
        stage(label+"_PROFILE_RESPONSE")
        profile_json=res.json()
        need(res.status==200 and profile_json["id"]==actor and (profile_json.get("employer_id") or actor)==tenant and profile_json["role"]==role,"BROWSER_"+proof_tag+label+"_REAL_PROFILE")
        expect(page.locator("[data-cb04-real-workspace]")).to_have_attribute("data-actor",label,timeout=30000)
        stage(label+"_CSP_WEBSOCKET_PROOF")
        # Explicit negative control: require an actual CSP violation, not just
        # a failed connection. No token, payload or private URI is recorded.
        proof=page.evaluate("""() => new Promise(resolve => {
          const target='ws://127.0.0.1:5173/__cb04_csp_probe__';
          let blocked=false, errored=false, opened=false, finished=false;
          let socket;
          const done=()=>{if(finished)return;finished=true;clearTimeout(timer);
            document.removeEventListener('securitypolicyviolation',violation);
            if(socket && socket.readyState===1)socket.close();
            resolve({blocked,errored,opened});};
          const check=()=>{if(opened||(blocked&&errored))done();};
          const violation=e=>{if(e.effectiveDirective==='connect-src' &&
             e.disposition==='enforce' && e.blockedURI===target){blocked=true;check();}};
          document.addEventListener('securitypolicyviolation',violation);
          const timer=setTimeout(done,3000);
          try{socket=new WebSocket(target);socket.onerror=()=>{errored=true;check();};
            socket.onopen=()=>{opened=true;check();};}
          catch{errored=true;check();}
        })""")
        need(proof=={"blocked":True,"errored":True,"opened":False},"BROWSER_"+proof_tag+label+"_CSP_WEBSOCKET_DENIED")
        stage(label+"_OPEN_CROWN_BOT")
        page.get_by_role("button",name="Ouvrir CrownBot",exact=True).click()
        panel=page.get_by_role("region",name="Briefing du jour",exact=True)
        expect(panel.get_by_role("button",name="Charger le briefing")).to_be_visible(timeout=30000)
        need(not calls and not responses,"BROWSER_"+proof_tag+label+"_NO_IMPLICIT_BRIEFING")
        return ctx,page,panel,calls,responses,writes,errors
    except BaseException:
        report["browser"]["failedStage"]=report.get("stage")
        stage(label+"_ERROR_CONTEXT_CLOSE")
        ctx.close();raise

NOTICE_LABELS={PATH:"Rendez-vous en salle d’attente",DEBTS:"Patients avec impayé",LAB:"Travaux sans laboratoire affecté"}
def notification_region(panel):
    return panel.get_by_role("region",name="Notifications du briefing",exact=True)
def notification_opt(panel):
    return notification_region(panel).get_by_role("checkbox",name="Notifications de cette consultation")
def verify_notifications(panel,responses,label,active,hidden=()):
    region=notification_region(panel)
    if any(r.status==423 for r in responses):
        need(region.count()==0,label+"_J4_LOCK_CLEARS")
        return
    expect(notification_opt(panel)).to_be_checked(checked=active)
    expected_notices={}
    if active:
        for r in responses:
            if r.status!=200:continue
            path=urlsplit(r.url).path
            data=r.json()
            count=data["status_counts"].get("EN_S_ATTENTE",0) if path==PATH else data["patients_with_debt"] if path==DEBTS else data["unassigned_open_jobs"]
            if count>0 and path not in hidden:expected_notices[path]=(count,data["as_of"])
    expect(region.get_by_role("group")).to_have_count(len(expected_notices))
    for path,(count,as_of) in expected_notices.items():
        group=region.get_by_role("group",name=NOTICE_LABELS[path],exact=True)
        expect(group.get_by_text(f"{NOTICE_LABELS[path]} : {count}",exact=True)).to_have_count(1)
        expect(group.locator("time")).to_have_attribute("datetime",as_of)
    need("SYNTHETIC_PRIVATE" not in region.inner_text() and "CB04-" not in region.inner_text(),label+"_J4_PROJECTION")
    report["browser"]["notificationScenarios"].append({"name":label,"count":len(expected_notices),"active":active})
def phase(page,panel,calls,responses,writes,errors,base,label,statuses,values,first=False):
    stage(label+"_ORACLE_BEFORE")
    calls.clear();responses.clear()
    before=snapshot()
    notice_active=False if first else (notification_opt(panel).is_checked() if notification_region(panel).count() else False)
    entry={"name":label,"expectedStatuses":statuses,"status":"RED"}
    report["browser"]["scenarios"].append(entry)
    button=panel.get_by_role("button",name="Charger le briefing" if first else "Actualiser",exact=True)
    stage(label+"_CLICK")
    button.click()
    stage(label+"_WAIT_RESULT")
    if all(code==423 for code in statuses.values()):
        expect(panel.get_by_role("alert")).to_have_text("Session ou poste verrouillé. Aucune donnée affichée.",timeout=30000)
    else:
        expect(panel.get_by_role("status")).to_contain_text("Briefing chargé.",timeout=30000)
    expect(panel.get_by_role("region",name="Résultats du briefing")).to_have_attribute("aria-busy","false")
    need(sorted(calls)==sorted([("GET",p,"",base) for p in titles]),label+"_EXACT_GETS")
    need(len(responses)==3 and {urlsplit(r.url).path:r.status for r in responses}==statuses,label+"_REAL_HTTP")
    stage(label+"_COMPARE_RESPONSES")
    ready=0
    for res in responses:
        p=urlsplit(res.url).path
        if res.status==200:
            actual=native_response(res)
            if p==PATH:check_payload(actual,{"PRÉVU":1} if values is foreign_values else expected,label+"_BROWSER")
            elif p==DEBTS:check_debts(actual,*( (1,1,0,250.0) if values is foreign_values else (3,1,1,675.0)),label+"_BROWSER")
            else:check_lab(actual,*( ({"READY":1},0,0) if values is foreign_values else (LAB_A,1,2)),label+"_BROWSER")
            card=panel.get_by_role("region",name=titles[p],exact=True)
            expect(card.locator("time")).to_have_attribute("datetime",res.json()["as_of"])
            rows=card.locator("dl > div")
            expect(rows).to_have_count(len(values[p]))
            observed={}
            for row in rows.all():
                observed[row.locator("dt").inner_text()]=row.locator("dd").inner_text()
            for k,v in values[p].items():
                if k=="Solde connu":
                    # Accept locale currency formatting, but require exact cents.
                    import re
                    normalized=re.sub(r"[\s\u00a0\u202f]","",observed[k])
                    need(re.fullmatch(v+r"(?:[,.]00)?(?:MAD|DH)",normalized) is not None,label+"_MONEY_FORMAT")
                else:assert observed[k]==v,(label,k)
            ready+=1
        elif res.status in (403,404):
            card=panel.get_by_role("region",name=titles[p],exact=True)
            expect(card.get_by_text("Accès non autorisé." if res.status==403 else "Source désactivée ou indisponible.",exact=True)).to_be_visible()
            expect(card.locator("dl")).to_have_count(0)
        elif res.status==423:
            assert res.json().get("detail")=="WORKSTATION_STATION_LOCKED"
            expect(panel.get_by_role("region",name=titles[p],exact=True)).to_have_count(0)
        else:raise AssertionError("Unexpected status")
    need(panel.locator("dl").count()==ready and panel.locator("[data-cb04-source-grid] time").count()==ready,label+"_UI_PROJECTION")
    verify_notifications(panel,responses,label,notice_active)
    need("SYNTHETIC_PRIVATE" not in panel.inner_text() and "CB04-" not in panel.inner_text(),label+"_NO_PRIVATE_DETAIL")
    need(not [x for x in writes if x[1] in titles],label+"_NO_BRIEFING_WRITE")
    stage(label+"_ORACLE_AFTER")
    need(snapshot()==before,label+"_DB_UNCHANGED")
    need(not errors,label+"_NO_PAGEERROR")
    shot(page,label)
    entry["status"]="GREEN"
    stage(label+"_COMPLETE")
def j4_refresh(page,panel,calls,responses,writes,errors,base,label,statuses,hidden=()):
    before=snapshot()
    calls.clear();responses.clear()
    panel.get_by_role("button",name="Actualiser",exact=True).click()
    expect(panel.get_by_role("region",name="Résultats du briefing")).to_have_attribute("aria-busy","false",timeout=30000)
    expect(panel.get_by_role("status")).to_contain_text("Briefing chargé.",timeout=30000)
    need(sorted(calls)==sorted([("GET",path,"",base) for path in titles]),label+"_J4_EXACT_GETS")
    need(len(responses)==3 and {urlsplit(r.url).path:r.status for r in responses}==statuses,label+"_J4_RESPONSE_MATRIX_HTTP")
    # The same independent fixture oracle as J3 for every extra real response.
    for res in responses:
        if res.status!=200:continue
        path=urlsplit(res.url).path
        actual=native_response(res)
        foreign=label.startswith("foreign")
        if path==PATH:check_payload(actual,{"PRÉVU":1} if foreign else expected,label+"_J4")
        elif path==DEBTS:check_debts(actual,*( (1,1,0,250.0) if foreign else (3,1,1,675.0)),label+"_J4")
        else:check_lab(actual,*( ({"READY":1},0,0) if foreign else (LAB_A,1,2)),label+"_J4")
    verify_notifications(panel,responses,label,True,hidden)
    need(snapshot()==before and not errors and not [x for x in writes if x[1] in titles],label+"_J4_NO_MUTATION")
    shot(page,label)
def enable_j4(page,panel,calls,responses,writes,errors,base,label,statuses):
    before=list(calls)
    opt=notification_opt(panel)
    expect(opt).not_to_be_checked()
    opt.check()
    expect(notification_region(panel).get_by_role("group")).to_have_count(0)
    need(calls==before,label+"_J4_OPT_IN_NO_HTTP")
    j4_refresh(page,panel,calls,responses,writes,errors,base,label+"_j4_enabled",statuses)
def close_panel(page,panel,calls,label):
    before=list(calls)
    panel.get_by_role("button",name="Fermer le briefing",exact=True).click()
    expect(panel.get_by_role("button",name="Charger le briefing",exact=True)).to_be_focused()
    need(panel.locator("dl").count()==0 and panel.locator("time").count()==0 and notification_region(panel).count()==0 and calls==before,label+"_CLOSED_CLEARED")
    shot(page,label+"_closed")

def characterize_lab_deadlines(owner, foreign):
    """Characterization only: real legacy create/list/status routes, synthetic DB.
    GREEN means the observations were obtained, never that legacy dates are safe.
    Run after the existing read-only browser scenarios, with no product change.
    """
    stage("LAB_DEADLINE_CHARACTERIZATION")
    endpoint="/api/lab-jobs/"
    inputs={
        "utc":"2035-01-15T12:00:00Z",
        "same_instant_offset":"2035-01-15T13:00:00+01:00",
        "naive":"2035-01-15T12:00:00",
        "same_wall_different_instant":"2035-01-15T12:00:00+01:00",
        "past":"2000-01-15T12:00:00Z",
    }
    probe={"classification":"HOLD_LEGACY_ORIGIN_UNPROVEN","inputs":inputs,
           "processTimezone":list(time.tzname),"cases":{}}
    report["deadlineProbe"]=probe
    checkpoint()
    with oracle_session() as db:
        connection=db.connection()
        column=next(x for x in sa.inspect(connection).get_columns("lab_jobs") if x["name"]=="deadline")
        probe["columnType"]=str(column["type"])
        probe["columnTimezone"]=getattr(column["type"],"timezone",None)
        if kind=="postgresql":
            probe["databaseSessionTimezone"]=connection.exec_driver_sql("SHOW TIMEZONE").scalar()
    need(probe["columnTimezone"] is False,"DEADLINE_PROBE_COLUMN_NAIVE")
    ids={}
    for label,deadline in inputs.items():
        response=owner.post(endpoint,json={"patient_id":pa,"act_id":aa,"lab_id":la,
            "type":"SYNTHETIC_PRIVATE","material":"SYNTHETIC_PRIVATE","deadline":deadline})
        need(response.status_code==201,"DEADLINE_PROBE_CREATE_"+label)
        body=response.json()
        need(type(body.get("id")) is int and body.get("status")=="PRESCRIPTION",
             "DEADLINE_PROBE_CREATE_CONTRACT_"+label)
        ids[label]=body["id"]
        with oracle_session() as db:
            row=db.get(models.LabJob,ids[label])
            need(row is not None and isinstance(row.deadline,datetime),
                 "DEADLINE_PROBE_DB_READ_"+label)
            probe["cases"][label]={"stored":row.deadline.isoformat(),
                "storedAware":row.deadline.tzinfo is not None and row.deadline.utcoffset() is not None}
        checkpoint()
    need(len(set(ids.values()))==len(inputs),"DEADLINE_PROBE_DISTINCT_ROWS")
    before=snapshot()
    response=owner.get(endpoint)
    need(response.status_code==200,"DEADLINE_PROBE_LIST_HTTP")
    rows={x["id"]:x for x in response.json()}
    for label,identifier in ids.items():
        item=rows.get(identifier,{})
        result=probe["cases"][label]
        result["apiDeadline"]=item.get("deadline")
        result["apiLate"]=item.get("is_late")
        need(result["apiDeadline"]==result["stored"] and type(result["apiLate"]) is bool,
             "DEADLINE_PROBE_API_DB_MATCH_"+label)
    need(probe["cases"]["past"]["apiLate"] is True and
         all(probe["cases"][x]["apiLate"] is False for x in inputs if x!="past"),
         "DEADLINE_PROBE_OBVIOUS_PAST_FUTURE")
    response=foreign.get(endpoint)
    need(response.status_code==200 and not set(ids.values()).intersection(x["id"] for x in response.json()),
         "DEADLINE_PROBE_FOREIGN_ISOLATION")
    need(snapshot()==before,"DEADLINE_PROBE_READS_NO_MUTATION")
    for status in ("READY","DELIVERED"):
        response=owner.patch(endpoint+str(ids["past"]),json={"status":status})
        need(response.status_code==200 and response.json().get("status")==status,
             "DEADLINE_PROBE_STATUS_"+status)
        before=snapshot()
        response=owner.get(endpoint)
        need(response.status_code==200,"DEADLINE_PROBE_STATUS_LIST_"+status)
        past=next((x for x in response.json() if x["id"]==ids["past"]),{})
        need(past.get("status")==status and past.get("is_late") is False,
             "DEADLINE_PROBE_NOT_LATE_"+status)
        need(snapshot()==before,"DEADLINE_PROBE_STATUS_READ_NO_MUTATION_"+status)
    stored={label:case["stored"] for label,case in probe["cases"].items()}
    probe["observations"]={
        "sameInstantSameStored":stored["utc"]==stored["same_instant_offset"],
        "utcAndNaiveIndistinguishable":stored["utc"]==stored["naive"],
        "differentInstantsSameStored":stored["utc"]==stored["same_wall_different_instant"],
        "allOffsetsLost":all(not case["storedAware"] for case in probe["cases"].values()),
    }
    checkpoint()
    print("CB04_DEADLINE_OBSERVATION "+json.dumps(probe,sort_keys=True),flush=True)


def certify_j5(primary,service,clients,base,env):
    """Independent fixture oracle; true four-source HTTP; no intercepted responses."""
    stage("J5_START")
    path="/api/intelligence/briefing-cb04-lab-deadlines"
    owner=clients["owner"]
    service.stop();service.start(deadlines_on=True)
    before=snapshot()
    need(owner.get(path).status_code==503,"J5_MISSING_SCHEMA_REFUSED")
    need(snapshot()==before,"J5_MISSING_SCHEMA_NO_MUTATION")
    service.stop();engine.dispose()
    with engine.begin() as conn:
        count=conn.execute(sa.select(sa.func.count()).select_from(models.LabJob)).scalar_one()
        dt=sa.DateTime().compile(dialect=conn.dialect)
        conn.exec_driver_sql("ALTER TABLE lab_jobs ADD COLUMN deadline_utc_v1 "+str(dt)+" NULL")
        if kind=="postgresql":
            conn.exec_driver_sql("""CREATE FUNCTION cb04_d3_invalidate_deadline() RETURNS trigger
                LANGUAGE plpgsql AS $cb04$ BEGIN
                IF NEW.deadline IS DISTINCT FROM OLD.deadline THEN NEW.deadline_utc_v1 := NULL; END IF;
                RETURN NEW; END; $cb04$""")
            conn.exec_driver_sql("""CREATE TRIGGER cb04_d3_invalidate_deadline
                BEFORE UPDATE OF deadline ON lab_jobs FOR EACH ROW
                EXECUTE FUNCTION cb04_d3_invalidate_deadline()""")
        else:
            conn.exec_driver_sql("""CREATE TRIGGER cb04_d3_invalidate_deadline
                AFTER UPDATE OF deadline ON lab_jobs WHEN NEW.deadline IS NOT OLD.deadline
                BEGIN UPDATE lab_jobs SET deadline_utc_v1=NULL WHERE id=NEW.id; END""")
        need(conn.exec_driver_sql("SELECT COUNT(*) FROM lab_jobs WHERE deadline_utc_v1 IS NULL").scalar_one()==count,"J5_LEGACY_NO_BACKFILL")
    engine.dispose();service.start(deadlines_on=True)
    zone=ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE)
    now=datetime.now(zone)
    tomorrow=datetime.combine(now.date()+timedelta(days=1),datetime.min.time(),tzinfo=zone)
    assert now.date()==day and tomorrow-now>timedelta(minutes=5),"Fixture too close to local midnight"
    due=now+(tomorrow-now)/2
    initial={"overdue":0,"due_today":0,"upcoming":0,"unverified":8,"not_applicable":1}
    expected_deadlines=dict(initial,overdue=1,due_today=1,upcoming=1)
    def oracle(client,counts,label):
        r=client.get(path)
        need(r.status_code==200 and r.json()["deadline_counts"]==counts and r.json()["total_open_jobs"]==sum(counts.values()),label)
    oracle(owner,initial,"J5_LEGACY_COUNTS")
    ids=[]
    for tag,stamp in (("overdue",now-timedelta(days=2)),("today",due),("future",tomorrow+timedelta(days=2))):
        r=owner.post("/api/lab-jobs/",json={"patient_id":pa,"act_id":aa,"lab_id":la,
            "type":"SYNTHETIC_PRIVATE","material":"SYNTHETIC_PRIVATE","deadline":stamp.isoformat()})
        need(r.status_code==201,"J5_CREATE_"+tag)
        ids.append(r.json()["id"])
    with oracle_session() as db:
        rows=db.execute(sa.text("SELECT id, deadline, deadline_utc_v1 FROM lab_jobs WHERE id IN (:a,:b,:c)"),dict(zip(("a","b","c"),ids))).all()
        need(len(rows)==3 and all(str(r[1])==str(r[2]) and r[2] is not None for r in rows),"J5_DB_PROVENANCE")
    oracle(owner,expected_deadlines,"J5_INDEPENDENT_COUNTS")
    foreign_counts={"overdue":0,"due_today":0,"upcoming":0,"unverified":0,"not_applicable":1}
    oracle(clients["foreign"],foreign_counts,"J5_FOREIGN_COUNTS")
    need(primary.get(path).status_code==401,"J5_ANONYMOUS_REFUSED")
    titles[path]="Échéances laboratoire"
    env=dict(env,VITE_CROWN_BOT_CB04_LAB_DEADLINES_ENABLED="true")
    vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173","--strictPort"],cwd="frontend",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    report["j5"]={"schema":"disposable additive DDL only; versioned migration pending","scenarios":[],"scope":"MainLayout/CrownBotChat, real login/enrollment HTTP, browser auth/me, four actual GETs; no full LoginPage/ProtectedRoute or native zoom with deadline flag"}
    labels={"overdue":"En retard (vérifiées)","due_today":"Aujourd’hui (vérifiées)","upcoming":"À venir (vérifiées)","unverified":"Échéances non vérifiées","not_applicable":"Prêts — hors retard"}
    notice_over="Travaux labo en retard vérifié";notice_today="Travaux labo à échéance aujourd’hui"
    try:
        with httpx.Client(trust_env=False,timeout=2) as readiness:
            for _ in range(120):
                try:
                    if readiness.get(front+"/cb04-j3-real-http-lab.html").status_code==200:break
                except httpx.HTTPError:pass
                assert vite.poll() is None
                time.sleep(.3)
            else:raise AssertionError("J5 Vite not ready")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["DC_CHROME"],headless=True,timeout=30000,args=["--disable-background-networking","--disable-sync","--disable-quic","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            try:
                for actor in ("owner","foreign","secretary","denied"):
                    ctx,page,panel,calls,responses,writes,errors=open_browser(browser,base,clients,actor,"J5_")
                    try:
                        def refresh(tag,statuses,counts=None,first=False,active=False,hidden=False):
                            name="J5_"+actor+"_"+tag
                            before=snapshot();calls.clear();responses.clear()
                            panel.get_by_role("button",name="Charger le briefing" if first else "Actualiser",exact=True).click()
                            if all(v==423 for v in statuses.values()):
                                expect(panel.get_by_role("alert")).to_have_text("Session ou poste verrouillé. Aucune donnée affichée.",timeout=30000)
                            else:
                                expect(panel.get_by_role("status")).to_contain_text("Briefing chargé.",timeout=30000)
                            expect(panel.get_by_role("region",name="Résultats du briefing")).to_have_attribute("aria-busy","false")
                            need(sorted(calls)==sorted([("GET",x,"",base) for x in titles]),name+"_FOUR_GETS")
                            need(len(responses)==4 and {urlsplit(r.url).path:r.status for r in responses}==statuses,name+"_REAL_HTTP")
                            if all(v==423 for v in statuses.values()):
                                need(panel.locator("dl").count()==0 and notification_region(panel).count()==0,name+"_LOCK_CLEARS")
                            else:
                                card=panel.get_by_role("region",name=titles[path],exact=True)
                                region=notification_region(panel)
                                if counts is not None:
                                    r=next(r for r in responses if urlsplit(r.url).path==path);d=r.json()
                                    need(set(d)=={"date","as_of","source","total_open_jobs","deadline_counts"} and d["source"]=="lab_deadlines_verified_v1" and d["deadline_counts"]==counts and d["total_open_jobs"]==sum(counts.values()) and r.headers.get("cache-control")=="no-store",name+"_DEADLINE_ORACLE")
                                    expect(card.locator("time")).to_have_attribute("datetime",d["as_of"])
                                    expect(card.locator("dl > div")).to_have_count(5)
                                    for row in card.locator("dl > div").all():
                                        label=row.locator("dt").inner_text()
                                        expect(row.locator("dd")).to_have_text(str(counts[next(k for k,v in labels.items() if v==label)]))
                                    if active and counts["due_today"]:
                                        group=region.get_by_role("group",name=notice_today,exact=True)
                                        expect(group.get_by_text(notice_today+" : 1",exact=True)).to_be_visible()
                                        expect(group.locator("time")).to_have_attribute("datetime",d["as_of"])
                                    else:expect(region.get_by_role("group",name=notice_today,exact=True)).to_have_count(0)
                                    if active and counts["overdue"] and not hidden:
                                        expect(region.get_by_role("group",name=notice_over,exact=True).get_by_text(notice_over+" : 1",exact=True)).to_be_visible()
                                    else:expect(region.get_by_role("group",name=notice_over,exact=True)).to_have_count(0)
                                else:
                                    expect(card.locator("dl")).to_have_count(0)
                                    expect(card.get_by_text("Accès non autorisé." if statuses[path]==403 else "Source désactivée ou indisponible.",exact=True)).to_be_visible()
                                    expect(region.get_by_role("group",name=notice_today,exact=True)).to_have_count(0)
                                    expect(region.get_by_role("group",name=notice_over,exact=True)).to_have_count(0)
                                need("Échéances non vérifiées" not in region.inner_text(),name+"_NO_UNKNOWN_ALERT")
                            need("SYNTHETIC_PRIVATE" not in panel.inner_text() and "CB04-" not in panel.inner_text(),name+"_NO_PRIVATE_DETAIL")
                            need(snapshot()==before and not errors and not [x for x in writes if x[1] in titles],name+"_NO_MUTATION")
                            shot(page,name);report["j5"]["scenarios"].append(name)
                        statuses={p:200 for p in titles} if actor in ("owner","foreign") else {p:(200 if actor=="secretary" and p==PATH else 403) for p in titles}
                        counts=expected_deadlines if actor=="owner" else foreign_counts if actor=="foreign" else None
                        refresh("load",statuses,counts,first=True)
                        before=list(calls);notification_opt(panel).check()
                        expect(notification_region(panel).get_by_role("group")).to_have_count(0)
                        need(calls==before,"J5_"+actor+"_OPT_IN_NO_HTTP")
                        refresh("opt_in",statuses,counts,active=True)
                        if actor=="owner":
                            region=notification_region(panel)
                            expect(region.get_by_role("group")).to_have_count(5)
                            today=region.get_by_role("group",name=notice_today,exact=True)
                            overdue=region.get_by_role("group",name=notice_over,exact=True)
                            before=list(calls);db_before=snapshot()
                            today.get_by_role("button",name="Marquer vu : "+notice_today,exact=True).click()
                            overdue.get_by_role("button",name="Masquer : "+notice_over,exact=True).click()
                            expect(notification_opt(panel)).to_be_focused()
                            need(calls==before and snapshot()==db_before,"J5_MARKERS_NO_WRITE")
                            refresh("dedup",statuses,counts,active=True,hidden=True)
                            expect(today.get_by_role("button",name="Marquer vu : "+notice_today,exact=True)).to_have_attribute("aria-pressed","true")
                            for width,height in ((1280,900),(430,844),(390,844),(768,768)):
                                page.set_viewport_size({"width":width,"height":height})
                                need(region.evaluate("""e=>e.scrollWidth<=e.clientWidth+1&&[...e.querySelectorAll('[role=group]')].every(x=>x.scrollWidth<=x.clientWidth+1)&&[...e.querySelectorAll('button')].every(x=>{const r=x.getBoundingClientRect();return r.width>=44&&r.height>=44})"""),"J5_GEOMETRY_"+str(width))
                                shot(page,"J5_VIEW_"+str(width))
                            service.stop();service.start()
                            refresh("flag_off",dict(statuses,**{path:404}),active=True)
                            service.stop();service.start(deadlines_on=True)
                        if actor=="secretary":
                            with oracle_session() as db:
                                original=dict(db.get(models.User,secretary_id).permissions)
                                db.get(models.User,secretary_id).permissions={"agenda":True,"patients":True,"accounting":True};db.commit()
                            try:
                                refresh("granted",{p:200 for p in titles},expected_deadlines,active=True)
                                with oracle_session() as db:
                                    ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
                                    previous=ws.default_experience;ws.default_experience="station";ws.mode_revision+=1;db.commit()
                                try:refresh("locked",{p:423 for p in titles})
                                finally:
                                    with oracle_session() as db:
                                        ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
                                        ws.default_experience=previous;ws.mode_revision+=1;db.commit()
                                refresh("restored",{p:200 for p in titles},expected_deadlines)
                            finally:
                                with oracle_session() as db:
                                    db.get(models.User,secretary_id).permissions=original;db.commit()
                            refresh("revoked",statuses)
                        close_panel(page,panel,calls,"J5_"+actor)
                    finally:ctx.close()
            finally:browser.close()
    finally:
        titles.pop(path,None)
        vite.terminate()
        try:vite.wait(timeout=10)
        except subprocess.TimeoutExpired:vite.kill();vite.wait(timeout=10)
        report["j5"]["viteStopped"]=vite.poll() is not None
        with socket.socket() as probe:
            probe.settimeout(1)
            report["j5"]["viteListenerStopped"]=probe.connect_ex(("127.0.0.1",5173))!=0
    need(report["j5"]["viteStopped"],"J5_VITE_STOPPED")
    need(report["j5"]["viteListenerStopped"],"J5_VITE_LISTENER_STOPPED")
    report["j5"]["verdict"]="GREEN"
    checkpoint()

faulthandler.enable()
faulthandler.dump_traceback_later(90,repeat=True)
stage("SERVER_START")
try:
    with server() as (primary,service), ExitStack() as stack:
        base=str(primary.base_url).rstrip("/")
        clients={label:stack.enter_context(httpx.Client(base_url=base,trust_env=False,timeout=45)) for label in actors}
        for label,client in clients.items():connect(client,label)
        for label in ("secretary","denied"):
            clients[label].cookies.set("dc_workstation",clients["owner"].cookies.get("dc_workstation"))
        env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","XDG_CONFIG_HOME","XDG_RUNTIME_DIR","XDG_DATA_HOME") if k in os.environ}
        env.update(VITE_API_URL=base,VITE_CB04_J3_REAL_HTTP_LAB="true",
            VITE_CB04_J3_REAL_ACTORS=json.dumps(actors,separators=(",",":")),
            VITE_CROWN_BOT_CB04_READONLY_ENABLED="true",VITE_CROWN_BOT_CB04_NOTIFICATIONS_ENABLED="true",VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED="true",
            VITE_CROWN_BOT_ASSOCIATE_SIDECAR_ENABLED="true",VITE_CROWN_BOT_GUIDED_NLU_ENABLED="true",
            VITE_CROWN_BOT_CB03_G3_ENABLED="true",VITE_CROWN_BOT_CB03_CHAT_ENABLED="true",
            VITE_CROWN_BOT_CB03_DOCUMENT_HANDOFF_ENABLED="false",VITE_CB03_G4_NATIVE_A11Y_LAB="true",VITE_ENABLE_HTTPS="false")
        stage("VITE_START")
        vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173","--strictPort"],cwd="frontend",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False,timeout=2) as readiness:
                for _ in range(120):
                    try:
                        if readiness.get(front+"/cb04-j3-real-http-lab.html").status_code==200:break
                    except httpx.HTTPError:pass
                    assert vite.poll() is None,"Vite exited"
                    time.sleep(.3)
                else:raise AssertionError("Vite not ready")
            stage("VITE_READY_PLAYWRIGHT_START")
            with sync_playwright() as pw:
                stage("CHROMIUM_LAUNCH")
                browser=pw.chromium.launch(executable_path=os.environ["DC_CHROME"],headless=True,timeout=30000,args=["--disable-background-networking","--disable-sync","--disable-quic","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                stage("CHROMIUM_READY")
                try:
                    all_ok={p:200 for p in titles}
                    for label,statuses,values in (
                        ("owner",all_ok,owner_values),
                        ("foreign",all_ok,foreign_values),
                        ("denied",{p:403 for p in titles},owner_values),
                        ("secretary",{PATH:200,DEBTS:403,LAB:403},owner_values)):
                        ctx,page,panel,calls,responses,writes,errors=open_browser(browser,base,clients,label)
                        try:
                            phase(page,panel,calls,responses,writes,errors,base,label,statuses,values,True)
                            enable_j4(page,panel,calls,responses,writes,errors,base,label,statuses)
                            if label=="owner":
                                reg=notification_region(panel)
                                wait=reg.get_by_role("group",name=NOTICE_LABELS[PATH],exact=True)
                                debt=reg.get_by_role("group",name=NOTICE_LABELS[DEBTS],exact=True)
                                before=list(calls);mark_before=snapshot()
                                wait.get_by_role("button",name="Marquer vu : "+NOTICE_LABELS[PATH],exact=True).click()
                                debt.get_by_role("button",name="Masquer : "+NOTICE_LABELS[DEBTS],exact=True).click()
                                expect(notification_opt(panel)).to_be_focused()
                                need(calls==before and snapshot()==mark_before,"owner_J4_MARKERS_NO_WRITE")
                                j4_refresh(page,panel,calls,responses,writes,errors,base,"owner_j4_markers",statuses,(DEBTS,))
                                expect(wait.get_by_role("button",name="Marquer vu : "+NOTICE_LABELS[PATH],exact=True)).to_have_attribute("aria-pressed","true")
                            if label=="secretary":
                                with oracle_session() as db:
                                    original=dict(db.get(models.User,secretary_id).permissions)
                                    db.get(models.User,secretary_id).permissions={"agenda":True,"patients":True,"accounting":True};db.commit()
                                try:
                                    phase(page,panel,calls,responses,writes,errors,base,"secretary_granted",all_ok,owner_values)
                                    with oracle_session() as db:
                                        ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
                                        previous=ws.default_experience
                                        ws.default_experience="station";ws.mode_revision+=1;db.commit()
                                    try:
                                        phase(page,panel,calls,responses,writes,errors,base,"station_locked",{p:423 for p in titles},owner_values)
                                    finally:
                                        with oracle_session() as db:
                                            ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
                                            ws.default_experience=previous;ws.mode_revision+=1;db.commit()
                                    phase(page,panel,calls,responses,writes,errors,base,"station_restored",all_ok,owner_values)
                                    enable_j4(page,panel,calls,responses,writes,errors,base,"station_restored",all_ok)
                                    service.stop();service.start(flags_on=True,debts_on=False,lab_on=True)
                                    phase(page,panel,calls,responses,writes,errors,base,"finance_flag_off",{PATH:200,DEBTS:404,LAB:200},owner_values)
                                    service.stop();service.start()
                                    phase(page,panel,calls,responses,writes,errors,base,"server_restart",all_ok,owner_values)
                                finally:
                                    with oracle_session() as db:
                                        db.get(models.User,secretary_id).permissions=original;db.commit()
                                phase(page,panel,calls,responses,writes,errors,base,"secretary_revoked",{PATH:200,DEBTS:403,LAB:403},owner_values)
                            close_panel(page,panel,calls,label)
                        finally:
                            stage(label+"_CONTEXT_CLOSE")
                            ctx.close()
                finally:
                    stage("BROWSER_CLOSE")
                    browser.close()
            need(len(report["browser"]["scenarios"])==10 and all(s["status"]=="GREEN" for s in report["browser"]["scenarios"]),"BROWSER_ALL_TEN_SCENARIOS")
        finally:
            vite.terminate()
            try:vite.wait(timeout=10)
            except subprocess.TimeoutExpired:vite.kill();vite.wait(timeout=10)
            report["viteStopped"]=vite.poll() is not None
        assert len(report["checks"])==204,"Historical browser proof count changed before deadline probe"
        report["preDeadlineProbeChecks"]=len(report["checks"])
        characterize_lab_deadlines(clients["owner"],clients["foreign"])
        certify_j5(primary,service,clients,base,env)
    need(report.get("apiStopped") is True and report.get("viteStopped") is True,"API_AND_VITE_STOPPED")
    from collections import Counter
    duplicate_labels={label:n for label,n in Counter(c["label"] for c in report["checks"]).items() if n>1}
    assert not duplicate_labels, "Duplicate control labels: "+repr(duplicate_labels)
    assert len({c["label"] for c in report["checks"]})==len(report["checks"])
    report["verdict"]="GREEN"
    stage("COMPLETE")
finally:
    faulthandler.cancel_dump_traceback_later()
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags) and all(n not in os.environ for n in ("CROWN_BOT_CB04_READONLY_ENABLED","CROWN_BOT_CB04_DEBTS_READONLY_ENABLED","CROWN_BOT_CB04_LAB_READONLY_ENABLED","CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED"))
    checkpoint()
