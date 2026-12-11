"""LOGIN-01: real full desktop App, actual browser login/enrollment/logout, no session injection. Disposable lab only."""
import os, json, secrets, socket, subprocess, threading, hashlib, faulthandler
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="f27116c8606514f864cc75967710ce4de36d12bd"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
from lab.cb04_ux_network_probe import assert_isolated_network, set_browser_network_state
assert_isolated_network()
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
exact_delta("f6b23f67ff40e8d7204d48ea51b76ccb186668d1","5520cff064f64e1cb7b46eb777eb1b44c2de8c14",{"lab/cb04_j5_real_http.py",".github/workflows/cb04-j5-real-http.yml"})
exact_delta("5520cff064f64e1cb7b46eb777eb1b44c2de8c14","8c943c0502b497df56348387bf455e6a96fb118f",{"lab/cb04_schema_versioned.py","lab/cb04_schema_versions/cb04_deadline_v1_lab.py",".github/workflows/cb04-schema-versioned.yml"})
exact_delta("8c943c0502b497df56348387bf455e6a96fb118f","6a7c0ff41597ab05e01e41d7acc81af0260f6705",{"lab/cb04_login01_real.py",".github/workflows/cb04-login01-real.yml"})
exact_delta("6a7c0ff41597ab05e01e41d7acc81af0260f6705","8bdf514c149d6a66c3fedfd0167fdf1176ce40f3",{"lab/cb04_login01_real.py",".github/workflows/cb04-login01-real.yml","frontend/src/components/Header.tsx"})
exact_delta("8bdf514c149d6a66c3fedfd0167fdf1176ce40f3","28b8c5e50b837b2a7381e99000fcb02ec07b3cd7",{"frontend/src/components/mobile/OfflineQueueViewer.tsx","frontend/src/components/Header.tsx","frontend/src/components/CrownBot/CrownBotDailyBriefingCB04.tsx","lab/cb04_login01_real.py",".github/workflows/cb04-login01-real.yml"})
exact_delta("28b8c5e50b837b2a7381e99000fcb02ec07b3cd7","6eb69407cbf7e24e92264db726fb93df63cc197d",{"lab/cb04_login01_real.py",".github/workflows/cb04-login01-real.yml",".github/workflows/cb04-j3-desktop-http.yml",".github/workflows/cb04-j4-contract.yml",".github/workflows/cb04-j3-native.yml","lab/cb04_j3_desktop_http.py"})
exact_delta("6eb69407cbf7e24e92264db726fb93df63cc197d","fa7ef2d0d0082f426117c5243dca3a29cb8c5faf",{"lab/cb04_login01_real.py",".github/workflows/cb04-login01-real.yml","lab/cb04_ux_network_probe.py"})
# Integration-only qualification: exact combined source and exact qualification delta.
assert subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()=="134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52"
assert subprocess.check_output(["git","rev-parse","134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52^{tree}"],text=True).strip()=="2c4d09ca9cc67f719404c875877b9fbbca82f5f6"
assert subprocess.check_output(["git","rev-parse","134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52^1"],text=True).strip()=="25bd0aec27309227724b48dc8ceca1fc6ba33997"
assert subprocess.check_output(["git","rev-parse","134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52^2"],text=True).strip()=="caaf0ccfc5511d2458c0437f966e8b78e629f6a8"
exact_delta("134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52","HEAD",{".github/workflows/cb04-int-cb04-login01-real.yml",".github/workflows/cb04-int-cb04-j3-native.yml",".github/workflows/cb04-int-cb04-j3-desktop-http.yml",".github/workflows/cb04-int-cb04-j4-contract.yml",".github/workflows/cb04-int-cb04-j2a-http-contract.yml",".github/workflows/cb04-int-cb04-j2a-aggregate-contract.yml",".github/workflows/cb04-int-r33-postmerge.yml",".github/workflows/cb04-int-j501.yml","lab/cb04_j3_desktop_http.py","lab/cb04_login01_real.py"})
assert subprocess.check_output(["git","diff","--name-status","--no-renames","134f44a55b63a06dcdaf11b1a7f5a5e5aa870a52","HEAD"],text=True).splitlines()==["A\t.github/workflows/cb04-int-cb04-j2a-aggregate-contract.yml","A\t.github/workflows/cb04-int-cb04-j2a-http-contract.yml","A\t.github/workflows/cb04-int-cb04-j3-desktop-http.yml","A\t.github/workflows/cb04-int-cb04-j3-native.yml","A\t.github/workflows/cb04-int-cb04-j4-contract.yml","A\t.github/workflows/cb04-int-cb04-login01-real.yml","A\t.github/workflows/cb04-int-j501.yml","A\t.github/workflows/cb04-int-r33-postmerge.yml","M\tlab/cb04_j3_desktop_http.py","M\tlab/cb04_login01_real.py"]
exact_delta("fa7ef2d0d0082f426117c5243dca3a29cb8c5faf","192f08cbdaf7e470fc115a5f10a2191c5a2d77ca",{"frontend/src/components/mobile/OfflineQueueViewer.tsx","lab/cb04_login01_real.py","lab/cb04_j3_desktop_http.py",".github/workflows/cb04-login01-real.yml",".github/workflows/cb04-j3-desktop-http.yml",".github/workflows/cb04-j4-contract.yml",".github/workflows/cb04-j3-native.yml"})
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
# Reserved documentation domain accepted by EmailStr. Namespace has no external network route;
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
    # Two distinct legitimate product branches: a new cabinet may register its
    # very first workstation automatically; an existing cabinet requires
    # explicit enrollment. Seed only a synthetic historical foreign station
    # row; no credential for this row is retained or injected into a browser.
    db.add(models.WorkstationMode(
        employer_id=foreign_id,token_hash=hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
        default_experience=None,mode_revision=0,last_seen_at=datetime.utcnow(),
        updated_by_user_id=foreign_id))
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
    print("CB04_LOGIN_PASS",kind,label,flush=True)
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
report["browser"]={"scope":"Actual main.tsx/App.tsx, LoginPage, ProtectedRoute, WorkstationModeGate, Hub and Header; first station auto-registration and existing-cabinet re-enrollment; real HTTP; no cookie/token/storage injection; no response mocks; headless lab, lifespan off; deadline DDL lab only","scenarios":[],"screenshots":[]}
evidence=root/"browser-evidence"
evidence.mkdir()
front="http://127.0.0.1:5173"
PATHS=(PATH,DEBTS,LAB,"/api/intelligence/briefing-cb04-lab-deadlines")
DEAD=PATHS[3]
titles={PATH:"Agenda",DEBTS:"Impayés du jour",LAB:"Laboratoire",DEAD:"Échéances laboratoire"}
actors={"owner":(owner_id,owner_id,"DENTISTE"),"secretary":(secretary_id,owner_id,"SECRETAIRE"),"denied":(denied_id,owner_id,"SECRETAIRE"),"foreign":(foreign_id,foreign_id,"DENTISTE")}
def shot(page,label):
    file=label+".png"
    page.screenshot(path=str(evidence/file),animations="disabled")
    report["browser"]["screenshots"].append({"file":file,"sha256":hashlib.sha256((evidence/file).read_bytes()).hexdigest()})
    checkpoint()

# Install the already qualified candidate's exact DDL in the disposable neo33
# snapshot, without stamping or modifying the canonical runtime graph. This
# isolates login proof from the unresolved shared migration integration.
# Use the J5 exact temporary DDL instead of pretending a versioned upgrade here.
with engine.begin() as conn:
    count=conn.exec_driver_sql("SELECT COUNT(*) FROM lab_jobs").scalar_one()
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
    need(conn.exec_driver_sql("SELECT COUNT(*) FROM lab_jobs WHERE deadline_utc_v1 IS NULL").scalar_one()==count,"LOGIN_LEGACY_NO_BACKFILL")
assert_database_at_current_head(engine)

def auth_cookies(ctx,base):
    return {c["name"]:c for c in ctx.cookies(base)}
def observe_context(browser,base):
    ctx=browser.new_context(viewport={"width":1280,"height":900},service_workers="block",reduced_motion="reduce")
    ctx.set_default_timeout(30000)
    ctx.set_default_navigation_timeout(90000)
    assert not ctx.cookies()
    # Requests are forwarded unchanged. No fulfill, no mocked bodies/statuses,
    # no injected browser state. Only lifecycle POSTs permitted by the harness.
    allowed={"/api/auth/login","/api/auth/logout","/api/auth/refresh","/api/workstation/enroll"}
    blocked=[];calls=[];responses=[];errors=[];lifecycle=[]
    def guard(route):
        req=route.request;u=urlsplit(req.url)
        if f"{u.scheme}://{u.netloc}" not in (base,front):
            return route.abort()
        if req.method not in ("GET","HEAD","OPTIONS") and not (req.method=="POST" and u.path in allowed and f"{u.scheme}://{u.netloc}"==base):
            blocked.append((req.method,u.path))
            return route.abort()
        return route.continue_()
    ctx.route("**/*",guard)
    page=ctx.new_page()
    page.on("pageerror",lambda e:errors.append(type(e).__name__))
    def req_observer(req):
        u=urlsplit(req.url)
        if u.path in PATHS and req.method!="OPTIONS":
            calls.append((req.method,u.path,u.query,f"{u.scheme}://{u.netloc}"))
    def res_observer(res):
        u=urlsplit(res.url)
        if u.path in PATHS and res.request.method!="OPTIONS":responses.append(res)
        if u.path in allowed and res.request.method=="POST":lifecycle.append((u.path,res.status))
    page.on("request",req_observer);page.on("response",res_observer)
    return ctx,page,calls,responses,blocked,errors,lifecycle

def wait_login(page):
    expect(page).to_have_url(re.compile(r"^http://127[.]0[.]0[.]1:5173/login(?:[?].*)?$"),timeout=90000)
    expect(page.locator('form input[type="email"]')).to_be_visible(timeout=90000)
def fill_password(field,secret):
    # Playwright's failure call log can echo a synthetic ephemeral password.
    # Keep exception type and stage, not input values, in CI diagnostics.
    try:
        field.fill(secret)
    except Exception as exc:
        raise AssertionError("PASSWORD_FILL_FAILED_"+type(exc).__name__) from None

def submit(page,label,secret):
    page.locator('form input[type="email"]').fill("cb04-"+label+"@example.com")
    fill_password(page.locator('form input[type="password"]'),secret)
    with page.expect_response(lambda r:urlsplit(r.url).path=="/api/auth/login" and r.request.method=="POST",timeout=60000) as event:
        page.locator('form button[type="submit"]').click()
    return event.value
def verify_profile(page,label,base,tag="PROFILE"):
    # Browser session, not a separate HTTP client: same origin cookies set by
    # actual login; read-only independent profile oracle, no token extraction.
    p=page.evaluate("""async base=>{const r=await fetch(base+'/api/auth/me',{credentials:'include',cache:'no-store'});const p=await r.json();return {status:r.status,id:p.id,tenant:p.employer_id??p.id,role:p.role}}""",base)
    aid,tenant,role=actors[label]
    need(p=={"status":200,"id":aid,"tenant":tenant,"role":role},"LOGIN_"+label+"_"+tag)
def workstation_count(tenant):
    with oracle_session() as db:
        return db.query(models.WorkstationMode).filter_by(employer_id=tenant,revoked_at=None).count()

def login(ctx,page,label,base,calls,enroll=False):
    stage("LOGIN_"+label+"_FORM")
    wait_login(page)
    need(page.evaluate("()=>!localStorage.getItem('token')&&!localStorage.getItem('refresh_token')"),"LOGIN_"+label+"_NO_PRESEEDED_TOKEN")
    need(not calls,"LOGIN_"+label+"_NO_PREAUTH_BRIEFING")
    tenant=actors[label][1]
    prior=workstation_count(tenant)
    need(prior==(0 if label=="owner" else 1),"LOGIN_"+label+"_EXPECTED_STATION_HISTORY")
    if label in ("owner","foreign"):
        need("dc_workstation" not in auth_cookies(ctx,base),"LOGIN_"+label+"_FRESH_BROWSER")
    response=submit(page,label,password)
    need(response.status==200,"LOGIN_"+label+"_HTTP_200")
    if enroll:
        expect(page).to_have_url(re.compile(r"^http://127[.]0[.]0[.]1:5173/hub[?]enroll=1$"),timeout=90000)
        section=page.locator("[data-workstation-enrollment]")
        expect(section).to_be_visible(timeout=90000)
        expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_have_count(0)
        need(not calls,"LOGIN_"+label+"_UNENROLLED_NO_BRIEFING")
        recovery=section.locator("details").filter(has=page.get_by_text("Récupération propriétaire sans code",exact=True))
        expect(recovery).to_have_count(1)
        summary=recovery.locator("summary")
        expect(summary).to_be_visible()
        need(not recovery.evaluate("e=>e.open"),"LOGIN_"+label+"_RECOVERY_INITIALLY_CLOSED")
        summary.click()
        need(recovery.evaluate("e=>e.open"),"LOGIN_"+label+"_RECOVERY_OPENED_BY_USER")
        field=recovery.get_by_label("Mot de passe du compte propriétaire",exact=True)
        expect(field).to_be_visible()
        fill_password(field,password)
        with page.expect_response(lambda r:urlsplit(r.url).path=="/api/workstation/enroll" and r.request.method=="POST",timeout=60000) as event:
            section.get_by_role("button",name="Réenregistrer le poste",exact=True).click()
        need(event.value.status==200,"LOGIN_"+label+"_ENROLL_HTTP")
        expect(section).to_have_count(0,timeout=60000)
        page.locator('[data-hub-experience="cabinet"]').click()
    expect(page).to_have_url(re.compile(r"^http://127[.]0[.]0[.]1:5173/(dashboard|cabinet)$"),timeout=90000)
    expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_be_visible(timeout=90000)
    cookies=auth_cookies(ctx,base)
    need(all(cookies.get(n,{}).get("httpOnly") for n in ("access_token","refresh_token","dc_workstation")),"LOGIN_"+label+"_SERVER_COOKIES")
    verify_profile(page,label,base)
    need(workstation_count(tenant)==prior+(1 if label in ("owner","foreign") else 0),"LOGIN_"+label+"_SERVER_STATION_REGISTRATION")
    if label=="owner":
        need(not enroll,"LOGIN_FIRST_WORKSTATION_AUTO_REGISTERED")
    need(not calls,"LOGIN_"+label+"_NO_IMPLICIT_BRIEFING")

def briefing(page,label,tag,base,calls,responses,blocked,errors):
    stage("LOGIN_"+label+"_"+tag)
    page.get_by_role("button",name="Ouvrir CrownBot",exact=True).click()
    panel=page.get_by_role("region",name="Briefing du jour",exact=True)
    expect(panel.get_by_role("button",name="Charger le briefing",exact=True)).to_be_visible()
    before=snapshot()
    calls.clear();responses.clear()
    block_start=len(blocked)
    panel.get_by_role("button",name="Charger le briefing",exact=True).click()
    expect(panel.get_by_role("status")).to_contain_text("Briefing chargé.",timeout=60000)
    expect(panel.get_by_role("region",name="Résultats du briefing")).to_have_attribute("aria-busy","false")
    name="LOGIN_"+label+"_"+tag
    statuses={p:200 for p in PATHS} if label in ("owner","foreign") else {p:(200 if label=="secretary" and p==PATH else 403) for p in PATHS}
    need(sorted(calls)==sorted([("GET",p,"",base) for p in PATHS]),name+"_EXACT_FOUR_GETS")
    need(len(responses)==4 and {urlsplit(r.url).path:r.status for r in responses}==statuses,name+"_HTTP_MATRIX")
    for r in responses:
        path=urlsplit(r.url).path
        card=panel.get_by_role("region",name=titles[path],exact=True)
        if r.status==403:
            expect(card.get_by_text("Accès non autorisé.",exact=True)).to_be_visible()
            expect(card.locator("dl")).to_have_count(0)
            continue
        class Actual:
            status_code=r.status
            headers=r.headers
            text=r.text()
            def json(self):return r.json()
        actual=Actual()
        if path==PATH:check_payload(actual,{"PRÉVU":1} if label=="foreign" else {"PRÉVU":4,"EN_S_ATTENTE":1,"ANNULÉ":2},name)
        elif path==DEBTS:check_debts(actual,*((1,1,0,250.0) if label=="foreign" else (3,1,1,675.0)),name)
        elif path==LAB:check_lab(actual,*(({"READY":1},0,0) if label=="foreign" else (LAB_A,1,2)),name)
        else:
            d=r.json()
            counts={"overdue":0,"due_today":0,"upcoming":0,"unverified":0 if label=="foreign" else 4,"not_applicable":1}
            need(d["source"]=="lab_deadlines_verified_v1" and d["deadline_counts"]==counts and d["total_open_jobs"]==sum(counts.values()) and r.headers.get("cache-control")=="no-store",name+"_DEADLINE_ORACLE")
        expect(card.locator("dl")).to_be_visible()
    need("SYNTHETIC_PRIVATE" not in panel.inner_text() and "CB04-" not in panel.inner_text(),name+"_NO_PRIVATE_DETAIL")
    need(not [x for x in blocked[block_start:] if x[1] in PATHS] and snapshot()==before,name+"_NO_BRIEFING_MUTATION")
    reg=panel.get_by_role("region",name="Notifications du briefing",exact=True)
    expect(reg.get_by_role("group")).to_have_count(0)
    shot(page,name)
    report["browser"]["scenarios"].append(name)
    return panel

def ux_connectivity(ctx,page,base,calls,blocked):
    stage("UX01_CONNECTIVITY")
    panel=page.get_by_role("region",name="Briefing du jour",exact=True)
    viewer=page.locator("[data-offline-queue-viewer]")
    slot=panel.locator("[data-offline-queue-briefing-slot]")
    baseline=snapshot()
    calls.clear()
    block_start=len(blocked)
    # CDP network-state override is separate from transport emulation: the
    # isolated local API and Vite modules remain reachable while Chromium
    # reports network status. No JS state/event injection, no mocked response.
    cdp=ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    def state(offline):
        set_browser_network_state(cdp,page,offline)
    state(False)
    expect(viewer).to_have_count(0,timeout=15000)
    need(True,"UX01_INITIAL_ONLINE_EMPTY_QUEUE_HIDDEN")
    state(True)
    verify_profile(page,"owner",base,"UX01_LOCAL_API_WHILE_OFFLINE")
    for width,height in ((1280,900),(1600,900),(640,450)):
        name="UX01_"+str(width)+"x"+str(height)
        page.set_viewport_size({"width":width,"height":height})
        expect(viewer).to_have_count(1)
        expect(slot.locator("[data-offline-queue-viewer]")).to_be_visible()
        expect(viewer).to_have_attribute("data-offline-queue-inline","true")
        collapsed=viewer.get_by_role("button",name="Afficher le statut hors-ligne",exact=True)
        expect(collapsed).to_be_visible()
        expect(collapsed).to_contain_text("Hors ligne")
        need(viewer.evaluate("e=>getComputedStyle(e).position !== 'fixed'"),name+"_INLINE")
        # The entire results scrolling surface must not intersect the notice.
        results=panel.get_by_role("region",name="Résultats du briefing")
        def disjoint():
            return page.evaluate("""()=>{const v=document.querySelector('[data-offline-queue-viewer]');const r=document.querySelector('[aria-label="Résultats du briefing"]');if(!v||!r)return false;const a=v.getBoundingClientRect(),b=r.getBoundingClientRect();return b.height>0&&(a.bottom<=b.top+.5||a.top>=b.bottom-.5||a.right<=b.left+.5||a.left>=b.right-.5)}""")
        need(disjoint(),name+"_NO_RESULTS_OVERLAP")
        for target in (panel.get_by_role("button",name="Actualiser",exact=True),panel.get_by_role("button",name="Fermer le briefing",exact=True),panel.get_by_role("checkbox",name="Notifications de cette consultation")):
            target.scroll_into_view_if_needed()
            target.click(trial=True,timeout=10000)
        need(True,name+"_REAL_CONTROL_HIT_TESTS")
        shot(page,name+"_offline")
        # Keyboard expand/collapse and restore focus, retaining notice and count.
        collapsed.focus();page.keyboard.press("Enter")
        reduce=viewer.get_by_role("button",name="Réduire le bandeau hors-ligne",exact=True)
        expect(reduce).to_be_focused()
        expect(viewer.get_by_text("Mode Hors-ligne",exact=True)).to_be_visible()
        need(disjoint(),name+"_EXPANDED_NO_OVERLAP")
        shot(page,name+"_expanded")
        page.keyboard.press("Enter")
        expect(collapsed).to_be_focused()
        need(disjoint(),name+"_COLLAPSE_FOCUS")
    page.set_viewport_size({"width":1280,"height":900})
    state(False)
    verify_profile(page,"owner",base,"UX01_LOCAL_API_AFTER_RECONNECT")
    expect(viewer).to_have_count(0,timeout=10000)
    need(not calls,"UX01_NO_IMPLICIT_BRIEFING_AFTER_RECONNECT")
    need(not [x for x in blocked[block_start:] if x[1] in PATHS] and snapshot()==baseline,"UX01_NO_BRIEFING_MUTATION")
    shot(page,"UX01_online")
    need(True,"UX01_ONLINE_EMPTY_QUEUE_HIDDEN")


def ux_transport_nonempty(ctx,page,base,calls,responses,blocked,errors,service):
    """CB04 desktop queue visibility, not Pocket pairing/replay qualification."""
    stage("UX01_R5_REAL_TRANSPORT_NONEMPTY")
    baseline=snapshot()
    calls.clear()
    block_start=len(blocked)
    viewer=page.locator("[data-offline-queue-viewer]")
    panel=page.get_by_role("region",name="Briefing du jour",exact=True)
    slot=panel.locator("[data-offline-queue-briefing-slot]")
    cdp=ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    set_browser_network_state(cdp,page,False)
    expect(viewer).to_have_count(0)
    verify_profile(page,"owner",base,"UX_R5_BEFORE_CUT")
    # Only the non-authenticating Pocket fixture scope is seeded directly in
    # the existing IndexedDB store. MobileStorage.saveCredentials and
    # clearCredentials also erase desktop localStorage tokens: never call
    # them in this desktop session. Enqueue/read/remove use real MobileStorage.
    # No mobile write is permitted by observe_context. No pairing or replay.
    auth_present=page.evaluate("()=>Boolean(localStorage.getItem('refresh_token'))")
    need(auth_present,"UX_R5_DESKTOP_REFRESH_PRESENT_BEFORE_FIXTURE")
    seed=page.evaluate("""async base=>{
      const {MobileStorage:s}=await import('/src/services/zka/MobileStorage.ts');
      if(await s.getCredentials() || (await s.getActionQueue()).length)
        throw new Error('R5 fixture storage not empty');
      const db=await new Promise((resolve,reject)=>{
        const request=indexedDB.open('digital-crown-zka');
        request.onupgradeneeded=()=>request.transaction.abort();
        request.onerror=()=>reject(new Error('R5 fixture store missing'));
        request.onsuccess=()=>resolve(request.result);
      });
      try {
        await new Promise((resolve,reject)=>{
          const tx=db.transaction('secure_keys','readwrite');
          tx.oncomplete=()=>resolve();tx.onabort=tx.onerror=()=>reject(new Error('R5 fixture seed failed'));
          tx.objectStore('secure_keys').add({
            publicId:'0123456789abcdef',masterKey:'',
            access_token:'CB04-LAB-INVALID',refresh_token:'CB04-LAB-INVALID',
            device_id:crypto.randomUUID(),api_base_url:base},'zka_credentials');
        });
      } finally {db.close();}
      const id=await s.enqueueAction(base+'/api/mobile/appointments/999999999/status','PATCH',{status:'CONFIRMED'});
      const queue=await s.getActionQueue();
      if(queue.length!==1 || queue[0].id!==id) throw new Error('R5 seed mismatch');
      return {id,queue};
    }""",base)
    def read_queue():
        return page.evaluate("""async()=>{const {MobileStorage:s}=await import('/src/services/zka/MobileStorage.ts');return await s.getActionQueue()}""")
    need(len(seed["queue"])==1 and read_queue()==seed["queue"],"UX_R5_REAL_STORAGE_ONE_PENDING")
    need(page.evaluate("()=>Boolean(localStorage.getItem('refresh_token'))"),"UX_R5_DESKTOP_REFRESH_PRESERVED_AFTER_SEED")
    # Phase A: the advisory network signal with real local authority intact.
    # Complete the UX interaction before the full outage; the clinical gate
    # must not be forced to retain protected content after authority is lost.
    set_browser_network_state(cdp,page,True)
    expect(slot.locator("[data-offline-queue-viewer]")).to_be_visible(timeout=15000)
    collapsed=viewer.get_by_role("button",name="Afficher le statut hors-ligne",exact=True)
    expect(collapsed).to_contain_text("Hors ligne · 1 action")
    verify_profile(page,"owner",base,"UX_R5_LOCAL_AUTHORITY_WITH_OFFLINE_SIGNAL")
    need(read_queue()==seed["queue"],"UX_R5_QUEUE_PRESERVED_DURING_SIGNAL")
    shot(page,"UX01_R5_signal_pending")
    collapsed.focus()
    expect(collapsed).to_be_focused()
    page.keyboard.press("Enter")
    reduce=viewer.get_by_role("button",name="Réduire le bandeau hors-ligne",exact=True)
    expect(reduce).to_be_focused()
    expect(viewer.get_by_text("PATCH",exact=True)).to_be_visible()
    expect(viewer.get_by_text("status",exact=True)).to_be_visible()
    shot(page,"UX01_R5_signal_expanded")
    page.keyboard.press("Enter")
    expect(collapsed).to_be_focused()
    need(read_queue()==seed["queue"],"UX_R5_KEYBOARD_EXPAND_COLLAPSE_QUEUE_UNCHANGED")
    # Phase B: stop the entire isolated API and require the actual fail-closed
    # workstation gate to remove the clinical surface, not merely allow
    # either result. No mocked authority, timer freezing or route overrides.
    authority_failures=[]
    def observe_authority_failure(req):
        if urlsplit(req.url).path=="/api/workstation/state":
            authority_failures.append(req.failure or "unknown")
    page.on("requestfailed",observe_authority_failure)
    try:
        stopped=service.stop()
        need(stopped is not None and service.process is None,"UX_R5_API_PROCESS_STOPPED")
        with socket.socket() as probe:
            probe.settimeout(2)
            need(probe.connect_ex(("127.0.0.1",service.port))!=0,"UX_R5_TCP_LISTENER_CLOSED")
        failed=[]
        def observe_failure(req):
            if req.url==base+"/api/auth/me?cb04_ux_r5=1":
                failed.append(req.failure)
        page.on("requestfailed",observe_failure)
        try:
            result=page.evaluate("""async base=>{
              try {const r=await fetch(base+'/api/auth/me?cb04_ux_r5=1',
                {credentials:'include',cache:'no-store',signal:AbortSignal.timeout(8000)});
                return {failed:false,status:r.status};}
              catch(e){return {failed:true,kind:e.name};}
            }""",base)
            need(result.get("failed") is True and result.get("kind")=="TypeError","UX_R5_BROWSER_HTTP_TRANSPORT_FAILED")
            page.wait_for_timeout(100)
            need(len(failed)==1 and isinstance(failed[0],str) and "ERR_CONNECTION_REFUSED" in failed[0],"UX_R5_BROWSER_CONNECTION_REFUSED")
        finally:
            page.remove_listener("requestfailed",observe_failure)
        try:
            expect(page).to_have_url(re.compile(r"^http://127[.]0[.]0[.]1:5173/hub[?]mode-check=failed$"),timeout=25000)
            expect(panel).to_have_count(0)
            expect(viewer).to_have_count(0)
            expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_have_count(0)
            need(any("ERR_CONNECTION_REFUSED" in x for x in authority_failures),"UX_R5_WORKSTATION_AUTHORITY_REFUSED")
            need(True,"UX_R5_FAIL_CLOSED_HUB_NO_CLINICAL_SURFACE")
            need(read_queue()==seed["queue"],"UX_R5_QUEUE_PRESERVED_DURING_CUT")
            shot(page,"UX01_R5_cut_fail_closed_hub")
        except Exception:
            report["uxR5GateDiagnostic"]=page.evaluate("""()=>({path:location.pathname,
              modeCheckFailed:new URLSearchParams(location.search).get('mode-check')==='failed',
              online:navigator.onLine,
              briefing:document.querySelectorAll('[aria-label="Briefing du jour"]').length,
              slot:document.querySelectorAll('[data-offline-queue-briefing-slot]').length,
              viewer:document.querySelectorAll('[data-offline-queue-viewer]').length,
              refreshPresent:Boolean(localStorage.getItem('refresh_token'))})""")
            report["uxR5AuthorityFailureCount"]=len(authority_failures)
            checkpoint()
            shot(page,"UX01_R5_gate_diagnostic")
            raise
        need(not calls and not [x for x in blocked[block_start:] if x[1] in PATHS or x[1].startswith("/api/mobile/")],"UX_R5_NO_BRIEFING_OR_POCKET_WRITE_DURING_CUT")
    finally:
        page.remove_listener("requestfailed",observe_authority_failure)
        if service.process is None:
            service.start(deadlines_on=True)
    # Re-enter through the actual protected route, which must revalidate
    # workstation authority. No cookie, token or route-state injection.
    set_browser_network_state(cdp,page,False)
    verify_profile(page,"owner",base,"UX_R5_AFTER_REAL_RESTART")
    need(read_queue()==seed["queue"],"UX_R5_RECONNECT_PENDING_UNCHANGED_NO_DUPLICATION")
    page.goto(front+"/dashboard",wait_until="domcontentloaded")
    expect(page).to_have_url(re.compile(r"^http://127[.]0[.]0[.]1:5173/dashboard$"),timeout=90000)
    expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_be_visible(timeout=90000)
    verify_profile(page,"owner",base,"UX_R5_RECOVERY_PROFILE")
    need(not calls,"UX_R5_RECOVERY_NO_IMPLICIT_BRIEFING")
    # Actual authorized four-read briefing after the full outage, including
    # the existing independent DB/HTTP oracle.
    briefing(page,"owner","r5_recovery",base,calls,responses,blocked,errors)
    calls.clear();responses.clear()
    expect(slot.locator("[data-offline-queue-viewer]")).to_be_visible(timeout=15000)
    expect(viewer.get_by_role("button",name="Afficher le statut hors-ligne",exact=True)).to_contain_text("Synchronisation · 1 action",timeout=15000)
    need(read_queue()==seed["queue"],"UX_R5_QUEUE_PRESERVED_AFTER_REENTRY")
    need(not [x for x in blocked[block_start:] if x[1] in PATHS or x[1].startswith("/api/mobile/")],"UX_R5_NO_BRIEFING_OR_POCKET_WRITE")
    need(snapshot()==baseline,"UX_R5_DB_UNCHANGED")
    shot(page,"UX01_R5_reconnected_pending")
    # Explicit fixture cleanup, never mistaken for successful synchronization.
    page.evaluate("""async id=>{const {MobileStorage:s}=await import('/src/services/zka/MobileStorage.ts');
      await s.removeActionFromQueue(id);
      if((await s.getActionQueue()).length) throw new Error('R5 cleanup mismatch');
      await s.clearActionQueue();
      const db=await new Promise((resolve,reject)=>{
        const request=indexedDB.open('digital-crown-zka');
        request.onupgradeneeded=()=>request.transaction.abort();
        request.onerror=()=>reject(new Error('R5 fixture store missing'));
        request.onsuccess=()=>resolve(request.result);
      });
      try {
        await new Promise((resolve,reject)=>{
          const tx=db.transaction('secure_keys','readwrite');
          tx.oncomplete=()=>resolve();tx.onabort=tx.onerror=()=>reject(new Error('R5 fixture cleanup failed'));
          tx.objectStore('secure_keys').delete('zka_credentials');
        });
      } finally {db.close();}
      if(await s.getCredentials()) throw new Error('R5 fixture scope survived');
    }""",seed["id"])
    need(not read_queue(),"UX_R5_FIXTURE_QUEUE_CLEANED")
    need(page.evaluate("()=>Boolean(localStorage.getItem('refresh_token'))"),"UX_R5_DESKTOP_REFRESH_PRESERVED_AFTER_CLEANUP")
    set_browser_network_state(cdp,page,True)
    set_browser_network_state(cdp,page,False)
    expect(viewer).to_have_count(0,timeout=15000)
    verify_profile(page,"owner",base,"UX_R5_DESKTOP_SESSION_AFTER_FIXTURE_CLEANUP")
    need(snapshot()==baseline,"UX_R5_FINAL_DB_UNCHANGED")
    report["uxR5Scope"]="Separate advisory offline signal with reachable authority, then real API outage with mandatory workstation fail-closed Hub, actual authenticated protected route reentry and four GET briefing; synthetic IndexedDB fixture retained, not replayed; no Pocket pairing or mutation proof."
    checkpoint()



def ux_a11y_themes(ctx,page,base,calls,blocked):
    """Scoped CB04 accessibility and reflow audit; not an OS/browser zoom claim."""
    stage("UX01_R6_ACCESSIBILITY_THEMES")
    baseline=snapshot()
    calls.clear()
    block_start=len(blocked)
    panel=page.get_by_role("region",name="Briefing du jour",exact=True)
    results=panel.get_by_role("region",name="Résultats du briefing")
    viewer=page.locator("[data-offline-queue-viewer]")
    refresh=panel.get_by_role("button",name="Actualiser",exact=True)
    close=panel.get_by_role("button",name="Fermer le briefing",exact=True)
    toggle=panel.get_by_role("checkbox",name="Notifications de cette consultation")
    cdp=ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    # Invoke the real visual token service; no persisted preference, auth
    # changes, API mocks or injected CSS. This tests rendering, not settings UI.
    original=page.evaluate("""()=>({theme:document.documentElement.dataset.theme||'elite',
      tokens:Object.fromEntries(['--primary','--secondary','--accent','--app-accent','--text-on-primary'].map(k=>[k,document.documentElement.style.getPropertyValue(k)]))})""")
    def theme(name):
        page.evaluate("""async name=>{const {applyRuntimeTheme}=await import('/src/services/runtimeTheme.ts');applyRuntimeTheme({selected_theme:name},false)}""",name)
        need(page.evaluate("()=>document.documentElement.dataset.theme") == ("" if name=="elite" else name),"UX_R6_THEME_"+name)
    def audit_contrast(locator,label):
        # The nearest opaque painted surface hides ancestor backgrounds.
        # A gradient behind that surface cannot affect local text contrast.
        # Reject only unresolved visible backgrounds and compositing effects;
        # do not classify an unsupported sample as an AA pass.
        value=locator.evaluate("""e=>{
          const cv=document.createElement('canvas');cv.width=cv.height=1;
          const c=cv.getContext('2d',{willReadFrequently:true});
          const rgb=s=>{c.clearRect(0,0,1,1);c.fillStyle=s;c.fillRect(0,0,1,1);
            return Array.from(c.getImageData(0,0,1,1).data).map(v=>v/255)};
          const over=(a,b)=>a.slice(0,3).map((v,i)=>v*a[3]+b[i]*(1-a[3])).concat(1);
          const lum=a=>a.slice(0,3).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
            .reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
          const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
          if(Math.abs(ratio([0,0,0],[1,1,1])-21)>1e-9||ratio([1,1,1],[1,1,1])!==1)
            throw new Error('contrast arithmetic self-check failed');
          const chain=[];for(let n=e;n;n=n.parentElement)chain.push(n);
          for(const n of chain){const s=getComputedStyle(n);
            if(Number(s.opacity)!==1||s.filter!=='none'||s.mixBlendMode!=='normal')
              return {unsupported:true,reason:'ancestor-compositing',tag:n.tagName}}
          const layers=[];
          let opaque=null;
          for(const n of chain){
            const s=getComputedStyle(n);
            if(s.backgroundImage!=='none')
              return {unsupported:true,reason:'visible-background-image',tag:n.tagName};
            const color=rgb(s.backgroundColor);
            if(color[3]===1){opaque=color;break}
            if(s.backdropFilter&&s.backdropFilter!=='none')
              return {unsupported:true,reason:'visible-backdrop-filter',tag:n.tagName};
            layers.push(color);
          }
          if(!opaque)return {unsupported:true,reason:'no-opaque-surface'};
          let bg=opaque;
          for(const layer of layers.reverse())bg=over(layer,bg);
          const fg=over(rgb(getComputedStyle(e).color),bg);
          const actual=ratio(fg,bg);
          return {ratio:actual,foreground:fg.slice(0,3),background:bg.slice(0,3)};
        }""")
        report.setdefault("uxR6Contrast",[]).append({"label":label,**value})
        return not value.get("unsupported") and value.get("ratio",0)>=4.5
    # Collect contrast failures across all cases, preserving screenshots
    # and report rather than stopping at the first low-contrast element.
    contrast_fail=[]
    try:
        for name in ("elite","dark"):
            theme(name)
            for width,height,case in ((1280,900,"desktop"),(640,450,"reflow200")):
                tag="UX_R6_"+name+"_"+case
                page.set_viewport_size({"width":width,"height":height})
                set_browser_network_state(cdp,page,True)
                collapsed=viewer.get_by_role("button",name="Afficher le statut hors-ligne",exact=True)
                expect(collapsed).to_be_visible()
                expect(results).to_have_attribute("aria-busy","false")
                need(panel.evaluate("""e=>{const r=e.getBoundingClientRect();return r.width>0&&r.left>=-1&&r.right<=innerWidth+1&&e.scrollWidth<=e.clientWidth+1}"""),tag+"_PANEL_REFLOW")
                need(results.evaluate("e=>e.clientHeight>0&&e.scrollWidth<=e.clientWidth+1"),tag+"_RESULTS_REFLOW")
                refresh.focus()
                expect(refresh).to_be_focused()
                page.keyboard.press("Tab")
                expect(close).to_be_focused()
                page.keyboard.press("Tab")
                expect(results).to_be_focused()
                page.keyboard.press("Tab")
                expect(toggle).to_be_focused()
                need(True,tag+"_NATIVE_TAB_ORDER")
                page.keyboard.press("Space")
                expect(toggle).to_be_checked()
                page.keyboard.press("Space")
                expect(toggle).not_to_be_checked()
                need(True,tag+"_NATIVE_CHECKBOX")
                for key,target in (("refresh",refresh),("close",close),("toggle",toggle),("queue",collapsed)):
                    target.scroll_into_view_if_needed()
                    need(target.evaluate("""e=>{const r=e.getBoundingClientRect();const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return r.width>0&&r.height>0&&!!hit&&(hit===e||e.contains(hit))}"""),tag+"_HIT_"+key)
                    target.focus()
                    expect(target).to_be_focused()
                    need(target.evaluate("""e=>{const s=getComputedStyle(e);return (s.outlineStyle!=='none'&&parseFloat(s.outlineWidth)>0)||s.boxShadow!=='none'}"""),tag+"_FOCUS_STYLE_"+key)
                for key,target in (("refresh",refresh),("close",close),("queue",collapsed),("title",panel.get_by_role("heading",name="Briefing du jour")),("source",results.locator("p").filter(has_text="Source :").first)):
                    if not audit_contrast(target,tag+"_"+key):contrast_fail.append(tag+"_"+key)
                shot(page,tag+"_collapsed")
                collapsed.focus()
                page.keyboard.press("Enter")
                reduce=viewer.get_by_role("button",name="Réduire le bandeau hors-ligne",exact=True)
                expect(reduce).to_be_focused()
                need(viewer.evaluate("""e=>{const r=e.getBoundingClientRect(),p=document.querySelector('[aria-label="Résultats du briefing"]').getBoundingClientRect();return r.bottom<=p.top+1||r.top>=p.bottom-1}"""),tag+"_NO_OVERLAP")
                shot(page,tag+"_expanded")
                page.keyboard.press("Enter")
                expect(collapsed).to_be_focused()
                set_browser_network_state(cdp,page,False)
                expect(viewer).to_have_count(0,timeout=15000)
                need(True,tag+"_ONLINE_RESTORE")
    finally:
        page.set_viewport_size({"width":1280,"height":900})
        set_browser_network_state(cdp,page,False)
        page.evaluate("""async orig=>{const {applyRuntimeTheme}=await import('/src/services/runtimeTheme.ts');
          applyRuntimeTheme({selected_theme:orig.theme},false);
          for(const e of [document.documentElement,document.body])for(const [k,v] of Object.entries(orig.tokens)){if(v)e.style.setProperty(k,v);else e.style.removeProperty(k)}}""",original)
    need(not calls and not [x for x in blocked[block_start:] if x[1] in PATHS] and snapshot()==baseline,"UX_R6_NO_MUTATION_OR_IMPLICIT_BRIEFING")
    report["uxR6Scope"]="Native keyboard, focus indicators, hit tests, scoped computed text contrast and real runtime theme tokens; 640x450 CSS viewport is 200% reflow proxy only, not native browser zoom; no settings persistence or full WCAG claim."
    report["uxR6ContrastFailures"]=contrast_fail
    checkpoint()
    need(not contrast_fail,"UX_R6_SCOPED_CONTRAST_AA")



def ux_native_zoom(ctx,page,base,calls,blocked):
    """Real Chrome browser UI zoom via X11 on a dedicated, disposable display."""
    stage("UX01_R7_NATIVE_ZOOM")
    assert os.environ.get("DISPLAY") and os.environ.get("XAUTHORITY")
    baseline=snapshot()
    calls.clear()
    block_start=len(blocked)
    panel=page.get_by_role("region",name="Briefing du jour",exact=True)
    results=panel.get_by_role("region",name="Résultats du briefing")
    viewer=page.locator("[data-offline-queue-viewer]")
    refresh=panel.get_by_role("button",name="Actualiser",exact=True)
    close=panel.get_by_role("button",name="Fermer le briefing",exact=True)
    toggle=panel.get_by_role("checkbox",name="Notifications de cette consultation")
    cdp=ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    original=page.evaluate("""()=>({theme:document.documentElement.dataset.theme||'elite',
      tokens:Object.fromEntries(['--primary','--secondary','--accent','--app-accent','--text-on-primary'].map(k=>[k,document.documentElement.style.getPropertyValue(k)]))})""")
    def x(*args):
        return subprocess.check_output(["xdotool",*args],text=True,timeout=10).strip()
    def metrics():
        return page.evaluate("""()=>({dpr:devicePixelRatio,w:innerWidth,h:innerHeight,
          outerW:outerWidth,outerH:outerHeight,visual:visualViewport.scale})""")
    # Disable Playwright's emulated device metrics before measuring native zoom.
    # No CSS zoom, pinch scale or deviceScaleFactor substitution.
    cdp.send("Emulation.clearDeviceMetricsOverride")
    page.bring_to_front()
    title=page.title()
    assert title
    candidates=x("search","--onlyvisible","--name",re.escape(title)).splitlines()
    windows=[wid for wid in candidates if title in x("getwindowname",wid)]
    need(len(windows)==1,"UX_R7_SINGLE_BROWSER_WINDOW")
    window=windows[0]
    x("windowsize","--sync",window,"1280","900")
    x("windowfocus","--sync",window)
    need(x("getwindowfocus")==window,"UX_R7_NATIVE_WINDOW_FOCUS")
    def key(combo):
        # Actual browser accelerator, not Playwright DOM keyboard dispatch.
        x("windowfocus","--sync",window)
        x("key","--clearmodifiers",combo)
    def reset():
        key("ctrl+0")
        page.wait_for_function("()=>Math.abs(devicePixelRatio-1)<.02 && Math.abs(visualViewport.scale-1)<.02",timeout=10000)
    def native200(before):
        for _ in range(5):
            key("ctrl+equal")
            page.wait_for_timeout(250)
        page.wait_for_function("d=>Math.abs(devicePixelRatio/d-2)<.03",arg=before["dpr"],timeout=10000)
        after=metrics()
        need(abs(after["outerW"]-before["outerW"])<=2 and abs(after["outerH"]-before["outerH"])<=2,"UX_R7_"+current+"_WINDOW_UNCHANGED")
        need(abs(after["w"]*2-before["w"])<=4 and abs(after["visual"]-1)<.02,"UX_R7_"+current+"_NATIVE_200_REFLOW")
        report.setdefault("uxR7Metrics",[]).append({"theme":current,"before":before,"after":after})
        checkpoint()
    try:
        reset()
        for current in ("elite","dark"):
            page.evaluate("""async name=>{const {applyRuntimeTheme}=await import('/src/services/runtimeTheme.ts');applyRuntimeTheme({selected_theme:name},false)}""",current)
            need(page.evaluate("()=>document.documentElement.dataset.theme")==("" if current=="elite" else current),"UX_R7_"+current+"_THEME")
            before=metrics()
            need(before["w"]>=1200 and before["h"]>=650 and abs(before["dpr"]-1)<.02,"UX_R7_"+current+"_NATIVE_100_BASELINE")
            set_browser_network_state(cdp,page,True)
            collapsed=viewer.get_by_role("button",name="Afficher le statut hors-ligne",exact=True)
            expect(collapsed).to_be_visible()
            shot(page,"UX_R7_"+current+"_100_collapsed")
            native200(before)
            tag="UX_R7_"+current
            expect(collapsed).to_be_visible()
            expect(results).to_have_attribute("aria-busy","false")
            need(panel.evaluate("""e=>{const r=e.getBoundingClientRect();return r.width>0&&r.left>=-1&&r.right<=innerWidth+1&&e.scrollWidth<=e.clientWidth+1}"""),tag+"_PANEL_REFLOW")
            need(results.evaluate("e=>e.clientHeight>0&&e.scrollWidth<=e.clientWidth+1"),tag+"_RESULTS_REFLOW")
            for name,target in (("refresh",refresh),("close",close),("toggle",toggle),("queue",collapsed)):
                target.scroll_into_view_if_needed()
                target.click(trial=True,timeout=10000)
                need(True,tag+"_HIT_"+name)
            refresh.focus()
            expect(refresh).to_be_focused()
            page.keyboard.press("Tab")
            expect(close).to_be_focused()
            page.keyboard.press("Tab")
            expect(results).to_be_focused()
            page.keyboard.press("Tab")
            expect(toggle).to_be_focused()
            page.keyboard.press("Space")
            expect(toggle).to_be_checked()
            page.keyboard.press("Space")
            expect(toggle).not_to_be_checked()
            need(True,tag+"_KEYBOARD")
            for source in ("Agenda","Impayés du jour","Laboratoire","Échéances laboratoire"):
                item=results.get_by_role("region",name=source,exact=True)
                item.locator("dl").scroll_into_view_if_needed()
                expect(item.locator("dl")).to_be_visible()
            need(True,tag+"_FOUR_SOURCE_RESULTS_PRESENT")
            collapsed.scroll_into_view_if_needed()
            shot(page,tag+"_200_collapsed")
            collapsed.focus()
            page.keyboard.press("Enter")
            reduce=viewer.get_by_role("button",name="Réduire le bandeau hors-ligne",exact=True)
            expect(reduce).to_be_focused()
            need(viewer.evaluate("""e=>{const r=e.getBoundingClientRect(),p=document.querySelector('[aria-label="Résultats du briefing"]').getBoundingClientRect();return r.bottom<=p.top+1||r.top>=p.bottom-1}"""),tag+"_NO_OVERLAP")
            # UX-01 compact acceptance: preserve a usable results viewport
            # and the complete empty notice, without relaxing native zoom.
            geometry=page.evaluate("""()=>{const r=document.querySelector('[aria-label="Résultats du briefing"]');
              const slot=document.querySelector('[data-offline-queue-briefing-slot]');
              const viewer=slot.querySelector('[data-offline-queue-viewer]');
              return {resultsHeight:r.clientHeight,slotHeight:slot.clientHeight,slotScrollHeight:slot.scrollHeight,viewerHeight:viewer.getBoundingClientRect().height}}""")
            report.setdefault("uxR8CompactGeometry",[]).append({"theme":current,**geometry})
            checkpoint()
            shot(page,tag+"_200_expanded")
            need(geometry["resultsHeight"]>=80,tag+"_R8_MIN_RESULTS_HEIGHT")
            need(geometry["slotScrollHeight"]<=geometry["slotHeight"]+1,tag+"_R8_EMPTY_NOTICE_UNCLIPPED")
            page.keyboard.press("Enter")
            expect(collapsed).to_be_focused()
            set_browser_network_state(cdp,page,False)
            expect(viewer).to_have_count(0,timeout=15000)
            verify_profile(page,"owner",base,"UX_R7_"+current+"_LOCAL_AUTHORITY")
            reset()
            restored=metrics()
            need(abs(restored["w"]-before["w"])<=4 and abs(restored["dpr"]-before["dpr"])<.02,tag+"_100_RESTORED")
    finally:
        reset()
        set_browser_network_state(cdp,page,False)
        page.set_viewport_size({"width":1280,"height":900})
        page.evaluate("""async orig=>{const {applyRuntimeTheme}=await import('/src/services/runtimeTheme.ts');
          applyRuntimeTheme({selected_theme:orig.theme},false);
          for(const e of [document.documentElement,document.body])for(const [k,v] of Object.entries(orig.tokens)){if(v)e.style.setProperty(k,v);else e.style.removeProperty(k)}}""",original)
    need(not calls and not [x for x in blocked[block_start:] if x[1] in PATHS] and snapshot()==baseline,"UX_R7_NO_MUTATION_OR_IMPLICIT_BRIEFING")
    report["uxR7Scope"]="Headed Chrome on isolated Xvfb; actual X11 Ctrl+= browser zoom accelerator, DPR doubled and CSS viewport halved with unchanged outer window and no pinch scaling; native 100% restored. Theme token rendering only."
    checkpoint()


def logout(ctx,page,label,base,calls):
    stage("LOGIN_"+label+"_LOGOUT")
    trigger=page.locator('button[title="Déconnexion"]')
    expect(page.get_by_role("region",name="Briefing du jour",exact=True)).to_be_visible()
    trigger.click()
    dialog=page.get_by_role("dialog",name="Déconnexion",exact=True)
    expect(dialog).to_be_visible()
    confirm=dialog.get_by_role("button",name="Confirmer",exact=True)
    need(dialog.evaluate("e=>e.matches(':modal')"),"LOGIN_"+label+"_LOGOUT_NATIVE_TOP_LAYER")
    # Prove real pointer hit-testing; never use forced/synthetic clicks.
    confirm.click(trial=True)
    need(confirm.evaluate("e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"),"LOGIN_"+label+"_LOGOUT_HIT_TEST")
    if label=="owner":
        shot(page,"LOGIN_owner_logout_modal_desktop")
        expect(dialog.get_by_role("button",name="Annuler",exact=True)).to_be_focused()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(trigger).to_be_focused()
        need(bool(auth_cookies(ctx,base).get("access_token")),"LOGIN_OWNER_LOGOUT_ESCAPE_PRESERVES_SESSION")
        trigger.click()
        expect(dialog).to_be_visible()
        dialog.get_by_role("button",name="Annuler",exact=True).click()
        expect(dialog).to_have_count(0)
        expect(trigger).to_be_focused()
        need(bool(auth_cookies(ctx,base).get("access_token")),"LOGIN_OWNER_LOGOUT_CANCEL_PRESERVES_SESSION")
        trigger.click()
        expect(dialog).to_be_visible()
    with page.expect_response(lambda r:urlsplit(r.url).path=="/api/auth/logout" and r.request.method=="POST",timeout=60000) as event:
        confirm.click()
    need(event.value.status==204,"LOGIN_"+label+"_LOGOUT_HTTP")
    wait_login(page)
    cookies=auth_cookies(ctx,base)
    need(not any(n in cookies for n in ("access_token","refresh_token")),"LOGIN_"+label+"_COOKIES_CLEARED")
    need(page.evaluate("()=>!localStorage.getItem('token')&&!localStorage.getItem('refresh_token')&&!localStorage.getItem('auth-storage')"),"LOGIN_"+label+"_LOCAL_SESSION_CLEARED")
    calls.clear()
    page.goto(front+"/dashboard",wait_until="domcontentloaded")
    wait_login(page)
    expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_have_count(0)
    need(not calls,"LOGIN_"+label+"_POST_LOGOUT_ROUTE_REFUSED")

import re
faulthandler.enable()
faulthandler.dump_traceback_later(120,repeat=True)
try:
    with server() as (primary,service):
        base=str(primary.base_url).rstrip("/")
        service.stop();service.start(deadlines_on=True)
        env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","XDG_CONFIG_HOME","XDG_RUNTIME_DIR","XDG_DATA_HOME") if k in os.environ}
        env.update(VITE_API_URL=base,VITE_CROWN_BOT_CB04_READONLY_ENABLED="true",VITE_CROWN_BOT_CB04_NOTIFICATIONS_ENABLED="true",VITE_CROWN_BOT_CB04_LAB_DEADLINES_ENABLED="true",VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED="true",VITE_CROWN_BOT_ASSOCIATE_SIDECAR_ENABLED="true",VITE_CROWN_BOT_GUIDED_NLU_ENABLED="true",VITE_CROWN_BOT_CB03_G3_ENABLED="true",VITE_CROWN_BOT_CB03_CHAT_ENABLED="true",VITE_CROWN_BOT_CB03_DOCUMENT_HANDOFF_ENABLED="false",VITE_CB03_G4_NATIVE_A11Y_LAB="true",VITE_ENABLE_HTTPS="false",VITE_TELEMETRY_ENABLED="false")
        # Network namespace contains only loopback and an internal veth pair; no external API can be reached.
        vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173","--strictPort"],cwd="frontend",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False,timeout=2) as readiness:
                for _ in range(150):
                    try:
                        if readiness.get(front+"/login").status_code==200:break
                    except httpx.HTTPError:pass
                    assert vite.poll() is None
                    time.sleep(.3)
                else:raise AssertionError("Vite not ready")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ["DC_CHROME"],headless=False,timeout=30000,args=["--force-device-scale-factor=1","--window-size=1280,900","--disable-background-networking","--disable-sync","--disable-quic","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    for group in (("owner","secretary","denied"),("foreign",)):
                        ctx,page,calls,responses,blocked,errors,lifecycle=observe_context(browser,base)
                        try:
                            stage("LOGIN_ANONYMOUS_"+group[0])
                            page.goto(front+"/dashboard",wait_until="domcontentloaded")
                            wait_login(page)
                            expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_have_count(0)
                            need(not calls,"LOGIN_ANONYMOUS_"+group[0]+"_REFUSED")
                            if group[0]=="owner":
                                bad=submit(page,"owner",password+"-invalid")
                                need(bad.status==401,"LOGIN_WRONG_PASSWORD_401")
                                expect(page.get_by_text("Email ou mot de passe incorrect",exact=True)).to_be_visible()
                                need(not auth_cookies(ctx,base).get("access_token") and not calls,"LOGIN_WRONG_PASSWORD_NO_SESSION")
                            for n,label in enumerate(group):
                                login(ctx,page,label,base,calls,enroll=label=="foreign")
                                briefing(page,label,"initial",base,calls,responses,blocked,errors)
                                if label=="owner":
                                    calls.clear();responses.clear()
                                    page.reload(wait_until="domcontentloaded")
                                    expect(page.get_by_role("button",name="Ouvrir CrownBot",exact=True)).to_be_visible(timeout=90000)
                                    verify_profile(page,label,base,"RELOAD_PROFILE")
                                    need(not calls,"LOGIN_OWNER_RELOAD_NO_IMPLICIT_BRIEFING")
                                    briefing(page,label,"reload",base,calls,responses,blocked,errors)
                                    ux_connectivity(ctx,page,base,calls,blocked)
                                    ux_transport_nonempty(ctx,page,base,calls,responses,blocked,errors,service)
                                    ux_a11y_themes(ctx,page,base,calls,blocked)
                                    ux_native_zoom(ctx,page,base,calls,blocked)
                                logout(ctx,page,label,base,calls)
                            report["browser"].setdefault("lifecycle",[]).extend(lifecycle)
                            report["browser"].setdefault("blockedUnrelatedWrites",[]).extend(sorted(set(blocked)))
                            report["browser"].setdefault("pageErrorTypes",[]).extend(errors)
                            need(not errors,"LOGIN_"+group[0]+"_NO_PAGEERROR")
                        finally:
                            ctx.close()
                finally:
                    browser.close()
            need(len(report["browser"]["scenarios"])==6,"LOGIN_ALL_SIX_BRIEFINGS_INCLUDING_RECOVERY")
        finally:
            vite.terminate()
            try:vite.wait(timeout=10)
            except subprocess.TimeoutExpired:vite.kill();vite.wait(timeout=10)
            with socket.socket() as probe:
                probe.settimeout(1)
                report["viteStopped"]=vite.poll() is not None and probe.connect_ex(("127.0.0.1",5173))!=0
        need(report["viteStopped"],"LOGIN_VITE_STOPPED")
    need(report.get("apiStopped") is True,"LOGIN_API_STOPPED")
    need(len({c["label"] for c in report["checks"]})==len(report["checks"]),"LOGIN_UNIQUE_LABELS")
    report["verdict"]="GREEN"
    stage("COMPLETE")
finally:
    faulthandler.cancel_dump_traceback_later()
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags) and all(n not in os.environ for n in ("CROWN_BOT_CB04_READONLY_ENABLED","CROWN_BOT_CB04_DEBTS_READONLY_ENABLED","CROWN_BOT_CB04_LAB_READONLY_ENABLED","CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED"))
    checkpoint()
