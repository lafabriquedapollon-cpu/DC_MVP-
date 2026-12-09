"""R33-A combined LAB candidate: R30 final reference corpus + R31 callback + R32 policy.
No global writer wiring, atomic publication journal, positive archive fallback or live activation.
"""
import os,re,shutil,subprocess,sys,tempfile,threading,time
from pathlib import Path
from lab.lot05_r30final_campaign import MARKS

def need(ok,label):
    if not ok:
        raise AssertionError("R33_"+label)

def worker():
    from lab.lot05_r22_iam import guard,network_guard,sha
    root=guard()
    attempts=network_guard()
    from backend.main import app
    from backend.services.backup_runtime_boundary_lab import RehearsalRuntimeBoundary,FLAG
    from backend.services.daily_scheduler import create_rehearsal_backup_boundary
    from backend.services.backup_policy_lab import destination,revalidate,capacity,Generation,retention_dry_run,MAX_BYTES
    from backend.services.backup_service import BackupService
    from lab.lot05_r30final_campaign import worker as replay
    need(FLAG not in os.environ,"BOUNDARY_UNEXPECTED_FLAG")
    try:
        RehearsalRuntimeBoundary()
    except ValueError as exc:
        need(str(exc)=="R33_BOUNDARY_GUARD","BOUNDARY_FLAG_REASON")
    else:
        raise AssertionError("R33_BOUNDARY_ENABLED_WITHOUT_FLAG")
    # Prove ordinary attachment behavior with the opt-in flag absent.
    from backend.services import acte_attachment_storage as ordinary_storage
    from backend.services.backup_runtime_boundary_lab import require_capture_owner,refuse_legacy_scheduler,media_writer
    from PIL import Image
    import io
    require_capture_owner()
    refuse_legacy_scheduler()
    with media_writer() as lease:
        need(lease is None,"ORDINARY_MEDIA_LEASE")
    ordinary_media=root/"rehearsal-media"/"acte-attachments"
    need(not ordinary_media.exists(),"ORDINARY_MEDIA_EMPTY")
    buf=io.BytesIO()
    Image.new("RGB",(8,8),(12,34,56)).save(buf,format="PNG")
    plain=buf.getvalue()
    ordinary_binding=(1,1,901)
    url=ordinary_storage.stage_attachment(ordinary_binding,plain)
    name=url[len(ordinary_storage.PREFIX):]
    need(ordinary_storage.read_attachment(ordinary_binding,name)==(plain,"image/png"),"ORDINARY_READBACK")
    target,_=ordinary_storage._location(ordinary_binding,name)
    need(target.parent==ordinary_media and set(ordinary_media.iterdir())=={target},"ORDINARY_SCOPE")
    target.unlink()
    ordinary_media.rmdir()
    print("R33_ORDINARY_MEDIA_COMPAT_PASS",flush=True)
    os.environ[FLAG]="1"
    runtime=RehearsalRuntimeBoundary()
    gate=runtime.gate
    source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
    backups=data/"backups"
    if not backups.exists():
        backups.mkdir() if os.name=="nt" else backups.mkdir(mode=0o700)
    binding=destination(backups,data,[media])
    actual=BackupService.backup_active_database
    successful=[]
    failed=[]
    direct_refusals=[]
    direct_media_refusals=[]
    direct_fs_refusals=[]
    drained_writer=[]
    callback_budget=3600 if os.name=="nt" else 600
    def archive_hashes():
        return {p.name:sha(p) for p in backups.iterdir() if p.is_file()}
    def invoke():
        from backend import database
        from sqlalchemy import text
        # Force a fresh pool for the first callback, and prove the new-connect
        # hook as well as the checkout hook on an already established pool.
        for open_handle in (database.engine.connect,database.engine.raw_connection):
            try:
                with_handle=open_handle()
            except RuntimeError as exc:
                need(str(exc)=="R31_WRITER_BLOCKED","DIRECT_DB_REASON")
                direct_refusals.append(1)
            else:
                with_handle.close()
                raise AssertionError("R33_DIRECT_DB_ADMITTED")
        if not successful and not failed:
            database.engine.dispose()
            try:
                with database.engine.connect():
                    raise AssertionError("R33_NEW_CONNECT_ADMITTED")
            except RuntimeError as exc:
                need(str(exc)=="R31_WRITER_BLOCKED","NEW_CONNECT_REASON")
                direct_refusals.append(1)
        for kind in ("db","media"):
            try:
                with gate.writer(kind):
                    raise AssertionError("R33_WRITER_ADMITTED")
            except RuntimeError as exc:
                need(str(exc)=="R31_WRITER_BLOCKED","WRITER_REASON")
        from backend.services import acte_attachment_storage as storage
        for direct in (lambda:storage.stage_attachment((1,1,1),b""),
                       lambda:storage.append_upload(None,None,1,b"")):
            try:
                direct()
            except RuntimeError as exc:
                need(str(exc)=="R31_WRITER_BLOCKED","DIRECT_MEDIA_REASON")
                direct_media_refusals.append(1)
            else:
                raise AssertionError("R33_DIRECT_MEDIA_ADMITTED")
        from backend.services import clinical_asset_storage
        try:
            clinical_asset_storage.store_clinical_asset_bytes(None,employer_id=1,
                patient_id=1,asset_id=1,content=b"synthetic")
        except RuntimeError as exc:
            need(str(exc)=="R31_WRITER_BLOCKED","CLINICAL_MEDIA_REASON")
            direct_media_refusals.append(1)
        else:
            raise AssertionError("R33_CLINICAL_MEDIA_ADMITTED")
        sentinel=media/"r33-source-write-negative"
        need(not sentinel.exists(),"SOURCE_SENTINEL")
        for mutate in (lambda:sentinel.write_bytes(b"synthetic"),
                       lambda:sentinel.mkdir(),
                       lambda:sentinel.unlink(),
                       lambda:os.replace(root/"nonexistent-r33-source",sentinel)):
            try:
                mutate()
            except RuntimeError as exc:
                need(str(exc)=="R33_SOURCE_MEDIA_WRITE_REFUSED","SOURCE_FS_REASON")
                direct_fs_refusals.append(1)
            else:
                raise AssertionError("R33_SOURCE_FS_ADMITTED")
        need(not sentinel.exists(),"SOURCE_FS_MUTATION")
        # Exercise actual adapter entry points, not only the abstract gate.
        for attempt in (lambda:runtime.stage_attachment((1,1,1),b""),):
            try:
                attempt()
            except RuntimeError as exc:
                need(str(exc)=="R31_WRITER_BLOCKED","MEDIA_ADAPTER_REASON")
            else:
                raise AssertionError("R33_MEDIA_ADAPTER_ADMITTED")
        try:
            with runtime.db_session():
                raise AssertionError("R33_DB_ADAPTER_ADMITTED")
        except RuntimeError as exc:
            need(str(exc)=="R31_WRITER_BLOCKED","DB_ADAPTER_REASON")
        revalidate(binding,data,[media])
        before=archive_hashes()
        try:
            capacity(binding,snapshot_bytes=MAX_BYTES,media_bytes=0,workspace_bytes=0,publication_bytes=0,reserve_bytes=0)
        except OSError as exc:
            need(str(exc)=="R32_INSUFFICIENT_CAPACITY","CAPACITY_REASON")
        else:
            raise AssertionError("R33_CAPACITY_ALLOWED")
        need(archive_hashes()==before,"CAPACITY_MUTATION")
        db_size=source.stat().st_size
        media_size=sum(p.stat().st_size for p in media.rglob("*") if p.is_file())
        total=db_size+media_size
        # LAB estimate only, not a proven production upper bound.
        decision=capacity(binding,snapshot_bytes=db_size,media_bytes=media_size,
                          workspace_bytes=4*total,publication_bytes=4*total,reserve_bytes=64*1024*1024)
        need(decision.free>=decision.required,"CAPACITY")
        # Native witness is exercised during the real successful capture,
        # not in a separately simulated callback. The earlier negative
        # captures preserve their existing behavior.
        prove_external=len(failed)==3 and not successful
        if prove_external:
            os.environ["DC_R33_EXTERNAL_PROOF"]="1"
        try:
            value=actual()
        finally:
            os.environ.pop("DC_R33_EXTERNAL_PROOF",None)
        revalidate(binding,data,[media])
        need(value.get("cabinet_backup_verified") is False and value.get("apply_permitted") is False and value.get("boot_permitted") is False,"CABINET_FLAGS")
        if value["status"]=="LAB_PRESERVATION_VERIFIED":
            filename=value["backup_filename"]
            need(filename=="pair-"+value["pair"]+".zip" and sha(backups/filename)==value["checksum"],"PAIR_BINDING")
            successful.append((value["pair"],filename))
        elif value["status"]=="FAILED":
            failed.append(value["status"])
            need(archive_hashes()==before,"FAILED_MUTATION")
        else:
            raise AssertionError("R33_UNEXPECTED_STATUS")
        return value
    def scheduled():
        started=time.monotonic()
        done=threading.Event()
        outcome=[]
        errors=[]
        def run():
            try:
                return invoke()
            except BaseException as exc:
                errors.append(exc)
                done.set()
                raise
        def observed(value):
            outcome.append(value)
            done.set()
        timer=create_rehearsal_backup_boundary(runtime,run,drain_timeout=15,
                                               initial=0,interval=86400,on_result=observed)
        try:
            need(timer.start(),"START")
            need(done.wait(callback_budget),"CALLBACK_TIMEOUT")
        finally:
            drained=timer.stop(timeout=600)
            print(f"R33_CALLBACK_TIMING elapsed_ms={int((time.monotonic()-started)*1000)} drained={int(drained)}",flush=True)
            need(drained,"DRAIN")
        if errors:
            raise errors[0]
        need(len(outcome)==1,"CALLBACK_RESULT")
        return outcome[0]
    def prove_real_writer_drain():
        # Run on the fresh synthetic baseline BEFORE the reference campaign
        # hashes its source. SQLAlchemy's connection initialization may set
        # journal_mode=WAL even when the transaction is rolled back.
        from backend import database
        from sqlalchemy import text
        from contextlib import closing
        from backend.core.key_material import sqlcipher_passphrase
        from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
        ready=threading.Event()
        release=threading.Event()
        done=threading.Event()
        errors=[]
        results=[]
        def holder():
            try:
                with database.SessionLocal() as db:
                    changed=db.execute(text("UPDATE alembic_version SET version_num=version_num"))
                    need(changed.rowcount==1,"WRITER_ROW")
                    ready.set()
                    need(release.wait(15),"WRITER_RELEASE")
                    db.rollback()
                drained_writer.append(1)
            except BaseException as exc:
                errors.append(exc)
                ready.set()
        def probe():
            need(drained_writer==[1] or release.is_set(),"WRITER_RELEASE_ORDER")
            with closing(offline._conn(source,sqlcipher_passphrase())) as conn:
                need(conn.execute("SELECT version_num FROM alembic_version").fetchall()==[("neo000000033",)],"WRITER_BASELINE")
            return "HOLD"
        def observe(result):
            results.append(result)
            done.set()
        timer=create_rehearsal_backup_boundary(runtime,probe,drain_timeout=15,
                                              initial=0,interval=86400,on_result=observe)
        t=threading.Thread(target=holder)
        t.start()
        try:
            need(ready.wait(10) and not errors,"WRITER_READY")
            need(timer.start(),"WRITER_TIMER_START")
            with gate._cv:
                need(gate._cv.wait_for(lambda:gate._capture,timeout=5),"WRITER_DRAIN_GATE")
                need(bool(gate._leases) and not done.is_set(),"WRITER_DRAIN_WAIT")
            release.set()
            t.join(16)
            need(not t.is_alive() and not errors and drained_writer==[1],"WRITER_DRAINED")
            need(done.wait(15) and results==["HOLD"],"WRITER_PROBE_RESULT")
        finally:
            release.set()
            t.join(16)
            need(timer.stop(timeout=30),"WRITER_TIMER_STOP")
        # Restore DELETE mode before freezing any R30 source witness.
        database.engine.dispose()
        with closing(pair._open_db(source,sqlcipher_passphrase())) as conn:
            need(conn.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"WRITER_JOURNAL_RESET")
        offline._sidecars(source)
        print("R33_WRITER_PREFLIGHT_PASS",flush=True)

    def prove_real_media_drain():
        from backend.services import acte_attachment_storage as storage
        from PIL import Image
        import io
        ready=threading.Event()
        release=threading.Event()
        done=threading.Event()
        errors=[]
        outcome=[]
        results=[]
        binding=(1,1,901)
        buf=io.BytesIO()
        Image.new("RGB",(16,16),(40,80,120)).save(buf,format="PNG")
        payload=buf.getvalue()
        folder=media/"acte-attachments"
        need(not folder.exists(),"MEDIA_PREFLIGHT_EMPTY")
        def holder():
            try:
                with runtime.writer("media") as lease:
                    ready.set()
                    need(release.wait(15),"MEDIA_WRITER_RELEASE")
                    # Real public entry under an already admitted operation,
                    # including write, fsync and authenticated readback.
                    outcome.append(storage.stage_attachment(binding,payload,_lease=lease))
            except BaseException as exc:
                errors.append(exc)
                ready.set()
        def probe():
            need(len(outcome)==1,"MEDIA_WRITER_OUTCOME")
            name=outcome[0][len(storage.PREFIX):]
            need(storage.read_attachment(binding,name)==(payload,"image/png"),"MEDIA_WRITER_READBACK")
            return "HOLD"
        def observe(value):
            results.append(value)
            done.set()
        timer=create_rehearsal_backup_boundary(runtime,probe,drain_timeout=15,
                                              initial=0,interval=86400,on_result=observe)
        t=threading.Thread(target=holder)
        t.start()
        try:
            need(ready.wait(10) and not errors,"MEDIA_WRITER_READY")
            need(timer.start(),"MEDIA_TIMER_START")
            with gate._cv:
                need(gate._cv.wait_for(lambda:gate._capture,timeout=5),"MEDIA_DRAIN_GATE")
                need(bool(gate._leases) and not done.is_set(),"MEDIA_DRAIN_WAIT")
            release.set()
            t.join(16)
            need(not t.is_alive() and not errors and len(outcome)==1,"MEDIA_WRITER_DRAINED")
            need(done.wait(15) and results==["HOLD"],"MEDIA_PROBE_RESULT")
        finally:
            release.set()
            t.join(16)
            need(timer.stop(timeout=30),"MEDIA_TIMER_STOP")
        # Remove only the preflight-owned encrypted file and empty directory,
        # before the reference campaign computes its immutable source oracle.
        name=outcome[0][len(storage.PREFIX):]
        target,_=storage._location(binding,name)
        need(target.parent==folder and set(folder.iterdir())=={target},"MEDIA_FIXTURE_SCOPE")
        target.unlink()
        folder.rmdir()
        need(not folder.exists(),"MEDIA_PREFLIGHT_CLEANUP")
        print("R33_MEDIA_PREFLIGHT_PASS",flush=True)

    from backend.services import backup_entry_pair_lab as entry,daily_scheduler
    for bypass,reason in ((BackupService.backup_active_database,"R33_CAPTURE_BOUNDARY_REQUIRED"),
                          (entry._capture,"R33_CAPTURE_BOUNDARY_REQUIRED"),
                          (daily_scheduler.start_daily_scheduler,"R33_LEGACY_SCHEDULER_REFUSED")):
        try:
            bypass()
        except RuntimeError as exc:
            need(str(exc)==reason,"BOUNDARY_BYPASS_REASON")
        else:
            raise AssertionError("R33_BOUNDARY_BYPASS_ADMITTED")
    print("R33_CAPTURE_ENTRY_REFUSED_PASS",flush=True)
    from backend import database
    from contextlib import closing
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    # Enrollment with an already borrowed real connection must fail closed.
    with database.engine.connect():
        try:
            with runtime.protect_engine_checkouts():
                raise AssertionError("R33_PREEXISTING_HANDLE_ADMITTED")
        except RuntimeError as exc:
            need(str(exc)=="R33_POOL_PREEXISTING_HANDLE","PREEXISTING_HANDLE_REASON")
    database.engine.dispose()
    with closing(pair._open_db(source,sqlcipher_passphrase())) as conn:
        need(conn.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"PREEXISTING_JOURNAL")
    offline._sidecars(source)
    print("R33_PREEXISTING_HANDLE_REFUSED_PASS",flush=True)
    try:
        with runtime.protect_engine_checkouts(),runtime.protect_media_writers():
            prove_real_writer_drain()
            prove_real_media_drain()
            os.environ["DC_R33_BASE_ARCHIVE_LAB"]="1"
            os.environ["DC_R33_PUBLICATION_LAB"]="1"
            try:
                replay(runtime=runtime,backup_callback=scheduled)
                from lab.lot05_r33_publication import prove
                from backend.services import backup_pair_lab as pair
                witness=(sha(source),pair._inventory(media))
                prove(root,successful)
                need((sha(source),pair._inventory(media))==witness,"PUBLICATION_SOURCE_CHANGED")
            finally:
                os.environ.pop("DC_R33_PUBLICATION_LAB",None)
                os.environ.pop("DC_R33_BASE_ARCHIVE_LAB",None)
    finally:
        os.environ.pop(FLAG,None)
    need(BackupService.backup_active_database is actual,"BACKUP_ENTRY_CHANGED")
    need(len(successful)==2 and len(failed)==3,"STATUS")
    need(len(direct_refusals)==11 and drained_writer==[1],"DIRECT_DB_PROOF")
    need(len(direct_media_refusals)==15 and len(direct_fs_refusals)==20,"DIRECT_MEDIA_PROOF")
    print("R33_SOURCE_FS_REFUSED_PASS",flush=True)
    print("R33_DIRECT_MEDIA_REFUSED_PASS",flush=True)
    print("R33_DIRECT_ENGINE_DRAIN_PASS",flush=True)
    before=archive_hashes()
    need(all(filename in before for _,filename in successful),"OLD_PAIR")
    records=[Generation(successful[0][0],1,"UNKNOWN"),Generation(successful[1][0],2,"RECOVERABLE")]
    plan=retention_dry_run(records,keep=1)
    need(plan["status"]=="DRY_RUN_ONLY" and not plan["candidates"] and set(plan["preserve"])=={x[0] for x in successful},"RETENTION")
    need(archive_hashes()==before and not attempts,"UNCHANGED")
    print("R33_EXPLICIT_RUNTIME_ADAPTERS_PASS",flush=True)
    print("R33_COMBINED_CALLBACK_POLICY_PASS",flush=True)
    print("R33_REAL_PAIR_RETENTION_PASS",flush=True)
    print("R33_CONVERGENCE_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-final-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (root/name).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        baseline="FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0"
        need(p.returncode==0 and baseline in p.stdout.splitlines(),"BASELINE")
        print(baseline,flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_convergence","worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=13200 if os.name=="nt" else 3600)
        expected=["R33_ORDINARY_MEDIA_COMPAT_PASS","R33_CAPTURE_ENTRY_REFUSED_PASS","R33_PREEXISTING_HANDLE_REFUSED_PASS","R33_WRITER_PREFLIGHT_PASS","R33_MEDIA_PREFLIGHT_PASS"]+["R30FINAL_"+m+"_PASS" for m in MARKS]+["R30FINAL_COMPLETE_KEEP_HOLD","R33_DIRECT_MEDIA_REFUSED_PASS","R33_DIRECT_ENGINE_DRAIN_PASS","R33_EXPLICIT_RUNTIME_ADAPTERS_PASS","R33_COMBINED_CALLBACK_POLICY_PASS","R33_REAL_PAIR_RETENTION_PASS","R33_CONVERGENCE_KEEP_HOLD"]
        expected.insert(expected.index("R30FINAL_OPAQUE_SOURCE_PASS")+1,"R33_COMBINED_APPEND_PASS")
        expected.insert(expected.index("R30FINAL_ENTRY_PASS"),"R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS")
        expected.insert(expected.index("R30FINAL_MIXED_PASS"),"R33_BASE_SOURCE_STAGE_PASS")
        expected.insert(expected.index("R30FINAL_TARGET_HOLD_PASS"),"R33_BASE_TARGET_READBACK_PASS")
        index=expected.index("R30FINAL_COMPLETE_KEEP_HOLD")+1
        expected[index:index]=["R33_PUBLICATION_COMMIT_PASS","R33_PUBLICATION_CRASH_BEFORE_PASS",
                               "R33_PUBLICATION_CRASH_AFTER_PASS","R33_PUBLICATION_CRASH_STAGING_PASS",
                               "R33_PUBLICATION_RESIDUE_HOLD_PASS","R33_PUBLICATION_OLD_PRESERVED_PASS"]
        expected.insert(expected.index("R33_DIRECT_MEDIA_REFUSED_PASS"),"R33_SOURCE_FS_REFUSED_PASS")
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        timings=[x for x in p.stdout.splitlines() if re.fullmatch(r"R33_CALLBACK_TIMING elapsed_ms=[0-9]{1,10} drained=[01]",x)]
        for x in timings:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28|29|30|33|30FINAL)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R(?:30|31|33|30FINAL)_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0,"WORKER_FAILED")
        need(len(timings)==5 and all(x.endswith("drained=1") for x in timings),"CALLBACK_TIMINGS")
        need(observed==expected,"MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R33_RUNTIME_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R33_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R33_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R33_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"R(?:30|31|33|30FINAL)_[A-Z_]+",str(exc)):
            print("R33_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
