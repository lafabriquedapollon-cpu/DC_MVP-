"""R32 FUE-I: policy preflight around the actual R30 SQLCipher pair and independent recovery.
No live policy, retention deletion, key export, or cabinet activation.
"""
import os,re,shutil,subprocess,sys,tempfile
from pathlib import Path
from lab.lot05_r30_references import MARKS,B_MARKS,C_MARKS

def need(ok,label):
    if not ok:
        raise AssertionError("R32_"+label)

def worker():
    from lab.lot05_r22_iam import guard,network_guard,sha
    from contextlib import closing
    root=guard()
    attempts=network_guard()
    from backend.main import app
    from backend.services.backup_policy_lab import destination,revalidate,capacity,Generation,retention_dry_run,MAX_BYTES
    from backend.services.backup_service import BackupService
    from lab.lot05_r30_references import worker as replay
    source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
    backups=data/"backups"
    if not backups.exists():
        backups.mkdir() if os.name=="nt" else backups.mkdir(mode=0o700)
    binding=destination(backups,data,[media])
    actual=BackupService.backup_active_database
    successful=[]
    failed=[]
    def archive_hashes():
        return {p.name:sha(p) for p in backups.iterdir() if p.is_file()}
    def checked():
        revalidate(binding,data,[media])
        before=archive_hashes()
        # Deliberate capacity refusal without creating or deleting a file.
        try:
            capacity(binding,snapshot_bytes=MAX_BYTES,media_bytes=0,workspace_bytes=0,publication_bytes=0,reserve_bytes=0)
        except OSError as exc:
            need(str(exc)=="R32_INSUFFICIENT_CAPACITY","CAPACITY_REASON")
        else:
            raise AssertionError("R32_CAPACITY_ALLOWED")
        need(archive_hashes()==before,"CAPACITY_MUTATION")
        db_size=source.stat().st_size
        media_size=sum(p.stat().st_size for p in media.rglob("*") if p.is_file())
        total=db_size+media_size
        # Conservative fixture estimate, not a proven production upper bound.
        decision=capacity(binding,snapshot_bytes=db_size,media_bytes=media_size,
                          workspace_bytes=4*total,publication_bytes=4*total,reserve_bytes=64*1024*1024)
        need(decision.free>=decision.required,"CAPACITY")
        value=actual()
        revalidate(binding,data,[media])
        need(value.get("cabinet_backup_verified") is False,"CABINET_FLAG")
        if value["status"]=="LAB_PRESERVATION_VERIFIED":
            filename=value["backup_filename"]
            need(filename=="pair-"+value["pair"]+".zip" and sha(backups/filename)==value["checksum"],"PAIR_BINDING")
            successful.append((value["pair"],filename))
        elif value["status"]=="FAILED":
            failed.append(value["status"])
            need(archive_hashes()==before,"FAILED_MUTATION")
        else:
            raise AssertionError("R32_UNEXPECTED_STATUS")
        return value
    BackupService.backup_active_database=staticmethod(checked)
    try:
        replay(True,True)
    finally:
        BackupService.backup_active_database=staticmethod(actual)
    need(len(successful)==2 and bool(failed),"STATUS")
    before=archive_hashes()
    need(all(filename in before for _,filename in successful),"OLD_PAIR")
    # Only the second pair was independently restored by replay; the first
    # remains UNKNOWN for retention policy even though its local readback passed.
    records=[Generation(successful[0][0],1,"UNKNOWN"),Generation(successful[1][0],2,"RECOVERABLE")]
    plan=retention_dry_run(records,keep=1)
    need(plan["status"]=="DRY_RUN_ONLY" and not plan["candidates"] and set(plan["preserve"])=={x[0] for x in successful},"RETENTION")
    need(archive_hashes()==before and not attempts,"UNCHANGED")
    print("R32_REAL_POLICY_PAIR_PASS",flush=True)
    print("R32_REAL_POLICY_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-",dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r32_runtime","worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        marks=list(MARKS)
        marks.insert(marks.index("BC_SOURCE")+1,B_MARKS[0])
        at=marks.index("SOURCE_UNCHANGED")
        marks[at:at]=B_MARKS[1:]
        at=marks.index("NO_NETWORK")
        marks[at:at]=C_MARKS
        expected=["R30_"+m+"_PASS" for m in marks]+["R30_PREFLIGHT_COMPLETE_KEEP_HOLD","R32_REAL_POLICY_PAIR_PASS","R32_REAL_POLICY_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28|29|30|32)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R(?:30|32)_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R32_RUNTIME_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R32_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R32_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R32_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"R(?:30|32)_[A-Z_]+",str(exc)):
            print("R32_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
