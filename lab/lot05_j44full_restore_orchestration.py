"""R20 actual worker entrypoint, synthetic encrypted DB/media only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4
import zipfile

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44full_iam_persistent_lock import probe
from backend.core.restore_provenance import active_lock_paths
from backend.core.runtime_supervisor import RuntimeSupervisor

MARKS=("CABINET_APPLY_HOLD","BUSY_LEASE_NO_MUTATION","TAMPER_NO_MUTATION",
       "PORTABLE_NO_MUTATION","SUCCESS_HOLD","SUCCESS_DB_MEDIA",
       "SUCCESS_RESCUES_VAULT","ROLLBACK_HOLD","ROLLBACK_DB_MEDIA",
       "ROLLBACK_RESCUES_VAULT","CRASH_HOLD","CRASH_RESCUES",
       "NO_RUNTIME_RELEASE","SOURCE_UNCHANGED")
TERMINAL="J44ORCH_14_CHECKS_COMPLETE_CANDIDATE_HOLD"
REMAINING_MARKS=MARKS[10:]
REMAINING_TERMINAL="J44ORCH_4_REMAINING_CHECKS_COMPLETE_CANDIDATE_HOLD"

def need(ok,label):
    if not ok:
        raise ValueError("ORCH_"+label)

def mark(label):
    print("J44ORCH_"+label+"_PASS",flush=True)

CHILD=r"""
import os,sys
from backend.services.guided_restore_worker import GuidedRestoreWorker
class Worker(GuidedRestoreWorker):
    @staticmethod
    def _launch_app(*a,**k):
        raise AssertionError("ORCH_LAUNCH_FORBIDDEN")
    @staticmethod
    def _smoke_check(*a,**k):
        raise AssertionError("ORCH_SMOKE_FORBIDDEN")
    @staticmethod
    def _apply_media(*a,**k):
        GuidedRestoreWorker._apply_media(*a,**k)
        if sys.argv[2]=="rollback":
            raise RuntimeError("SYNTHETIC_POST_MEDIA_FAILURE")
        if sys.argv[2]=="crash":
            os._exit(73)
# Exception events are emitted even when the product catches them.
# Restrict diagnostics to source filename, function, line, exception class and
# numeric Windows/OS error code. No exception messages or filesystem paths.
from pathlib import Path
import re
def trace(frame,event,arg):
    name=Path(frame.f_code.co_filename).name
    if name not in ("guided_restore_worker.py","guided_restore.py","guided_restore_archive.py","restore_provenance.py","windows_pair_acl_lab.py"):
        return None
    if event=="exception":
        typ,exc,_=arg
        code=getattr(exc,"winerror",None)
        if not isinstance(code,int):
            code=getattr(exc,"errno",None)
        if not isinstance(code,int):
            code=0
        fn=frame.f_code.co_name
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",fn) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",typ.__name__):
            print(f"R20TRACE {name} {fn} {frame.f_lineno} {typ.__name__} {code}",flush=True)
            if name=="windows_pair_acl_lab.py" and typ is ValueError:
                # Existing ACL helper generates a strictly bounded diagnostic.
                msg=str(exc)
                if re.fullmatch(r"WINPAIR_(?:REPARSE|NONREGULAR|HARDLINK|LIMIT|ROOT|LAB_ONLY|ACL_REFUSED rc=\d+ WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z0-9_]{1,48} hresult=-?\d{1,10}))",msg):
                    print("R20ACL "+msg,flush=True)
    return trace
sys.settrace(trace)
sys.exit(Worker.run(sys.argv[1],int(sys.argv[3])))
"""

def campaign(root,original,restored,db_enc,media_enc,recovered,key,rows):
    from backend.services import backup_pair_lab as pair
    from backend.services.guided_restore_archive import _directory_digest
    from backend.services.guided_restore import GuidedRestoreService
    from backend.core.runtime_safety import database_target_fingerprint
    need(os.environ.get("GITHUB_ACTIONS")=="true" and root==Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True),"LAB")
    need(original==root/"fresh-rehearsal.db" and restored.name=="restored.db"
         and db_enc.name=="database.enc" and media_enc.name=="media.enc"
         and all(root in p.resolve().parents for p in (restored,db_enc,media_enc,recovered)),"PATH")
    if os.name=="nt":
        from backend.services import windows_pair_acl_lab as acl
        acl.assert_private_tree(root)
    else:
        need(offline.guard()[0]==root,"GUARD")
    need(GuidedRestoreService.runtime_apply_supported() is False,"CABINET_HOLD")
    targeted=os.name=="nt"
    if not targeted:
        mark("CABINET_APPLY_HOLD")
    else:
        print("R20DIAG_PREVIOUS_TEN_NOT_REPLAYED",flush=True)
    sha=pair.archive._sha256
    before={p:sha(p) for p in (original,restored,db_enc,media_enc)}
    old_rows=offline.inventory(original,key,check_scope=False)
    restored_files=pair._inventory(recovered)
    with pair._scratch_directory(prefix=".r20-orchestration-",dir=root) as tmp:
        scratch=Path(tmp)
        print("R20DIAG_PARENT_START",flush=True)
        exited=subprocess.Popen([sys.executable,"-B","-c","pass"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        exited.wait(timeout=30)
        print("R20DIAG_PARENT_EXITED",flush=True)
        for mode in (("crash",) if targeted else ("busy","tamper","portable","success","rollback","crash")):
            print("R20DIAG_"+mode.upper()+"_BEGIN",flush=True)
            case=scratch/("r20-"+mode)
            data=case/"data"
            runtime=case/"runtime"
            media=case/"rehearsal-media"
            # Windows 3.12 mode 0700 can create a non-inherited DACL; inherit
            # the already-attested parent instead, as existing LAB ACL helper does.
            case.mkdir() if os.name=="nt" else case.mkdir(mode=0o700)
            for p in (data,runtime,media):
                p.mkdir() if os.name=="nt" else p.mkdir(mode=0o700)
            target=data/"clinical_vault.db"
            shutil.copyfile(original,target)
            shutil.copyfile(root/"data"/"backup.key",data/"backup.key")
            vault=data/"license_vault.bin"
            vault.write_bytes(b"SYNTHETIC_VAULT_R20")
            shutil.copytree(root/"rehearsal-media",media,dirs_exist_ok=True)
            (media/"old-only.txt").write_bytes(b"SYNTHETIC_OLD_MEDIA")
            old_media=_directory_digest(media)
            job_id=uuid4().hex
            directory=data/"guided-restore"/job_id
            directory.mkdir(parents=True) if os.name=="nt" else directory.mkdir(parents=True,mode=0o700)
            source=directory/"source.upload"
            if mode=="portable":
                with zipfile.ZipFile(source,"w") as z:
                    z.writestr("manifest.json",json.dumps({"format":"digital-crown-guided-restore","portable":{}}))
            else:
                source.write_bytes(b"SYNTHETIC_R20_STAGED")
            shutil.copyfile(db_enc,directory/"database.enc")
            shutil.copyfile(media_enc,directory/"media.enc")
            job={"restore_id":job_id,"status":"scheduled","compatible":True,
                 "active_driver":"pysqlcipher","target_db_path":str(target),"restore_media":True,
                 "source_sha256":sha(source),"database_sha256":sha(directory/"database.enc"),
                 "media_sha256":sha(directory/"media.enc"),"prepared_media_digest":old_media,"steps":[]}
            job_path=directory/"job.json"
            job_path.write_text(json.dumps(job),encoding="utf-8")
            if mode=="tamper":
                (directory/"database.enc").write_bytes(b"CORRUPT")
            env=os.environ.copy()
            env.update(DATABASE_URL=f"sqlite:///{target}",DIGITALCROWN_USER_DATA_DIR=str(data),
                       DIGITALCROWN_RUNTIME_DIR=str(runtime),MEDIA_ROOT=str(media))
            env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(env["DATABASE_URL"])
            lease=None
            if mode=="busy":
                lease=RuntimeSupervisor(8765,runtime_dir=runtime).try_acquire_instance()
                need(lease is not None,"PARENT_LEASE")
            try:
                print("R20DIAG_"+mode.upper()+"_CHILD_START",flush=True)
                with (case/"child.stdout").open("wb") as out, (case/"child.stderr").open("wb") as err:
                    p=subprocess.run([sys.executable,"-B","-c",CHILD,job_id,mode,str(exited.pid)],
                                     env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,timeout=180)
                print("R20DIAG_"+mode.upper()+"_CHILD_EXIT",flush=True)
            finally:
                if lease is not None:
                    lease.release()
            expected={"busy":3,"tamper":3,"portable":3,"success":4,"rollback":2,"crash":73}[mode]
            if p.returncode!=expected:
                import re
                print("R20DIAG_"+mode.upper()+"_UNEXPECTED_EXIT",flush=True)
                print(f"R20EXIT {mode} {p.returncode} {expected}",flush=True)
                for line in (case/"child.stdout").read_text(encoding="utf-8",errors="replace").splitlines():
                    if re.fullmatch(r"R20TRACE [a-z_]+\.py [A-Za-z_][A-Za-z0-9_]* \d+ [A-Za-z_][A-Za-z0-9_]* -?\d+",line):
                        print(line,flush=True)
                    elif re.fullmatch(r"R20ACL WINPAIR_(?:REPARSE|NONREGULAR|HARDLINK|LIMIT|ROOT|LAB_ONLY|ACL_REFUSED rc=\d+ WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z0-9_]{1,48} hresult=-?\d{1,10}))",line):
                        print(line,flush=True)
                result=json.loads(job_path.read_text(encoding="utf-8"))
                status=result.get("status")
                if status in ("scheduled","rescue_verified","applying_quarantined","database_swapped","rolling_back_quarantined","recovery_failed","rollback_recovery_required","recovery_required"):
                    print("R20STATE "+status,flush=True)
                print("R20DIAG_LOCK_PRESENT" if all(p.exists() for p in active_lock_paths(target)) else "R20DIAG_LOCK_INCOMPLETE",flush=True)
            need(p.returncode==expected,"EXIT_"+mode.upper())
            result=json.loads(job_path.read_text(encoding="utf-8"))
            rescue=directory/"rescue"
            if mode in ("busy","tamper","portable"):
                need(sha(target)==before[original] and _directory_digest(media)==old_media
                     and not any(p.exists() for p in active_lock_paths(target))
                     and not rescue.exists() and vault.read_bytes()==b"SYNTHETIC_VAULT_R20","UNCHANGED_"+mode.upper())
                need(result["status"]==("blocked" if mode=="portable" else "scheduled"),"STATE_"+mode.upper())
                mark({"busy":"BUSY_LEASE_NO_MUTATION","tamper":"TAMPER_NO_MUTATION","portable":"PORTABLE_NO_MUTATION"}[mode])
                continue
            need(all(p.exists() for p in active_lock_paths(target)),"LOCK_"+mode.upper())
            # Reuse actual R18 pre-DB probe; set original process config only in its child.
            probe(target)
            mark(mode.upper()+"_HOLD")
            if mode=="rollback":
                need(result["status"]=="rollback_recovery_required" and result["rollback"]=="passed"
                     and sha(target)==before[original] and offline.inventory(target,key,check_scope=False)==old_rows
                     and _directory_digest(media)==old_media,"ROLLBACK_EXACT")
                mark("ROLLBACK_DB_MEDIA")
            else:
                need(result["status"]==("recovery_required" if mode=="success" else "database_swapped")
                     and sha(target)==before[restored] and offline.inventory(target,key,check_scope=False)[1]==rows
                     and pair._inventory(media)==restored_files,"APPLIED_"+mode.upper())
                if mode=="success":
                    mark("SUCCESS_DB_MEDIA")
            need(sha(rescue/"db"/"clinical_vault.db")==before[original]
                 and _directory_digest(rescue/"media-before")==old_media
                 and vault.read_bytes()==(rescue/"license_vault.bin").read_bytes()==b"SYNTHETIC_VAULT_R20"
                 and result["smoke_check"]=="not_run","RESCUES_"+mode.upper())
            if mode!="rollback":
                need(_directory_digest(rescue/"media-live")==old_media,"LIVE_RESCUE")
            mark(mode.upper()+("_RESCUES" if mode=="crash" else "_RESCUES_VAULT"))
            offline._sidecars(target)
        mark("NO_RUNTIME_RELEASE")
    need(all(sha(p)==v for p,v in before.items()) and pair._inventory(recovered)==restored_files,"EVIDENCE")
    offline._sidecars(original)
    offline._sidecars(restored)
    if os.name=="nt":
        acl.assert_private_tree(root)
    mark("SOURCE_UNCHANGED")
    print(REMAINING_TERMINAL if targeted else TERMINAL,flush=True)
