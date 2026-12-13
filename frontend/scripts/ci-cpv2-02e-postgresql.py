"""DEC-E7 PostgreSQL parity, using existing CB04 real HTTP/bootstrap pattern.
Disposable local DB only. Never writes credentials or patient payloads to evidence.
"""
import os, json, secrets, socket, subprocess, hashlib, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
import httpx
import sqlalchemy as sa
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

assert os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("ENVIRONMENT") == "rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME") == "1" and os.getuid() != 0
assert [n for _, n in socket.if_nameindex()] == ["lo"]
root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
u = urlsplit(os.environ["DATABASE_URL"])
assert (u.scheme, u.hostname, u.port, u.username, u.path) == (
    "postgresql", "127.0.0.1", 5432, "cb04_lab", "/cb04_read_lab")
assert not u.query and not u.fragment
assert Path(os.environ["MEDIA_ROOT"]).resolve() == root / "rehearsal-media"
from backend import database, models
from backend.main import app
from backend.security import get_password_hash
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.models_document_provenance_p3 import install_document_provenance_p3
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
from backend.core.postgresql_alembic_baseline import bootstrap_empty_postgresql_to_head
engine = database.engine
assert engine.dialect.name == "postgresql"
install_document_provenance_p3()
register_operator_baseline_metadata(models.Base.metadata)
with engine.begin() as conn:
    assert not sa.inspect(conn).get_table_names()
    assert conn.exec_driver_sql("SELECT current_database()").scalar() == "cb04_read_lab"
    assert bootstrap_empty_postgresql_to_head(conn, models.Base.metadata, [CURRENT_ALEMBIC_HEAD])
    version = conn.exec_driver_sql("SHOW server_version").scalar()
assert_database_at_current_head(engine)
report = {"head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
          "database": "postgresql", "version": version, "schemaHead": CURRENT_ALEMBIC_HEAD, "checks": []}
assert report["head"] == os.environ["DC_EXPECTED_HEAD"]
def save():
    (root / "report.json").write_text(json.dumps(report))
def need(ok, label):
    report["checks"].append({"label": label, "pass": bool(ok)})
    save()
    assert ok, label
    print("CPV2_E7_PG_PASS " + label, flush=True)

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
        env.pop("CROWN_BOT_CB04_READONLY_ENABLED",None)
        if flags_on:env["CROWN_BOT_CB04_READONLY_ENABLED"]="1"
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

password = secrets.token_urlsafe(28)
with database.SessionLocal() as db:
    assert db.query(models.User).count() == db.query(models.Patient).count() == 0
    def seed(label):
        user = models.User(email=f"e7-{label}@example.com", hashed_password=get_password_hash(password),
                           role=models.UserRole.DENTISTE, is_active=True, is_licensed=True,
                           approval_status=models.ApprovalStatus.APPROVED.value,
                           subscription_plan=models.SubscriptionPlan.PREMIUM.value,
                           nom_complet="Synthetic " + label)
        db.add(user); db.flush()
        db.add(models.CabinetConfig(owner_id=user.id, nom_cabinet="Synthetic E7",
                                    nom_praticien="Synthetic owner", is_initialized=True))
        patient = models.Patient(nom="CI-SYNTHETIC", prenom=label, sexe="M",
                                 date_naissance=datetime(2000,1,1), employer_id=user.id)
        db.add(patient); db.flush()
        appointment = models.Appointment(employer_id=user.id, patient_id=patient.id,
                                         status=models.AppointmentStatus.PREVU,
                                         datetime_start=datetime.now()+timedelta(days=1))
        if hasattr(models.Appointment, "praticien_id"):
            appointment.praticien_id = user.id
        db.add(appointment); db.flush()
        return user.id, appointment.id
    owner, aid = seed("owner")
    foreign, bid = seed("foreign")
    db.commit()

def state(tenant, appointment):
    with database.SessionLocal() as db:
        a = db.query(models.Appointment).filter_by(id=appointment, employer_id=tenant).one()
        receipts = db.query(models.AuditLog).filter_by(
            employer_id=tenant, action="MOBILE_APPOINTMENT_STATUS_COMMITTED",
            resource_type="Appointment", resource_id=str(appointment)).count()
        return (a.clinical_revision, a.status.name, receipts)

service = RestartableServer()
def client():
    return httpx.Client(base_url=f"http://127.0.0.1:{service.port}", timeout=30, trust_env=False)
def pair(label, tenant):
    with client() as c:
        login = c.post("/api/auth/login", data={"username":f"e7-{label}@example.com","password":password})
        assert login.status_code == 200, "login"
        c.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        enrollment = c.post("/api/workstation/enroll", json={"accountPassword":password})
        assert enrollment.status_code == 200 and c.cookies.get("dc_workstation"), "enrollment"
        bridge = c.post("/api/mobile/bridge-pairing", json={"target_user_id":tenant,"destination":"agenda"})
        assert bridge.status_code == 200, "bridge"
        pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
        claim = c.post("/api/mobile/claim-token", json={"token":bridge.json()["token_code"],"client_public_key_hex":pub})
        assert claim.status_code == 200, "claim"
        body = claim.json()
        assert body["tenant_id"] == tenant == body["user_id"]
        return {"Authorization":"Bearer "+body["access_token"]}
def patch(auth, appointment, action, rev, status):
    with client() as c:
        return c.patch(f"/api/mobile/appointments/{appointment}/status",
                       headers={**auth,"X-Mobile-Action-Id":action},
                       json={"status":status,"expected_revision":rev})
def new_id(): return str(uuid.uuid4())
initial = state(owner, aid)
other_initial = state(foreign, bid)
engine.dispose()
try:
    service.start(False)
    auth = pair("owner",owner)
    auth2 = pair("owner",owner)
    foreign_auth = pair("foreign",foreign)
    need(True,"actual desktop login enrollment and three paired devices")
    bad = patch(foreign_auth,aid,new_id(),initial[0],"EN_ATTENTE")
    missing = patch(foreign_auth,2147483647,new_id(),initial[0],"EN_ATTENTE")
    need(bad.status_code==missing.status_code==404 and bad.json()==missing.json() and state(owner,aid)==initial,
         "foreign and nonexistent appointments indistinguishable")
    action=new_id()
    first=patch(auth,aid,action,initial[0],"EN_ATTENTE")
    committed=state(owner,aid)
    need(first.status_code==200 and committed==(initial[0]+1,"EN_SALLE_ATTENTE",initial[2]+1),
         "status and receipt commit atomically")
    newer_action=new_id()
    newer_res=patch(auth2,aid,newer_action,committed[0],"TERMINE")
    newer=state(owner,aid)
    need(newer_res.status_code==200 and newer==(committed[0]+1,"TERMINE",committed[2]+1),
         "second paired device commits newer revision")
    same=patch(auth,aid,action,initial[0],"EN_ATTENTE")
    need(same.status_code==200 and same.json()==first.json() and state(owner,aid)==newer,
         "duplicate returns original response without stale write")
    conflict=patch(auth,aid,action,newer[0],"PLANIFIE")
    need(conflict.status_code==409 and conflict.json()["detail"]=="MOBILE_STATUS_INTENT_CONFLICT" and state(owner,aid)==newer,
         "changed same-ID intent rejected")
    stale=patch(auth,aid,new_id(),initial[0],"PLANIFIE")
    need(stale.status_code==409 and state(owner,aid)==newer,"first delivery stale revision rejected")
    with client() as c:
        legacy=c.patch(f"/api/mobile/appointments/{aid}/status",headers={**auth,"X-Mobile-Action-Id":new_id()},json={"status":"PLANIFIE"})
    need(legacy.status_code==409 and state(owner,aid)==newer,"legacy unbound intent rejected")
    concurrent_id=new_id()
    with ThreadPoolExecutor(max_workers=2) as ex:
        results=list(ex.map(lambda _:patch(auth,aid,concurrent_id,newer[0],"TERMINE"),range(2)))
    current=state(owner,aid)
    need([r.status_code for r in results]==[200,200] and current==(newer[0]+1,"TERMINE",newer[2]+1),
         "concurrent duplicate exactly one commit")
    with ThreadPoolExecutor(max_workers=2) as ex:
        results=list(ex.map(lambda a:patch(a,aid,new_id(),current[0],"TERMINE"),[auth,auth2]))
    before_fault=state(owner,aid)
    need(sorted(r.status_code for r in results)==[200,409] and before_fault==(current[0]+1,"TERMINE",current[2]+1),
         "concurrent independent devices exactly one write")
    with engine.begin() as conn:
        conn.exec_driver_sql("""CREATE FUNCTION dc_e7_test_abort_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN IF NEW.action = 'MOBILE_APPOINTMENT_STATUS_COMMITTED' THEN RAISE EXCEPTION 'DC_E7_TEST_RECEIPT_ABORT'; END IF; RETURN NEW; END $$""")
        conn.exec_driver_sql("CREATE TRIGGER dc_e7_test_abort_receipt BEFORE INSERT ON audit_logs FOR EACH ROW EXECUTE FUNCTION dc_e7_test_abort_receipt()")
    fault_id=new_id()
    try:
        failure=patch(auth,aid,fault_id,before_fault[0],"PLANIFIE")
        need(failure.status_code==500 and state(owner,aid)==before_fault,"receipt failure rolls back status revision and audit")
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER IF EXISTS dc_e7_test_abort_receipt ON audit_logs")
            conn.exec_driver_sql("DROP FUNCTION IF EXISTS dc_e7_test_abort_receipt()")
    retry=patch(auth,aid,fault_id,before_fault[0],"PLANIFIE")
    restored=state(owner,aid)
    need(retry.status_code==200 and restored==(before_fault[0]+1,"PREVU",before_fault[2]+1),"failed intent can be retried once")
    service.stop()
    service.start(False)
    need(state(owner,aid)==restored,"real API restart preserves committed DB state")
    replay=patch(auth,aid,action,initial[0],"EN_ATTENTE")
    need(replay.status_code==200 and replay.json()==first.json() and state(owner,aid)==restored,"receipt survives restart without stale write")
    with client() as c:
        revoked=c.post("/api/mobile/revoke-device",headers=auth)
    need(revoked.status_code==200 and patch(auth,aid,action,initial[0],"EN_ATTENTE").status_code==401 and state(owner,aid)==restored,
         "revoked device denied even committed receipt")
    need(state(foreign,bid)==other_initial,"foreign cabinet unchanged")
    # Simulate missing historical receipt, not a product retention operation:
    # revision still independently prevents an old action from being applied.
    with database.SessionLocal() as db:
        rows=db.query(models.AuditLog).filter_by(employer_id=owner,action="MOBILE_APPOINTMENT_STATUS_COMMITTED",resource_id=str(aid)).all()
        # Remove only the first synthetic receipt in this disposable DB.
        row=next(r for r in rows if json.loads(r.details.split(":",1)[1])==[aid,initial[0],"EN_ATTENTE"])
        db.delete(row);db.commit()
    lost=patch(auth2,aid,new_id(),initial[0],"EN_ATTENTE")
    need(lost.status_code==409 and state(owner,aid)[:2]==restored[:2],"revision rejects stale intent even without historical receipt")
finally:
    service.stop()
    report["apiStopped"]=service.process is None
    save()
assert len(report["checks"])==17 and all(r["pass"] for r in report["checks"]) and report["apiStopped"]
print("CPV2_E7_PG_17_OF_17_PASS",flush=True)
