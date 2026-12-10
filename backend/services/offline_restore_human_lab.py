"""R21 rollback-only synthetic LAB candidate. No release, boot or licence rebind.

Human authorization here is an explicit exact-job/binding digest, not an
authenticated cabinet operator. Process interruption only; no power-loss claim.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from contextlib import contextmanager
from uuid import uuid4

from backend.core.restore_provenance import active_lock_paths, entry_exists, _sync_directory
from backend.core.runtime_supervisor import RuntimeSupervisor
from backend.core.runtime_safety import is_explicitly_isolated
from backend.services.guided_restore_archive import (
    _sha256, _directory_digest, _decrypt_backup_key, _extract_encrypted_media,
    _validate_database_file,
)
from backend.services.guided_restore import GuidedRestoreService

class RecoveryRefused(RuntimeError):
    pass

def need(ok, code):
    if not ok:
        raise RecoveryRefused("R21_" + code)

def raw(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")

def write_once(path, obj):
    with path.open("xb") as f:
        f.write(raw(obj))
        f.flush()
        os.fsync(f.fileno())
    _sync_directory(path.parent)

def read_record(path):
    need(path.is_file() and path.stat().st_size <= 65536, "RECORD")
    return json.loads(path.read_bytes())

def no_sidecars(path):
    need(not any(entry_exists(Path(str(path)+s)) for s in ("-wal","-shm","-journal")), "SIDECAR")

def tree_guard(root):
    if os.name == "nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
        return
    need(stat.S_IMODE(root.stat().st_mode)==0o700 and root.stat().st_uid==os.getuid(), "ROOT_MODE")
    count=0
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs+files:
            p=Path(folder)/name
            st=p.lstat()
            count+=1
            need(count<=20000 and st.st_uid==os.getuid()
                 and (stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink==1)), "TREE")

def fingerprint(root):
    need(root.is_dir() and not root.is_symlink(), "MEDIA_ROOT")
    items=[]
    for p in sorted(root.rglob("*"), key=lambda p:p.relative_to(root).as_posix()):
        st=p.lstat()
        if stat.S_ISDIR(st.st_mode):
            items.append(["dir",p.relative_to(root).as_posix()])
        else:
            need(stat.S_ISREG(st.st_mode) and st.st_nlink==1, "MEDIA_ENTRY")
            items.append(["file",p.relative_to(root).as_posix(),st.st_size,_sha256(p)])
        need(len(items)<=20000,"MEDIA_LIMIT")
    return hashlib.sha256(raw(items)).hexdigest()

def env_paths():
    need(os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and not getattr(sys,"frozen",False), "LAB_ONLY")
    root=Path(os.environ["DC_LAB_ROOT"])
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(root.parent==base and root.resolve(strict=True)==root
         and root.name.startswith(("dc-r21-","dc-j41-win-r21-")), "ROOT")
    data=Path(os.environ["DIGITALCROWN_USER_DATA_DIR"])
    case=data.parent
    target=data/"clinical_vault.db"
    runtime=case/"runtime"
    media=case/"rehearsal-media"
    need(case.parent==root and case.name=="r20-crash" and data==case/"data"
         and all(p.resolve(strict=True)==p for p in (case,data,runtime,target))
         and (not entry_exists(media) or media.resolve(strict=True)==media)
         and os.environ.get("DIGITALCROWN_RUNTIME_DIR")==str(runtime)
         and os.environ.get("MEDIA_ROOT")==str(media)
         and os.environ.get("DATABASE_URL")==f"sqlite:///{target}"
         and is_explicitly_isolated(os.environ["DATABASE_URL"])
         and not os.environ.get("PATIENT_COMPANION_RELAY_URL")
         and not os.environ.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET"),"PATH")
    tree_guard(root)
    return root,case,data,target,runtime,media

def identity(job):
    keys=("restore_id","target_db_path","active_driver","restore_media","compatible",
          "source_sha256","database_sha256","media_sha256","prepared_media_digest",
          "rescue_db_sha256","rescue_media_digest","rescue_vault_sha256")
    if "r33_pair" in job:
        keys += ("r33_pair","prepared_db_sha256","prepared_vault_sha256")
    return {k:job[k] for k in keys}

def lock_proof(target):
    hold,lock=active_lock_paths(target)
    need(hold.is_dir() and not any(hold.iterdir()) and lock.is_file()
         and lock.read_bytes()==b"RESTORE_ACTIVE_HOLD_V1\n", "LOCKS")

@contextmanager
def private_stage(case,prefix):
    # Python 3.12 Windows mkdtemp uses mode 0700, which may introduce a
    # non-inherited DACL. Reuse the same inherited creation rule as the LAB.
    if os.name=="nt":
        stage=case/(prefix+uuid4().hex)
        stage.mkdir(exist_ok=False)
        try:
            tree_guard(case.parent)
            yield stage
        finally:
            shutil.rmtree(stage)
    else:
        with tempfile.TemporaryDirectory(prefix=prefix,dir=case) as tmp:
            yield Path(tmp)

def bind_recovery(root,target,media,directory,job):
    actual,case,data,db,runtime,active_media=env_paths()
    need((actual,db,active_media)==(root,target,media) and job["status"]=="rescue_verified"
         and directory==data/"guided-restore"/job["restore_id"], "BIND_CONTEXT")
    lock_proof(target)
    rescue=directory/"rescue"
    before_db=rescue/"db"/"clinical_vault.db"
    before_media=rescue/"media-before"
    need(_sha256(before_db)==job["rescue_db_sha256"]
         and _directory_digest(before_media)==job["rescue_media_digest"], "BIND_RESCUE")
    with private_stage(case,"r21-bind-") as stage:
        candidate=stage/"candidate.db"
        _decrypt_backup_key(directory/"database.enc",candidate)
        _validate_database_file(candidate,"pysqlcipher")
        if "r33_pair" in job:
            from backend.services.guided_restore_pair_lab import verify_worker_pair, extract_worker_media
            manifest=verify_worker_pair(directory,job)
            need(_sha256(candidate)==manifest["snapshot_sha256"],"R33_SNAPSHOT")
            extract_worker_media(directory/"media.enc",stage/"candidate-media",manifest)
        else:
            _extract_encrypted_media(directory/"media.enc",stage/"candidate-media")
        proof={"version":1,"job":identity(job),
               "old_db":_sha256(before_db),"new_db":_sha256(candidate),
               "old_media":fingerprint(before_media),"new_media":fingerprint(stage/"candidate-media")}
    need(proof["old_db"]!=proof["new_db"] and proof["old_media"]!=proof["new_media"],"INDISTINGUISHABLE")
    write_once(data/".dc-r21-binding.json",proof)

def media_state(path):
    return fingerprint(path) if entry_exists(path) else None

def sync_copy(src,dst):
    shutil.copyfile(src,dst)
    with dst.open("r+b") as f:
        os.fsync(f.fileno())
    _sync_directory(dst.parent)

def sync_tree(path):
    for p in path.rglob("*"):
        if p.is_file():
            with p.open("r+b") as f:
                os.fsync(f.fileno())
    for p in sorted([path]+[p for p in path.rglob("*") if p.is_dir()],key=lambda x:len(x.parts),reverse=True):
        _sync_directory(p)

def recover(restore_id, expected_job_sha, expected_binding_sha, *, checkpoint=lambda stage:None):
    """Explicit rollback request; preserve job, binding, both locks and all rescues."""
    root,case,data,target,runtime,media=env_paths()
    need(re.fullmatch("[a-f0-9]{32}",restore_id or "") is not None
         and all(re.fullmatch("[a-f0-9]{64}",x or "") for x in (expected_job_sha,expected_binding_sha)), "APPROVAL")
    supervisor=RuntimeSupervisor(8765,runtime_dir=runtime)
    lease=supervisor.try_acquire_instance()
    need(lease is not None,"BUSY")
    with lease:
        tree_guard(root)
        lock_proof(target)
        no_sidecars(target)
        directory=data/"guided-restore"/restore_id
        need(directory.is_dir() and directory.resolve(strict=True)==directory
             and [p.name for p in directory.parent.iterdir()]==[restore_id],"AMBIGUOUS_JOB")
        job_path=directory/"job.json"
        binding_path=data/".dc-r21-binding.json"
        need(_sha256(job_path)==expected_job_sha and _sha256(binding_path)==expected_binding_sha,"APPROVAL_MISMATCH")
        job=read_record(job_path)
        binding=read_record(binding_path)
        need(binding["version"]==1 and binding["job"]==identity(job)
             and job["restore_id"]==restore_id and job["target_db_path"]==str(target)
             and job["active_driver"]=="pysqlcipher" and job["restore_media"] is True
             and job["compatible"] is True,"IDENTITY")
        GuidedRestoreService._verify_staged_job(job)
        if root.name.startswith(("dc-r21-j501-","dc-j41-win-r21-j501-")):
            from backend.services.guided_restore_pair_lab import verify_worker_pair
            verify_worker_pair(directory,job)
        elif "r33_pair" in job:
            need(False,"R33_ROOT")
        rescue=directory/"rescue"
        before_db=rescue/"db"/"clinical_vault.db"
        before_media=rescue/"media-before"
        live_rescue=rescue/"media-live"
        vault=data/"license_vault.bin"
        rescue_vault=rescue/"license_vault.bin"
        old_db,new_db=binding["old_db"],binding["new_db"]
        old_media,new_media=binding["old_media"],binding["new_media"]
        need(old_db!=new_db and old_media!=new_media and old_db==job["rescue_db_sha256"]
             and _sha256(before_db)==old_db and fingerprint(before_media)==old_media
             and _directory_digest(before_media)==job["rescue_media_digest"],"RESCUE")
        no_sidecars(before_db)
        vault_hash=job["rescue_vault_sha256"]
        need((_sha256(vault) if entry_exists(vault) else None)==vault_hash
             and (_sha256(rescue_vault) if entry_exists(rescue_vault) else None)==vault_hash,"VAULT")
        live=media_state(live_rescue)
        need(live in (None,old_media),"LIVE_RESCUE")
        intent=directory/"r21-intent.json"
        done=directory/"r21-done.json"
        db_stage=data/".r21-prepared.db"
        media_stage=case/".r21-prepared-media"
        displaced=case/".r21-displaced-media"
        record={"version":1,"decision":"ROLLBACK_ONLY_KEEP_HOLD","restore_id":restore_id,
                "job_sha256":expected_job_sha,"binding_sha256":expected_binding_sha}
        db_hash=_sha256(target)
        media_hash=media_state(media)
        displaced_hash=media_state(displaced)
        need(db_hash in (old_db,new_db) and media_hash in (None,old_media,new_media)
             and displaced_hash in (None,new_media),"UNRECOGNIZED_TARGET")
        if entry_exists(intent):
            need(read_record(intent)==record,"INTENT")
        else:
            state=job["status"]
            allowed=(state=="applying_quarantined" and media_hash==old_media and live is None
                     or state=="database_swapped" and db_hash==new_db and
                     ((media_hash==old_media and live is None) or (media_hash in (None,new_media) and live==old_media))
                     or state=="recovery_required" and db_hash==new_db and media_hash==new_media and live==old_media
                     or state=="rollback_recovery_required" and db_hash==old_db and media_hash==old_media)
            need(allowed and displaced_hash is None and not any(entry_exists(p) for p in (done,db_stage,media_stage)),"INITIAL_STATE")
        if entry_exists(done):
            need(read_record(done)==record and db_hash==old_db and media_hash==old_media
                 and not entry_exists(db_stage) and not entry_exists(media_stage),"DONE_MISMATCH")
            return "ALREADY_ROLLED_BACK_HOLD"
        # For a replay after a media move, the new media may exist only in displaced.
        need(not (media_hash==new_media and displaced_hash is not None)
             and not (media_hash is None and displaced_hash is None and live!=old_media),"MEDIA_AMBIGUOUS")
        if entry_exists(db_stage):
            need(db_hash==new_db and _sha256(db_stage)==old_db,"DB_STAGE")
        if entry_exists(media_stage):
            need(media_hash!=old_media and fingerprint(media_stage)==old_media,"MEDIA_STAGE")
        # Validate a disposable SQLCipher copy, never open the rescue read-write.
        with private_stage(case,"r21-check-") as stage:
            check=stage/"rescue.db"
            shutil.copyfile(before_db,check)
            _validate_database_file(check,"pysqlcipher",require_referential_integrity=False)
            need(_sha256(check)==old_db,"RESCUE_VALIDATION_CHANGED")
        if not entry_exists(intent):
            write_once(intent,record)
            checkpoint("intent")
        if db_hash!=old_db:
            if not entry_exists(db_stage):
                sync_copy(before_db,db_stage)
            need(_sha256(db_stage)==old_db,"DB_COPY")
            os.replace(db_stage,target)
            _sync_directory(data)
            checkpoint("db")
        if media_hash!=old_media:
            if not entry_exists(media_stage):
                shutil.copytree(before_media,media_stage)
                sync_tree(media_stage)
            need(fingerprint(media_stage)==old_media,"MEDIA_COPY")
            if media_hash==new_media:
                os.rename(media,displaced)
                _sync_directory(case)
                checkpoint("media_displaced")
            need(not entry_exists(media),"MEDIA_DESTINATION")
            os.rename(media_stage,media)
            _sync_directory(case)
            checkpoint("media_published")
        tree_guard(root)
        lock_proof(target)
        no_sidecars(target)
        need(_sha256(target)==old_db and fingerprint(media)==old_media
             and _sha256(before_db)==old_db and fingerprint(before_media)==old_media
             and (_sha256(vault) if entry_exists(vault) else None)==vault_hash
             and (_sha256(rescue_vault) if entry_exists(rescue_vault) else None)==vault_hash
             and _sha256(job_path)==expected_job_sha and _sha256(binding_path)==expected_binding_sha
             and media_state(live_rescue)==live,"FINAL_ORACLE")
        write_once(done,record)
        checkpoint("done")
        return "ROLLED_BACK_HOLD"
