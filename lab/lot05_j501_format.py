"""J5-01A format diagnostic derived from qualified R33-INT-01 G5.
Actual published R33 pair; existing guided preflight and R21 rollback oracle.
Synthetic CI only; no runtime activation, overrides or restored boot.
"""
import json, os, re, secrets, shutil, subprocess, sys, tempfile, threading
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

def need(ok, label):
    if not ok:
        raise AssertionError("G5_"+label)

def mark(label):
    print("G5_"+label+"_PASS", flush=True)

def bot_state(db, key, executed, denied, actor, patient, *, committed):
    from backend.services import offline_backup_runtime_lab as offline
    with closing(offline._conn(db,key)) as c:
        actions=c.execute("SELECT id,status,user_id,employer_id,params_json FROM bot_pending_actions ORDER BY id").fetchall()
        need(len(actions)==2,"TWO_ACTIONS")
        by={str(r[0]):r for r in actions}
        need(set(by)=={executed,denied},"ACTION_IDS")
        a,d=by[executed],by[denied]
        need(a[2:4]==d[2:4]==(actor,actor) and d[1]=="prepared","ACTION_SCOPE")
        need(a[1]==("executed" if committed else "prepared"),"EXECUTION_STATE")
        appts=c.execute("SELECT id,patient_id,employer_id FROM appointments").fetchall()
        audits=c.execute("SELECT resource_id,user_id,employer_id FROM audit_logs WHERE action='CB03_ACTION_CONFIRMED'").fetchall()
        refused=c.execute("SELECT resource_id,user_id,employer_id,details FROM audit_logs WHERE action='CB03_ACTION_REFUSED' ORDER BY id").fetchall()
        need(len(refused)==1 and refused[0]==(None,actor,actor,"CONFIRM_HTTP_422"),"REFUSAL_BASELINE")
        if committed:
            need(len(appts)==1 and appts[0][1:]==(patient,actor),"ONE_APPOINTMENT")
            receipt=json.loads(a[4])["_cb03_receipt"]
            need(receipt=={"appointment_id":appts[0][0],"status":"CREATED"},"RECEIPT")
            need(audits==[(executed,actor,actor)],"ONE_ATOMIC_AUDIT")
        else:
            need(not appts and not audits and "_cb03_receipt" not in json.loads(a[4]),"NO_EARLY_WRITE")

def target(transfer, receipt, code):
    from lab.lot05_r22_iam import network_guard, sha
    from lab.lot05_j44full_windows_envelope import digest
    from lab.lot05_j44full_iam_persistent_lock import create_marker
    root=Path(os.environ["DC_LAB_ROOT"])
    need(root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.resolve(strict=True)==root
         and root.name.startswith(("dc-j41-r22-r28-r30-c-final-target-","dc-j41-win-r22-r28-r30-c-final-target-"))
         and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","TARGET_GUARD")
    attempts=network_guard()
    data=root/"data"
    need(not any(os.environ.get(n) for n in ("SECRET_KEY","CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","MOBILE_PAIRING_KEY_HEX"))
         and not any(data.iterdir()) and not (root/"fresh-rehearsal.db").exists(),"TARGET_EMPTY")
    from backend.services import backup_pair_lab as pair, backup_recovery_lab as recovery, offline_backup_runtime_lab as offline
    from lab.lot05_r30_reference_contract import references
    args={k:receipt[k] for k in ("cabinet_id","pair_id","pair_sha256")}
    try:
        recovery.open_envelope(transfer,**args,recovery_code=secrets.token_hex(32))
    except ValueError as e:
        need(str(e)=="RECOVERY_AUTHENTICATION","WRONG_CODE")
    else:
        need(False,"WRONG_CODE_ACCEPTED")
    material=recovery.open_envelope(transfer,**args,recovery_code=code)
    (data/"media").mkdir()
    (data/"backups").mkdir()
    local=data/"backups"/("pair-"+args["pair_id"]+".zip")
    shutil.copyfile(transfer/local.name,local)
    with os.fdopen(os.open(data/"backup.key",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(material.backup_key)
        f.flush()
        os.fsync(f.fileno())
    os.environ["CABINET_MASTER_KEY_HEX"]=material.master_hex
    os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1",DC_R30B_DOCUMENT_CONTEXT_LAB="1")
    key=material.sqlcipher_passphrase
    manifest=pair.verify_pair(root,cabinet_id=args["cabinet_id"],pair_id=args["pair_id"],passphrase=key)
    # J5-01A: verify the real incompatibility before changing any product code.
    import uuid, zipfile
    from cryptography.fernet import InvalidToken
    from backend.services.guided_restore import GuidedRestoreService
    need(GuidedRestoreService.runtime_apply_supported() is False,"J501_APPLY_HOLD")
    initial=sha(local)
    need(initial==args["pair_sha256"],"J501_PAIR_SHA")
    for field in ("cabinet_id","pair_id"):
        wrong={k:args[k] for k in ("cabinet_id","pair_id")}
        wrong[field]=str(uuid.uuid4())
        try:
            pair.verify_pair(root,**wrong,passphrase=key)
        except ValueError as exc:
            need(str(exc)==("PAIR_MANIFEST_IDENTITY" if field=="cabinet_id" else "PAIR_NOT_FOUND"),"J501_IDENTITY_REASON")
        else:
            need(False,"J501_WRONG_IDENTITY_ACCEPTED")
    with pair._scratch_directory(prefix=".j501-negative-",dir=root) as tmp:
        altered=Path(tmp)/"altered.zip"
        with zipfile.ZipFile(local) as src, zipfile.ZipFile(altered,"x",compression=zipfile.ZIP_STORED) as dst:
            for name in sorted(pair.MEMBERS):
                blob=src.read(name)
                if name=="manifest.enc":
                    blob=b"invalid"+blob[7:]
                dst.writestr(name,blob)
        try:
            pair._verify(altered,Path(tmp),args["cabinet_id"],args["pair_id"],key)
        except InvalidToken:
            pass
        else:
            need(False,"J501_TAMPER_ACCEPTED")
    mark("J501_IDENTITY_TAMPER")
    restore_id=uuid.uuid4().hex
    directory=GuidedRestoreService.job_dir(restore_id)
    need(not directory.exists(),"J501_JOB_FRESH")
    try:
        try:
            GuidedRestoreService.preflight_file(local,original_name=local.name,
                restore_id=restore_id,active_engine=("sqlite","pysqlcipher"))
        except ValueError as exc:
            need(str(exc)=="Archive non reconnue : manifeste unique requis","J501_GAP_REASON")
        else:
            need(False,"J501_GAP_NOT_REPRODUCED")
        need(not (directory/"job.json").exists() and not (directory/"database.enc").exists()
             and not (directory/"media.enc").exists() and not (directory/"preflight.db").exists(),"J501_NO_STAGING")
        need(sha(local)==initial and not (root/"fresh-rehearsal.db").exists()
             and not any((root/"rehearsal-media").iterdir()),"J501_ACTIVE_UNCHANGED")
        mark("J501_FORMAT_GAP")
    finally:
        if directory.exists():
            shutil.rmtree(directory)
    need(not directory.exists() and sha(local)==initial
         and GuidedRestoreService.runtime_apply_supported() is False,"J501_HOLD_CLEANUP")
    mark("J501_HOLD_CLEANUP")
    from backend.services.guided_restore_pair_lab import verified_components
    os.environ["SQLCIPHER_KEY_HEX"]=key
    def stage_pair(**changes):
        return verified_components(root,material=material,**{**args,**changes})
    for changes, reason in (({"pair_sha256":"0"*64},"J501_POINT_HASH"),
                            ({"cabinet_id":str(uuid.uuid4())},"PAIR_MANIFEST_IDENTITY")):
        try:
            with stage_pair(**changes):
                need(False,"J501_STAGE_WRONG_POINT_ACCEPTED")
        except ValueError as exc:
            need(str(exc)==reason,"J501_STAGE_REFUSAL_REASON")
    mark("J501_STAGE_REFUSALS")
    with stage_pair() as (stage, verified):
        need(verified==manifest and sha(stage/"source.upload")==initial
             and sha(stage/"database.enc")==manifest["database_sha256"]
             and sha(stage/"media.enc")==manifest["media_sha256"]
             and not (stage/"preflight.db").exists()
             and not (stage/".inspect-media.zip").exists(),"J501_STAGE_EXACT")
        if receipt.get("integrated"):
            need(len(verified["inventory"])==1 and verified["bound_assets"]==1,"J501_NONEMPTY_FIXTURE")
            from lab.lot05_j501_integrated import run
            run(stage,verified,material,receipt)
        else:
            need(verified["inventory"]=={},"J501_EMPTY_FIXTURE")
            try:
                pair.archive._inspect_encrypted_media(stage/"media.enc")
            except ValueError as exc:
                need(str(exc)=="Archive non reconnue ou trop complexe","J501_LEGACY_EMPTY_REASON")
            else:
                need(False,"J501_LEGACY_EMPTY_ACCEPTED")
            mark("J501_AUTHENTIC_EMPTY_ONLY")
            from lab.lot05_j501_integrated import run
            run(stage,verified,material,receipt)
    need(not stage.exists() and sha(local)==initial
         and not (root/"fresh-rehearsal.db").exists()
         and not any((root/"rehearsal-media").iterdir())
         and GuidedRestoreService.runtime_apply_supported() is False,"J501_STAGE_CLEAN")
    mark("J501_AUTHENTICATED_STAGE")
    try:
        with stage_pair() as (stage, verified):
            with (stage/"database.enc").open("ab") as f:
                f.write(b"x")
    except ValueError as exc:
        need(str(exc)=="J501_POINT_HASH","J501_MUTATION_REASON")
    else:
        need(False,"J501_STAGE_MUTATION_ACCEPTED")
    need(not stage.exists() and sha(local)==initial,"J501_MUTATION_CLEAN")
    mark("J501_STAGE_MUTATION_REFUSED")
    with pair._scratch_directory(prefix=".g5-restore-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(local,scratch)
        quarantine=scratch/"dc-restore-quarantine"
        quarantine.mkdir()
        create_marker(quarantine)
        restored=quarantine/"restored.db"
        restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
        schema,rows=offline.inventory(restored,key,check_scope=False)
        refs,files=references(restored,media,key)
        need(digest([schema,rows,refs,files])==receipt["oracle"]
             and sha(restored)==manifest["snapshot_sha256"] and sha(local)==args["pair_sha256"],"RESTORE_EXACT")
        bot_state(restored,key,receipt["executed"],receipt["denied"],receipt["actor"],receipt["patient"],committed=True)
    need(not attempts,"TARGET_NETWORK")
    mark("INDEPENDENT_RESTORE")

def exercise(root, app, origin, attempts, integrated=False):
    import httpx
    from sqlalchemy import event, text
    from backend import database, models
    from backend.config import settings
    from backend.security import get_password_hash
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services.backup_runtime_boundary_lab import RehearsalRuntimeBoundary, FLAG, HTTP_FLAG
    from backend.services import backup_service, backup_pair_lab as pair, offline_backup_runtime_lab as offline
    from backend.services.daily_scheduler import create_rehearsal_backup_boundary
    from lab.lot05_r29_convergence import new_root, transfer_root
    from lab.lot05_j44full_windows_envelope import environment, digest
    from lab.lot05_r30_reference_contract import references
    need(not app.dependency_overrides,"NO_OVERRIDES")
    os.chdir(root)
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    key=sqlcipher_passphrase()
    password=secrets.token_urlsafe(28)
    email="g5-owner@example.com"
    flags=("CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED","CROWN_BOT_GUIDED_NLU_ENABLED",
           "CROWN_BOT_CB03_PREPARATION_ENABLED","CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED",
           "CROWN_BOT_CB03_CONFIRMATION_ENABLED")
    need(all(getattr(settings,n) is False for n in flags),"DEFAULT_OFF")
    with database.SessionLocal() as db:
        need(db.query(models.User).count()==db.query(models.Patient).count()==0,"EMPTY")
        owner=models.User(email=email,hashed_password=get_password_hash(password),role=models.UserRole.DENTISTE,
                          nom_complet="Synthetic owner",is_active=True,is_licensed=True,
                          approval_status=models.ApprovalStatus.APPROVED.value,
                          license_expires_at=datetime.utcnow()+timedelta(days=30))
        db.add(owner); db.flush()
        actor=owner.id
        p=models.Patient(numero_dossier="G5-1",nom="BENALI",prenom="SYNTHETIC",sexe="F",
                         date_naissance=datetime(1990,1,1),employer_id=actor)
        db.add(p);db.flush()
        patient=p.id
        db.add(models.CabinetConfig(owner_id=actor,nom_cabinet="Synthetic G5",nom_praticien="Synthetic owner",is_initialized=True))
        if integrated:
            from backend.models_media_core import ClinicalAsset
            from backend.services.clinical_asset_storage import store_clinical_asset_bytes
            asset=ClinicalAsset(employer_id=actor,patient_id=patient,asset_type="PHOTO",
                source_kind="UPLOAD",source_ref="PATIENT_PROFILE_PHOTO")
            db.add(asset)
            db.flush()
            store_clinical_asset_bytes(db,employer_id=actor,patient_id=patient,
                asset_id=asset.id,content=b"SYNTHETIC J501 R33",media_root=media)
            p.photo_url=f"/api/patients/{patient}/photo"
        db.commit()
    database.engine.dispose()
    os.environ.update({FLAG:"1",HTTP_FLAG:"1","DC_R28_PRESERVATION_LAB":"1","DC_R30_REFERENCES_LAB":"1",
                       "DC_R30B_DOCUMENT_CONTEXT_LAB":"1","DC_R30C_RECOVERY_LAB":"1","DC_R29_ENVELOPE_LAB":"1",
                       "DC_R33_WAL_CAPTURE_LAB":"1","DC_R33_EXTERNAL_PROOF":"1","DC_R33_PUBLICATION_LAB":"1"})
    rt=RehearsalRuntimeBoundary()
    transfer=transfer_root()
    target_root=None
    code=secrets.token_hex(32)
    os.environ.update(DC_R29_TRANSFER=str(transfer),DC_R29_RECOVERY_CODE=code)
    try:
        with rt.protect_http_sessions():
            with httpx.Client(base_url=origin,trust_env=False,timeout=45) as client:
                login=client.post("/api/auth/login",data={"username":email,"password":password})
                need(login.status_code==200,"LOGIN")
                client.headers["Authorization"]="Bearer "+login.json()["access_token"]
                enroll=client.post("/api/workstation/enroll",json={"accountPassword":password})
                need(enroll.status_code==200 and bool(client.cookies.get("dc_workstation")),"ENROLL")
                off=client.post("/api/bot/guided/confirm",json={"preparation_id":"00000000-0000-0000-0000-000000000001","confirm":True})
                need(off.status_code==404,"OFF_REFUSED")
                for n in flags:setattr(settings,n,True)
                day=(datetime.now(ZoneInfo(settings.CROWN_BOT_CABINET_TIMEZONE))+timedelta(days=22)).date()
                while day.weekday()!=0:day+=timedelta(days=1)
                ids=[]
                for offset in (0,1):
                    r=client.post("/api/bot/guided/prepare-appointment",json={
                        "utterance":f"Prépare un RDV le {(day+timedelta(days=offset)).isoformat()} à 10h pour Mme Benali contrôle",
                        "duration_minutes":30})
                    need(r.status_code==200 and r.json().get("status")=="prepared","PREPARE")
                    ids.append(r.json()["preparation_id"])
                headers=dict(client.headers)
                cookies=dict(client.cookies)
                executed,denied=ids
                normal=client.post("/api/bot/guided/confirm",json={"preparation_id":denied,"confirm":False})
                need(normal.status_code==422,"NORMAL_AUDIT")
                mark("AUTH_PREPARE_REFUSAL")
            def confirm(aid, consent):
                with httpx.Client(base_url=origin,headers=headers,cookies=cookies,trust_env=False,timeout=100) as c:
                    return c.post("/api/bot/guided/confirm",json={"preparation_id":aid,"confirm":consent})
            bot_state(source,key,executed,denied,actor,patient,committed=False)
            with closing(offline._conn(source,key)) as c:
                cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
                need(c.execute("PRAGMA journal_mode").fetchone()==("wal",),"WAL")
            refusal_ready,refusal_release,ready,release,committed,finish,entered=(threading.Event() for _ in range(7))
            refusal_sessions=[]
            confirm_sessions=[]
            observed={}
            def after_rollback(session):
                # Real route rollback before creating the independent audit session.
                if session.get_bind() is not database.engine and not refusal_sessions:
                    refusal_sessions.append(session)
                    refusal_ready.set()
                    need(refusal_release.wait(60),"REFUSAL_RELEASE")
            def before_commit(session):
                if session.get_bind() is database.engine:return
                status=session.execute(text("SELECT status FROM bot_pending_actions WHERE id=:id"),{"id":executed}).scalar()
                if status!="executed":return
                need(not confirm_sessions,"SINGLE_CONFIRM")
                confirm_sessions.append(session)
                ready.set()
                need(release.wait(60),"COMMIT_RELEASE")
            def after_commit(session):
                if confirm_sessions and session is confirm_sessions[0]:
                    committed.set()
                    need(finish.wait(60),"POSTCOMMIT_RELEASE")
            def capture():
                entered.set()
                need(committed.is_set() and finish.is_set() and refusal_release.is_set(),"CAPTURE_ORDER")
                bot_state(source,key,executed,denied,actor,patient,committed=True)
                schema,rows=offline.inventory(source,key,check_scope=False)
                refs,files=references(source,media,key)
                observed.update(schema=schema,rows=rows,refs=refs,files=files)
                result=backup_service.BackupService.backup_active_database()
                need(result.get("status")=="LAB_PRESERVATION_VERIFIED" and result.get("lab_envelope_verified") is True
                     and all(result.get(k) is False for k in ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"CAPTURE_RESULT")
                need(offline.inventory(source,key,check_scope=False)==(schema,rows)
                     and references(source,media,key)==(refs,files),"CAPTURE_SOURCE")
                return result
            boundary=create_rehearsal_backup_boundary(rt,capture,drain_timeout=90)
            event.listen(database.SessionLocal,"after_rollback",after_rollback)
            event.listen(database.SessionLocal,"before_commit",before_commit)
            event.listen(database.SessionLocal,"after_commit",after_commit)
            try:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    try:
                        denial=pool.submit(confirm,denied,False)
                        need(refusal_ready.wait(30),"REFUSAL_READY")
                        writer=pool.submit(confirm,executed,True)
                        need(ready.wait(30),"CONFIRM_READY")
                        bot_state(source,key,executed,denied,actor,patient,committed=False)
                        backup=pool.submit(boundary.run_once)
                        with rt.gate._cv:
                            need(rt.gate._cv.wait_for(lambda:rt.gate._capture,timeout=15),"DRAIN")
                            need(bool(rt.gate._leases) and not entered.is_set(),"DRAIN_LEASES")
                        fresh=confirm(denied,True)
                        need(fresh.status_code==503 and fresh.json().get("detail")=="R33_HTTP_CAPTURE_BUSY","NEW_WRITER_REFUSED")
                        refusal_release.set()
                        refused=denial.result(timeout=40)
                        need(refused.status_code==503 and str(refused.json().get("detail","")).startswith("Audit indisponible"),"SEPARATE_AUDIT_REFUSED")
                        bot_state(source,key,executed,denied,actor,patient,committed=False)
                        need(not entered.is_set() and not any(transfer.iterdir()),"NO_EARLY_CAPTURE")
                        mark("DRAIN_REFUSAL")
                        release.set()
                        need(committed.wait(40),"COMMITTED")
                        bot_state(source,key,executed,denied,actor,patient,committed=True)
                        need(not entered.is_set(),"WAIT_POSTCOMMIT")
                        mark("ATOMIC_COMMIT_DRAIN")
                        finish.set()
                        response=writer.result(timeout=100)
                        need(response.status_code==200 and response.json().get("status")=="executed"
                             and response.json().get("safe_to_retry_automatically") is False,"CONFIRM_RESPONSE")
                        result=backup.result(timeout=1200)
                    finally:
                        refusal_release.set();release.set();finish.set()
            finally:
                event.remove(database.SessionLocal,"after_rollback",after_rollback)
                event.remove(database.SessionLocal,"before_commit",before_commit)
                event.remove(database.SessionLocal,"after_commit",after_commit)
            need(bool(observed) and not attempts,"CAPTURE_OBSERVED")
            mark("REAL_CAPTURE_HOLD")
            target_root=new_root("dc-j41-win-r22-r28-r30-c-final-target-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-target-")
            env=environment(target_root,False)
            if os.name!="nt":
                for n in ("data","rehearsal-media","runtime","home"):(target_root/n).chmod(0o700)
            receipt={"cabinet_id":cabinet,"pair_id":result["pair"],"pair_sha256":result["checksum"],
                     "oracle":digest([observed[k] for k in ("schema","rows","refs","files")]),
                     "executed":executed,"denied":denied,"actor":actor,"patient":patient,"integrated":integrated}
            p=subprocess.run([sys.executable,"-B","-m","lab.lot05_j501_format","target",str(transfer)],
                             env=env,input=json.dumps({"receipt":receipt,"code":code}),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
            forward(p)
            need(p.returncode==0 and p.stdout.splitlines().count("G5_INDEPENDENT_RESTORE_PASS")==1,"RESTORE")
            need(offline.inventory(source,key,check_scope=False)==(observed["schema"],observed["rows"])
                 and references(source,media,key)==(observed["refs"],observed["files"]),"SOURCE_UNCHANGED")
            replay=confirm(executed,True)
            need(replay.status_code==409,"REPLAY_REFUSED")
            with closing(offline._conn(source,key)) as c:
                need(c.execute("SELECT count(*) FROM appointments").fetchone()==(1,)
                     and c.execute("SELECT count(*) FROM audit_logs WHERE action='CB03_ACTION_CONFIRMED'").fetchone()==(1,),"REPLAY_NO_MUTATION")
            mark("SOURCE_AND_REPLAY")
            for n in flags:setattr(settings,n,False)
            need(confirm(denied,True).status_code==404,"FLAGS_OFF")
            mark("FLAGS_OFF")
    finally:
        for n in flags:setattr(settings,n,False)
        for n in (FLAG,HTTP_FLAG,"DC_R28_PRESERVATION_LAB","DC_R30_REFERENCES_LAB","DC_R30B_DOCUMENT_CONTEXT_LAB","DC_R30C_RECOVERY_LAB","DC_R29_ENVELOPE_LAB","DC_R29_TRANSFER","DC_R29_RECOVERY_CODE","DC_R33_WAL_CAPTURE_LAB","DC_R33_EXTERNAL_PROOF","DC_R33_PUBLICATION_LAB"):
            os.environ.pop(n,None)
        database.engine.dispose()
        for p in (target_root,transfer):
            if p is not None:shutil.rmtree(p)
    need(not attempts,"NETWORK")
    mark("WORKER")

def worker(integrated=False):
    from lab.lot05_r22_iam import guard
    from lab.lot05_r33_fue_g import local_asgi_loop, local_http
    root=guard()
    if os.name!="nt":(root/"fue-browser").mkdir()
    with local_asgi_loop() as loop:
        with local_http(loop,root) as (app,origin,attempts):
            exercise(root,app,origin,attempts,integrated)
    mark("HTTP_CLEANUP")

def forward(p):
    for line in p.stdout.splitlines():
        if re.fullmatch(r"G5_[A-Z0-9_]+_PASS|R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS|FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0",line):
            print(line,flush=True)
    for line in p.stderr.splitlines():
        if re.fullmatch(r"G5_SAFE_(?:FRAME [a-zA-Z_0-9]+\.py [0-9]+|ERROR [a-zA-Z_0-9]+|REASON G5_[A-Z_]+)|R27_SAFE_(?:FRAME [a-z_0-9]+\.py [0-9]+|ERROR [A-Za-z_]+)",line):
            print(line,file=sys.stderr,flush=True)

def launch(integrated=False):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-final-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-",dir=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for n in ("data","rehearsal-media","runtime","home"):(root/n).chmod(0o700)
        baseline=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        forward(baseline)
        need(baseline.returncode==0 and "FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0" in baseline.stdout.splitlines(),"BASELINE")
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_j501_format","worker-integrated" if integrated else "worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1800)
        forward(p)
        expected=["AUTH_PREPARE_REFUSAL","DRAIN_REFUSAL","ATOMIC_COMMIT_DRAIN","REAL_CAPTURE_HOLD","J501_IDENTITY_TAMPER","J501_FORMAT_GAP","J501_HOLD_CLEANUP","J501_STAGE_REFUSALS","J501_AUTHENTIC_EMPTY_ONLY","J501_AUTHENTICATED_STAGE","J501_STAGE_MUTATION_REFUSED","INDEPENDENT_RESTORE","SOURCE_AND_REPLAY","FLAGS_OFF","WORKER","HTTP_CLEANUP"]
        index=expected.index("J501_AUTHENTIC_EMPTY_ONLY")
        integrated_marks=["J501_WORKER_HANDOFF","J501_JOB_APPROVAL_REFUSED","J501_WORKER_TAMPER_REFUSED",
                "J501_SAME_PAIR_APPLIED","J501_SAME_PAIR_ROLLBACK","J501_SAME_PAIR_HOLD","J501_INTEGRATED_CLEANUP"]
        expected[index:index+1]=integrated_marks if integrated else ["J501_AUTHENTIC_EMPTY_ONLY"]+integrated_marks
        markers=["G5_"+x+"_PASS" for x in expected]
        need(p.returncode==0 and [x for x in p.stdout.splitlines() if x in markers]==markers
             and p.stdout.splitlines().count("R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS")==1,"WORKER_VERDICT")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        mark("CLEANUP")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:worker()
        elif sys.argv[1:]==["worker-integrated"]:worker(True)
        elif sys.argv[1:]==["integrated"]:launch(True)
        elif len(sys.argv)==3 and sys.argv[1]=="target":
            payload=json.load(sys.stdin)
            target(Path(sys.argv[2]),payload["receipt"],payload["code"])
        elif len(sys.argv)==1:launch()
        else:need(False,"ARGS")
    except BaseException as e:
        import traceback
        for f in traceback.extract_tb(e.__traceback__):
            name=Path(f.filename).name
            if re.fullmatch(r"[a-zA-Z_0-9]+\.py",name):
                print("G5_SAFE_FRAME "+name+" "+str(f.lineno),file=sys.stderr,flush=True)
        print("G5_SAFE_ERROR "+type(e).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"G5_[A-Z_]+",str(e)):print("G5_SAFE_REASON "+str(e),file=sys.stderr,flush=True)
        sys.exit(1)
