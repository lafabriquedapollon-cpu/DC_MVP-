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
        print(json.dumps({"committed":sorted(report["committed"]),"unknown":report["unknown"],"staging_residue":report["staging_residue"],"capture_blocked":report["capture_blocked"]},sort_keys=True),flush=True)
        return
    # Initialize the same model registry as the already qualified parent.
    # Import only; never start the ASGI lifespan or serve requests.
    from backend.main import app
    from backend.services.backup_runtime_boundary_lab import RehearsalRuntimeBoundary
    from backend.services.daily_scheduler import create_rehearsal_backup_boundary
    from backend.services.backup_service import BackupService
    runtime=RehearsalRuntimeBoundary()
    from backend.services import backup_pair_lab as pair
    if mode=="before-cleanup":
        real_build=pair.build_pair
        def interrupted_build(*args,**kwargs):
            result=real_build(*args,**kwargs)
            need(result.get("cabinet_backup_verified") is False,"EARLY_CRASH_SCOPE")
            # A real archive exists, but the capture entry has not yet
            # verified the source/readback or cleaned its staging.
            os._exit(73)
        pair.build_pair=interrupted_build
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
    if mode=="retry-residue":
        need(result.get("status")=="FAILED" and result.get("backup_filename") is None
             and result.get("cabinet_backup_verified") is False,"RESIDUE_RETRY_ALLOWED")
        need(not attempts,"RESIDUE_RETRY_NETWORK")
        print("R33_RESIDUE_RETRY_REFUSED_PASS",flush=True)
        return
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
    need(set(initial["committed"])==old_ids and not initial["unknown"] and not initial["capture_blocked"],"PUBLICATION_INITIAL")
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
                timeout=3600 if os.name=="nt" else 300)
            if p.returncode!=exit_code:
                forward_failure(p)
            need(p.returncode==exit_code,"PUBLICATION_CRASH_EXIT")
            need(all(pub.sha(dest/n)==h for n,h in old.items()),"PUBLICATION_OLD_CHANGED")
            need(not (root/"data"/"cabinet.db").exists() and not (root/"data"/"media").exists(),"PUBLICATION_STAGE_LEFT")
            observed=restart()
            need(not observed["capture_blocked"] and not observed["staging_residue"],"PUBLICATION_UNEXPECTED_RESIDUE")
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
    # Earlier crash: real pair publication, before outer source validation
    # and staging cleanup. Do not automatically remove any residues.
    from backend.services import backup_pair_lab as pair
    baseline=restart()
    previous={p.name:pub.sha(p) for p in dest.iterdir() if p.is_file()}
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    source_hash=pub.sha(source)
    source_inventory=pair._inventory(media)
    env=dict(os.environ)
    for flag in ("DC_R30C_RECOVERY_LAB","DC_R29_ENVELOPE_LAB","DC_R29_TRANSFER","DC_R29_RECOVERY_CODE"):
        env.pop(flag,None)
    def run_early(mode,code):
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_publication",mode],
            env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding="utf-8",errors="replace",
            timeout=3600 if os.name=="nt" else 300)
        if p.returncode!=code:
            forward_failure(p)
        need(p.returncode==code,"EARLY_CRASH_EXIT")
        return p
    run_early("before-cleanup",73)
    staged_db=root/"data"/"cabinet.db"
    staged_media=root/"data"/"media"
    need(staged_db.is_file() and staged_media.is_dir(),"EARLY_CRASH_RESIDUE")
    need(pub.sha(staged_db)==source_hash and pair._inventory(staged_media)==source_inventory,"EARLY_CRASH_STAGE_BINDING")
    blocked=restart()
    extra=set(blocked["unknown"])-set(baseline["unknown"])
    need(blocked["committed"]==baseline["committed"] and len(extra)==1
         and set(blocked["unknown"])==set(baseline["unknown"])|extra
         and blocked["capture_blocked"] is True and blocked["staging_residue"]==["cabinet.db","media"],"EARLY_CRASH_FALSE_SUCCESS")
    point=extra.pop()
    need((dest/("pair-"+point+".zip")).is_file() and not (dest/("commit-"+point+".enc")).exists(),"EARLY_CRASH_ORPHAN")
    frozen={p.name:pub.sha(p) for p in dest.iterdir() if p.is_file()}
    retry=run_early("retry-residue",0)
    need(retry.stdout.splitlines().count("R33_RESIDUE_RETRY_REFUSED_PASS")==1,"EARLY_RETRY_REFUSED")
    need(restart()==blocked and {p.name:pub.sha(p) for p in dest.iterdir() if p.is_file()}==frozen
         and pub.sha(staged_db)==source_hash and pair._inventory(staged_media)==source_inventory
         and pub.sha(source)==source_hash and pair._inventory(media)==source_inventory,"EARLY_RETRY_MUTATED")
    print("R33_PUBLICATION_CRASH_STAGING_PASS",flush=True)
    # Explicit synthetic fixture cleanup, only after exact attestation of the
    # owned stage. The engine/reconciler itself never deletes unknown files.
    need(staged_db.resolve(strict=True)==staged_db and staged_media.resolve(strict=True)==staged_media
         and staged_db.parent==staged_media.parent==root/"data","EARLY_CLEANUP_SCOPE")
    staged_db.unlink()
    shutil.rmtree(staged_media)
    cleared=restart()
    need(cleared["committed"]==blocked["committed"] and cleared["unknown"]==blocked["unknown"]
         and not cleared["capture_blocked"] and not cleared["staging_residue"]
         and {p.name:pub.sha(p) for p in dest.iterdir() if p.is_file()}==frozen,"EARLY_CLEANUP_RESTART")
    print("R33_PUBLICATION_RESIDUE_HOLD_PASS",flush=True)
    need(all(pub.sha(dest/n)==h for n,h in previous.items())
         and all(pub.sha(dest/n)==h for n,h in old.items()),"PUBLICATION_OLD_CHANGED")
    print("R33_PUBLICATION_OLD_PRESERVED_PASS",flush=True)

if __name__=="__main__":
    try:
        need(len(sys.argv)==2 and sys.argv[1] in ("restart","before-commit","after-commit","before-cleanup","retry-residue"),"PUBLICATION_ARGS")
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
