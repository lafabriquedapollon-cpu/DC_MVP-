"""Native Windows encrypted pair readback on a populated synthetic product DB.
No cabinet activation, envelope portability, physical outage or durable directory proof.
"""
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import faulthandler
from contextlib import closing
from uuid import uuid4
from hashlib import sha256

from backend.services import windows_pair_acl_lab as acl


EXPECTED_MARKS=(
    "PRIVATE_NTFS_DACL","REAL_POPULATED_SCHEMA_REFERENCES","CROSS_PROCESS_RUNTIME_LOCK",
    "ENCRYPTED_PAIR_PUBLISHED_READBACK","ALL_ROWS_SCHEMA_MEDIA_RESTORED",
    "COLLISION_NO_CLOBBER","WRONG_CABINET_REFUSED","WRONG_SQLCIPHER_KEY_REFUSED",
    "CORRUPT_PAIR_REFUSED","HARDLINK_REFUSED","JUNCTION_REFUSED",
    "SOURCE_UNCHANGED_FINAL_READBACK",
)
TERMINAL="COMPLETE_READBACK_NOT_POWERLOSS_OR_ENVELOPE"


def record(name):
    # Dedicated private evidence, never inferred from a mixed stdout/stderr stream.
    root=acl._root(Path(os.environ["DC_LAB_ROOT"]))
    if name not in (*EXPECTED_MARKS,TERMINAL):
        raise AssertionError("UNEXPECTED_MARKER")
    evidence=root/"worker-evidence.txt"
    mode="x" if name==EXPECTED_MARKS[0] else "a"
    with evidence.open(mode,encoding="ascii",newline="\n") as out:
        out.write(name+"\n")
    print("WINPAIR_OBSERVED "+name,flush=True)


def mark(name):
    record(name)


def require(value):
    if not value:
        raise AssertionError("WINDOWS_PAIR_ASSERTION")


def refuse(fn,code):
    try:
        fn()
    except ValueError as exc:
        require(str(exc)==code)
    else:
        raise AssertionError("WINDOWS_PAIR_REFUSAL_MISSING")


def seed(media):
    from backend import database,models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    with database.SessionLocal() as db:
        owner=_make_user(db,"winpair-owner@example.test")
        patient=_make_patient(db,owner.id,"WINPAIR-SYNTHETIC")
        asset=ClinicalAsset(employer_id=owner.id,patient_id=patient.id,asset_type="PHOTO",
            source_kind="UPLOAD",source_ref="PATIENT_PROFILE_PHOTO")
        db.add(asset)
        db.flush()
        store_clinical_asset_bytes(db,employer_id=owner.id,patient_id=patient.id,
            asset_id=asset.id,content=b"SYNTHETIC WINPAIR")
        patient.photo_url=f"/api/patients/{patient.id}/photo"
        cfg=models.CabinetConfig(owner_id=owner.id,is_initialized=True,
            nom_cabinet="WINPAIR SYNTHETIC",nom_praticien="WINPAIR SYNTHETIC")
        db.add(cfg)
        db.flush()
        def fake(name,content):
            path=media/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(content)
            return name
        cfg.logo_path=fake("clinics/"+cfg.public_id+"/logo.png",b"FAKE_LOGO")
        cfg.letterhead_path=fake("clinics/"+cfg.public_id+"/letterhead.png",b"FAKE_LETTERHEAD")
        fake("uploads/radios/ceph.png",b"FAKE_CEPH")
        fake("uploads/panoramic/pano.png",b"FAKE_PANO")
        db.add(models.CephaloAnalysis(patient_id=patient.id,image_original_path="radios/ceph.png"))
        db.add(models.PanoramicAnalysis(patient_id=patient.id,image_path="panoramic/pano.png"))
        import fitz
        with fitz.open() as doc:
            doc.new_page().insert_text((72,72),"SYNTHETIC WINPAIR")
            pdf=doc.tobytes()
        path=fake("documents/fake.pdf",pdf)
        thumb=fake("documents/fake-thumb.png",b"FAKE_THUMB")
        db.add(models.DocumentArchive(patient_id=patient.id,uploaded_by_id=owner.id,
            document_type=models.DocumentType.DOCUMENT_LIBRE,filename="fake.pdf",
            original_filename="fake.pdf",document_group_id=str(uuid4()),file_hash=sha256(pdf).hexdigest(),
            file_size=len(pdf),file_path="static/"+path,thumbnail_path="static/"+thumb))
        db.commit()
    database.engine.dispose()


def contend():
    from backend.core.runtime_supervisor import RuntimeSupervisor
    root=Path(os.environ["DC_LAB_ROOT"])
    lock=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    if lock is not None:
        lock.release()
        raise AssertionError("LOCK_NOT_EXCLUSIVE")
    print("LOCK_REFUSED")


def phase(name):
    print('WINPAIR_PHASE '+name,flush=True)


def worker():
    phase('IMPORT_BEGIN')
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.core.key_material import sqlcipher_passphrase
    from sqlcipher3 import dbapi2 as cipher
    root=Path(os.environ["DC_LAB_ROOT"])
    data=root/"data"
    media=root/"rehearsal-media"
    db=root/"fresh-rehearsal.db"
    phase('IMPORT_DONE')
    key=sqlcipher_passphrase()
    phase('ACL_BEGIN')
    acl.assert_private_tree(root)
    mark("PRIVATE_NTFS_DACL")
    phase('SEED_BEGIN')
    seed(media)
    phase('SEED_DONE')
    offline._sidecars(db)
    initial=pair.archive._sha256(db)
    phase('INVENTORY_BEGIN')
    schema,rows=offline.inventory(db,key)
    phase('REFERENCES_BEGIN')
    refs,files=offline.references(db,media,key)
    require(set(t for t,v in rows.items() if v)==offline.REVIEWED and len(files)==7)
    mark("REAL_POPULATED_SCHEMA_REFERENCES")
    phase('COPY_BEGIN')
    shutil.copyfile(db,data/"cabinet.db")
    shutil.copytree(media,data/"media")
    (data/"backups").mkdir()
    cabinet,point=str(uuid4()),str(uuid4())
    args=dict(cabinet_id=cabinet,pair_id=point,passphrase=key)
    phase('LOCK_BEGIN')
    lock=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    require(lock is not None)
    with lock:
        phase('CONTENTION_BEGIN')
        child=subprocess.run([sys.executable,"-B","-m","lab.lot05_j44full_windows_pair","contend"],
            capture_output=True,text=True,timeout=30)
        require(child.returncode==0 and child.stdout.strip()=="LOCK_REFUSED")
        mark("CROSS_PROCESS_RUNTIME_LOCK")
        phase('BUILD_BEGIN')
        result=pair.build_pair(root,**args)
        phase('BUILD_DONE')
        require(result["status"]=="LAB_PAIR_WINDOWS_READBACK_VERIFIED" and not result["cabinet_backup_verified"])
        target=data/"backups"/("pair-"+point+".zip")
        phase('READBACK_BEGIN')
        manifest=pair.verify_pair(root,**args)
        require(manifest["inventory"]==files and result["sha256"]==pair.archive._sha256(target))
        mark("ENCRYPTED_PAIR_PUBLISHED_READBACK")
        phase('ORACLE_BEGIN')
        with acl.private_tempdir(prefix=".win-oracle-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(target,scratch)
            recovered=scratch/"restored.db"
            recovered.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            restored_media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            require(offline.inventory(recovered,key)==(schema,rows))
            require(offline.references(recovered,restored_media,key)==(refs,files))
        mark("ALL_ROWS_SCHEMA_MEDIA_RESTORED")
        phase('NEGATIVES_BEGIN')
        saved=target.read_bytes()
        try:
            pair.build_pair(root,**args)
        except FileExistsError:
            pass
        else:
            raise AssertionError("COLLISION_ALLOWED")
        require(target.read_bytes()==saved)
        mark("COLLISION_NO_CLOBBER")
        refuse(lambda:pair.verify_pair(root,**dict(args,cabinet_id=str(uuid4()))),"PAIR_MANIFEST_IDENTITY")
        mark("WRONG_CABINET_REFUSED")
        phase("WRONG_KEY_BEGIN")
        try:
            pair.verify_pair(root,**dict(args,passphrase=secrets.token_hex(32)))
        except cipher.DatabaseError as exc:
            # A generic runtime failure is not evidence of native key rejection.
            require(getattr(exc,"sqlite_errorcode",None)==26 or
                    str(exc).lower() in ("file is not a database",
                                        "file is encrypted or is not a database"))
        else:
            raise AssertionError("WRONG_KEY_ALLOWED")
        mark("WRONG_SQLCIPHER_KEY_REFUSED")
        # Ciphertext copy is damaged only inside the synthetic root.
        phase("CORRUPTION_BEGIN")
        target.write_bytes(saved[:-1])
        try:
            import zipfile
            try:
                pair.verify_pair(root,**args)
            except (zipfile.BadZipFile,ValueError):
                pass
            else:
                raise AssertionError("CORRUPT_PAIR_ALLOWED")
        finally:
            target.write_bytes(saved)
        mark("CORRUPT_PAIR_REFUSED")
        phase("HARDLINK_BEGIN")
        alias=data/"alias.zip"
        os.link(target,alias)
        try:
            refuse(lambda:pair.verify_pair(root,**args),"WINPAIR_HARDLINK")
        finally:
            alias.unlink()
        mark("HARDLINK_REFUSED")
        phase("JUNCTION_BEGIN")
        junction=data/"junction"
        command=subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(junction),str(media)],
            capture_output=True,text=True,timeout=30)
        require(command.returncode==0)
        try:
            refuse(lambda:pair.verify_pair(root,**args),"WINPAIR_REPARSE")
        finally:
            os.rmdir(junction)
        mark("JUNCTION_REFUSED")
        phase('FINAL_READBACK_BEGIN')
        acl.assert_private_tree(root)
        require(pair.verify_pair(root,**args)==manifest and pair.archive._sha256(db)==initial
            and pair._inventory(media)==files)
        offline._sidecars(db)
        mark("SOURCE_UNCHANGED_FINAL_READBACK")
    record(TERMINAL)


def launch():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-",dir=base)).resolve(strict=True)
    try:
        acl.protect_new_root(root)
        # Exercise one and multiple paths before provisioning the database.
        # A nested path array must not be treated as a single concatenated path.
        with acl.private_tempdir(prefix="acl-probe-",dir=root) as probe:
            (Path(probe)/"first.txt").write_text("synthetic",encoding="utf-8")
            (Path(probe)/"second.txt").write_text("synthetic",encoding="utf-8")
            acl.assert_private_tree(root)
            try:
                acl.mkdir_private_child(root,Path(probe).name)
            except FileExistsError:
                pass
            else:
                raise AssertionError("ACL_CHILD_COLLISION_ALLOWED")
            require((Path(probe)/"first.txt").read_text(encoding="utf-8")=="synthetic")
        # Negative: Python's own special 0700 directory must still be refused.
        bad=root/"acl-negative-0700"
        bad.mkdir(mode=0o700)
        try:
            try:
                acl.assert_private_tree(root)
            except ValueError as exc:
                require("stage=CHECK_RULES" in str(exc))
            else:
                raise AssertionError("FOREIGN_ACE_ACCEPTED")
        finally:
            bad.rmdir()
        acl.assert_private_tree(root)
        print("WINPAIR_ACL_MULTI_PATH_PREFLIGHT_OK",flush=True)
        empty=root/"empty.env"
        empty.touch(exist_ok=False)
        home=root/"home"
        media=root/"rehearsal-media"
        for p in (home,media,root/"data",root/"runtime"):
            p.mkdir()
        keep=("SystemRoot","WINDIR","SystemDrive","PATH","PATHEXT","COMSPEC")
        env={k:os.environ[k] for k in keep if k in os.environ}
        env.update({k:str(home) for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP",
            "DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_LOG_DIR")})
        env.update(GITHUB_ACTIONS="true",RUNNER_TEMP=str(base),DC_LAB_ROOT=str(root),
            DC_BUILT_REHEARSAL="true",ENVIRONMENT="e2e_install_rehearsal",
            DIGITALCROWN_ENV_FILE=str(empty),DIGITALCROWN_ISOLATED_RUNTIME="true",
            TELEMETRY_ENABLED="false",SUPERADMIN_EMAIL="ci-platform-admin@example.com",
            ALLOWED_ORIGINS="http://127.0.0.1:5173",
            DATABASE_URL=f"sqlite:///{root/'fresh-rehearsal.db'}",MEDIA_ROOT=str(media),
            DIGITALCROWN_USER_DATA_DIR=str(root/"data"),DIGITALCROWN_RUNTIME_DIR=str(root/"runtime"),
            SECRET_KEY=secrets.token_hex(32),CABINET_MASTER_KEY_HEX=secrets.token_hex(32),
            SQLCIPHER_KEY_HEX=secrets.token_hex(32),MOBILE_PAIRING_KEY_HEX=secrets.token_hex(32),
            PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",PYTHONPATH=str(Path(__file__).resolve().parents[1]),
            GOOGLE_CLIENT_ID="",GOOGLE_CLIENT_SECRET="",SMTP_HOST="",
            PATIENT_COMPANION_RELAY_URL="",PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET="")
        result=subprocess.run([sys.executable,"-B","-c",
            "import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],
            env=env,capture_output=True,text=True,timeout=60)
        require(result.returncode==0 and re.fullmatch(r"[a-f0-9]{64}",result.stdout.strip()))
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=result.stdout.strip()
        for module in ("backend.scripts.ci_fresh_backend_rehearsal","lab.lot05_j44full_windows_pair"):
            is_worker=module.startswith("lab.")
            evidence={"baseline":False}
            phase("WORKER_START" if is_worker else "REHEARSAL_START")
            with subprocess.Popen([sys.executable,"-B","-m",module]+(["worker"] if is_worker else []),
                    env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                    encoding="utf-8",errors="replace") as process:
                def read_output(stream):
                    # Only bounded, structured diagnostics cross the private LAB boundary.
                    for raw in stream:
                        line=raw.rstrip("\r\n")
                        if line in {"WINPAIR_OBSERVED "+m for m in (*EXPECTED_MARKS,TERMINAL)}:
                            print(line,flush=True)
                        elif re.fullmatch(r"WINPAIR_ACL_TIMING entries=[0-9]{1,5} elapsed_ms=[0-9]{1,9}",line):
                            print(line,flush=True)
                        elif re.fullmatch(r"WINPAIR_PHASE [A-Z_]{1,40}",line):
                            print(line,flush=True)
                        elif re.fullmatch(r"FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0",line):
                            evidence["baseline"]=True
                        elif re.fullmatch(r"ValueError: WINPAIR_ACL_REFUSED rc=-?\d{1,10} WINPAIR_DIAG (?:unavailable|stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z0-9_]{1,48} hresult=-?\d{1,10})",line):
                            print(line,flush=True)
                        else:
                            match=re.search(r'File "[^"]*[\\/]((?:backend|lab)[\\/][A-Za-z0-9_./\\-]+)", line (\d+), in ([\w<>]+)',line)
                            if match:
                                print("TRACE",*match.groups(),flush=True)
                            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception):.*",line):
                                print("ERROR_TYPE",line.split(":",1)[0],flush=True)
                readers=[threading.Thread(target=read_output,args=(stream,),daemon=True)
                         for stream in (process.stdout,process.stderr)]
                for reader in readers:
                    reader.start()
                # D2 completed 7/12 in 600 s; remaining five include full native
                # readbacks. Bound the aggregate LAB campaign separately from
                # the unchanged per-command deadlines (ACL 90 s, lock 30 s).
                try:
                    rc=process.wait(timeout=1500 if is_worker else 600)
                except subprocess.TimeoutExpired:
                    phase("WORKER_TIMEOUT" if is_worker else "REHEARSAL_TIMEOUT")
                    process.kill()
                    process.wait(timeout=15)
                    for reader in readers:
                        reader.join(timeout=15)
                    raise RuntimeError("WINDOWS_PAIR_TIMEOUT") from None
                for reader in readers:
                    reader.join(timeout=15)
                require(not any(reader.is_alive() for reader in readers))
            if rc:
                raise RuntimeError("WINDOWS_PAIR_CASE_FAILED")
            if is_worker:
                acl.assert_private_tree(root)
                ledger=root/"worker-evidence.txt"
                require(ledger.is_file() and ledger.stat().st_size<=4096)
                observed=ledger.read_text(encoding="ascii").splitlines()
                if observed!=list((*EXPECTED_MARKS,TERMINAL)):
                    for name in EXPECTED_MARKS:
                        if observed.count(name)!=1:
                            print("WINPAIR_EVIDENCE_MISSING_OR_DUPLICATE "+name,flush=True)
                    raise AssertionError("WINPAIR_EXACT_LEDGER_MISMATCH")
                for name in EXPECTED_MARKS:
                    print("J44WINPAIR_"+name+"_PASS",flush=True)
                print("J44WINPAIR_12_CHECKS_COMPLETE_READBACK_NOT_POWERLOSS_OR_ENVELOPE",flush=True)
            else:
                require(evidence["baseline"])
    finally:
        shutil.rmtree(root)
        require(not root.exists())
        print("WINPAIR_ROOT_REMOVED",flush=True)
    print("J44WINPAIR_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    if sys.argv[1:]==["worker"]:
        faulthandler.dump_traceback_later(120,repeat=True)
        try:
            worker()
        finally:
            faulthandler.cancel_dump_traceback_later()
    elif sys.argv[1:]==["contend"]:
        contend()
    else:
        launch()
