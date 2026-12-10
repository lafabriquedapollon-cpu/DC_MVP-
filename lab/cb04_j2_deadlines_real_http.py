"""CB04 J2 real HTTP deadline candidate, preserves all 118 historical checks."""
import os, json, secrets, socket, subprocess, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="f2be5374719433150c4c9206f5faad7b18ef8066"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"backend/services/bot/daily_lab_deadlines_cb04.py","backend/routers/intelligence_cb04.py","backend/routers/lab_jobs.py","lab/cb04_j2_deadlines_real_http.py",".github/workflows/cb04-j2-deadlines-real-http.yml"}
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
def need(ok,label):
    report["checks"].append({"label":label,"pass":bool(ok)})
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

from itertools import product
from contextlib import ExitStack
report["verdict"]="RED"
try:
    with server() as (primary,service), ExitStack() as stack:
        clients={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45))
                 for label in ("owner","secretary","denied","foreign")}
        for label,c in clients.items():connect(c,label)
        owner,sec,denied,foreign=(clients[x] for x in ("owner","secretary","denied","foreign"))
        before=snapshot()
        need(primary.get(PATH).status_code==401,"ANONYMOUS_401")
        need(primary.get(PATH,headers={"Authorization":"Bearer invalid.synthetic.token"}).status_code==401,"BAD_TOKEN_401")
        need(primary.get(LAB).status_code==401,"LAB_ANONYMOUS_401")
        need(primary.get(LAB,headers={"Authorization":"Bearer invalid.synthetic.token"}).status_code==401,"LAB_BAD_TOKEN_401")
        need(primary.get(DEBTS).status_code==401,"DEBT_ANONYMOUS_401")
        need(primary.get(DEBTS,headers={"Authorization":"Bearer invalid.synthetic.token"}).status_code==401,"DEBT_BAD_TOKEN_401")
        need(sec.get(PATH).status_code==423,"MISSING_WORKSTATION_423")
        need(sec.get(LAB).status_code==423,"LAB_MISSING_WORKSTATION_423")
        need(sec.get(DEBTS).status_code==423,"DEBT_MISSING_WORKSTATION_423")
        sec.cookies.set("dc_workstation",foreign.cookies.get("dc_workstation"))
        need(sec.get(PATH).status_code==423,"FOREIGN_WORKSTATION_423")
        need(sec.get(LAB).status_code==423,"LAB_FOREIGN_WORKSTATION_423")
        need(sec.get(DEBTS).status_code==423,"DEBT_FOREIGN_WORKSTATION_423")
        for c in (sec,denied):c.cookies.set("dc_workstation",owner.cookies.get("dc_workstation"))
        expected={"PRÉVU":4,"EN_S_ATTENTE":1,"ANNULÉ":2}
        check_payload(owner.get(PATH),expected,"OWNER")
        check_payload(sec.get(PATH),expected,"AGENDA_ONLY")
        check_payload(foreign.get(PATH),{"PRÉVU":1},"FOREIGN_TENANT")
        need(denied.get(PATH).status_code==403,"ACCOUNTING_ONLY_403")
        need(sec.get(PATH,params={"employer_id":foreign_id,"date":day.isoformat()}).status_code==422,"CALLER_SCOPE_422")
        need(owner.post(PATH,json={}).status_code==405,"POST_405")
        check_debts(owner.get(DEBTS),3,1,1,675.0,"OWNER")
        check_debts(foreign.get(DEBTS),1,1,0,250.0,"FOREIGN")
        need(sec.get(DEBTS).status_code==403,"DEBT_AGENDA_ONLY_403")
        need(denied.get(DEBTS).status_code==403,"DEBT_NO_AGENDA_403")
        check_lab(owner.get(LAB),LAB_A,1,2,"OWNER")
        check_lab(foreign.get(LAB),{"READY":1},0,0,"FOREIGN")
        need(sec.get(LAB).status_code==403,"LAB_AGENDA_ONLY_403")
        need(denied.get(LAB).status_code==403,"LAB_NO_AGENDA_403")
        need(snapshot()==before,"READS_AND_REFUSALS_NO_MUTATION")

        # Change only synthetic permissions in the existing session. Auth reads the
        # actual DB on every request; no identity override and no extra logins.
        keys=("agenda","accounting","patients")
        with oracle_session() as db:
            initial_permissions=dict(db.get(models.User,secretary_id).permissions)
        for bits in product((False,True),repeat=3):
            with oracle_session() as db:
                db.get(models.User,secretary_id).permissions=dict(zip(keys,bits));db.commit()
            label="PERM_"+"".join(str(int(b)) for b in bits)
            if bits[0] and bits[2]:
                check_lab(sec.get(LAB),LAB_A,1,2,label)
            else:
                need(sec.get(LAB).status_code==403,"LAB_"+label+"_403")
            if all(bits):
                check_debts(sec.get(DEBTS),3,1,1,675.0,label)
            else:
                need(sec.get(DEBTS).status_code==403,"DEBT_"+label+"_403")
        before=snapshot()
        need(sec.get(DEBTS,params={"employer_id":foreign_id,"date":day.isoformat()}).status_code==422,"DEBT_SCOPE_422")
        need(sec.post(DEBTS,json={}).status_code==405,"DEBT_POST_405")
        need(sec.get(LAB,params={"employer_id":foreign_id,"date":day.isoformat()}).status_code==422,"LAB_SCOPE_422")
        need(sec.post(LAB,json={}).status_code==405,"LAB_POST_405")
        need(snapshot()==before,"DEBT_PERMISSION_PHASE_NO_MUTATION")

        # FK-valid inconsistency only in this disposable synthetic database.
        before=snapshot()
        with oracle_session() as db:
            original_updated_at=db.get(models.LabJob,bad_job).updated_at
            db.execute(models.LabJob.__table__.update().where(models.LabJob.id==bad_job).values(lab_id=lb,updated_at=original_updated_at))
            db.commit()
        try:
            corrupted=snapshot()
            r=sec.get(LAB)
            need(r.status_code==503 and r.json()=={"detail":"Briefing indisponible."},"LAB_CORRUPTION_503")
            need(snapshot()==corrupted,"LAB_CORRUPTION_NO_MUTATION")
        finally:
            with oracle_session() as db:
                db.execute(models.LabJob.__table__.update().where(models.LabJob.id==bad_job).values(lab_id=la,updated_at=original_updated_at))
                db.commit()
        need(snapshot()==before,"LAB_CORRUPTION_RESTORED_DB")
        check_lab(sec.get(LAB),LAB_A,1,2,"CORRUPTION_RESTORED")

        # The real ORM guard must reject newly created invalid bindings.
        before=snapshot()
        for binding,code,label in [
            ({"acte_id":aa,"installment_id":installment_id},422,"DEBT_WRITE_DUAL_BINDING_REJECTED"),
            ({"acte_id":ab},409,"DEBT_WRITE_FOREIGN_ACT_REJECTED"),
        ]:
            actual=None
            with oracle_session() as db:
                try:
                    db.add(models.Payment(patient_id=pa,amount=25,**binding))
                    db.commit()
                except HTTPException as exc:
                    actual=exc.status_code
                finally:
                    db.rollback()
            need(actual==code and snapshot()==before,label)

        # Explicit historical corruption fixture only in the attested disposable DB.
        # Core INSERT simulates a legacy FK-valid row; no guard is disabled.
        # If a database-level constraint rejects this fixture, fail rather than weaken it.
        with oracle_session() as db:
            result=db.execute(models.Payment.__table__.insert().values(
                patient_id=pa,acte_id=ab,amount=25))
            bad_payment_id=result.inserted_primary_key[0]
            db.commit()
        try:
            corrupted=snapshot()
            r=sec.get(DEBTS)
            need(r.status_code==503 and r.json()=={"detail":"Briefing indisponible."},"DEBT_CORRUPTION_503")
            need(snapshot()==corrupted,"DEBT_CORRUPTION_NO_MUTATION")
        finally:
            with oracle_session() as db:
                db.delete(db.get(models.Payment,bad_payment_id));db.commit()
        check_debts(sec.get(DEBTS),3,1,1,675.0,"CORRUPTION_RESTORED")
        # Deliberate synthetic station state change, outside the read oracle.
        with oracle_session() as db:
            ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
            previous=ws.default_experience
            ws.default_experience="station";ws.mode_revision+=1;db.commit()
        try:
            blocked=sec.get(PATH)
            need(blocked.status_code==423 and blocked.json().get("detail")=="WORKSTATION_STATION_LOCKED","STATION_LOCKED_423")
            blocked_lab=sec.get(LAB)
            need(blocked_lab.status_code==423 and blocked_lab.json().get("detail")=="WORKSTATION_STATION_LOCKED","LAB_STATION_LOCKED_423")
            blocked_debt=sec.get(DEBTS)
            need(blocked_debt.status_code==423 and blocked_debt.json().get("detail")=="WORKSTATION_STATION_LOCKED","DEBT_STATION_LOCKED_423")
        finally:
            with oracle_session() as db:
                ws=db.query(models.WorkstationMode).filter_by(employer_id=owner_id,revoked_at=None).one()
                ws.default_experience=previous;ws.mode_revision+=1;db.commit()
        check_payload(sec.get(PATH),expected,"STATION_RESTORED")
        check_debts(sec.get(DEBTS),3,1,1,675.0,"STATION_RESTORED")
        check_lab(sec.get(LAB),LAB_A,1,2,"STATION_RESTORED")
        with oracle_session() as db:
            u=db.get(models.User,owner_id);u.is_licensed=False;db.commit()
        try:
            need(sec.get(PATH).status_code==403,"OWNER_LICENSE_REVOKED_403")
            need(sec.get(DEBTS).status_code==403,"DEBT_LICENSE_REVOKED_403")
            need(sec.get(LAB).status_code==403,"LAB_LICENSE_REVOKED_403")
        finally:
            with oracle_session() as db:
                db.get(models.User,owner_id).is_licensed=True;db.commit()
        check_payload(sec.get(PATH),expected,"LICENSE_RESTORED")
        check_debts(sec.get(DEBTS),3,1,1,675.0,"LICENSE_RESTORED")
        check_lab(sec.get(LAB),LAB_A,1,2,"LICENSE_RESTORED")
        before=snapshot()
        pid=service.process.pid
        service.stop();service.start()
        need(service.process.pid!=pid,"RESTART_NEW_PROCESS")
        check_payload(sec.get(PATH),expected,"RESTART")
        check_debts(sec.get(DEBTS),3,1,1,675.0,"RESTART")
        check_lab(sec.get(LAB),LAB_A,1,2,"RESTART")
        need(snapshot()==before,"RESTART_NO_MUTATION")
        service.stop();service.start(flags_on=True,debts_on=False)
        need(owner.get(DEBTS).status_code==404 and sec.get(DEBTS).status_code==404,"DEBT_ONLY_FLAG_OFF")
        need(sec.get(PATH).status_code==200,"DEBT_OFF_AGENDA_ON")
        check_lab(sec.get(LAB),LAB_A,1,2,"DEBT_OFF_LAB_ON")
        service.stop();service.start(flags_on=True,debts_on=True,lab_on=False)
        need(owner.get(LAB).status_code==404 and sec.get(LAB).status_code==404,"LAB_ONLY_FLAG_OFF")
        need(sec.get(PATH).status_code==200 and sec.get(DEBTS).status_code==200,"LAB_OFF_OTHER_SOURCES_ON")
        service.stop();service.start(flags_on=False,debts_on=True)
        need(owner.get(DEBTS).status_code==404 and sec.get(DEBTS).status_code==404,"DEBT_MASTER_FLAG_OFF")
        need(sec.get(PATH).status_code==404,"DEBT_MASTER_OFF_AGENDA_OFF")
        need(owner.get(LAB).status_code==404 and sec.get(LAB).status_code==404,"LAB_MASTER_FLAG_OFF")
        service.stop();service.start(flags_on=False,debts_on=False,lab_on=False)
        need(owner.get(PATH).status_code==404 and sec.get(PATH).status_code==404,"DEFAULT_FLAG_OFF")
        need(owner.get(DEBTS).status_code==404 and sec.get(DEBTS).status_code==404,"DEBT_BOTH_FLAGS_OFF")
        need(owner.get(LAB).status_code==404 and sec.get(LAB).status_code==404,"LAB_BOTH_FLAGS_OFF")
        need(snapshot()==before,"FLAG_OFF_NO_MUTATION")
        with oracle_session() as db:
            db.get(models.User,secretary_id).permissions=initial_permissions;db.commit()
        with oracle_session() as db:
            need(db.get(models.User,secretary_id).permissions==initial_permissions,"DEBT_PERMISSIONS_RESTORED")
        assert len(report["checks"])==117,"Historical HTTP proof count changed"
        # Prove missing schema fails closed before the disposable DDL.
        service.stop();service.start(deadlines_on=True)
        deadline_path="/api/intelligence/briefing-cb04-lab-deadlines"
        body={"patient_id":pa,"act_id":aa,"lab_id":la,"material":"SYNTHETIC_PRIVATE","type":"SYNTHETIC_PRIVATE"}
        endpoint="/api/lab-jobs/"
        before=snapshot()
        need(owner.get(deadline_path).status_code==503,"D4_SCHEMA_MISSING_READ_REFUSED")
        need(owner.post(endpoint,json={**body,"deadline":"2035-01-15T12:00:00Z"}).status_code==503,
             "D4_SCHEMA_MISSING_WRITE_REFUSED")
        need(snapshot()==before,"D4_SCHEMA_MISSING_ROLLBACK")
        # Existing baseline is unchanged; apply D3's exact additive DDL only to
        # the disposable DB after proving the old application works with flags OFF.
        service.stop()
        engine.dispose()
        with engine.begin() as conn:
            before_count=conn.execute(sa.select(sa.func.count()).select_from(models.LabJob)).scalar_one()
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
            need(conn.exec_driver_sql("SELECT COUNT(*) FROM lab_jobs WHERE deadline_utc_v1 IS NULL").scalar_one()==before_count,
                 "D4_NO_BACKFILL")
        engine.dispose()
        service.start(deadlines_on=True)
        def check_deadline(client,expected,label):
            result=client.get(deadline_path)
            need(result.status_code==200,label+"_HTTP")
            p=result.json()
            need(set(p)=={"date","as_of","source","total_open_jobs","deadline_counts"}
                and p["source"]=="lab_deadlines_verified_v1"
                and p["deadline_counts"]==expected and p["total_open_jobs"]==sum(expected.values())
                and datetime.fromisoformat(p["as_of"]).tzinfo is not None
                and p["date"]==p["as_of"][:10] and result.headers.get("cache-control")=="no-store"
                and "SYNTHETIC_PRIVATE" not in result.text,label+"_PAYLOAD")
        initial={"unverified":4,"not_applicable":1,"overdue":0,"due_today":0,"upcoming":0}
        check_deadline(owner,initial,"D4_LEGACY")
        check_deadline(foreign,{"unverified":0,"not_applicable":1,"overdue":0,"due_today":0,"upcoming":0},"D4_FOREIGN")
        before=snapshot()
        need(primary.get(deadline_path).status_code==401,"D4_ANONYMOUS")
        need(sec.get(deadline_path).status_code==403,"D4_NO_PATIENT")
        need(denied.get(deadline_path).status_code==403,"D4_NO_AGENDA")
        need(owner.get(deadline_path,params={"employer_id":foreign_id}).status_code==422,"D4_NO_CALLER_SCOPE")
        need(owner.post(deadline_path,json={}).status_code==405,"D4_READ_ONLY")
        need(snapshot()==before,"D4_READS_NO_MUTATION")
        def create(value,**extra):
            return owner.post(endpoint,json={**body,"deadline":value,**extra})
        ids={}
        for label,value in {"utc":"2035-01-15T12:00:00Z","offset":"2035-01-15T13:00:00+01:00",
                            "past":"2000-01-15T12:00:00Z"}.items():
            result=create(value)
            need(result.status_code==201,"D4_CREATE_"+label)
            ids[label]=result.json()["id"]
        with oracle_session() as db:
            table=sa.Table("lab_jobs",sa.MetaData(),autoload_with=db.connection())
            rows={row["id"]:row for row in db.execute(sa.select(table).where(table.c.id.in_(ids.values()))).mappings()}
            need(rows[ids["utc"]]["deadline"]==rows[ids["utc"]]["deadline_utc_v1"]==datetime(2035,1,15,12),"D4_UTC")
            need(rows[ids["offset"]]["deadline"]==rows[ids["offset"]]["deadline_utc_v1"]==datetime(2035,1,15,12),"D4_OFFSET")
        expected=dict(initial,overdue=1,upcoming=2)
        check_deadline(owner,expected,"D4_COUNTS")
        before=snapshot()
        need(create("2035-01-15T12:00:00").status_code==422,"D4_NAIVE_REFUSED")
        need(create("2035-02-30T12:00:00Z").status_code==422,"D4_INVALID_REFUSED")
        need(create("2035-01-15T12:00:00",deadline_utc_v1="2035-01-15T12:00:00Z").status_code==422,
             "D4_CLIENT_PROVENANCE_CANNOT_BYPASS")
        need(create("2035-01-15T12:00:00Z",act_id=ab).status_code==422,"D4_FOREIGN_ACT_REFUSED")
        need(create("2035-01-15T12:00:00Z",lab_id=lb).status_code==422,"D4_FOREIGN_LAB_REFUSED")
        need(create("2035-01-15T12:00:00Z",patient_id=pd,act_id=ad).status_code==422,"D4_DELETED_REFUSED")
        need(snapshot()==before,"D4_REJECTED_WRITES_NO_MUTATION")
        need(owner.patch(endpoint+str(ids["past"]),json={"status":"READY"}).status_code==200,"D4_READY")
        expected=dict(expected,overdue=0,not_applicable=2)
        check_deadline(owner,expected,"D4_READY_COUNTS")
        before=snapshot()
        service.stop();service.start(deadlines_on=True)
        check_deadline(owner,expected,"D4_RESTART")
        need(snapshot()==before,"D4_RESTART_NO_MUTATION")
        service.stop();service.start(lab_on=False,deadlines_on=True)
        need(owner.get(deadline_path).status_code==404,"D4_LAB_FLAG_OFF")
        service.stop();service.start(flags_on=False,deadlines_on=True)
        need(owner.get(deadline_path).status_code==404,"D4_MASTER_FLAG_OFF")
        service.stop();service.start()
        need(owner.get(deadline_path).status_code==404,"D4_DEFAULT_OFF")
        need(owner.get(LAB).status_code==200,"D4_LEGACY_ROUTE_UNCHANGED")
        need(snapshot()==before,"D4_OFF_NO_MUTATION")
    need(report.get("apiStopped") is True,"API_STOPPED")
    assert len(report["checks"])>=145 and len({c["label"] for c in report["checks"]})==len(report["checks"]), "Unexpected proof count"
    report["verdict"]="GREEN"
finally:
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags) and all(n not in os.environ for n in ("CROWN_BOT_CB04_READONLY_ENABLED","CROWN_BOT_CB04_DEBTS_READONLY_ENABLED","CROWN_BOT_CB04_LAB_READONLY_ENABLED","CROWN_BOT_CB04_LAB_DEADLINES_REHEARSAL_ENABLED"))
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
