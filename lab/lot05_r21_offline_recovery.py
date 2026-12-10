"""R21 subprocess fault injection on real SQLCipher + encrypted staged media.

Uses the real R20 worker; no cabinet, model inference, network or API startup.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

MARKS=("WORKER_CRASH","BINDING","WRONG_APPROVAL","WRONG_JOB","LOCK_REFUSAL",
       "RESCUE_REFUSAL","AMBIGUOUS_TARGET","BUSY_LEASE","INTENT_CRASH",
       "DB_CRASH","MEDIA_DISPLACED_CRASH","MEDIA_PUBLISHED_CRASH","DONE_CRASH",
       "IDEMPOTENT","EXACT_DB_ROWS","EXACT_MEDIA","RESCUES_UNCHANGED",
       "QUARANTINE_AND_APPLY_HOLD","SOURCE_UNCHANGED")
TERMINAL="R21_19_CHECKS_COMPLETE_KEEP_HOLD"
NEGATIVE_MARKS=("NEG_TARGET_SIDECARS","NEG_RESCUE_SIDECARS","NEG_VAULT",
    "NEG_ARCHIVE","NEG_DUPLICATE_JOB","NEG_PREMATURE_DONE","NEG_WRONG_INTENT",
    "NEG_TRUNCATED_INTENT","NEG_DB_STAGE","NEG_MEDIA_STAGE","NEG_WRONG_DONE",
    "NEG_MISSING_INTENT","NEG_FINAL_RECOVERY")
GROUPS={"negative":("negative",),"early_a":("before_db","after_db","before_media"),
        "early_b":("media_moved","success","rollback")}
EARLY_MARKS=("WORKER_STATE","RECOVERY_EXACT_HOLD")
def expected_evidence(scenario):
    if scenario=="baseline":
        return ["R21_"+m+"_PASS" for m in MARKS]+[TERMINAL]
    if scenario=="negative":
        return ["R21_"+m+"_PASS" for m in NEGATIVE_MARKS]+["R21_13_NEGATIVES_COMPLETE_KEEP_HOLD"]
    return ["R21_"+scenario.upper()+"_"+m+"_PASS" for m in EARLY_MARKS]+["R21_"+scenario.upper()+"_COMPLETE_KEEP_HOLD"]
def need(ok, code):
    if not ok:
        raise AssertionError("R21_TEST_"+code)
def mark(code):
    print("R21_"+code+"_PASS",flush=True)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def snapshot(p):
    return {q.relative_to(p).as_posix():("dir" if q.is_dir() else sha(q)) for q in p.rglob("*")}
def mkdir(p):
    p.mkdir() if os.name=="nt" else p.mkdir(mode=0o700)

WORKER=r"""
import os,sys
from backend.services.guided_restore_worker import GuidedRestoreWorker
class CrashWorker(GuidedRestoreWorker):
    @staticmethod
    def _apply_database(*args,**kwargs):
        if sys.argv[3]=="before_db":
            os._exit(73)
        GuidedRestoreWorker._apply_database(*args,**kwargs)
        if sys.argv[3]=="after_db":
            os._exit(73)
    @staticmethod
    def _apply_media(*args,**kwargs):
        mode=sys.argv[3]
        if mode=="before_media":
            os._exit(73)
        if mode=="media_moved":
            # Interrupt the actual worker immediately after the real rename of
            # the active media to its rescue. No replacement implementation.
            original=os.replace
            def interrupt(src,dst,*a,**kw):
                result=original(src,dst,*a,**kw)
                if Path(src)==args[1] and Path(dst)==args[2]:
                    os._exit(73)
                return result
            os.replace=interrupt
            try:
                GuidedRestoreWorker._apply_media(*args,**kwargs)
            finally:
                os.replace=original
            raise AssertionError("R21_EXPECTED_RENAME_NOT_OBSERVED")
        GuidedRestoreWorker._apply_media(*args,**kwargs)
        if mode=="rollback":
            raise RuntimeError("R21_SYNTHETIC_ROLLBACK_INJECTION")
        if mode!="success":
            os._exit(73)
    @staticmethod
    def _launch_app(*args,**kwargs):
        raise AssertionError("UNEXPECTED_RESTART")
    @staticmethod
    def _smoke_check(*args,**kwargs):
        raise AssertionError("UNEXPECTED_SMOKE")

# Diagnostics are deliberately limited to source location and exception class.
from pathlib import Path
import re
def r21_trace(frame,event,arg):
    name=Path(frame.f_code.co_filename).name
    if name not in ("guided_restore_worker.py","offline_restore_human_lab.py","guided_restore.py","guided_restore_archive.py","restore_provenance.py","windows_pair_acl_lab.py","platform.py"):
        return None
    if event=="exception":
        typ,exc,_=arg
        code=getattr(exc,"winerror",None)
        if not isinstance(code,int):
            code=getattr(exc,"errno",None)
        if not isinstance(code,int):
            code=0
        print("R21TRACE %s %s %d %s %d"%(name,frame.f_code.co_name,frame.f_lineno,typ.__name__,code),flush=True)
        if name=="windows_pair_acl_lab.py" and typ is ValueError:
            msg=str(exc)
            if re.fullmatch(r"WINPAIR_(?:REPARSE|NONREGULAR|HARDLINK|LIMIT|ROOT|LAB_ONLY|ACL_REFUSED rc=\d+ WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z_]{1,48} hresult=-?\d{1,10}))",msg):
                print("R21ACL "+msg,flush=True)
    return r21_trace
sys.settrace(r21_trace)

sys.exit(CrashWorker.run(sys.argv[1],int(sys.argv[2])))
"""
RECOVER=r"""
import os,sys
from backend.services.offline_restore_human_lab import recover
def checkpoint(stage):
    if stage==sys.argv[4]:
        os._exit(74)

# Diagnostics are deliberately limited to source location and exception class.
from pathlib import Path
import re
def r21_trace(frame,event,arg):
    name=Path(frame.f_code.co_filename).name
    if name not in ("guided_restore_worker.py","offline_restore_human_lab.py","guided_restore.py","guided_restore_archive.py","restore_provenance.py","windows_pair_acl_lab.py","platform.py"):
        return None
    if event=="exception":
        typ,exc,_=arg
        code=getattr(exc,"winerror",None)
        if not isinstance(code,int):
            code=getattr(exc,"errno",None)
        if not isinstance(code,int):
            code=0
        print("R21TRACE %s %s %d %s %d"%(name,frame.f_code.co_name,frame.f_lineno,typ.__name__,code),flush=True)
        if name=="windows_pair_acl_lab.py" and typ is ValueError:
            msg=str(exc)
            if re.fullmatch(r"WINPAIR_(?:REPARSE|NONREGULAR|HARDLINK|LIMIT|ROOT|LAB_ONLY|ACL_REFUSED rc=\d+ WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z_]{1,48} hresult=-?\d{1,10}))",msg):
                print("R21ACL "+msg,flush=True)
    return r21_trace
sys.settrace(r21_trace)

try:
    result=recover(*sys.argv[1:4],checkpoint=checkpoint)
except Exception as exc:
    reason=str(exc)
    safe=(" "+reason) if type(exc).__name__=="RecoveryRefused" and re.fullmatch(r"R21_[A-Z_]+",reason) else ""
    print("R21_CHILD_REFUSED "+type(exc).__name__+safe,flush=True)
    sys.exit(3)
print(result,flush=True)
"""
def child(code,*args):
    p=subprocess.run([sys.executable,"-B","-c",code,*args],stdin=subprocess.DEVNULL,
                     capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=480)
    # Report only bounded diagnostic names, never arbitrary logs, paths or key data.
    for line in p.stdout.splitlines():
        if line in ("ROLLED_BACK_HOLD","ALREADY_ROLLED_BACK_HOLD") or line.startswith("R21_CHILD_REFUSED "):
            print(line,flush=True)
    if p.returncode not in (0,73,74):
        import re
        safe=[line for line in p.stdout.splitlines() if re.fullmatch(r"R21TRACE [a-z_]+\.py [A-Za-z_][A-Za-z0-9_]* \d+ [A-Za-z_][A-Za-z0-9_]* -?\d+|R21ACL WINPAIR_(?:REPARSE|NONREGULAR|HARDLINK|LIMIT|ROOT|LAB_ONLY|ACL_REFUSED rc=\d+ WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z_]{1,48} hresult=-?\d{1,10}))|WINPAIR_ACL_TIMING entries=\d+ elapsed_ms=\d+",line)]
        print("R21DIAG_CHILD_EXIT "+str(p.returncode),flush=True)
        for line in safe[-40:]:
            print(line,flush=True)
    return p

def fixture(scenario):
    from sqlcipher3 import dbapi2 as cipher
    from cryptography.fernet import Fernet
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.restore_provenance import active_lock_paths, assert_not_restore_staging, arm_active_restore
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.services.guided_restore import GuidedRestoreService
    from backend.services.guided_restore_archive import _directory_digest,_encrypt_streaming_media_archive
    root=Path(os.environ["DC_LAB_ROOT"])
    case=root/"r20-crash"
    data=case/"data"
    runtime=case/"runtime"
    media=case/"rehearsal-media"
    db=data/"clinical_vault.db"
    other=root/"synthetic-new.db"
    key=sqlcipher_passphrase()
    def create(path,label):
        con=cipher.connect(str(path))
        try:
            con.execute("PRAGMA key = '"+key+"'")
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
            con.execute("CREATE TABLE patients(id INTEGER PRIMARY KEY, owner INTEGER REFERENCES users(id), label TEXT NOT NULL)")
            con.execute("INSERT INTO users VALUES(1,?)",(label,))
            con.execute("INSERT INTO patients VALUES(2,1,?)",(label,))
            con.commit()
        finally:
            con.close()
    create(db,"synthetic-before")
    create(other,"synthetic-after")
    original_db=sha(db)
    (media/"old.txt").write_bytes(b"synthetic-before-media")
    mkdir(media/"empty")
    original_media=snapshot(media)
    vault=data/"license_vault.bin"
    vault.write_bytes(b"SYNTHETIC_R21_VAULT")
    backup_key=Fernet.generate_key()
    (data/"backup.key").write_bytes(backup_key)
    jobs=data/"guided-restore"
    mkdir(jobs)
    job_id=uuid.uuid4().hex
    directory=jobs/job_id
    mkdir(directory)
    source=directory/"source.upload"
    source.write_bytes(b"SYNTHETIC_R21_STAGED")
    enc=directory/"database.enc"
    enc.write_bytes(Fernet(backup_key).encrypt(other.read_bytes()))
    archive=root/"synthetic-media.zip"
    with zipfile.ZipFile(archive,"w") as z:
        z.writestr("new.txt",b"synthetic-after-media")
        z.writestr("empty-new/",b"")
    media_enc=directory/"media.enc"
    _encrypt_streaming_media_archive(archive,media_enc)
    job_path=directory/"job.json"
    job={"restore_id":job_id,"status":"scheduled","compatible":True,
         "active_driver":"pysqlcipher","target_db_path":str(db),"restore_media":True,
         "source_sha256":sha(source),"database_sha256":sha(enc),
         "media_sha256":sha(media_enc),"prepared_media_digest":_directory_digest(media),"steps":[]}
    job_path.write_text(json.dumps(job),encoding="utf-8")
    sealed={p:sha(p) for p in (other,archive,source,enc,media_enc,data/"backup.key")}
    dead=subprocess.Popen([sys.executable,"-B","-c","pass"],stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    dead.wait(timeout=30)
    if os.name=="nt":
        # Negative calibration: compare native mode=0700 and inherited DACLs
        # on empty disposable directories. Never touch real quarantine entries.
        from backend.services.windows_pair_acl_lab import assert_private_tree
        probe_dir=case/"acl-probe-0700"
        probe_dir.mkdir(mode=0o700)
        try:
            try:
                assert_private_tree(root)
            except ValueError as exc:
                # Native ACL verifier replaced the PowerShell diagnostic format.
                if str(exc) not in {"NATIVE_FOREIGN_ACE", "NATIVE_OWNER"}:
                    raise
                print("R21DIAG_MODE0700_ACL_REFUSED "+str(exc),flush=True)
            else:
                print("R21DIAG_MODE0700_ACL_ACCEPTED",flush=True)
        finally:
            probe_dir.rmdir()
        probe_dir=case/"acl-probe-inherited"
        probe_dir.mkdir()
        try:
            assert_private_tree(root)
            print("R21DIAG_INHERITED_ACL_PASS",flush=True)
        finally:
            probe_dir.rmdir()
    mode="post_media" if scenario in ("baseline","negative") else scenario
    p=child(WORKER,job_id,str(dead.pid),mode)
    if scenario not in ("baseline","negative"):
        verify_early(scenario,p,root,case,data,media,db,other,original_db,original_media,
                     directory,job_id,job_path,vault,sealed)
        return
    if p.returncode!=73 or sha(db)!=sha(other) or not (media/"new.txt").exists():
        state=json.loads(job_path.read_text(encoding="utf-8")).get("status")
        if state in ("scheduled","rescue_verified","applying_quarantined","database_swapped","rolling_back_quarantined","rollback_recovery_required","recovery_failed","recovery_required"):
            print("R21DIAG_WORKER_STATE "+state,flush=True)
        print("R21DIAG_WORKER_EXIT "+str(p.returncode),flush=True)
        print("R21DIAG_BINDING_"+("PRESENT" if (data/".dc-r21-binding.json").is_file() else "ABSENT"),flush=True)
    need(p.returncode==73 and sha(db)==sha(other) and (media/"new.txt").exists(),"WORKER_CRASH")
    if scenario=="negative":
        verify_negatives(root,case,data,media,db,original_db,original_media,directory,job_id,job_path,vault,sealed)
        return
    mark("WORKER_CRASH")
    binding=data/".dc-r21-binding.json"
    job_sha=sha(job_path)
    binding_sha=sha(binding)
    rescue=directory/"rescue"
    rescues=snapshot(rescue)
    need(json.loads(job_path.read_text())["status"]=="database_swapped"
         and json.loads(binding.read_text())["job"]["restore_id"]==job_id
         and sha(rescue/"db"/"clinical_vault.db")==original_db
         and snapshot(rescue/"media-before")==original_media,"BINDING")
    mark("BINDING")
    def run(stage="",jid=job_id,jhash=job_sha,bhash=binding_sha):
        return child(RECOVER,jid,jhash,bhash,stage)
    def state():
        return (sha(db),snapshot(media),snapshot(directory),sha(binding),sha(vault))
    def refused(p):
        need(p.returncode==3,"REFUSED_EXIT")
    before=state()
    refused(run(jhash="0"*64))
    refused(run(bhash="0"*64))
    need(state()==before,"APPROVAL_MUTATION")
    mark("WRONG_APPROVAL")
    refused(run(jid=uuid.uuid4().hex))
    need(state()==before,"JOB_MUTATION")
    mark("WRONG_JOB")
    hold,lock=active_lock_paths(db)
    saved=lock.read_bytes()
    lock.unlink()
    refused(run())
    need(state()==before and hold.is_dir() and not lock.exists(),"LOCK_MUTATION")
    lock.write_bytes(saved)
    mark("LOCK_REFUSAL")
    rdb=rescue/"db"/"clinical_vault.db"
    saved=rdb.read_bytes()
    rdb.write_bytes(b"synthetic-corruption")
    corrupt=state()
    refused(run())
    need(state()==corrupt,"CORRUPT_MUTATION")
    rdb.write_bytes(saved)
    mark("RESCUE_REFUSAL")
    (media/"unexpected.txt").write_bytes(b"unknown")
    ambiguous=state()
    refused(run())
    need(state()==ambiguous,"AMBIGUOUS_MUTATION")
    (media/"unexpected.txt").unlink()
    mark("AMBIGUOUS_TARGET")
    lease=RuntimeSupervisor(8765,runtime_dir=runtime).try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease:
        refused(run())
        need(state()==before,"BUSY_MUTATION")
    mark("BUSY_LEASE")
    intent=directory/"r21-intent.json"
    done=directory/"r21-done.json"
    for stage,label in (("intent","INTENT_CRASH"),("db","DB_CRASH"),
        ("media_displaced","MEDIA_DISPLACED_CRASH"),("media_published","MEDIA_PUBLISHED_CRASH"),("done","DONE_CRASH")):
        p=run(stage=stage)
        need(p.returncode==74 and intent.is_file() and hold.is_dir() and lock.is_file()
             and snapshot(rescue)==rescues and sha(vault)==hashlib.sha256(b"SYNTHETIC_R21_VAULT").hexdigest(),"CHECKPOINT_"+stage)
        if stage=="intent":
            need(sha(db)==sha(other) and (media/"new.txt").exists(),"INTENT_STATE")
        if stage=="db":
            need(sha(db)==original_db and (media/"new.txt").exists(),"DB_STATE")
        if stage=="media_displaced":
            need(not media.exists() and (case/".r21-displaced-media"/"new.txt").exists(),"DISPLACED_STATE")
        if stage in ("media_published","done"):
            need(snapshot(media)==original_media and sha(db)==original_db,"PUBLISHED_STATE")
        mark(label)
    need(done.is_file(),"DONE")
    complete=state()
    for _ in range(2):
        p=run()
        need(p.returncode==0 and "ALREADY_ROLLED_BACK_HOLD" in p.stdout.splitlines()
             and state()==complete,"REPLAY")
    mark("IDEMPOTENT")
    need(sha(db)==original_db,"DB_HASH")
    con=cipher.connect(db.as_uri()+"?mode=ro",uri=True)
    try:
        con.execute("PRAGMA key = '"+key+"'")
        need(con.execute("PRAGMA integrity_check").fetchone()==("ok",)
             and con.execute("PRAGMA foreign_key_check").fetchone() is None
             and con.execute("SELECT * FROM users").fetchall()==[(1,"synthetic-before")]
             and con.execute("SELECT * FROM patients").fetchall()==[(2,1,"synthetic-before")],"ROWS")
    finally:
        con.close()
    need(sha(db)==original_db,"READBACK_HASH")
    mark("EXACT_DB_ROWS")
    need(snapshot(media)==original_media,"MEDIA")
    mark("EXACT_MEDIA")
    need(snapshot(rescue)==rescues and sha(job_path)==job_sha and sha(binding)==binding_sha
         and vault.read_bytes()==b"SYNTHETIC_R21_VAULT","RESCUES")
    mark("RESCUES_UNCHANGED")
    try:
        assert_not_restore_staging(os.environ["DATABASE_URL"])
    except RuntimeError:
        pass
    else:
        raise AssertionError("R21_BOOT_ALLOWED")
    need(hold.is_dir() and lock.is_file() and GuidedRestoreService.runtime_apply_supported() is False,"HOLD")
    mark("QUARANTINE_AND_APPLY_HOLD")
    need(all(sha(p)==h for p,h in sealed.items()),"SOURCE")
    mark("SOURCE_UNCHANGED")
    print(TERMINAL,flush=True)


def recovery_call(data,directory,job_id):
    return child(RECOVER,job_id,sha(directory/"job.json"),sha(data/".dc-r21-binding.json"),"")

def final_oracle(root,case,data,media,db,original_db,original_media,directory,vault,sealed):
    from backend.core.restore_provenance import active_lock_paths,assert_not_restore_staging,DENIAL
    from backend.services.guided_restore import GuidedRestoreService
    from backend.core.key_material import sqlcipher_passphrase
    from sqlcipher3 import dbapi2 as cipher
    hold,lock=active_lock_paths(db)
    need(sha(db)==original_db and snapshot(media)==original_media,"DELTA_FINAL")
    need(vault.read_bytes()==b"SYNTHETIC_R21_VAULT" and all(sha(p)==h for p,h in sealed.items()),"DELTA_SOURCE")
    need(hold.is_dir() and not any(hold.iterdir()) and lock.read_bytes()==b"RESTORE_ACTIVE_HOLD_V1\n","DELTA_HOLD")
    need(GuidedRestoreService.runtime_apply_supported() is False,"DELTA_APPLY")
    try:
        assert_not_restore_staging(os.environ["DATABASE_URL"])
    except RuntimeError as exc:
        need(str(exc)==DENIAL,"DELTA_DENIAL")
    else:
        raise AssertionError("R21_DELTA_BOOT_ALLOWED")
    con=cipher.connect(db.as_uri()+"?mode=ro",uri=True)
    try:
        con.execute("PRAGMA key = '"+sqlcipher_passphrase()+"'")
        need(con.execute("PRAGMA integrity_check").fetchone()==("ok",)
             and con.execute("PRAGMA foreign_key_check").fetchone() is None
             and con.execute("SELECT * FROM users").fetchall()==[(1,"synthetic-before")]
             and con.execute("SELECT * FROM patients").fetchall()==[(2,1,"synthetic-before")],"DELTA_ROWS")
    finally:
        con.close()
    need(sha(db)==original_db and not any(Path(str(db)+s).exists() for s in ("-wal","-shm","-journal")),"DELTA_SIDECARS")

def verify_early(scenario,p,root,case,data,media,db,other,original_db,original_media,directory,job_id,job_path,vault,sealed):
    expected={
        "before_db":(73,"applying_quarantined",original_db,"old",False),
        "after_db":(73,"applying_quarantined",sha(other),"old",False),
        "before_media":(73,"database_swapped",sha(other),"old",False),
        "media_moved":(73,"database_swapped",sha(other),"absent",True),
        "success":(4,"recovery_required",sha(other),"new",True),
        "rollback":(2,"rollback_recovery_required",original_db,"old",False),
    }[scenario]
    rc,status,db_hash,media_state,live=expected
    job=json.loads(job_path.read_text(encoding="utf-8"))
    rescue=directory/"rescue"
    binding=data/".dc-r21-binding.json"
    if p.returncode!=rc:
        print("R21DIAG_EARLY_EXIT "+str(p.returncode),flush=True)
    need(p.returncode==rc and job["status"]==status and sha(db)==db_hash,"EARLY_STATE")
    if media_state=="old":
        need(snapshot(media)==original_media,"EARLY_MEDIA_OLD")
    elif media_state=="new":
        need((media/"new.txt").read_bytes()==b"synthetic-after-media" and not (media/"old.txt").exists(),"EARLY_MEDIA_NEW")
    else:
        need(not media.exists(),"EARLY_MEDIA_ABSENT")
    need((rescue/"media-live").exists()==live,"EARLY_LIVE_RESCUE")
    if live:
        need(snapshot(rescue/"media-live")==original_media,"EARLY_LIVE_EXACT")
    need(binding.is_file() and sha(rescue/"db"/"clinical_vault.db")==original_db
         and snapshot(rescue/"media-before")==original_media,"EARLY_RESCUE")
    rescues=snapshot(rescue)
    journal_hash=sha(job_path)
    bind_hash=sha(binding)
    # The interrupted R20 prepared media is evidence, not a cleanup target.
    orphan={p.name:snapshot(p) for p in case.glob(".guided-restore-media-*")}
    need((len(orphan)==1)==(scenario=="media_moved"),"EARLY_ORPHAN")
    mark(scenario.upper()+"_WORKER_STATE")
    p=recovery_call(data,directory,job_id)
    need(p.returncode==0 and "ROLLED_BACK_HOLD" in p.stdout.splitlines(),"EARLY_RECOVER")
    final_oracle(root,case,data,media,db,original_db,original_media,directory,vault,sealed)
    need(snapshot(rescue)==rescues and sha(job_path)==journal_hash and sha(binding)==bind_hash
         and {p.name:snapshot(p) for p in case.glob(".guided-restore-media-*")}==orphan,"EARLY_IMMUTABLE")
    complete=snapshot(root)
    p=recovery_call(data,directory,job_id)
    need(p.returncode==0 and "ALREADY_ROLLED_BACK_HOLD" in p.stdout.splitlines()
         and snapshot(root)==complete,"EARLY_IDEMPOTENT")
    mark(scenario.upper()+"_RECOVERY_EXACT_HOLD")
    print("R21_"+scenario.upper()+"_COMPLETE_KEEP_HOLD",flush=True)

def verify_negatives(root,case,data,media,db,original_db,original_media,directory,job_id,job_path,vault,sealed):
    binding=data/".dc-r21-binding.json"
    rescue=directory/"rescue"
    intent=directory/"r21-intent.json"
    done=directory/"r21-done.json"
    db_stage=data/".r21-prepared.db"
    media_stage=case/".r21-prepared-media"
    record={"version":1,"decision":"ROLLBACK_ONLY_KEEP_HOLD","restore_id":job_id,
            "job_sha256":sha(job_path),"binding_sha256":sha(binding)}
    record_bytes=json.dumps(record,sort_keys=True,separators=(",",":")).encode()
    clean=snapshot(root)
    def refusal(expected):
        before=snapshot(root)
        p=recovery_call(data,directory,job_id)
        need(p.returncode==3 and ("R21_CHILD_REFUSED "+expected) in p.stdout.splitlines(),"NEG_WRONG_REFUSAL")
        need(snapshot(root)==before,"NEG_MUTATION")
    def file_case(path,content,expected):
        existed=path.exists()
        original=path.read_bytes() if existed else None
        path.write_bytes(content)
        try:
            refusal(expected)
        finally:
            if existed:
                path.write_bytes(original)
            else:
                path.unlink()
    for suffix in ("-wal","-shm","-journal"):
        file_case(Path(str(db)+suffix),b"synthetic-sidecar","RecoveryRefused R21_SIDECAR")
    mark("NEG_TARGET_SIDECARS")
    for suffix in ("-wal","-shm","-journal"):
        file_case(Path(str(rescue/"db"/"clinical_vault.db")+suffix),b"synthetic-sidecar","RecoveryRefused R21_SIDECAR")
    mark("NEG_RESCUE_SIDECARS")
    for target in (vault,rescue/"license_vault.bin"):
        file_case(target,b"synthetic-bad-vault","RecoveryRefused R21_VAULT")
    mark("NEG_VAULT")
    for target in (directory/"source.upload",directory/"database.enc",directory/"media.enc"):
        file_case(target,b"synthetic-bad-archive","ValueError")
    mark("NEG_ARCHIVE")
    duplicate=directory.parent/uuid.uuid4().hex
    mkdir(duplicate)
    try:
        refusal("RecoveryRefused R21_AMBIGUOUS_JOB")
    finally:
        duplicate.rmdir()
    mark("NEG_DUPLICATE_JOB")
    file_case(done,record_bytes,"RecoveryRefused R21_INITIAL_STATE")
    mark("NEG_PREMATURE_DONE")
    file_case(intent,json.dumps({**record,"decision":"RELEASE"}).encode(),"RecoveryRefused R21_INTENT")
    mark("NEG_WRONG_INTENT")
    file_case(intent,b"{","JSONDecodeError")
    mark("NEG_TRUNCATED_INTENT")
    intent.write_bytes(record_bytes)
    try:
        file_case(db_stage,b"synthetic-partial-db","RecoveryRefused R21_DB_STAGE")
        mark("NEG_DB_STAGE")
        mkdir(media_stage)
        try:
            (media_stage/"partial").write_bytes(b"synthetic-partial-media")
            refusal("RecoveryRefused R21_MEDIA_STAGE")
        finally:
            shutil.rmtree(media_stage)
        mark("NEG_MEDIA_STAGE")
    finally:
        intent.unlink()
    need(snapshot(root)==clean,"NEG_FIXTURE_RESTORED")
    p=recovery_call(data,directory,job_id)
    need(p.returncode==0 and "ROLLED_BACK_HOLD" in p.stdout.splitlines(),"NEG_RECOVER")
    complete=snapshot(root)
    file_case(done,json.dumps({**record,"decision":"RELEASE"}).encode(),"RecoveryRefused R21_DONE_MISMATCH")
    mark("NEG_WRONG_DONE")
    original=intent.read_bytes()
    intent.unlink()
    try:
        refusal("RecoveryRefused R21_INITIAL_STATE")
    finally:
        intent.write_bytes(original)
    mark("NEG_MISSING_INTENT")
    p=recovery_call(data,directory,job_id)
    need(p.returncode==0 and "ALREADY_ROLLED_BACK_HOLD" in p.stdout.splitlines()
         and snapshot(root)==complete,"NEG_FINAL_IDEMPOTENT")
    final_oracle(root,case,data,media,db,original_db,original_media,directory,vault,sealed)
    mark("NEG_FINAL_RECOVERY")
    print("R21_13_NEGATIVES_COMPLETE_KEEP_HOLD",flush=True)

def launch(scenario):
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    prefix="dc-j41-win-r21-" if os.name=="nt" else "dc-r21-"
    root=Path(tempfile.mkdtemp(prefix=prefix,dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        case=root/"r20-crash"
        mkdir(case)
        home=root/"home"
        mkdir(home)
        for p in (case/"data",case/"runtime",case/"rehearsal-media"):
            mkdir(p)
        empty=root/"empty.env"
        empty.touch()
        keep=("SystemRoot","WINDIR","SystemDrive","PATH","PATHEXT","COMSPEC")
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update({k:str(home) for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP","TMPDIR",
                   "DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_LOG_DIR")})
        env.update(GITHUB_ACTIONS="true",RUNNER_TEMP=str(base),DC_LAB_ROOT=str(root),
            DC_BUILT_REHEARSAL="true",ENVIRONMENT="e2e_install_rehearsal",
            DIGITALCROWN_ENV_FILE=str(empty),DIGITALCROWN_ISOLATED_RUNTIME="true",
            TELEMETRY_ENABLED="false",SUPERADMIN_EMAIL="ci-platform-admin@example.invalid",
            ALLOWED_ORIGINS="http://127.0.0.1:5173",
            DATABASE_URL=f"sqlite:///{case/'data'/'clinical_vault.db'}",
            MEDIA_ROOT=str(case/"rehearsal-media"),DIGITALCROWN_USER_DATA_DIR=str(case/"data"),
            DIGITALCROWN_RUNTIME_DIR=str(case/"runtime"),SECRET_KEY=secrets.token_hex(32),
            CABINET_MASTER_KEY_HEX=secrets.token_hex(32),SQLCIPHER_KEY_HEX=secrets.token_hex(32),
            MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",
            PYTHONPATH=str(Path(__file__).resolve().parents[1]),GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",
            SMTP_HOST="",PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        p=subprocess.run([sys.executable,"-B","-c",
            "import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],
            env=env,capture_output=True,text=True,timeout=90)
        need(p.returncode==0 and len(p.stdout.strip())==64,"FINGERPRINT")
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=p.stdout.strip()
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r21_offline_recovery","fixture",scenario],
            env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=4200)
        expected=expected_evidence(scenario)
        observed=[line for line in p.stdout.splitlines() if line in expected]
        for line in observed:
            print(line,flush=True)
        for line in p.stdout.splitlines():
            if line.startswith(("R21TRACE ","R21ACL ","R21DIAG_","WINPAIR_ACL_TIMING ")):
                print(line,flush=True)
        for line in p.stderr.splitlines():
            if line.startswith("R21_SAFE_ERROR ") or line.startswith("R21_SAFE_FRAME "):
                print(line,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_EVIDENCE")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R21_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if len(sys.argv)==3 and sys.argv[1]=="fixture":
            need(sys.argv[2] in ("baseline","negative","before_db","after_db","before_media","media_moved","success","rollback"),"SCENARIO")
            fixture(sys.argv[2])
        elif len(sys.argv)==2 and sys.argv[1] in GROUPS:
            for scenario in GROUPS[sys.argv[1]]:
                launch(scenario)
        elif len(sys.argv)==1:
            launch("baseline")
        else:
            raise AssertionError("R21_UNKNOWN_SCENARIO")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            if Path(frame.filename).name in ("lot05_r21_offline_recovery.py","offline_restore_human_lab.py","guided_restore_worker.py","windows_pair_acl_lab.py"):
                print("R21_SAFE_FRAME "+Path(frame.filename).name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R21_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        sys.exit(1)
