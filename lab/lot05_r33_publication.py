"""Process-crash and restart witness over the real isolated R33 capture engine."""
import json
import re
import traceback
import os
from pathlib import Path
import shutil
import subprocess
import sys

def need(ok,reason):
    if not ok:
        raise AssertionError("R33_"+reason)

def child(mode):
    from lab.lot05_r22_iam import guard,network_guard
    root=guard()
    attempts=network_guard()
    from backend.services import backup_publication_lab as pub
    if mode=="restart":
        report=pub.reconcile(root)
        print(json.dumps({"committed":sorted(report["committed"]),"unknown":report["unknown"]},sort_keys=True),flush=True)
        return
    # Initialize the same model registry as the already qualified parent.
    # Import only; never start the ASGI lifespan or serve requests.
    from backend.main import app
    from backend.services.backup_runtime_boundary_lab import RehearsalRuntimeBoundary
    from backend.services.daily_scheduler import create_rehearsal_backup_boundary
    from backend.services.backup_service import BackupService
    runtime=RehearsalRuntimeBoundary()
    original=pub.publish_bytes
    def interrupted(dest,name,payload):
        if mode=="before-commit" and name.startswith("commit-"):
            # Real pair and encrypted envelope are already published, staging
            # cleaned, but the authenticated commit has not been created.
            os._exit(71)
        result=original(dest,name,payload)
        if mode=="after-commit" and name.startswith("commit-"):
            # Receipt durable/readable, but capture has not returned SUCCESS.
            os._exit(72)
        return result
    pub.publish_bytes=interrupted
    with runtime.protect_engine_checkouts(),runtime.protect_media_writers():
        boundary=create_rehearsal_backup_boundary(runtime,BackupService.backup_active_database,drain_timeout=15)
        result=boundary.run_once()
    need(result.get("status")!="FAILED","PUBLICATION_CAPTURE_REFUSED")
    need(False,"CRASH_NOT_REACHED")

def forward_failure(p):
    # Forward only existing safe markers, never raw output, paths or secrets.
    for line in p.stderr.splitlines():
        if re.fullmatch(r"R(?:27|33)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R33_[A-Z_]+)",line):
            print(line,file=sys.stderr,flush=True)


def prove(root,successful):
    from backend.services import backup_publication_lab as pub
    from lab.lot05_r29_convergence import transfer_root
    import secrets
    dest=pub.directory(root)
    initial=pub.reconcile(root)
    old_ids={point for point,_ in successful}
    need(set(initial["committed"])==old_ids and not initial["unknown"],"PUBLICATION_INITIAL")
    need(sum(x["envelope_sha256"] is not None for x in initial["committed"].values())==1,"PUBLICATION_ENVELOPE_BINDING")
    old={p.name:pub.sha(p) for p in dest.iterdir() if p.is_file()}
    print("R33_PUBLICATION_COMMIT_PASS",flush=True)
    def restart():
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_publication","restart"],
            stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=180)
        if p.returncode!=0:
            forward_failure(p)
        need(p.returncode==0,"PUBLICATION_RESTART")
        return json.loads(p.stdout.strip().splitlines()[-1])
    for mode,exit_code in (("before-commit",71),("after-commit",72)):
        transfer=transfer_root()
        env=dict(os.environ,DC_R30C_RECOVERY_LAB="1",DC_R29_ENVELOPE_LAB="1",
                 DC_R29_TRANSFER=str(transfer),DC_R29_RECOVERY_CODE=secrets.token_hex(32))
        try:
            p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_publication",mode],
                env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding="utf-8",errors="replace",
                timeout=1800 if os.name=="nt" else 300)
            if p.returncode!=exit_code:
                forward_failure(p)
            need(p.returncode==exit_code,"PUBLICATION_CRASH_EXIT")
            need(all(pub.sha(dest/n)==h for n,h in old.items()),"PUBLICATION_OLD_CHANGED")
            need(not (root/"data"/"cabinet.db").exists() and not (root/"data"/"media").exists(),"PUBLICATION_STAGE_LEFT")
            observed=restart()
            if mode=="before-commit":
                need(set(observed["committed"])==old_ids and len(observed["unknown"])==1,"PUBLICATION_FALSE_SUCCESS")
                orphan=observed["unknown"][0]
                need((dest/("pair-"+orphan+".zip")).is_file()
                     and (dest/("envelope-"+orphan+".json")).is_file()
                     and not (dest/("commit-"+orphan+".enc")).exists(),"PUBLICATION_ORPHAN")
                print("R33_PUBLICATION_CRASH_BEFORE_PASS",flush=True)
            else:
                need(old_ids<set(observed["committed"]) and len(observed["committed"])==3
                     and observed["unknown"]==[orphan],"PUBLICATION_RESTART_COMMIT")
                new_id=(set(observed["committed"])-old_ids).pop()
                # Reconciliation must reject corruption of the new encrypted
                # envelope without invalidating old valid points or deleting it.
                target=dest/("envelope-"+new_id+".json")
                payload=target.read_bytes()
                target.write_bytes(bytes([payload[0]^1])+payload[1:])
                try:
                    corrupted=restart()
                    need(set(corrupted["committed"])==old_ids and set(corrupted["unknown"])=={orphan,new_id},"PUBLICATION_CORRUPT_ACCEPTED")
                finally:
                    target.write_bytes(payload)
                need(restart()==observed,"PUBLICATION_RESTART_RESET")
                print("R33_PUBLICATION_CRASH_AFTER_PASS",flush=True)
        finally:
            shutil.rmtree(transfer)
            need(not transfer.exists(),"PUBLICATION_TRANSFER_CLEANUP")
    need(all(pub.sha(dest/n)==h for n,h in old.items()),"PUBLICATION_OLD_CHANGED")
    print("R33_PUBLICATION_OLD_PRESERVED_PASS",flush=True)

if __name__=="__main__":
    try:
        need(len(sys.argv)==2 and sys.argv[1] in ("restart","before-commit","after-commit"),"PUBLICATION_ARGS")
        child(sys.argv[1])
    except BaseException as exc:
        print("R33_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if name in {"lot05_r33_publication.py","backup_publication_lab.py","backup_runtime_boundary_lab.py","backup_entry_pair_lab.py","backup_orchestration_lab.py","daily_scheduler.py","database.py","main.py"}:
                print(f"R33_SAFE_FRAME {name} {frame.lineno}",file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R33_[A-Z_]+",str(exc)):
            print("R33_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
