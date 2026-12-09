"""R31 FUE-I: real backup callback on the existing R30 mixed SQLCipher LAB.
No runtime startup or actual scheduler email/push. Global writer wiring remains R33.
"""
import os,re,shutil,subprocess,sys,tempfile,threading,time
from pathlib import Path
from lab.lot05_r30_references import MARKS,B_MARKS,C_MARKS

def need(ok,label):
    if not ok:
        raise AssertionError("R31_"+label)

def worker():
    from lab.lot05_r22_iam import guard,network_guard
    root=guard()
    attempts=network_guard()
    from backend.main import app
    from backend.services.backup_orchestration_lab import Quiescence,Scheduler
    from backend.services.backup_service import BackupService
    from lab.lot05_r30_references import worker as replay
    gate=Quiescence()
    actual=BackupService.backup_active_database
    results=[]
    # Test watchdog only: Windows ACL attestations repeatedly spawn PowerShell.
    # R32 same fixture took 41m overall on Windows. Keep drain and capture
    # admission bounds unchanged; do not treat watchdog expiry as success.
    callback_budget=1800 if os.name=="nt" else 600
    def scheduled():
        started=time.monotonic()
        done=threading.Event()
        outcome=[]
        errors=[]
        def run():
            try:
                def invoke():
                    for kind in ("db","media"):
                        try:
                            with gate.writer(kind):
                                raise AssertionError("R31_WRITER_ADMITTED")
                        except RuntimeError as exc:
                            need(str(exc)=="R31_WRITER_BLOCKED","WRITER_REASON")
                    return actual()
                outcome.append(gate.capture(invoke,timeout=5))
            except BaseException as exc:
                errors.append(exc)
            finally:
                done.set()
        timer=Scheduler(run,initial=0,interval=86400)
        try:
            need(timer.start(),"START")
            need(done.wait(callback_budget),"CALLBACK_TIMEOUT")
        finally:
            drained=timer.stop(timeout=600)
            elapsed_ms=int((time.monotonic()-started)*1000)
            print(f"R31_CALLBACK_TIMING elapsed_ms={elapsed_ms} drained={int(drained)}",flush=True)
            need(drained,"DRAIN")
        if errors:
            raise errors[0]
        need(len(outcome)==1,"CALLBACK_RESULT")
        value=outcome[0]
        need(value.get("cabinet_backup_verified") is False,"CABINET_FLAG")
        results.append(value["status"])
        return value
    # Adapt only the call site in this disposable test process; underlying
    # BackupService, SQLCipher pair capture, verification and recovery are real.
    BackupService.backup_active_database=staticmethod(scheduled)
    try:
        replay(True,True)
    finally:
        BackupService.backup_active_database=staticmethod(actual)
    need(results.count("LAB_PRESERVATION_VERIFIED")==2 and "FAILED" in results,"STATUS")
    need(not attempts,"NETWORK")
    print("R31_REAL_CALLBACK_STATUS_PASS",flush=True)
    print("R31_REAL_CALLBACK_KEEP_HOLD",flush=True)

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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r31_runtime","worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=6600 if os.name=="nt" else 3600)
        marks=list(MARKS)
        marks.insert(marks.index("BC_SOURCE")+1,B_MARKS[0])
        at=marks.index("SOURCE_UNCHANGED")
        marks[at:at]=B_MARKS[1:]
        at=marks.index("NO_NETWORK")
        marks[at:at]=C_MARKS
        expected=["R30_"+m+"_PASS" for m in marks]+["R30_PREFLIGHT_COMPLETE_KEEP_HOLD","R31_REAL_CALLBACK_STATUS_PASS","R31_REAL_CALLBACK_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        timings=[x for x in p.stdout.splitlines() if re.fullmatch(r"R31_CALLBACK_TIMING elapsed_ms=[0-9]{1,10} drained=[01]",x)]
        for x in timings:
            print(x,flush=True)
        need(bool(timings) and all(x.endswith("drained=1") for x in timings),"CALLBACK_TIMINGS")
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28|29|30|31)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R(?:30|31)_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R31_RUNTIME_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R31_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R31_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R31_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"R(?:30|31)_[A-Z_]+",str(exc)):
            print("R31_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
