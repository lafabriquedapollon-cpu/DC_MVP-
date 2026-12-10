"""Synthetic CI-only CB03 distinct-slot competition, no route overrides."""
import os, json, secrets, socket, subprocess, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
BASE="7fabccad0eb5c75313664a1b912374055e66a833"
assert os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("ENVIRONMENT")=="rehearsal"
assert os.getenv("DIGITALCROWN_ISOLATED_RUNTIME")=="1" and os.getuid()!=0
assert [n for _,n in socket.if_nameindex()]==["lo"]
evid_doc=os.getenv("DC_R33_EVID_DOC01")=="1"
if evid_doc:
    parent="4e3620401f5865ca75d31dbe54b094ded792b7c2"
    assert subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()==parent
    assert subprocess.check_output(["git","rev-parse",parent+"^{tree}"],text=True).strip()=="1d727098b6d466a121b800a5d54908a37f99efb4"
    assert set(subprocess.check_output(["git","diff","--name-only",parent,"HEAD"],text=True).splitlines())=={"lab/cb03_g5_01_http.py",".github/workflows/r33-evid-doc01.yml"}
    print("EVID_DOC01_EXACT_DELTA_PASS",flush=True)
elif os.getenv("DC_R33_INT01_GUARD")=="1":
    parent="51e5c93f1ac098b7d2062c395d8427f6cf3ca889"
    assert subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()==parent
    assert subprocess.check_output(["git","rev-parse",parent+"^{tree}"],text=True).strip()=="6d67cde204ecde7337aa9bb02275cdc41a67bdc2"
    assert set(subprocess.check_output(["git","diff","--name-only",parent,"HEAD"],text=True).splitlines())=={".github/workflows/r33-int01-cb02-j6a-http.yml",".github/workflows/r33-int01-cb02-j6b-browser.yml",".github/workflows/r33-int01-cb03-audit-01.yml",".github/workflows/r33-int01-cb03-g5-01-http.yml",".github/workflows/r33-int01-cb03-g5-01.yml",".github/workflows/r33-int01-lot05-r33-fue-g.yml","lab/cb03_audit_01_http.py","lab/cb03_g5_01_http.py"}
    assert len(subprocess.check_output(["git","diff","--diff-filter=M","--name-only",parent,"HEAD"],text=True).splitlines())==8
    print("R33_INT01_INTERNAL_SCOPE_PASS",flush=True)
else:
    assert subprocess.run(["git","merge-base","--is-ancestor",BASE,"HEAD"],check=False).returncode==0
    assert set(subprocess.check_output(["git","diff","--name-only",BASE,"HEAD"],text=True).splitlines())=={"lab/cb03_g5_01_http.py",".github/workflows/cb03-g5-01-http.yml",".github/workflows/cb03-g5-01.yml","frontend/cb03-g5-01-mainlayout-lab.html","frontend/scripts/cb03-g5-01.mjs","frontend/src/components/CrownBot/CB03G501MainLayoutLab.tsx","frontend/src/components/CrownBot/CrownBotGuidedConversationG5.tsx","backend/routers/bot_cb03_safe_actions.py","frontend/src/components/Layout/MainLayout.tsx","frontend/src/components/CrownBot/CrownBotChat.tsx","backend/routers/bot_cb03_confirm_g2.py"}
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
# CI-only pause after the real final receipt UPDATE and before db.commit.
# Never change SQL, skip a check, or fabricate an HTTP response.
import time
from pathlib import Path
from sqlalchemy import event
from backend.database import engine
lab=Path(os.environ["DC_LAB_ROOT"])
arm=lab/"precommit-arm"
reached=lab/"precommit-reached"
@event.listens_for(engine,"after_cursor_execute")
def precommit_pause(conn,cursor,statement,params,context,executemany):
    sql=statement.strip().lower()
    if not arm.exists() or not sql.startswith("update bot_pending_actions") or "_cb03_receipt" not in str(params):
        return
    assert cursor.rowcount==1
    reached.write_text(str(os.getpid()))
    # Timeout fails the real transaction if the controller does not kill us.
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:time.sleep(.05)
    raise RuntimeError("precommit controller did not terminate process")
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
print("RACE_DB_READY",kind,CURRENT_ALEMBIC_HEAD,flush=True)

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
    print("G501_HTTP_PASS",kind,label,flush=True)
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
def browser_fue(primary, day, owner_client, competitor, service):
    """Actual G5 component -> FastAPI -> independent DB reads; no clinical API stubs."""
    from playwright.sync_api import sync_playwright, expect
    base=str(primary.base_url).rstrip("/")
    front="http://127.0.0.1:5173"
    evidence=root/"browser-evidence"
    evidence.mkdir()
    report["browser"]={"scope":"actual MainLayout/G5; owner reuses real HTTP login/enrollment, secretary fresh real HTTP login; /auth/me verified in browser context and wrapper; no full LoginPage or ProtectedRoute; headless Chromium", "scenarios":[], "screenshots":[]}
    env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","XDG_CONFIG_HOME","XDG_RUNTIME_DIR","XDG_DATA_HOME") if k in os.environ}
    env.update(VITE_API_URL=base,VITE_CB03_G501_MAINLAYOUT_LAB="true",VITE_CB03_G501_REAL_HTTP_LAB="true",
        VITE_CB03_G501_SYNTHETIC_OWNER_ID=str(owner_id),VITE_CB03_G501_SYNTHETIC_SECRETARY_ID=str(secretary_id),
        VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED="true",VITE_CROWN_BOT_ASSOCIATE_SIDECAR_ENABLED="true",
        VITE_CROWN_BOT_GUIDED_NLU_ENABLED="true",VITE_CROWN_BOT_CB03_G3_ENABLED="true",
        VITE_CROWN_BOT_CB03_CHAT_ENABLED="true",VITE_CROWN_BOT_CB03_DOCUMENT_HANDOFF_ENABLED="true",VITE_CB03_G4_NATIVE_A11Y_LAB="true",VITE_ENABLE_HTTPS="false")
    vite=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173","--strictPort"],cwd="frontend",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(trust_env=False,timeout=2) as readiness:
            for _ in range(100):
                try:
                    if readiness.get(front+"/cb03-g5-01-mainlayout-lab.html").status_code==200:break
                except httpx.HTTPError:pass
                assert vite.poll() is None,"Vite exited"
                time.sleep(.3)
            else:raise AssertionError("Vite not ready")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["DC_CHROME"],headless=True,args=["--disable-background-networking","--disable-sync","--disable-quic","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            workstation=None
            try:
                for role,actor,actor_id,offset in (("dentist","owner",owner_id,7),("secretary","secretary",secretary_id,14)):
                    ctx=browser.new_context(viewport={"width":1280,"height":900},service_workers="block")
                    # Four API logins + ONE actual LoginPage submission later.
                    # Reuse genuine credentials for both LAB browser roles.
                    # Never reset the persisted 5-attempt/600s login protection.
                    actor_client=owner_client if actor=="owner" else competitor
                    auth=actor_client.headers["Authorization"]
                    assert auth.startswith("Bearer ")
                    token=auth.removeprefix("Bearer ")
                    if actor=="owner":
                        owner_cookie=next(c for c in owner_client.cookies.jar if c.name=="dc_workstation")
                        need(bool(token) and bool(owner_cookie.value) and owner_cookie.has_nonstandard_attr("HttpOnly"),"BROWSER_OWNER_SESSION_FROM_REAL_HTTP")
                        ctx.add_cookies([{"name":"dc_workstation","value":owner_cookie.value,"url":base,"httpOnly":True,"secure":owner_cookie.secure}])
                        workstation=[c for c in ctx.cookies(base) if c["name"]=="dc_workstation"]
                        need(len(workstation)==1 and workstation[0]["httpOnly"],"BROWSER_OWNER_WORKSTATION")
                    else:
                        need(bool(token) and workstation is not None,"BROWSER_SECRETARY_SESSION_FROM_REAL_HTTP")
                        ctx.add_cookies(workstation)
                    profile=ctx.request.get(base+"/api/auth/me",headers={"Authorization":"Bearer "+token})
                    need(profile.status==200 and profile.json()["id"]==actor_id and profile.json()["email"]==f"cb03-{actor}@example.com","BROWSER_REAL_PROFILE_"+role)
                    ctx.add_init_script("localStorage.setItem('token',"+json.dumps(token)+");")
                    page=ctx.new_page()
                    calls=[]
                    page_errors=[]
                    fault={"id":None,"receipt":None,"attempts":0}
                    page.on("pageerror",lambda e:page_errors.append(type(e).__name__))
                    def guard(route):
                        u=urlsplit(route.request.url)
                        origin=f"{u.scheme}://{u.netloc}"
                        if origin not in (base,front):return route.abort()
                        if origin==base and route.request.method not in ("GET","HEAD","OPTIONS") and u.path not in ("/api/bot/guided/prepare-appointment","/api/bot/guided/prepare-status","/api/bot/guided/confirm","/api/bot/guided/document-handoff") and not (u.path.startswith("/api/bot/guided/actions/") and u.path.endswith("/cancel")):
                            return route.abort()
                        if origin==base and route.request.method=="POST" and u.path=="/api/bot/guided/confirm" and fault["id"] is not None:
                            # Forward exactly once to the REAL backend. Drop only the
                            # response after the server returned its committed receipt.
                            assert route.request.post_data_json=={"preparation_id":fault["id"],"confirm":True}
                            assert fault["attempts"]==0
                            fault["attempts"]+=1
                            upstream=route.fetch(max_retries=0,max_redirects=0,timeout=30000)
                            assert upstream.status==200
                            body=upstream.json()
                            assert body["preparation_id"]==fault["id"] and body["status"]=="executed"
                            fault["receipt"]=body["result"]
                            upstream.dispose()
                            return route.abort("failed")
                        return route.continue_()
                    ctx.route("**/*",guard)
                    def observe(req):
                        u=urlsplit(req.url)
                        if u.path.startswith("/api/bot/guided/") and req.method!="OPTIONS" and u.path!="/api/bot/guided/practitioners":
                            calls.append((req.method,u.path))
                    page.on("request",observe)
                    page.goto(front+"/cb03-g5-01-mainlayout-lab.html?role="+role,wait_until="load",timeout=60000)
                    expect(page.locator("[data-cb03-g501-workspace]")).to_have_attribute("data-role",role,timeout=30000)
                    page.get_by_role("button",name="Ouvrir CrownBot",exact=True).click()
                    panel=page.get_by_role("region",name="Conversation Crown Bot — actions guidées CB-03")
                    panel.wait_for(timeout=20000)
                    draft=panel.get_by_role("textbox",name="Votre message à Crown Bot")
                    submit=panel.get_by_role("button",name="Envoyer",exact=True)
                    ack=panel.get_by_role("checkbox",name="J’ai vérifié le patient, la date, le rendez-vous et l’opération.")
                    confirm=panel.get_by_role("button",name="Confirmer explicitement cette action")
                    verify=panel.get_by_role("button",name="Vérifier l’état (lecture seule)")
                    if role=="secretary":
                        choice=panel.get_by_label("Praticien pour le RDV")
                        expect(choice.locator(f'option[value="{owner_id}"]')).to_have_count(1)
                        expect(choice).to_have_value("")
                        choice.select_option(str(owner_id))
                        need(choice.input_value()==str(owner_id),"BROWSER_EXPLICIT_PRACTITIONER")
                    def shot(label):
                        file=label+".png"
                        page.screenshot(path=str(evidence/file))
                        report["browser"]["screenshots"].append({"file":file,"sha256":hashlib.sha256((evidence/file).read_bytes()).hexdigest()})
                    for doc in ("devis","ordonnance"):
                        initial=document_oracle()
                        calls.clear()
                        attempts=[]
                        def capture_write(req):
                            u=urlsplit(req.url)
                            if f"{u.scheme}://{u.netloc}"==base and req.method not in ("GET","HEAD","OPTIONS"):
                                attempts.append((req.method,u.path))
                        page.on("request",capture_write)
                        endpoint="/api/bot/guided/document-handoff"
                        phrase="Ouvrir un devis pour Mme Benali" if doc=="devis" else "Ouvrir une ordonnance pour Mme Benali"
                        draft.fill(phrase)
                        with page.expect_response(lambda r:urlsplit(r.url).path==endpoint and r.request.method=="POST") as pr:
                            submit.click()
                        response=pr.value
                        if role=="secretary":
                            need(response.status==403,"DOC_R10_DENIED_"+role+"_"+doc)
                            expect(panel.get_by_text("Crown Bot : Session verrouillée ou accès refusé. Ouvrez une nouvelle session autorisée.",exact=True)).to_be_visible()
                            expect(panel.get_by_role("button",name="Confirmer et ouvrir le brouillon")).to_have_count(0)
                            need(document_oracle()==initial,"DOC_R10_DENIED_NO_MUTATION_"+doc)
                            shot("doc-denied-"+role+"-"+doc)
                        else:
                            need(response.status==200 and response.json()["status"]=="verified","DOC_R10_VERIFIED_"+doc)
                            card=panel.locator('[aria-label="Document à ouvrir"]')
                            consent=card.get_by_role("checkbox",name="J’ai vérifié le patient et le type de document.")
                            open_button=card.get_by_role("button",name="Confirmer et ouvrir le brouillon")
                            expect(card).to_be_visible()
                            expect(open_button).to_be_disabled()
                            expect(consent).not_to_be_checked()
                            need(document_oracle()==initial,"DOC_R10_PREVIEW_NO_MUTATION_"+doc)
                            shot("doc-prepared-"+doc)
                            # EVID-DOC-01: observe actual requests before the explicit handoff.
                            doc_responses=[]
                            doc_pending=set()
                            doc_failed=[]
                            doc_error_start=len(page_errors)
                            def doc_request(req):
                                u=urlsplit(req.url)
                                if f"{u.scheme}://{u.netloc}"==base:
                                    doc_pending.add(req)
                            def doc_response(res):
                                u=urlsplit(res.url)
                                if f"{u.scheme}://{u.netloc}"==base:
                                    doc_responses.append((res.request.method,u.path,res.status))
                            def doc_finished(req):
                                doc_pending.discard(req)
                            def doc_failure(req):
                                u=urlsplit(req.url)
                                if f"{u.scheme}://{u.netloc}"==base:
                                    doc_failed.append((req.method,u.path))
                                doc_pending.discard(req)
                            if evid_doc:
                                page.on("request",doc_request)
                                page.on("response",doc_response)
                                page.on("requestfinished",doc_finished)
                                page.on("requestfailed",doc_failure)
                            consent.check()
                            with page.expect_response(lambda r:urlsplit(r.url).path==endpoint and r.request.method=="POST") as confirmed:
                                open_button.click()
                            receipt=confirmed.value
                            need(receipt.status==200 and receipt.json()["status"]=="authorized" and receipt.json()["patient"]==response.json()["patient"],"DOC_R10_CONFIRM_"+doc)
                            tab=page.locator('[aria-label="Types de documents"]').get_by_role("button",name="Devis" if doc=="devis" else "Ordonnance",exact=True)
                            expect(tab).to_have_attribute("aria-pressed","true",timeout=60000)
                            if evid_doc:
                                patient_id=receipt.json()["patient"]["id"]
                                required={"/api/patients/"+str(patient_id),"/api/patients/_clinic/practitioners","/api/patients/"+str(patient_id)+"/practitioner"}
                                if doc=="ordonnance":
                                    required.add("/api/patients/"+str(patient_id)+"/clinical-context")
                                ready={"document":doc,"requiredGetPaths":sorted(required),"responses":doc_responses,"failedRequests":doc_failed,"status":"FAIL"}
                                report["browser"].setdefault("editorReadiness",[]).append(ready)
                                try:
                                    content=page.locator('[data-tour="document-hub-content"]')
                                    expect(content).to_be_visible(timeout=60000)
                                    expect(page.get_by_text("BENALI SYNTHETIC",exact=True).first).to_be_visible(timeout=30000)
                                    author=page.get_by_role("combobox",name="Auteur clinique du document")
                                    expect(author).to_be_enabled(timeout=30000)
                                    expect(author).to_have_value(str(owner_id),timeout=30000)
                                    if doc=="devis":
                                        expect(content.locator('[aria-label="Parcours du document"]')).to_be_visible(timeout=30000)
                                    else:
                                        expect(content.locator('[data-clinical-context-summary="compact"]')).to_be_visible(timeout=30000)
                                        expect(content.locator('[data-prescription-intelligence-studio="v1"]')).to_be_visible(timeout=30000)
                                        expect(content.get_by_role("button",name="Ajouter une ligne",exact=True)).to_be_enabled(timeout=30000)
                                    deadline=time.monotonic()+30
                                    quiet_since=None
                                    while time.monotonic()<deadline:
                                        good={path for method,path,status in doc_responses if method=="GET" and 200<=status<300}
                                        if required<=good and not doc_pending:
                                            if quiet_since is None:quiet_since=time.monotonic()
                                            if time.monotonic()-quiet_since>=1:break
                                        else:quiet_since=None
                                        page.wait_for_timeout(100)
                                    else:raise AssertionError("EVID_DOC01 required GET/quiet window not attained")
                                    need(required<=good,"EVID_DOC01_REQUIRED_GET_"+doc)
                                    need(not doc_failed and all(200<=status<400 for _,_,status in doc_responses),"EVID_DOC01_NO_HTTP_ERROR_"+doc)
                                    need(len(page_errors)==doc_error_start,"EVID_DOC01_NO_JS_ERROR_"+doc)
                                    expect(page.get_by_text("Erreur Serveur (500)",exact=True)).to_have_count(0)
                                    expect(page.get_by_text("Serveur injoignable",exact=True)).to_have_count(0)
                                    expect(page.get_by_text("Dossier patient introuvable ou accès non autorisé.",exact=True)).to_have_count(0)
                                    if doc=="ordonnance":
                                        expect(content.get_by_text("Contexte non chargé. Aucune valeur n’est supposée.",exact=False)).to_have_count(0)
                                    ready["status"]="PASS"
                                    shot("evid-doc01-ready-"+doc)
                                    print("EVID_DOC01_EDITOR_READY",kind,doc,flush=True)
                                finally:
                                    for event,callback in (("request",doc_request),("response",doc_response),("requestfinished",doc_finished),("requestfailed",doc_failure)):
                                        page.remove_listener(event,callback)
                                    if ready["status"]!="PASS":
                                        shot("evid-doc01-failed-"+doc)
                                        print("EVID_DOC01_EDITOR_DIAGNOSTIC",json.dumps(ready),flush=True)
                            else:
                                shot("doc-opened-"+doc)
                            final=document_oracle()
                            # Read audits can be appended by actual patient GET.
                            need({k:v for k,v in final.items() if "audit" not in k}=={k:v for k,v in initial.items() if "audit" not in k},"DOC_R10_EDITOR_NO_MUTATION_"+doc)
                            page.get_by_role("button",name="Retour au laboratoire").click()
                            expect(page.locator("[data-cb03-g501-workspace]")).to_be_visible(timeout=30000)
                            page.get_by_role("button",name="Ouvrir CrownBot",exact=True).click()
                            expect(panel).to_be_visible()
                        need(attempts==[("POST",endpoint)]*(1 if role=="secretary" else 2) and calls==attempts,"DOC_R10_NO_GENERATION_OR_LEGACY_"+role+"_"+doc)
                        page.remove_listener("request",capture_write)
                    report["browser"]["documentOpening"]="REAL_DOCUMENT_HUB_OWNER_AND_DENIED_SECRETARY"
                    appt=None
                    for mode in ("appointment","status"):
                        name=role+"_"+mode
                        before=counts()
                        calls.clear()
                        text=(f"Prépare un RDV le {(day+timedelta(days=offset)).isoformat()} à 10h pour Mme Benali contrôle" if mode=="appointment" else f"Statut RDV {appt} en salle d'attente")
                        draft.fill(text)
                        with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/prepare-"+mode and r.request.method=="POST") as pending:
                            submit.click()
                        res=pending.value
                        need(res.status==200,"BROWSER_PREPARE_"+name)
                        data=res.json()
                        action_id=data["preparation_id"]
                        expect(panel.get_by_text("Préparation vérifiée · non exécutée",exact=True)).to_be_visible()
                        expect(confirm).to_be_disabled()
                        need(data["status"]=="prepared" and data["executable"] is False and counts()==(before[0],before[1]+1,before[2]),"BROWSER_NO_WRITE_BEFORE_CONSENT_"+name)
                        with oracle_session() as db:
                            action=db.get(models.BotPendingAction,action_id)
                            need(action.status=="prepared" and action.user_id==actor_id and action.employer_id==owner_id,"BROWSER_SCOPED_PREPARATION_"+name)
                            if mode=="status":
                                row=db.get(models.Appointment,appt)
                                need(row.clinical_revision==data["summary"]["expected_revision"] and row.status.name==data["summary"]["expected_status"],"BROWSER_STATUS_UNCHANGED_"+name)
                        shot(name+"-prepared")
                        ack.check()
                        with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/confirm" and r.request.method=="POST") as pending:
                            confirm.click()
                        res=pending.value
                        need(res.status==200,"BROWSER_CONFIRM_"+name)
                        receipt=res.json()["result"]
                        appt=receipt["appointment_id"]
                        expected="CREATED" if mode=="appointment" else "EN_SALLE_ATTENTE"
                        need(receipt["status"]==expected,"BROWSER_RECEIPT_"+name)
                        expect(panel.get_by_text(f"Crown Bot : Action exécutée et vérifiée · RDV #{appt} · {expected}.",exact=True)).to_be_visible()
                        expect(panel.get_by_text("Exécution déjà vérifiée · aucune répétition",exact=True)).to_be_visible()
                        expect(confirm).to_have_count(0)
                        after=counts()
                        need(after==(before[0]+(mode=="appointment"),before[1]+1,before[2]+1),"BROWSER_ATOMIC_COUNTS_"+name)
                        with oracle_session() as db:
                            action=db.get(models.BotPendingAction,action_id)
                            row=db.get(models.Appointment,appt)
                            audit=db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=action_id,user_id=actor_id,employer_id=owner_id).count()
                            need(action.status=="executed" and action.params_json["_cb03_receipt"]==receipt and audit==1 and row.employer_id==owner_id,"BROWSER_DURABLE_RECEIPT_AUDIT_"+name)
                            if mode=="status":
                                need(row.status.name==expected and row.clinical_revision>data["summary"]["expected_revision"],"BROWSER_DURABLE_REVISION_"+name)
                        shot(name+"-executed")
                        with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/actions/"+action_id and r.request.method=="GET") as pending:
                            verify.click()
                        res=pending.value
                        need(res.status==200 and res.json()["result"]==receipt and res.json()["safe_to_retry_automatically"] is False,"BROWSER_READ_ONLY_RECEIPT_"+name)
                        expect(panel.get_by_text(f"Crown Bot : Reçu retrouvé en lecture seule : action exécutée et vérifiée · RDV #{appt} · {expected}.",exact=True)).to_be_visible()
                        need(counts()==after and calls==[("POST","/api/bot/guided/prepare-"+mode),("POST","/api/bot/guided/confirm"),("GET","/api/bot/guided/actions/"+action_id)],"BROWSER_EXACT_HTTP_NO_RETRY_"+name)
                        shot(name+"-reconciled")
                        report["browser"]["scenarios"].append(name)
                    if role=="dentist":
                        # Lifecycle: local abandon and remount, then server TTL/RBAC.
                        # Only expiry timestamp is aged in the disposable fixture;
                        # no clinical row, status, receipt or audit is fabricated.
                        for life,delta in (("abandon",1),("remount",2)):
                            life_before=counts()
                            calls.clear()
                            draft.fill(f"Prépare un RDV le {(day+timedelta(days=delta)).isoformat()} à 10h pour Mme Benali contrôle")
                            with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/prepare-appointment" and r.request.method=="POST") as pending:
                                submit.click()
                            res=pending.value
                            need(res.status==200 and res.json()["status"]=="prepared","LIFE_PREPARE_"+life)
                            life_id=res.json()["preparation_id"]
                            expect(panel.get_by_text("Préparation vérifiée · non exécutée",exact=True)).to_be_visible()
                            ack.check()
                            expect(confirm).to_be_enabled()
                            shot("life-"+life+"-prepared")
                            if life=="abandon":
                                cancel_path="/api/bot/guided/actions/"+life_id+"/cancel"
                                with page.expect_response(lambda r:urlsplit(r.url).path==cancel_path and r.request.method=="POST") as cancelled:
                                    panel.get_by_role("button",name="Abandonner sans exécuter").click()
                                need(cancelled.value.status==200 and cancelled.value.json()["status"]=="cancelled","FINAL_CANCEL_HTTP")
                                expect(panel.get_by_text("Crown Bot : Proposition annulée par le serveur. Aucune exécution clinique.",exact=True)).to_be_visible()
                            else:
                                page.get_by_role("button",name="Fermer Crown Bot",exact=True).click()
                                expect(panel).to_have_count(0)
                                page.get_by_role("button",name="Ouvrir CrownBot",exact=True).click()
                                expect(panel).to_be_visible()
                            expect(confirm).to_have_count(0)
                            expect(ack).to_have_count(0)
                            expect(draft).to_be_enabled()
                            expect(draft).to_have_value("")
                            expect(panel.get_by_text("Préparation vérifiée · non exécutée",exact=True)).to_have_count(0)
                            need(counts()==(life_before[0],life_before[1]+1,life_before[2]) and calls==[("POST","/api/bot/guided/prepare-appointment")]+([("POST",cancel_path)] if life=="abandon" else []),"LIFE_NO_CONFIRM_"+life)
                            shot("life-"+life+"-cleared")
                            read=owner_client.get("/api/bot/guided/actions/"+life_id)
                            need(read.status_code==200 and read.json()["status"]==("cancelled" if life=="abandon" else "prepared") and read.json()["safe_to_retry_automatically"] is False,"LIFE_SERVER_STATE_"+life)
                            need(competitor.get("/api/bot/guided/actions/"+life_id).status_code==404,"LIFE_OTHER_ACTOR_GET_DENIED_"+life)
                            need(competitor.post("/api/bot/guided/confirm",json={"preparation_id":life_id,"confirm":True}).status_code==404,"LIFE_OTHER_ACTOR_CONFIRM_DENIED_"+life)
                            need(owner_client.post("/api/bot/execute",json={"pending_action_id":life_id}).status_code==409,"LIFE_LEGACY_EXECUTE_DENIED_"+life)
                            need(competitor.post("/api/bot/guided/actions/"+life_id+"/cancel").status_code==404,"FINAL_CANCEL_OTHER_ACTOR_"+life)
                            if life=="abandon":
                                need(owner_client.post("/api/bot/guided/confirm",json={"preparation_id":life_id,"confirm":True}).status_code==409,"FINAL_CANCEL_CANNOT_CONFIRM")
                                need(owner_client.post(cancel_path).status_code==409,"FINAL_CANCEL_NO_REPLAY")
                                with oracle_session() as db:
                                    action=db.get(models.BotPendingAction,life_id)
                                    need(action.status=="cancelled" and action.expires_at>datetime.utcnow() and "_cb03_receipt" not in action.params_json and db.query(models.AuditLog).filter_by(action="CB03_ACTION_CANCELLED",resource_id=life_id).count()==1,"FINAL_CANCEL_DURABLE_AUDIT")
                            else:
                                with oracle_session() as db:
                                    action=db.get(models.BotPendingAction,life_id)
                                    need(action.status=="prepared" and action.expires_at>datetime.utcnow(),"LIFE_REAL_TTL_"+life)
                                    action.expires_at=datetime.utcnow()-timedelta(seconds=1)
                                    db.commit()
                                read=owner_client.get("/api/bot/guided/actions/"+life_id)
                                need(read.status_code==200 and read.json()["status"]=="expired" and read.json()["result"] is None and read.json()["safe_to_retry_automatically"] is False,"LIFE_EXPIRED_GET_"+life)
                                need(owner_client.post("/api/bot/guided/confirm",json={"preparation_id":life_id,"confirm":True}).status_code==410,"LIFE_EXPIRED_CONFIRM_DENIED_"+life)
                                need(owner_client.post("/api/bot/guided/actions/"+life_id+"/cancel").status_code==410,"FINAL_CANCEL_EXPIRED")
                            need(counts()==(life_before[0],life_before[1]+1,life_before[2]),"LIFE_NO_CLINICAL_WRITE_"+life)
                            report["browser"]["scenarios"].append("life_"+life)
                    # Real conflict and post-commit response loss; keep all nominal
                    # assertions and reuse the existing authenticated isolated browser.
                    if role=="dentist":
                        for scenario,offset_negative in (("lost_ack",21),("conflict",28)):
                            name="dentist_"+scenario
                            before=counts()
                            calls.clear()
                            utterance=f"Prépare un RDV le {(day+timedelta(days=offset_negative)).isoformat()} à 10h pour Mme Benali contrôle"
                            draft.fill(utterance)
                            with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/prepare-appointment" and r.request.method=="POST") as pending:
                                submit.click()
                            res=pending.value
                            need(res.status==200 and res.json()["status"]=="prepared","NEG_PREPARE_"+name)
                            prepared_data=res.json()
                            aid=prepared_data["preparation_id"]
                            expect(panel.get_by_text("Préparation vérifiée · non exécutée",exact=True)).to_be_visible()
                            expect(confirm).to_be_disabled()
                            need(counts()==(before[0],before[1]+1,before[2]),"NEG_NO_WRITE_BEFORE_CONSENT_"+name)
                            with oracle_session() as db:
                                action=db.get(models.BotPendingAction,aid)
                                need(action.status=="prepared" and action.user_id==actor_id and action.employer_id==owner_id,"NEG_SCOPED_PREPARATION_"+name)
                            shot(name+"-prepared")
                            if scenario=="conflict":
                                # Second real actor wins the same slot after browser preparation.
                                # No direct DB mutation and no artificial HTTP 409.
                                comp=competitor.post("/api/bot/guided/prepare-appointment",json={"utterance":utterance,"duration_minutes":prepared_data["summary"]["duration_minutes"],"praticien_id":owner_id})
                                need(comp.status_code==200 and comp.json()["status"]=="prepared","NEG_COMPETITOR_PREPARED")
                                cid=comp.json()["preparation_id"]
                                need(cid!=aid and comp.json()["summary"]["datetime_start"]==prepared_data["summary"]["datetime_start"] and counts()==(before[0],before[1]+2,before[2]),"NEG_SAME_SLOT_NO_RESERVATION")
                                won=competitor.post("/api/bot/guided/confirm",json={"preparation_id":cid,"confirm":True})
                                need(won.status_code==200 and won.json()["result"]["status"]=="CREATED","NEG_COMPETITOR_COMMITTED")
                                winner=won.json()["result"]["appointment_id"]
                                expected_counts=(before[0]+1,before[1]+2,before[2]+1)
                                need(counts()==expected_counts,"NEG_WINNER_ATOMIC_COUNTS")
                            else:
                                fault.update(id=aid,receipt=None,attempts=0)
                                expected_counts=(before[0]+1,before[1]+1,before[2]+1)
                            success_text=panel.get_by_text("Crown Bot : Action exécutée et vérifiée",exact=False)
                            prior_success=success_text.count()
                            ack.check()
                            if scenario=="conflict":
                                with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/confirm" and r.request.method=="POST") as pending:
                                    confirm.click()
                                need(pending.value.status==409,"NEG_REAL_HTTP_409")
                            else:
                                confirm.click()
                            expect(panel.get_by_role("alert")).to_have_text("Résultat incertain. Utilisez uniquement « Vérifier l’état » (GET). Ne confirmez pas deux fois.",timeout=30000)
                            expect(panel.get_by_text("Résultat à réconcilier · ne pas confirmer une deuxième fois",exact=True)).to_be_visible()
                            expect(confirm).to_have_count(0)
                            expect(draft).to_be_disabled()
                            need(success_text.count()==prior_success,"NEG_NO_OPTIMISTIC_SUCCESS_"+name)
                            need(counts()==expected_counts,"NEG_ATOMIC_COUNTS_"+name)
                            with oracle_session() as db:
                                action=db.get(models.BotPendingAction,aid)
                                audits=db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=aid,user_id=actor_id,employer_id=owner_id).count()
                                if scenario=="lost_ack":
                                    receipt=fault["receipt"]
                                    need(fault["attempts"]==1 and receipt is not None and receipt["status"]=="CREATED","NEG_REAL_COMMIT_RESPONSE_DROPPED")
                                    row=db.get(models.Appointment,receipt["appointment_id"])
                                    need(action.status=="executed" and action.params_json["_cb03_receipt"]==receipt and audits==1 and row.employer_id==owner_id,"NEG_LOST_ACK_DURABLE_RECEIPT_AUDIT")
                                else:
                                    row=db.get(models.Appointment,winner)
                                    winning_action=db.get(models.BotPendingAction,cid)
                                    need(action.status=="prepared" and "_cb03_receipt" not in action.params_json and audits==0 and winning_action.status=="executed" and row.employer_id==owner_id,"NEG_CONFLICT_ROLLBACK")
                                    need(db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=cid,user_id=secretary_id,employer_id=owner_id).count()==1,"NEG_WINNER_SINGLE_AUDIT")
                            shot(name+"-uncertain")
                            if scenario=="lost_ack":
                                old_pid,exit_code=service.stop()
                                need(exit_code==-9,"OUTAGE_API_PROCESS_KILLED")
                                try:
                                    with httpx.Client(trust_env=False,timeout=2) as probe:
                                        probe.get(base+"/api/auth/me")
                                except httpx.ConnectError:
                                    need(True,"OUTAGE_NO_HTTP_LISTENER")
                                else:need(False,"OUTAGE_NO_HTTP_LISTENER")
                                verify.click()
                                expect(panel.get_by_role("alert")).to_have_text("Lecture de suivi indisponible. Ne répétez pas la confirmation.",timeout=30000)
                                expect(verify).to_be_enabled()
                                expect(confirm).to_have_count(0)
                                need(counts()==expected_counts and calls==[("POST","/api/bot/guided/prepare-appointment"),("POST","/api/bot/guided/confirm"),("GET","/api/bot/guided/actions/"+aid)],"OUTAGE_FAILED_GET_NO_RETRY")
                                shot(name+"-api-down")
                                service.start()
                                need(service.process.pid!=old_pid,"OUTAGE_NEW_API_PROCESS")
                                engine.dispose()
                                with oracle_session() as db:
                                    action=db.get(models.BotPendingAction,aid)
                                    row=db.get(models.Appointment,receipt["appointment_id"])
                                    need(action.status=="executed" and action.params_json["_cb03_receipt"]==receipt and row.employer_id==owner_id and db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=aid).count()==1,"OUTAGE_RESTART_DURABLE")
                            with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/actions/"+aid and r.request.method=="GET") as pending:
                                verify.click()
                            res=pending.value
                            result=res.json()
                            need(res.status==200 and result["preparation_id"]==aid and result["safe_to_retry_automatically"] is False,"NEG_READ_ONLY_GET_"+name)
                            if scenario=="lost_ack":
                                need(result["status"]=="executed" and result["result"]==receipt and result["manual_reconciliation_required"] is False,"NEG_LOST_ACK_RECONCILED")
                                expect(panel.get_by_text(f"Crown Bot : Reçu retrouvé en lecture seule : action exécutée et vérifiée · RDV #{receipt['appointment_id']} · CREATED.",exact=True)).to_be_visible()
                                expect(panel.get_by_text("Exécution déjà vérifiée · aucune répétition",exact=True)).to_be_visible()
                                fault["id"]=None
                            else:
                                need(result["status"]=="prepared" and result["result"] is None,"NEG_CONFLICT_NO_RECEIPT")
                                expect(panel.get_by_text("Crown Bot : État serveur : prepared. Aucune nouvelle confirmation automatique ; vérification manuelle si nécessaire.",exact=True)).to_be_visible()
                                expect(draft).to_be_disabled()
                            expect(confirm).to_have_count(0)
                            expected_calls=[("POST","/api/bot/guided/prepare-appointment"),("POST","/api/bot/guided/confirm")]+[("GET","/api/bot/guided/actions/"+aid)]*(2 if scenario=="lost_ack" else 1)
                            need(counts()==expected_counts and calls==expected_calls,"NEG_EXACT_HTTP_NO_RETRY_"+name)
                            shot(name+"-reconciled")
                            report["browser"]["scenarios"].append(name)
                    need(not page_errors,"BROWSER_NO_PAGE_ERRORS_"+role)
                    ctx.close()
                # Actual App entry, actual login form and ProtectedRoute. Reuse
                # the genuinely enrolled workstation, not an injected auth store.
                # Previous outage has already restarted the isolated API; never
                # reset or bypass the login limiter for this qualification.
                ctx=browser.new_context(viewport={"width":1280,"height":900},service_workers="block")
                ctx.add_cookies(workstation)
                page=ctx.new_page()
                full_writes=[]
                def full_guard(route):
                    u=urlsplit(route.request.url)
                    origin=f"{u.scheme}://{u.netloc}"
                    if origin not in (base,front):return route.abort()
                    if origin==base and route.request.method not in ("GET","HEAD","OPTIONS"):
                        full_writes.append((route.request.method,u.path))
                        if u.path not in ("/api/auth/login","/api/auth/refresh","/api/auth/logout","/api/bot/guided/document-handoff"):
                            return route.abort()
                    return route.continue_()
                ctx.route("**/*",full_guard)
                page.goto(front+"/dashboard",wait_until="domcontentloaded",timeout=60000)
                expect(page).to_have_url(front+"/login",timeout=60000)
                expect(page.locator('input[type="email"]')).to_be_visible(timeout=60000)
                need(not page.get_by_role("button",name="Ouvrir CrownBot",exact=True).count(),"FINAL_APP_ANONYMOUS_DENIED")
                def full_shot(label):
                    file=label+".png"
                    page.screenshot(path=str(evidence/file))
                    report["browser"]["screenshots"].append({"file":file,"sha256":hashlib.sha256((evidence/file).read_bytes()).hexdigest()})
                full_shot("final-app-anonymous")
                page.locator('input[type="email"]').fill("cb03-owner@example.com")
                page.locator('input[type="password"]').fill(password)
                with page.expect_response(lambda r:urlsplit(r.url).path=="/api/auth/login" and r.request.method=="POST") as login:
                    page.get_by_role("button",name="Se connecter",exact=True).click()
                need(login.value.status==200,"FINAL_APP_REAL_LOGIN")
                need(sum(path=="/api/auth/login" for _,path in full_writes)==1,"FINAL_APP_ONE_UI_LOGIN_BUDGET")
                expect(page).to_have_url(front+"/dashboard",timeout=60000)
                launch=page.get_by_role("button",name="Ouvrir CrownBot",exact=True)
                expect(launch).to_be_visible(timeout=60000)
                launch.click()
                panel=page.get_by_role("region",name="Conversation Crown Bot — actions guidées CB-03")
                expect(panel).to_be_visible()
                draft=panel.get_by_role("textbox",name="Votre message à Crown Bot")
                draft.fill("Ouvrir un devis pour Mme Benali")
                panel.get_by_role("button",name="Envoyer",exact=True).click()
                card=panel.locator('[aria-label="Document à ouvrir"]')
                expect(card).to_be_visible(timeout=30000)
                ack=card.get_by_role("checkbox",name="J’ai vérifié le patient et le type de document.")
                button=card.get_by_role("button",name="Confirmer et ouvrir le brouillon")
                expect(button).to_be_disabled()
                ack.focus()
                page.keyboard.press("Space")
                expect(ack).to_be_checked()
                expect(button).to_be_enabled()
                full_shot("final-app-owner-consent")
                # Desktop authentication intentionally gives HttpOnly access
                # cookies precedence over bearer headers. Rotate the real
                # secretary session through the canonical refresh endpoint,
                # which issues both cookies; never spoof a user or bypass
                # the login limiter. This is a LAB credential transition.
                secretary_refresh=competitor.cookies.get("refresh_token")
                need(bool(secretary_refresh),"FINAL_APP_REAL_STAFF_REFRESH_CREDENTIAL")
                with page.expect_response(lambda r:urlsplit(r.url).path=="/api/auth/refresh" and r.request.method=="POST") as refreshed:
                    result=page.evaluate("""async ({base,refresh}) => {
                        const response=await fetch(base+'/api/auth/refresh',{
                            method:'POST',credentials:'include',
                            headers:{'Content-Type':'application/json'},
                            body:JSON.stringify({refresh_token:refresh})
                        });
                        if (!response.ok) return {status:response.status};
                        const data=await response.json();
                        if (!data.access_token || !data.refresh_token) return {status:0};
                        localStorage.setItem('token',data.access_token);
                        localStorage.setItem('refresh_token',data.refresh_token);
                        return {status:response.status};
                    }""",{"base":base,"refresh":secretary_refresh})
                need(refreshed.value.status==200 and result["status"]==200,"FINAL_APP_REAL_STAFF_REFRESH")
                profile=ctx.request.get(base+"/api/auth/me")
                need(profile.status==200 and profile.json()["id"]==secretary_id and profile.json()["role"]=="SECRETAIRE","FINAL_APP_COOKIE_PRINCIPAL")
                need(any(c["name"]=="access_token" and c["httpOnly"] for c in ctx.cookies(base)),"FINAL_APP_HTTPONLY_PRESERVED")
                page.evaluate("""async () => {
                    const {useAuthStore}=await import('/src/stores/useAuthStore.ts');
                    await useAuthStore.getState().checkAuth();
                }""")
                need(page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().user?.id""")==secretary_id,"FINAL_APP_PRINCIPAL_REAL")
                # If the keyed layout resets to closed, reopen only AFTER
                # asserting that the old consent/card is absent. Do not close
                # the old panel ourselves and thereby hide a failed scrub.
                expect(panel.locator('[aria-label="Document à ouvrir"]')).to_have_count(0)
                if not panel.is_visible():
                    expect(launch).to_be_visible(timeout=30000)
                    launch.click()
                expect(panel).to_be_visible()
                expect(panel.locator('[aria-label="Document à ouvrir"]')).to_have_count(0)
                expect(panel.get_by_role("textbox",name="Votre message à Crown Bot")).to_have_value("")
                need(not panel.get_by_text("SYNTHETIC BENALI",exact=False).count(),"FINAL_APP_PRINCIPAL_SCRUB")
                full_shot("final-app-principal-switch")
                # Explicit staff rights are a fixture change only; the normal
                # backend auth/profile and UI policy must reflect them live.
                with oracle_session() as db:
                    staff=db.get(models.User,secretary_id)
                    original=dict(staff.permissions)
                    staff.permissions={**original,"accounting":True,"prescriptions":True}
                    db.commit()
                try:
                    page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().refreshProfile()""")
                    expect(launch).to_be_visible(timeout=30000)
                    launch.click()
                    for doc in ("devis","ordonnance"):
                        expect(panel).to_be_visible()
                        panel.get_by_role("textbox",name="Votre message à Crown Bot").fill("Ouvrir "+("un devis" if doc=="devis" else "une ordonnance")+" pour Mme Benali")
                        panel.get_by_role("button",name="Envoyer",exact=True).click()
                        card=panel.locator('[aria-label="Document à ouvrir"]')
                        expect(card).to_be_visible(timeout=30000)
                        card.get_by_role("checkbox").check()
                        if doc=="devis":
                            card.get_by_role("button",name="Confirmer et ouvrir le brouillon").click()
                            expect(page.locator('[aria-label="Types de documents"]').get_by_role("button",name="Devis",exact=True)).to_have_attribute("aria-pressed","true",timeout=60000)
                            full_shot("final-app-staff-devis")
                            page.goto(front+"/dashboard",wait_until="domcontentloaded",timeout=60000)
                            expect(launch).to_be_visible(timeout=60000)
                            launch.click()
                        else:
                            # Revoke after a verified summary and consent, but
                            # before confirmation; no cached authority accepted.
                            with oracle_session() as db:
                                staff=db.get(models.User,secretary_id)
                                staff.permissions={**original,"accounting":True,"prescriptions":False}
                                db.commit()
                            with page.expect_response(lambda r:urlsplit(r.url).path=="/api/bot/guided/document-handoff" and r.request.method=="POST") as denied:
                                card.get_by_role("button",name="Confirmer et ouvrir le brouillon").click()
                            need(denied.value.status==403,"FINAL_APP_REVOKED_CONFIRM")
                            expect(card).to_have_count(0)
                            expect(page).to_have_url(front+"/dashboard")
                            # Match the complete live log, including its real screen-reader author prefix.
                            denied_log=panel.get_by_role("log",name="Échanges Crown Bot sécurisés",exact=True)
                            expect(denied_log).to_be_visible()
                            expect(denied_log).to_have_text("Crown Bot : Session verrouillée ou accès refusé. Ouvrez une nouvelle session autorisée.")
                            expect(panel.get_by_role("textbox",name="Votre message à Crown Bot")).to_have_value("")
                            expect(panel.get_by_role("button",name="Envoyer",exact=True)).to_be_disabled()
                            need(True,"R16_DENIED_CONTEXT_SCRUBBED")
                            full_shot("final-app-revoked")
                            # The denial keeps the panel open. Close it through
                            # its real UI only after proving the scrub, then
                            # start a new conversation after rights restoration.
                            panel_root=page.get_by_role("button",name="Fermer Crown Bot",exact=True)
                            panel_root.click()
                            expect(panel).to_have_count(0)
                            expect(launch).to_be_visible(timeout=30000)
                    # R14: the previous revocation left accounting granted and
                    # prescriptions denied. Restore the latter, then exercise
                    # a real staff ordonnance and an in-flight stale response.
                    with oracle_session() as db:
                        staff=db.get(models.User,secretary_id)
                        staff.permissions={**original,"accounting":True,"prescriptions":True}
                        # Separate surname: never alter any R13 Benali fixture.
                        patients=[]
                        for index,tenant in enumerate((owner_id,owner_id,foreign_id)):
                            patient=models.Patient(numero_dossier="G501-DOC-HOM-"+str(index),nom="HOMONYME",prenom="SYNTHETIC"+str(index),sexe="F",date_naissance=datetime(1990,1,1),employer_id=tenant)
                            db.add(patient);db.flush();patients.append(patient.id)
                        db.commit()
                    page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().refreshProfile()""")
                    profile=ctx.request.get(base+"/api/auth/me")
                    need(profile.status==200 and profile.json()["id"]==secretary_id and profile.json()["permissions"]["prescriptions"] is True,"R16_STAFF_RIGHT_RESTORED_SERVER")
                    need(page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().user.permissions.prescriptions""") is True,"R16_STAFF_RIGHT_RESTORED_UI")
                    expect(launch).to_be_visible(timeout=30000)
                    launch.click()
                    expect(panel).to_be_visible(timeout=30000)
                    expect(panel.get_by_role("textbox",name="Votre message à Crown Bot")).to_have_value("")
                    expect(panel.locator('[aria-label="Document à ouvrir"]')).to_have_count(0)
                    doc_endpoint="/api/bot/guided/document-handoff"
                    doc_summary=panel.locator('[aria-label="Document à ouvrir"]')
                    # Independent oracle after fixture setup (not counting fixture inserts).
                    doc_initial=document_oracle()
                    panel.get_by_role("textbox",name="Votre message à Crown Bot").fill("Ouvrir une ordonnance pour Mme Homonyme")
                    with page.expect_response(lambda r:urlsplit(r.url).path==doc_endpoint and r.request.method=="POST") as ambiguous:
                        panel.get_by_role("button",name="Envoyer",exact=True).click()
                    result=ambiguous.value.json()
                    need(ambiguous.value.status==200 and result["status"]=="disambiguation" and {x["id"] for x in result["candidates"]}==set(patients[:2]),"R14_HOMONYMS_TENANT_EXACT")
                    expect(panel.get_by_text("Choisissez le dossier vérifié",exact=True)).to_be_visible()
                    expect(doc_summary).to_have_count(0)
                    expect(panel.get_by_role("button",name="Confirmer et ouvrir le brouillon")).to_have_count(0)
                    full_shot("r14-homonyms")
                    chosen=panel.get_by_role("button",name="SYNTHETIC1 HOMONYME · Dossier G501-DOC-HOM-1",exact=True)
                    with page.expect_response(lambda r:urlsplit(r.url).path==doc_endpoint and r.request.method=="POST") as picked:
                        chosen.click()
                    need(picked.value.status==200 and picked.value.json()["patient"]["id"]==patients[1],"R14_HOMONYM_EXPLICIT_CHOICE")
                    expect(doc_summary).to_be_visible()
                    expect(doc_summary.get_by_role("checkbox")).not_to_be_checked()
                    expect(doc_summary.get_by_role("button",name="Confirmer et ouvrir le brouillon")).to_be_disabled()
                    doc_summary.get_by_role("checkbox").check()
                    with page.expect_response(lambda r:urlsplit(r.url).path==doc_endpoint and r.request.method=="POST") as authorized:
                        doc_summary.get_by_role("button",name="Confirmer et ouvrir le brouillon").click()
                    need(authorized.value.status==200 and authorized.value.json()["patient"]["id"]==patients[1] and authorized.value.json()["status"]=="authorized","R14_STAFF_PRESCRIPTION_AUTHORIZED")
                    expect(page).to_have_url(front+"/patients/"+str(patients[1])+"?tab=admin&documentTab=ordonnance",timeout=60000)
                    expect(page.locator('[aria-label="Types de documents"]').get_by_role("button",name="Ordonnance",exact=True)).to_have_attribute("aria-pressed","true",timeout=60000)
                    full_shot("r14-staff-prescription")
                    final_doc=document_oracle()
                    need({k:v for k,v in final_doc.items() if "audit" not in k}=={k:v for k,v in doc_initial.items() if "audit" not in k},"R14_STAFF_PRESCRIPTION_NO_MUTATION")
                    page.goto(front+"/dashboard",wait_until="domcontentloaded",timeout=60000)
                    expect(launch).to_be_visible(timeout=60000)
                    launch.click()
                    # Obtain a genuine authorized response, but keep it in the
                    # browser transport until an actual profile refresh revokes
                    # the right. The response is not fabricated or edited.
                    held=[]
                    def hold_handoff(route):
                        request=route.request
                        if request.method!="POST" or not request.post_data_json.get("confirm"):
                            return route.fallback()
                        full_writes.append(("POST",doc_endpoint))
                        upstream=route.fetch()
                        held.append((route,upstream))
                    page.route("**"+doc_endpoint,hold_handoff)
                    try:
                        panel.get_by_role("textbox",name="Votre message à Crown Bot").fill("Ouvrir une ordonnance pour dossier:G501-DOC-HOM-1")
                        panel.get_by_role("button",name="Envoyer",exact=True).click()
                        expect(doc_summary).to_be_visible(timeout=30000)
                        doc_summary.get_by_role("checkbox").check()
                        doc_summary.get_by_role("button",name="Confirmer et ouvrir le brouillon").click()
                        # Pump Playwright events with a bounded wait, not a retry.
                        deadline=time.monotonic()+20
                        while not held and time.monotonic()<deadline:
                            page.wait_for_timeout(50)
                        need(len(held)==1 and held[0][1].status==200 and held[0][1].json()["status"]=="authorized","R14_REAL_RESPONSE_HELD")
                        with oracle_session() as db:
                            staff=db.get(models.User,secretary_id)
                            staff.permissions={**original,"accounting":True,"prescriptions":False}
                            db.commit()
                        page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().refreshProfile()""")
                        need(page.evaluate("""async () => (await import('/src/stores/useAuthStore.ts')).useAuthStore.getState().user.permissions.prescriptions""") is False,"R14_LIVE_REVOKED_PROFILE")
                        expect(doc_summary).to_have_count(0)
                        held[0][0].fulfill(response=held[0][1])
                        held[0][1].dispose()
                        held.clear()
                        # Observe after release, with no confirm retry or user navigation.
                        page.wait_for_timeout(500)
                        expect(page).to_have_url(front+"/dashboard")
                        expect(doc_summary).to_have_count(0)
                        need(page.locator('[aria-label="Types de documents"]').count()==0,"R14_STALE_AUTHORIZED_RESPONSE_NO_NAVIGATION")
                        full_shot("r14-revoked-in-flight")
                    finally:
                        for route,upstream in held:
                            route.abort()
                            upstream.dispose()
                        page.unroute("**"+doc_endpoint,hold_handoff)
                    need(all(path in ("/api/auth/login","/api/auth/refresh","/api/auth/logout","/api/bot/guided/document-handoff") for _,path in full_writes),"FINAL_APP_NO_DOCUMENT_WRITE")
                finally:
                    with oracle_session() as db:
                        db.get(models.User,secretary_id).permissions=original
                        db.commit()
                    ctx.close()
                report["fullApplication"]={"login":"PASS","protectedRoute":"PASS","sameSpaPrincipal":"PASS","staffDevis":"PASS","staffPrescription":"PASS","homonyms":"PASS","inFlightRevocation":"PASS","prescriptionRevocation":"PASS","scope":"actual App entry, pre-enrolled real workstation, UI owner login, same-SPA canonical refresh of existing real secretary session, HttpOnly cookie identity verified + checkAuth (fixture credential transition, not a second UI login); synthetic permission fixture"}
            finally:browser.close()
    finally:
        vite.terminate()
        try:vite.wait(timeout=10)
        except subprocess.TimeoutExpired:vite.kill();vite.wait()

try:
    for n in flags:setattr(settings,n,True)
    with server() as (primary,service):
        from contextlib import ExitStack
        with ExitStack() as stack:
            clients={label:stack.enter_context(httpx.Client(base_url=primary.base_url,trust_env=False,timeout=45)) for label in ("owner","secretary","denied","foreign")}
            for label,client in clients.items():connect(client,label)
            for label in ("secretary","denied"):
                clients[label].cookies.set("dc_workstation",clients["owner"].cookies.get("dc_workstation"))
            for label, expected_id in (("owner",owner_id),("secretary",secretary_id),("foreign",foreign_id)):
                me=clients[label].get("/api/auth/me")
                need(me.status_code==200 and me.json()["id"]==expected_id and me.json()["email"]==f"cb03-{label}@example.com","PROFILE_CONTRACT_"+label)
            for label in ("owner","secretary","denied","foreign"):
                r=clients[label].get("/api/bot/guided/practitioners")
                if label=="denied":need(r.status_code==403,"DIRECTORY_DENIED")
                else:
                    expected=foreign_id if label=="foreign" else owner_id
                    need(r.status_code==200 and [x["id"] for x in r.json()]==[expected],"DIRECTORY_TENANT_"+label)
            day=(datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))+timedelta(days=22)).date()
            while day.weekday()!=0:day+=timedelta(days=1)
            def payload(date):return {"utterance":f"Prépare un RDV le {date.isoformat()} à 10h pour Mme Benali contrôle","duration_minutes":30}
            # Qualify the existing deterministic /devis preview independently.
            # Never invoke the legacy prescription suggestion or execute route.
            doc_before=document_oracle()
            owner=clients["owner"]
            preview="/api/bot/workflows/preview"
            request={"messages":["/devis","Mme Benali","couronne","CONFIRMER"]}
            pending=owner.post(preview,json={"messages":request["messages"][:-1]})
            need(pending.status_code==200 and pending.json()["status"]=="confirmation_required" and pending.json()["proposal"] is None,"DOC_PREVIEW_NO_PROPOSAL_WITHOUT_CONFIRM")
            proposed=owner.post(preview,json=request)
            need(proposed.status_code==200,"DOC_PREVIEW_REAL_HTTP")
            data=proposed.json()
            need(data["status"]=="proposal_only" and data["proposal"]["type"]=="OPEN_DEVIS_EDITOR" and "preparation_id" not in data and "pending_action_id" not in data and "redirect_url" not in data and "redirect_url" not in data["proposal"],"DOC_PREVIEW_NONEXECUTABLE_ONLY")
            for actor in ("secretary","denied"):
                need(clients[actor].post(preview,json=request).status_code==403,"DOC_PREVIEW_PERMISSION_DENIED_"+actor)
            need(clients["foreign"].post(preview,json=request).status_code==404,"DOC_PREVIEW_FOREIGN_PATIENT_DENIED")
            need(owner.post(preview,json={"messages":["/ordonnance","Mme Benali"]}).status_code==422,"DOC_PRESCRIPTION_PREVIEW_UNSUPPORTED")
            need(document_oracle()==doc_before,"DOC_PREVIEW_NO_DB_MUTATION")
            handoff="/api/bot/guided/document-handoff"
            for doc in ("devis","ordonnance"):
                data={"document":doc,"selector":"Mme Benali","confirm":False}
                prepared=owner.post(handoff,json=data)
                need(prepared.status_code==200 and prepared.json()["status"]=="verified","DOC_R10_API_PREPARE_"+doc)
                pid=prepared.json()["patient"]["id"]
                need(owner.post(handoff,json={**data,"confirm":True}).status_code==422,"DOC_R10_API_EXPLICIT_ID_"+doc)
                need(owner.post(handoff,json={**data,"confirm":"true","chosen_patient_id":pid}).status_code==422,"DOC_R10_API_STRICT_BOOL_"+doc)
                need(owner.post(handoff,json={**data,"confirm":True,"chosen_patient_id":pid+99999}).status_code==404,"DOC_R10_API_FORGED_ID_"+doc)
                need(owner.post(handoff,json={**data,"confirm":True,"chosen_patient_id":pid,"redirect_url":"https://example.com"}).status_code==422,"DOC_R10_API_NO_URL_"+doc)
                for actor in ("secretary","denied"):
                    need(clients[actor].post(handoff,json={**data,"confirm":True,"chosen_patient_id":pid}).status_code==403,"DOC_R10_API_DENIED_"+actor+"_"+doc)
                need(clients["foreign"].post(handoff,json={**data,"confirm":True,"chosen_patient_id":pid}).status_code==404,"DOC_R10_API_TENANT_"+doc)
                approved=owner.post(handoff,json={**data,"confirm":True,"chosen_patient_id":pid})
                need(approved.status_code==200 and approved.json()=={"status":"authorized","document":doc,"patient":prepared.json()["patient"]},"DOC_R10_API_AUTHORIZED_"+doc)
            need(document_oracle()==doc_before,"DOC_R10_API_NO_DB_MUTATION")
            report["documentAudit"]={"devisPreview":"NONEXECUTABLE_ONLY","ordonnancePreview":"UNSUPPORTED_LEGACY_PREVIEW","handoff":"READ_ONLY_AUTHORIZATION","businessTablesObserved":len(doc_before)}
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
            observed=counts()
            expected=(before[0],before[1]+1,before[2])
            report["firstPrepareOracle"]={"before":before,"expected":expected,"observed":observed}
            print("G501_FIRST_PREPARE_COUNTS",kind,before,expected,observed,flush=True)
            need(observed==expected,"NO_CLINICAL_WRITE_PREPARE")
            with oracle_session() as db:
                row=db.get(models.BotPendingAction,a)
                need(row is not None and row.status=="prepared" and row.user_id==secretary_id and row.employer_id==owner_id and "_cb03_receipt" not in row.params_json,"FIRST_PREPARE_INDEPENDENT_ROW")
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
            with oracle_session() as db:
                row=db.get(models.Appointment,appt)
                need(row.status==models.AppointmentStatus.EN_SALLE_ATTENTE and row.clinical_revision>j["summary"]["expected_revision"],"STATUS_PERSISTED_REVISION")
            need(counts()==(after[0],after[1]+1,after[2]+1),"STATUS_ONE_AUDIT_NO_NEW_RDV")
            # Two real preparations for the same current status/revision;
            # winner changes it, loser must not overwrite even with fresh consent.
            owner=clients["owner"]
            stale_before=counts()
            prepared=owner.post("/api/bot/guided/prepare-appointment",json=payload(day+timedelta(days=3)))
            need(prepared.status_code==200 and prepared.json()["status"]=="prepared","LIFE_STALE_FIXTURE_PREPARE")
            created=owner.post("/api/bot/guided/confirm",json={"preparation_id":prepared.json()["preparation_id"],"confirm":True})
            need(created.status_code==200 and created.json()["result"]["status"]=="CREATED","LIFE_STALE_FIXTURE_CREATE")
            stale_appt=created.json()["result"]["appointment_id"]
            status_payload={"selected_appointment_id":stale_appt,"utterance":"Prépare le statut du RDV en salle d'attente"}
            first=owner.post("/api/bot/guided/prepare-status",json=status_payload)
            second=sec.post("/api/bot/guided/prepare-status",json=status_payload)
            need(first.status_code==second.status_code==200 and first.json()["status"]==second.json()["status"]=="prepared","LIFE_STALE_TWO_PREPARATIONS")
            one,two=first.json(),second.json()
            need(one["preparation_id"]!=two["preparation_id"] and one["summary"]["expected_revision"]==two["summary"]["expected_revision"],"LIFE_STALE_SAME_REVISION")
            win=owner.post("/api/bot/guided/confirm",json={"preparation_id":one["preparation_id"],"confirm":True})
            need(win.status_code==200 and win.json()["result"]["status"]=="EN_SALLE_ATTENTE","LIFE_STALE_WINNER")
            need(sec.post("/api/bot/guided/confirm",json={"preparation_id":two["preparation_id"],"confirm":True}).status_code==409,"LIFE_STALE_LOSER_409")
            with oracle_session() as db:
                row=db.get(models.Appointment,stale_appt)
                loser=db.get(models.BotPendingAction,two["preparation_id"])
                need(row.status.name=="EN_SALLE_ATTENTE" and row.clinical_revision>one["summary"]["expected_revision"] and loser.status=="prepared" and "_cb03_receipt" not in loser.params_json,"LIFE_STALE_ROLLBACK")
            need(counts()==(stale_before[0]+1,stale_before[1]+3,stale_before[2]+2),"LIFE_STALE_ATOMIC_COUNTS")
            report["lifecycle"]={"staleRevision":"PASS","expiryFixture":"only expires_at aged; real server clock","abandonContract":"local only; no server revocation before TTL"}
            browser_fue(primary,day,clients["owner"],clients["secretary"],service)
            # Final transaction gate: kill the actual API process after the
            # receipt UPDATE, before the single real COMMIT, on each DB.
            pre=counts()
            target_day=day+timedelta(days=35)
            response=owner.post("/api/bot/guided/prepare-appointment",json=payload(target_day))
            need(response.status_code==200 and response.json()["status"]=="prepared","FINAL_PRECOMMIT_PREPARE")
            pid_action=response.json()["preparation_id"]
            prepared_counts=(pre[0],pre[1]+1,pre[2])
            need(counts()==prepared_counts,"FINAL_PRECOMMIT_NO_WRITE")
            arm=root/"precommit-arm"
            reached=root/"precommit-reached"
            assert not arm.exists() and not reached.exists()
            arm.touch(exist_ok=False)
            try:
                def interrupted_confirm():
                    try:
                        with httpx.Client(base_url=primary.base_url,headers={"Authorization":owner.headers["Authorization"]},
                                          cookies={"dc_workstation":owner.cookies.get("dc_workstation")},trust_env=False,timeout=40) as http:
                            return http.post("/api/bot/guided/confirm",json={"preparation_id":pid_action,"confirm":True}).status_code
                    except (httpx.RemoteProtocolError,httpx.ReadError,httpx.ConnectError) as exc:
                        return type(exc).__name__
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future=pool.submit(interrupted_confirm)
                    deadline=time.monotonic()+20
                    while not reached.exists() and not future.done() and time.monotonic()<deadline:time.sleep(.05)
                    need(reached.exists() and not future.done() and reached.read_text()==str(service.process.pid),"FINAL_PRECOMMIT_REAL_TRANSACTION_PAUSED")
                    stopped,code=service.stop()
                    need(code==-9,"FINAL_PRECOMMIT_SIGKILL")
                    outcome=future.result(timeout=15)
                    need(outcome in ("RemoteProtocolError","ReadError","ConnectError"),"FINAL_PRECOMMIT_TRANSPORT_LOST")
            finally:
                arm.unlink(missing_ok=True)
                reached.unlink(missing_ok=True)
            service.start()
            need(service.process.pid!=stopped,"FINAL_PRECOMMIT_NEW_PID")
            need(counts()==prepared_counts,"FINAL_PRECOMMIT_ROLLBACK_COUNTS")
            with oracle_session() as db:
                row=db.get(models.BotPendingAction,pid_action)
                need(row.status=="prepared" and "_cb03_receipt" not in row.params_json and db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=pid_action).count()==0,"FINAL_PRECOMMIT_ROLLBACK_ACTION_AUDIT")
            state=owner.get("/api/bot/guided/actions/"+pid_action)
            need(state.status_code==200 and state.json()["status"]=="prepared" and state.json()["result"] is None and state.json()["safe_to_retry_automatically"] is False and counts()==prepared_counts,"FINAL_PRECOMMIT_GET_NO_REPLAY")

            # Real parallel HTTP confirms of one action and then two distinct
            # preparations for one slot, with independent authenticated clients.
            for variant,offset_race in (("same_action",42),("distinct_actions",49)):
                race_before=counts()
                p=payload(day+timedelta(days=offset_race))
                first=owner.post("/api/bot/guided/prepare-appointment",json=p)
                need(first.status_code==200 and first.json()["status"]=="prepared","FINAL_RACE_PREPARE_"+variant)
                a1=first.json()["preparation_id"]
                if variant=="distinct_actions":
                    other=sec.post("/api/bot/guided/prepare-appointment",json={**p,"praticien_id":owner_id})
                    need(other.status_code==200 and other.json()["status"]=="prepared","FINAL_RACE_DISTINCT_PREPARE")
                    a2=other.json()["preparation_id"]
                    need(a1!=a2,"FINAL_RACE_DISTINCT_IDS")
                    actors=(owner,sec)
                else:
                    a2=a1
                    actors=(owner,owner)
                n_preparations=1 if a1==a2 else 2
                need(counts()==(race_before[0],race_before[1]+n_preparations,race_before[2]),"FINAL_RACE_NO_RESERVATION_"+variant)
                gate=threading.Barrier(2,timeout=10)
                def attempt(actor,aid):
                    with httpx.Client(base_url=primary.base_url,headers={"Authorization":actor.headers["Authorization"]},
                                      cookies={"dc_workstation":actor.cookies.get("dc_workstation")},trust_env=False,timeout=45) as http:
                        gate.wait()
                        return http.post("/api/bot/guided/confirm",json={"preparation_id":aid,"confirm":True})
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fs=[pool.submit(attempt,actor,aid) for actor,aid in zip(actors,(a1,a2))]
                    results=[future.result(timeout=55) for future in fs]
                codes=[r.status_code for r in results]
                need(sorted(codes)==[200,409],"FINAL_RACE_ONE_WINNER_"+variant)
                winner=(a1,a2)[codes.index(200)]
                receipt=results[codes.index(200)].json()["result"]
                race_after=(race_before[0]+1,race_before[1]+n_preparations,race_before[2]+1)
                need(counts()==race_after,"FINAL_RACE_ATOMIC_COUNTS_"+variant)
                with oracle_session() as db:
                    row=db.get(models.BotPendingAction,winner)
                    appt=db.get(models.Appointment,receipt["appointment_id"])
                    need(row.status=="executed" and row.params_json["_cb03_receipt"]==receipt and appt.employer_id==owner_id and db.query(models.AuditLog).filter_by(action="CB03_ACTION_CONFIRMED",resource_id=winner).count()==1,"FINAL_RACE_DURABLE_RECEIPT_"+variant)
                    if a1!=a2:
                        loser=db.get(models.BotPendingAction,(a1,a2)[codes.index(409)])
                        need(loser.status=="prepared" and "_cb03_receipt" not in loser.params_json,"FINAL_RACE_LOSER_ROLLBACK")
                for index,(actor,aid) in enumerate(zip(actors,(a1,a2))):
                    read=actor.get("/api/bot/guided/actions/"+aid)
                    data=read.json()
                    need(read.status_code==200 and data["safe_to_retry_automatically"] is False and data["status"]==("executed" if aid==winner else "prepared") and data["result"]==(receipt if aid==winner else None),"FINAL_RACE_GET_"+variant+"_"+str(index))
                need(counts()==race_after,"FINAL_RACE_READ_ONLY_"+variant)
            report["finalTransactions"]={"preCommitKill":"PASS","sameActionRace":"PASS","distinctActionsRace":"PASS","raceScope":"concurrent client HTTP barrier; no claim-level barrier","faultScope":"SQLAlchemy observation after final receipt UPDATE before commit; no product SQL changed"}
            # Genuine cancel/confirm race on a single preparation; one winner,
            # one terminal audit, no clinical write if cancellation wins.
            before=counts()
            r=owner.post("/api/bot/guided/prepare-appointment",json=payload(day+timedelta(days=56)))
            need(r.status_code==200 and r.json()["status"]=="prepared","FINAL_CANCEL_RACE_PREPARE")
            aid=r.json()["preparation_id"]
            gate=threading.Barrier(2,timeout=10)
            def compete_cancel(confirm):
                with httpx.Client(base_url=primary.base_url,headers={"Authorization":owner.headers["Authorization"]},cookies={"dc_workstation":owner.cookies.get("dc_workstation")},trust_env=False,timeout=45) as http:
                    gate.wait()
                    return http.post("/api/bot/guided/confirm",json={"preparation_id":aid,"confirm":True}) if confirm else http.post("/api/bot/guided/actions/"+aid+"/cancel")
            with ThreadPoolExecutor(max_workers=2) as pool:
                fs=[pool.submit(compete_cancel,x) for x in (True,False)]
                responses=[f.result(timeout=55) for f in fs]
            need(sorted(x.status_code for x in responses)==[200,409],"FINAL_CANCEL_RACE_ONE_WINNER")
            executed=responses[0].status_code==200
            with oracle_session() as db:
                row=db.get(models.BotPendingAction,aid)
                expected_status="executed" if executed else "cancelled"
                need(row.status==expected_status and ("_cb03_receipt" in row.params_json)==executed,"FINAL_CANCEL_RACE_TERMINAL")
                need(db.query(models.AuditLog).filter(models.AuditLog.resource_id==aid,models.AuditLog.action.in_(["CB03_ACTION_CONFIRMED","CB03_ACTION_CANCELLED"])).count()==1,"FINAL_CANCEL_RACE_ONE_AUDIT")
            need(counts()==(before[0]+int(executed),before[1]+1,before[2]+int(executed)),"FINAL_CANCEL_RACE_COUNTS")
            # Defaults OFF on a real fresh API process, not merely parent settings.
            service.stop()
            service.start(flags_on=False)
            off_before=counts()
            for label,path,body in (
                ("prepare","/api/bot/guided/prepare-appointment",payload(day)),
                ("confirm","/api/bot/guided/confirm",{"preparation_id":aid,"confirm":True}),
                ("cancel","/api/bot/guided/actions/"+aid+"/cancel",None),
                ("handoff","/api/bot/guided/document-handoff",{"document":"devis","selector":"Mme Benali","confirm":False})):
                need(owner.post(path,json=body).status_code==404,"FINAL_FLAGS_OFF_"+label)
            need(owner.get("/api/bot/guided/actions/"+aid).status_code==404 and counts()==off_before,"FINAL_FLAGS_OFF_READ_NO_WRITE")
    report["historicalCorpusInventory"]={"trackedCandidates":[name for name in subprocess.check_output(["git","ls-files"],text=True).splitlines() if "cb03" in name.lower() and ("test" in name.lower() or "g4" in name.lower())],"status":"HISTORICAL_EXACT_CORPUS_NOT_ATTESTED"}
    report["verdict"]="GREEN"
finally:
    for n in flags:setattr(settings,n,False)
    engine.dispose()
    report["flagsRestored"]=all(getattr(settings,n) is False for n in flags)
    (root/"report.json").write_text(json.dumps(report,indent=2)+"\n")
