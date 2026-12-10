"""G6: full ASGI lifespan, flags OFF, synthetic isolated rehearsal only."""
import os, sys, re, json, secrets, socket, subprocess, tempfile, shutil, time
import asyncio
from pathlib import Path
from contextlib import closing
from datetime import datetime, timedelta

def need(ok, label):
    if not ok:
        raise AssertionError("G6_"+label)

def mark(label):
    print("G6_"+label+"_PASS", flush=True)

FLAGS=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
       "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED",
       "CROWN_BOT_CB03_CONFIRMATION_ENABLED")

def worker(password, seed):
    from lab.lot05_r22_iam import guard
    from lab.lot05_r33_fue_g import local_asgi_loop
    root=guard()
    need(not any(k in os.environ for k in FLAGS),"FLAG_ENV_ABSENT")
    need(not any(k.startswith(("DC_R28_","DC_R29_","DC_R30","DC_R33_")) for k in os.environ),"BACKUP_LAB_ABSENT")
    with local_asgi_loop() as loop:
        import uvicorn, httpx
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        sock.bind(("127.0.0.1",0)); sock.listen(128)
        port=sock.getsockname()[1]
        attempts=[]
        def audit(event,args):
            if event=="socket.connect":
                if type(args[1]) is tuple and args[1]==("127.0.0.1",port): return
            elif event=="socket.getaddrinfo":
                if args[0] in ("127.0.0.1",b"127.0.0.1") and args[1] in (port,str(port),str(port).encode()): return
            elif event not in ("socket.sendto","socket.gethostbyname","socket.gethostbyaddr","socket.getnameinfo"):
                return
            attempts.append(event)
            raise RuntimeError("G6_NETWORK_REFUSED")
        sys.addaudithook(audit)
        from backend.main import app, _IMPORT_BOOT_POLICY
        from backend.core.runtime_safety import REHEARSAL_MIGRATION_ONLY
        from backend import database, models
        from backend.config import settings
        from backend.security import get_password_hash
        from backend.services import offline_backup_runtime_lab as offline
        from backend.core.key_material import sqlcipher_passphrase
        need(_IMPORT_BOOT_POLICY==REHEARSAL_MIGRATION_ONLY and not app.dependency_overrides,"POLICY")
        need(all(getattr(settings,n) is False for n in FLAGS),"DEFAULT_OFF")
        email="g6-owner@example.invalid"
        with database.SessionLocal() as db:
            if seed:
                need(db.query(models.User).count()==db.query(models.Patient).count()==0,"EMPTY")
                owner=models.User(email=email,hashed_password=get_password_hash(password),role=models.UserRole.DENTISTE,
                    nom_complet="Synthetic owner",is_active=True,is_licensed=True,
                    approval_status=models.ApprovalStatus.APPROVED.value,
                    license_expires_at=datetime.utcnow()+timedelta(days=30))
                db.add(owner);db.flush()
                db.add(models.CabinetConfig(owner_id=owner.id,nom_cabinet="Synthetic G6",
                    nom_praticien="Synthetic owner",is_initialized=True))
                db.commit()
            need(db.query(models.User).count()==1 and db.query(models.Patient).count()==0,"OWNER_PERSISTED")
            need(db.query(models.User).filter_by(email=email).count()==1,"OWNER_ID")
        database.engine.dispose()
        key=sqlcipher_passphrase()
        def state():
            with closing(offline._conn(root/"fresh-rehearsal.db",key)) as c:
                return tuple(c.execute("SELECT count(*) FROM "+t).fetchone()[0]
                             for t in ("appointments","bot_pending_actions","patients")), tuple(c.execute(
                    "SELECT id,action,resource_id FROM audit_logs WHERE action LIKE 'CB03_%' ORDER BY id").fetchall())
        before=state()
        need(before==((0,0,0),()),"DOMAIN_EMPTY")
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,lifespan="on",
            access_log=False,log_level="critical",proxy_headers=False,loop="asyncio"))
        future=asyncio.run_coroutine_threadsafe(server.serve(sockets=[sock]),loop)
        try:
            deadline=time.monotonic()+120
            while not server.started and not future.done() and time.monotonic()<deadline:time.sleep(.05)
            need(server.started and not future.done() and not server.lifespan.startup_failed,"LIFESPAN_START")
            mark("LIFESPAN_START")
            with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=45) as c:
                health=c.get("/health")
                need(health.status_code==200 and health.json().get("db")=="ok","HEALTH")
                need(c.get("/api/appointments/").status_code in (401,403),"UNAUTH")
                login=c.post("/api/auth/login",data={"username":email,"password":password})
                need(login.status_code==200,"LOGIN")
                c.headers["Authorization"]="Bearer "+login.json()["access_token"]
                enroll=c.post("/api/workstation/enroll",json={"accountPassword":password})
                need(enroll.status_code==200 and bool(c.cookies.get("dc_workstation")),"ENROLL")
                normal=c.get("/api/appointments/")
                need(normal.status_code==200 and normal.json()==[],"NORMAL_AGENDA")
                mark("HEALTH_AUTH_NORMAL")
                aid="00000000-0000-0000-0000-000000000001"
                cases=[("POST","/api/bot/guided/preview",{"utterance":"RDV test"}),
                       ("POST","/api/bot/guided/prepare-appointment",{"utterance":"RDV test","duration_minutes":30}),
                       ("POST","/api/bot/guided/prepare-status",{"utterance":"RDV test","selected_appointment_id":1}),
                       ("POST","/api/bot/guided/confirm",{"preparation_id":aid,"confirm":True}),
                       ("GET","/api/bot/guided/actions/"+aid,None),
                       ("POST","/api/bot/guided/actions/"+aid+"/cancel",None)]
                for method,path,body in cases:
                    response=c.request(method,path,json=body) if body is not None else c.request(method,path)
                    need(response.status_code==404,"OFF_ENDPOINT")
                need(all(getattr(settings,n) is False for n in FLAGS) and state()==before,"OFF_NO_MUTATION")
                mark("OFF_NO_MUTATION")
        finally:
            server.should_exit=True
            future.result(timeout=60)
            sock.close()
            database.engine.dispose()
        need(server.lifespan.shutdown_event.is_set() and not server.lifespan.shutdown_failed and not attempts,"SHUTDOWN_NETWORK")
        need(state()==before,"SHUTDOWN_STATE")
        mark("LIFESPAN_SHUTDOWN")
    mark("LOOP_CLEANUP")

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-final-" if os.name=="nt" else
        "dc-j41-r22-r28-r30-c-final-",dir=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for n in ("data","rehearsal-media","runtime","home"):(root/n).chmod(0o700)
        # Negative import must fail before database import can create a database.
        for mode,reason in (("e2e_install_rehearsal","rehearsal refusé sans attestation"),
                            ("cabinet","INSTALLABLE_CERTIFIED")):
            bad=dict(env,ENVIRONMENT=mode,DEBUG="false")
            bad.pop("DIGITALCROWN_ISOLATION_DB_FINGERPRINT",None)
            p=subprocess.run([sys.executable,"-B","-c","from lab.lot05_r22_iam import network_guard; network_guard(); import backend.main"],
                env=bad,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120)
            need(p.returncode!=0 and reason in p.stderr and not (root/"fresh-rehearsal.db").exists(),"BOOT_REFUSAL")
        mark("BOOT_REFUSALS")
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        need(p.returncode==0 and "FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0" in p.stdout.splitlines(),"BASELINE")
        mark("BASELINE")
        password=secrets.token_urlsafe(28)
        expected=["G6_"+x+"_PASS" for x in ("LIFESPAN_START","HEALTH_AUTH_NORMAL","OFF_NO_MUTATION","LIFESPAN_SHUTDOWN","LOOP_CLEANUP")]
        for seed in (True,False):
            p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_int01_g6","worker"],
                env=env,input=json.dumps({"password":password,"seed":seed}),capture_output=True,text=True,
                encoding="utf-8",errors="replace",timeout=600)
            for line in p.stderr.splitlines():
                if re.fullmatch(r"G6_SAFE_(?:FRAME [a-zA-Z_0-9]+\.py [0-9]+|ERROR [a-zA-Z_0-9]+|REASON G6_[A-Z_]+)",line):print(line,file=sys.stderr,flush=True)
            markers=[x for x in p.stdout.splitlines() if x in expected]
            need(p.returncode==0 and markers==expected,"WORKER_VERDICT")
            for x in markers:print(x,flush=True)
            mark("FIRST_BOOT" if seed else "RESTART")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        mark("CLEANUP")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:worker(**json.load(sys.stdin))
        elif len(sys.argv)==1:launch()
        else:need(False,"ARGS")
    except BaseException as e:
        import traceback
        for f in traceback.extract_tb(e.__traceback__):
            name=Path(f.filename).name
            if re.fullmatch(r"[a-zA-Z_0-9]+\.py",name):
                print("G6_SAFE_FRAME "+name+" "+str(f.lineno),file=sys.stderr,flush=True)
        print("G6_SAFE_ERROR "+type(e).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"G6_[A-Z_]+",str(e)):print("G6_SAFE_REASON "+str(e),file=sys.stderr,flush=True)
        sys.exit(1)
