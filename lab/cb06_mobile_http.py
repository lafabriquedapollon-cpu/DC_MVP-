"""CB06 real paired mobile HTTP dual DB lab; transport/bootstrap adapted from CB03 audit."""
import os, json, secrets, socket, subprocess, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="89249d04f65257c5b9ff14698c3cf2fc0840aade"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
# Original candidate scope is strict; integrated main is qualified by exact SHA,
# historical integration scope and ancestry, not a frozen future-main diff.
INTEGRATED="9d13f5ec7afc31af2f6a56ba2e178ff5c42fd6e7"
CONVERGENCE_BASE="2f3f299abd2143d3bde8bdf6575395801880a222"
ref=os.environ["DC_CB06_REF"]
head=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
assert head==os.environ["DC_CB06_HEAD"]
if ref=="qualification/cb06-readonly-20261212":
    scope_end="HEAD"
elif ref in {"main","fix/cb06-main-convergence-20261217"}:
    assert subprocess.run(["git","merge-base","--is-ancestor",INTEGRATED,"HEAD"],check=False).returncode==0
    scope_end=INTEGRATED
    if ref=="fix/cb06-main-convergence-20261217":
        assert subprocess.run(["git","merge-base","--is-ancestor",CONVERGENCE_BASE,"HEAD"],check=False).returncode==0
        assert set(subprocess.check_output(["git","diff","--name-only",CONVERGENCE_BASE,"HEAD"],text=True).splitlines())=={".github/workflows/cb06-mobile-http.yml","lab/cb06_mobile_http.py"}
else:
    raise AssertionError("Unexpected CB06 qualification ref")
assert set(subprocess.check_output(["git","diff","--name-only",BASE,scope_end],text=True).splitlines())=={".github/workflows/cb06-mobile-http.yml",".github/workflows/cb06-pocket-browser.yml",".github/workflows/cb06-read-policy.yml","backend/routers/__init__.py","backend/routers/mobile_bot_cb06.py","backend/services/bot/pocket_read_preview_cb06.py","frontend/scripts/cb06-pocket-browser.mjs","frontend/src/features/mobile/Dashboard/MobileDashboard.tsx","frontend/src/features/mobile/Dashboard/components/MobileBottomNav.tsx","frontend/src/features/mobile/Dashboard/views/BotView.tsx","lab/cb06_mobile_http.py","lab/cb06_network.sh","lab/cb06_pocket_browser.py","lab/test_cb06_read_policy.py"}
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
uvicorn.run(app,host="127.0.0.1",port=int(sys.argv[1]),lifespan="off",
            access_log=False,log_level="warning",proxy_headers=False,workers=1)
"""
        env=os.environ.copy()
        env.pop("CROWN_BOT_CB06_READONLY_ENABLED",None)
        if flags_on:env["CROWN_BOT_CB06_READONLY_ENABLED"]="1"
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
          ("patient","appointment","acte","payment","accounting","invoice","document","prescription","bot_","audit_log","lab_job"))]
        assert {"patients","appointments","audit_logs"} <= set(selected)
        out={}
        meta=sa.MetaData()
        for name in sorted(selected):
            table=sa.Table(name,meta,autoload_with=conn)
            rows=sorted(json.dumps(dict(r._mapping),sort_keys=True,default=str,ensure_ascii=False)
                        for r in conn.execute(sa.select(table)))
            out[name]=(len(rows),hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest())
        return out


from contextlib import ExitStack
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from backend.services.zka_crypto import decrypt_payload

PATH="/api/mobile/bot/workflows/preview"

def pair(desktop, uid, label):
    issue=desktop.post("/api/mobile/bridge-pairing",json={"target_user_id":uid,"destination":"agenda"})
    need(issue.status_code==200,"PAIR_ISSUE_"+label)
    k=ec.generate_private_key(ec.SECP256R1())
    public=k.public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint).hex()
    with httpx.Client(base_url=desktop.base_url,trust_env=False,timeout=45) as c:
        claim=c.post("/api/mobile/claim-token",json={"token":issue.json()["token_code"],"client_public_key_hex":public})
    need(claim.status_code==200,"PAIR_CLAIM_"+label)
    b=claim.json()
    need(b.get("user_id")==uid and bool(b.get("access_token")) and bool(b.get("refresh_token")),"PAIRED_"+label)
    return b

def call(c,text,label,expected=200):
    r=c.post(PATH,json={"utterance":text})
    need(r.status_code==expected,label+"_HTTP")
    if expected!=200:
        return r
    need(r.headers.get("cache-control")=="no-store" and set(r.json())=={"payload"}
         and "SYNTHETIC_PRIVATE" not in r.text,label+"_ENCRYPTED")
    p=decrypt_payload(r.json()["payload"])
    need(p.get("executable") is False and not ({"proposal","action_id","pending_action_id"} & set(p)),label+"_READ_ONLY")
    return p

report["verdict"]="RED"
try:
    with server() as (primary,service), ExitStack() as stack:
        owners={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45))
                for label in ("owner","foreign")}
        for label,c in owners.items():connect(c,label)
        owner,foreign=owners["owner"],owners["foreign"]
        tokens={label:pair(desktop,uid,label) for label,desktop,uid in
                (("owner",owner,owner_id),("secretary",owner,secretary_id),("foreign",foreign,foreign_id))}
        mobiles={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45,
                   headers={"Authorization":"Bearer "+token["access_token"]})) for label,token in tokens.items()}
        a,s,b=mobiles["owner"],mobiles["secretary"],mobiles["foreign"]
        before=snapshot()
        call(primary,"agenda aujourd'hui","ANONYMOUS",401)
        call(owner,"agenda aujourd'hui","DESKTOP_TOKEN",401)
        call(a,"prépare rdv patient 123 demain 10h consultation","WRITE_REFUSED")
        p=call(a,"agenda aujourd'hui","AGENDA_OWNER")
        need(p["status"]=="read" and p["agenda"]["total_appointments"]==4
             and p["agenda"]["date"]==day.isoformat(),"AGENDA_OWNER_SCOPE")
        p=call(s,"agenda aujourd'hui","AGENDA_STAFF")
        need(p["agenda"]["total_appointments"]==4,"AGENDA_STAFF_SCOPE")
        p=call(b,"agenda aujourd'hui","AGENDA_FOREIGN")
        need(p["agenda"]["total_appointments"]==1,"AGENDA_FOREIGN_SCOPE")
        p=call(a,f"patient {pa}","PATIENT_OWNER")
        need(p["patient"]["id"]==pa and set(p["patient"])=={"id","nom","prenom","numero_dossier"},"PATIENT_MINIMAL")
        call(s,f"patient {pa}","PATIENT_PERMISSION",403)
        call(a,f"patient {pb}","PATIENT_FOREIGN",404)
        call(a,f"patient {pd}","PATIENT_DELETED",404)
        call(b,f"patient {pa}","PATIENT_REVERSE_FOREIGN",404)
        need(a.post(PATH,json={"utterance":"agenda demain","tenant_id":foreign_id}).status_code==422,"BODY_SCOPE_422")
        need(a.post(PATH,params={"tenant_id":foreign_id},json={"utterance":"agenda demain"}).status_code==422,"QUERY_SCOPE_422")
        need(a.post(PATH,content=b"x"*2050,headers={"Content-Type":"application/json"}).status_code==413,"BODY_BOUNDED")
        need(snapshot()==before,"NO_CLINICAL_MUTATION")
        # Existing device token must observe current server permission changes.
        with oracle_session() as db:
            u=db.get(models.User,secretary_id)
            previous=dict(u.permissions);u.permissions={"agenda":False,"patients":True};db.commit()
        try:
            call(s,"agenda aujourd'hui","AGENDA_PERMISSION_REVOKED",403)
            p=call(s,f"patient {pa}","PATIENT_PERMISSION_CHANGED")
            need(p["patient"]["id"]==pa,"LIVE_PERMISSION_SCOPE")
        finally:
            with oracle_session() as db:
                db.get(models.User,secretary_id).permissions=previous;db.commit()
        need(s.post("/api/mobile/revoke-device").status_code==200,"REVOKE_DEVICE")
        call(s,"agenda aujourd'hui","REVOKED_DEVICE",401)
        call(a,"agenda aujourd'hui","OTHER_DEVICE_UNAFFECTED")
        service.stop();service.start(flags_on=False)
        call(a,"agenda aujourd'hui","DEFAULT_FLAG_OFF",404)
    need(report.get("apiStopped") is True,"API_STOPPED")
    report["verdict"]="GREEN"
finally:
    engine.dispose()
    report["flagsRestored"]="CROWN_BOT_CB06_READONLY_ENABLED" not in os.environ
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
