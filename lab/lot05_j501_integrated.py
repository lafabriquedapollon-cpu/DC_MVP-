"""J5-01C synthetic integration of authenticated R33 and existing R21 worker.
No product route or Apply enablement. The scheduler record is a LAB fixture,
issued only after independent verification of the original and its components.
"""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import uuid


def need(ok, label):
    if not ok:
        raise AssertionError("G5_J501_"+label)


def run(stage, manifest, material, receipt):
    from lab.lot05_r29_convergence import new_root
    from lab.lot05_r21_offline_recovery import mkdir, sha
    root = new_root("dc-j41-win-r21-j501-" if os.name=="nt" else "dc-r21-j501-")
    try:
        case = root/"r20-crash"
        data, runtime, media = case/"data", case/"runtime", case/"rehearsal-media"
        for p in (case,data,runtime,media,root/"home"):
            mkdir(p)
        empty=root/"empty.env"
        empty.touch()
        job_id=uuid.uuid4().hex
        jobs=data/"guided-restore"
        mkdir(jobs)
        directory=jobs/job_id
        mkdir(directory)
        for name in ("source.upload","manifest.enc","database.enc","media.enc"):
            shutil.copyfile(stage/name,directory/name)
            need(sha(stage/name)==sha(directory/name),"HANDOFF_HASH")
        (data/"backup.key").write_bytes(material.backup_key)
        if os.name!="nt":
            (data/"backup.key").chmod(0o600)
        keep=("SystemRoot","WINDIR","SystemDrive","PATH","PATHEXT","COMSPEC","PYTHONPATH")
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update({k:str(root/"home") for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP","TMPDIR",
                   "DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_LOG_DIR")})
        env.update(GITHUB_ACTIONS="true",RUNNER_TEMP=str(root.parent),DC_LAB_ROOT=str(root),
            DC_BUILT_REHEARSAL="true",ENVIRONMENT="e2e_install_rehearsal",
            DIGITALCROWN_ENV_FILE=str(empty),DIGITALCROWN_ISOLATED_RUNTIME="true",
            TELEMETRY_ENABLED="false",SUPERADMIN_EMAIL="ci-platform-admin@example.invalid",
            ALLOWED_ORIGINS="http://127.0.0.1:5173",
            DATABASE_URL=f"sqlite:///{data/'clinical_vault.db'}",
            MEDIA_ROOT=str(media),DIGITALCROWN_USER_DATA_DIR=str(data),
            DIGITALCROWN_RUNTIME_DIR=str(runtime),SECRET_KEY=secrets.token_hex(32),
            CABINET_MASTER_KEY_HEX=material.master_hex,SQLCIPHER_KEY_HEX=material.sqlcipher_passphrase,
            MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",
            GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",
            PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        p=subprocess.run([sys.executable,"-B","-c",
            "import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],
            env=env,capture_output=True,text=True,timeout=90)
        need(p.returncode==0 and re.fullmatch(r"[a-f0-9]{64}",p.stdout.strip()),"FINGERPRINT")
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=p.stdout.strip()
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_j501_integrated"],
            env=env,input=json.dumps({"receipt":receipt,"job_id":job_id,"manifest":manifest}),
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        expected=["G5_J501_WORKER_HANDOFF_PASS","G5_J501_JOB_APPROVAL_REFUSED_PASS","G5_J501_WORKER_TAMPER_REFUSED_PASS",
                  "G5_J501_SAME_PAIR_APPLIED_PASS","G5_J501_SAME_PAIR_ROLLBACK_PASS",
                  "G5_J501_SAME_PAIR_HOLD_PASS"]
        for line in p.stdout.splitlines():
            if line in expected: print(line,flush=True)
        for line in p.stderr.splitlines():
            if re.fullmatch(r"G5_SAFE_(?:FRAME [a-zA-Z_0-9]+\.py [0-9]+|ERROR [a-zA-Z_0-9]+|REASON G5_[A-Z_0-9]+)",line):
                print(line,file=sys.stderr,flush=True)
        need(p.returncode==0 and [l for l in p.stdout.splitlines() if l in expected]==expected,"INTEGRATED_CHILD")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"INTEGRATED_CLEANUP")
    print("G5_J501_INTEGRATED_CLEANUP_PASS",flush=True)


def fixture(payload):
    from lab.lot05_r22_iam import network_guard
    from lab.lot05_r21_offline_recovery import WORKER, RECOVER, child, sha, snapshot, mkdir
    from lab.lot05_j501_format import bot_state
    from backend.services import backup_pair_lab as pair
    from backend.services.guided_restore import GuidedRestoreService
    from backend.services.guided_restore_archive import _directory_digest
    from backend.services.offline_restore_human_lab import tree_guard, lock_proof
    from backend.core.restore_provenance import active_lock_paths
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_safety import is_explicitly_isolated
    from sqlcipher3 import dbapi2 as cipher
    attempts=network_guard()
    root=Path(os.environ["DC_LAB_ROOT"])
    case=root/"r20-crash"
    data=case/"data"
    target=data/"clinical_vault.db"
    media=case/"rehearsal-media"
    receipt=payload["receipt"]
    job_id=payload["job_id"]
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.resolve(strict=True)==root and root.name.startswith(("dc-r21-j501-","dc-j41-win-r21-j501-"))
         and re.fullmatch(r"[a-f0-9]{32}",job_id) and not target.exists()
         and os.environ.get("DATABASE_URL")==f"sqlite:///{target}"
         and is_explicitly_isolated(os.environ["DATABASE_URL"]),"INTEGRATED_GUARD")
    tree_guard(root)
    directory=data/"guided-restore"/job_id
    original=directory/"source.upload"
    key=sqlcipher_passphrase()
    need(sha(original)==receipt["pair_sha256"],"HANDOFF_POINT")
    manifest=pair._verify(original,directory,receipt["cabinet_id"],receipt["pair_id"],key)
    count=1 if receipt.get("integrated") else 0
    need(manifest==payload["manifest"] and len(manifest["inventory"])==count and manifest["bound_assets"]==count
         and sha(directory/"database.enc")==manifest["database_sha256"]
         and sha(directory/"media.enc")==manifest["media_sha256"],"HANDOFF_AUTH")
    with pair._scratch_directory(prefix=".handoff-",dir=directory) as tmp:
        pair._unpack(original,Path(tmp))
        need(all(sha(directory/n)==sha(Path(tmp)/n) for n in pair.MEMBERS),"HANDOFF_BYTES")
    con=cipher.connect(str(target))
    try:
        con.execute("PRAGMA key = '"+key+"'")
        con.execute("PRAGMA journal_mode=DELETE")
        con.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
        con.execute("CREATE TABLE patients(id INTEGER PRIMARY KEY, owner INTEGER REFERENCES users(id), label TEXT NOT NULL)")
        con.execute("INSERT INTO users VALUES(1,'synthetic-before')")
        con.execute("INSERT INTO patients VALUES(2,1,'synthetic-before')")
        con.commit()
    finally:
        con.close()
    (media/"old.txt").write_bytes(b"synthetic-before-media")
    mkdir(media/"empty")
    vault=data/"license_vault.bin"
    vault.write_bytes(b"SYNTHETIC_J501_VAULT")
    before_db,before_media,before_vault=sha(target),snapshot(media),sha(vault)
    sealed={p:sha(p) for p in (original,directory/"manifest.enc",directory/"database.enc",directory/"media.enc",data/"backup.key")}
    from backend.services.guided_restore_pair_lab import prepare_worker_job
    approved=prepare_worker_job(directory,restore_id=job_id,cabinet_id=receipt["cabinet_id"],
        pair_id=receipt["pair_id"],pair_sha256=receipt["pair_sha256"],expected_manifest=manifest)
    job_path=directory/"job.json"
    need(approved==sha(job_path),"PREPARE_HASH")
    job=GuidedRestoreService.get_job(job_id)
    GuidedRestoreService._verify_staged_job(job)
    need(GuidedRestoreService.runtime_apply_supported() is False,"APPLY_DISABLED")
    print("G5_J501_WORKER_HANDOFF_PASS",flush=True)
    dead=subprocess.Popen([sys.executable,"-B","-c","pass"],stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    dead.wait(timeout=30)
    # Exact independently retained approval digest, not a cabinet credential.
    os.environ["DC_J501_APPROVED_JOB_SHA256"]="0"*64
    p=child(WORKER,job_id,str(dead.pid),"post_media")
    need(p.returncode==3 and sha(target)==before_db and snapshot(media)==before_media
         and not any(q.exists() for q in active_lock_paths(target)) and not (directory/"rescue").exists(),"JOB_APPROVAL")
    os.environ["DC_J501_APPROVED_JOB_SHA256"]=approved
    original_job=job_path.read_bytes()
    changed={**job,"r33_pair":{**job["r33_pair"],"cabinet_id":str(uuid.uuid4())}}
    GuidedRestoreService._write_job(changed)
    p=child(WORKER,job_id,str(dead.pid),"post_media")
    need(p.returncode==3 and sha(target)==before_db and not (directory/"rescue").exists(),"JOB_MUTATION")
    job_path.write_bytes(original_job)
    need(sha(job_path)==approved,"JOB_RESET")
    print("G5_J501_JOB_APPROVAL_REFUSED_PASS",flush=True)
    # Real worker refuses post-verification mutation before arming.
    enc=directory/"database.enc"
    with enc.open("ab") as f: f.write(b"x")
    p=child(WORKER,job_id,str(dead.pid),"post_media")
    need(p.returncode==3 and sha(target)==before_db and snapshot(media)==before_media
         and sha(vault)==before_vault and not any(q.exists() for q in active_lock_paths(target))
         and not (directory/"rescue").exists(),"WORKER_TAMPER")
    with pair._scratch_directory(prefix=".repair-fixture-",dir=directory) as tmp:
        pair._unpack(original,Path(tmp))
        shutil.copyfile(Path(tmp)/"database.enc",enc)
    need(all(sha(p)==h for p,h in sealed.items()),"FIXTURE_RESET")
    print("G5_J501_WORKER_TAMPER_REFUSED_PASS",flush=True)
    p=child(WORKER,job_id,str(dead.pid),"post_media")
    need(p.returncode==73 and sha(target)==manifest["snapshot_sha256"]
         and pair._inventory(media)==manifest["inventory"] and sha(vault)==before_vault,"SAME_PAIR_APPLY")
    need(pair._verify_refs(target,media,key)==manifest["bound_assets"],"SAME_PAIR_REFERENCES")
    bot_state(target,key,receipt["executed"],receipt["denied"],receipt["actor"],receipt["patient"],committed=True)
    need(sha(target)==manifest["snapshot_sha256"],"SAME_PAIR_READBACK")
    lock_proof(target)
    job_path=directory/"job.json"
    binding=data/".dc-r21-binding.json"
    jh,bh=sha(job_path),sha(binding)
    rescue=directory/"rescue"
    rescued=snapshot(rescue)
    print("G5_J501_SAME_PAIR_APPLIED_PASS",flush=True)
    p=child(RECOVER,job_id,"0"*64,bh,"")
    need(p.returncode==3 and sha(target)==manifest["snapshot_sha256"],"SAME_PAIR_APPROVAL")
    # Interrupt the actual rollback after DB publication, then replay.
    p=child(RECOVER,job_id,jh,bh,"db")
    need(p.returncode==74 and sha(target)==before_db,"SAME_PAIR_RECOVERY_CRASH")
    p=child(RECOVER,job_id,jh,bh,"")
    need(p.returncode==0 and "ROLLED_BACK_HOLD" in p.stdout.splitlines()
         and sha(target)==before_db and snapshot(media)==before_media and sha(vault)==before_vault,"SAME_PAIR_ROLLBACK")
    p=child(RECOVER,job_id,jh,bh,"")
    need(p.returncode==0 and "ALREADY_ROLLED_BACK_HOLD" in p.stdout.splitlines(),"SAME_PAIR_REPLAY")
    print("G5_J501_SAME_PAIR_ROLLBACK_PASS",flush=True)
    lock_proof(target)
    need(sha(target)==before_db and snapshot(media)==before_media and sha(vault)==before_vault
         and snapshot(rescue)==rescued and all(sha(p)==h for p,h in sealed.items())
         and sha(job_path)==jh and sha(binding)==bh
         and GuidedRestoreService.runtime_apply_supported() is False and not attempts,"SAME_PAIR_HOLD")
    tree_guard(root)
    print("G5_J501_SAME_PAIR_HOLD_PASS",flush=True)


if __name__=="__main__":
    try:
        fixture(json.load(sys.stdin))
    except BaseException as e:
        import traceback
        for f in traceback.extract_tb(e.__traceback__):
            name=Path(f.filename).name
            if re.fullmatch(r"[a-zA-Z_0-9]+\.py",name):
                print("G5_SAFE_FRAME "+name+" "+str(f.lineno),file=sys.stderr,flush=True)
        print("G5_SAFE_ERROR "+type(e).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"G5_[A-Z_0-9]+",str(e)): print("G5_SAFE_REASON "+str(e),file=sys.stderr,flush=True)
        sys.exit(1)
