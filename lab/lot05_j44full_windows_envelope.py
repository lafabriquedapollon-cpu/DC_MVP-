"""Native independent Windows recovery; isolated synthetic roots, no activation."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
from contextlib import closing
from backend.services import windows_pair_acl_lab as acl
from lab.lot05_j44full_windows_pair import require, refuse, seed


def mark(name):
    print("WINENV_"+name+"_PASS",flush=True)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def root_for(role):
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-"+role+"-",dir=os.environ["RUNNER_TEMP"])).resolve(strict=True)
    try:
        acl.protect_new_root(root)
    except BaseException:
        shutil.rmtree(root)
        raise
    return root


def environment(root,source):
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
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
    if not source:
        for name in ("CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","SECRET_KEY","MOBILE_PAIRING_KEY_HEX"):
            env.pop(name)
    result=subprocess.run([sys.executable,"-B","-c",
        "import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ['DATABASE_URL']))"],
        env=env,capture_output=True,text=True,timeout=60)
    require(result.returncode==0 and re.fullmatch(r"[a-f0-9]{64}",result.stdout.strip()))
    env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=result.stdout.strip()

    return env


def source_case(transfer,code):
    from backend.services import backup_pair_lab as pair, backup_recovery_lab as recovery, offline_backup_runtime_lab as offline
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    root=Path(os.environ["DC_LAB_ROOT"])
    data=root/"data"
    media=root/"rehearsal-media"
    db=root/"fresh-rehearsal.db"
    acl.assert_private_tree(root)
    seed(media)
    offline._sidecars(db)
    key=sqlcipher_passphrase()
    schema,rows=offline.inventory(db,key)
    refs,files=offline.references(db,media,key)
    require(set(t for t,v in rows.items() if v)==offline.REVIEWED and len(files)==7)
    initial=pair.archive._sha256(db)
    shutil.copyfile(db,data/"cabinet.db")
    shutil.copytree(media,data/"media")
    (data/"backups").mkdir()
    args=dict(cabinet_id=str(uuid4()),pair_id=str(uuid4()))
    lock=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    require(lock is not None)
    with lock:
        result=pair.build_pair(root,**args,passphrase=key)
        require(result["status"]=="LAB_PAIR_WINDOWS_READBACK_VERIFIED")
        target=data/"backups"/("pair-"+args["pair_id"]+".zip")
        shutil.copyfile(target,transfer/target.name)
        args["pair_sha256"]=result["sha256"]
        refuse(lambda:recovery.create_envelope(root,transfer,**args,passphrase=key,
            recovery_code=os.environ["CABINET_MASTER_KEY_HEX"]),"RECOVERY_CODE_NOT_INDEPENDENT")
        require(not (transfer/"recovery.json").exists())
        mark("REUSED_CODE")
        receipt=recovery.create_envelope(root,transfer,**args,passphrase=key,recovery_code=code)
        require(receipt["status"]=="LAB_RECOVERY_WINDOWS_READBACK_VERIFIED" and not receipt["cabinet_recovery_verified"])
        material=recovery.open_envelope(transfer,**args,recovery_code=code)
        require(material.backup_key==(data/"backup.key").read_bytes() and material.sqlcipher_passphrase==key
                and material.master_hex==os.environ["CABINET_MASTER_KEY_HEX"])
        raw=(transfer/"recovery.json").read_bytes()
        require(all(x not in raw for x in (material.backup_key,key.encode(),material.master_hex.encode(),code.encode())))
        try:
            recovery.create_envelope(root,transfer,**args,passphrase=key,recovery_code=code)
        except FileExistsError as exc:
            require(str(exc)=="RECOVERY_ENVELOPE_EXISTS")
        else:
            raise AssertionError("COLLISION_ALLOWED")
        require((transfer/"recovery.json").read_bytes()==raw and pair.archive._sha256(db)==initial)
        offline._sidecars(db)
        mark("SOURCE_SEALED")
    print("WINENV_RECEIPT "+json.dumps({**args,"oracle":digest([schema,rows,refs,files])},sort_keys=True),flush=True)


def target_case(transfer,code,receipt):
    root=Path(os.environ["DC_LAB_ROOT"])
    data=root/"data"
    require(not any(os.environ.get(k) for k in ("CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","SECRET_KEY","MOBILE_PAIRING_KEY_HEX")))
    require(not any(data.iterdir()) and not (root/"fresh-rehearsal.db").exists())
    from backend.services import backup_pair_lab as pair, backup_recovery_lab as recovery, offline_backup_runtime_lab as offline
    args={k:receipt[k] for k in ("cabinet_id","pair_id","pair_sha256")}
    def recover(**changes):
        return recovery.open_envelope(transfer,**{**args,"recovery_code":code,**changes})
    mark("TARGET_EMPTY_NO_KEYS")
    refuse(lambda:recover(recovery_code=secrets.token_hex(32)),"RECOVERY_AUTHENTICATION")
    mark("WRONG_CODE")
    refuse(lambda:recover(cabinet_id=str(uuid4())),"RECOVERY_IDENTITY")
    mark("WRONG_CABINET")
    other=str(uuid4())
    other_archive=transfer/("pair-"+other+".zip")
    shutil.copyfile(transfer/("pair-"+args["pair_id"]+".zip"),other_archive)
    try:
        refuse(lambda:recover(pair_id=other),"RECOVERY_IDENTITY")
    finally:
        other_archive.unlink()
    mark("WRONG_POINT")
    envelope=transfer/"recovery.json"
    raw=envelope.read_bytes()
    doc=json.loads(raw)
    cipher=bytearray(recovery._unb64(doc["ciphertext"]))
    cipher[-1]^=1
    doc["ciphertext"]=recovery._b64(cipher)
    try:
        envelope.write_bytes(recovery.bundle._canonical_json(doc))
        refuse(recover,"RECOVERY_AUTHENTICATION")
    finally:
        envelope.write_bytes(raw)
    mark("TAMPERED_ENVELOPE")
    archive=transfer/("pair-"+args["pair_id"]+".zip")
    size=archive.stat().st_size
    try:
        with archive.open("ab") as f:
            f.write(b"SYNTHETIC_CORRUPTION")
        refuse(recover,"RECOVERY_PAIR_MISMATCH")
    finally:
        with archive.open("r+b") as f:
            f.truncate(size)
    mark("TAMPERED_PAIR")
    alias=transfer/"alias.json"
    os.link(envelope,alias)
    try:
        refuse(recover,"WINPAIR_HARDLINK")
    finally:
        alias.unlink()
    mark("HARDLINK")
    foreign=transfer/"foreign"
    foreign.mkdir(mode=0o700)
    try:
        try:
            recover()
        except ValueError as exc:
            require("stage=CHECK_RULES" in str(exc))
        else:
            raise AssertionError("FOREIGN_ACE_ALLOWED")
    finally:
        foreign.rmdir()
    mark("FOREIGN_ACE")
    junction=transfer/"junction"
    p=subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(junction),str(root/"home")],
        capture_output=True,text=True,timeout=30)
    require(p.returncode==0)
    try:
        refuse(recover,"WINPAIR_REPARSE")
    finally:
        os.rmdir(junction)
    mark("JUNCTION")
    material=recover()
    (data/"media").mkdir()
    (data/"backups").mkdir()
    local=data/"backups"/archive.name
    shutil.copyfile(archive,local)
    with (data/"backup.key").open("xb") as f:
        f.write(material.backup_key)
        f.flush()
        os.fsync(f.fileno())
    os.environ["CABINET_MASTER_KEY_HEX"]=material.master_hex
    manifest=pair.verify_pair(root,cabinet_id=args["cabinet_id"],pair_id=args["pair_id"],passphrase=material.sqlcipher_passphrase)
    with acl.private_tempdir(prefix=".independent-",dir=root) as scratch:
        pair._unpack(local,scratch)
        db=scratch/"restored.db"
        db.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
        schema,rows=offline.inventory(db,material.sqlcipher_passphrase)
        refs,files=offline.references(db,media,material.sqlcipher_passphrase)
        require(digest([schema,rows,refs,files])==receipt["oracle"] and len(files)==7)
    mark("INDEPENDENT_DB_MEDIA")
    acl.assert_private_tree(root)
    mark("TARGET_FINAL_ACL")


def child(role,env,transfer,code,receipt=None):
    p=subprocess.run([sys.executable,"-B","-m","lab.lot05_j44full_windows_envelope",role,str(transfer)],
        env=env,input=json.dumps({"code":code,"receipt":receipt}),capture_output=True,text=True,
        encoding="utf-8",errors="replace",timeout=1500)
    for line in p.stdout.splitlines()+p.stderr.splitlines():
        if re.fullmatch(r"WINENV_[A-Z_]+_PASS|WINENV_ERROR [A-Za-z_][A-Za-z0-9_]*|WINENV_STAGE [A-Z_]+|WINENV_TRACE [a-z0-9_]+\\.py [0-9]+",line):
            print(line,flush=True)
    require(p.returncode==0)
    return p.stdout.splitlines()


def launch():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true")
    roots=[]
    try:
        transfer=root_for("transfer"); roots.append(transfer)
        source=root_for("source"); roots.append(source)
        code=secrets.token_hex(32)
        env=environment(source,True)
        p=subprocess.run([sys.executable,"-B","-m","backend.scripts.ci_fresh_backend_rehearsal"],
                         env=env,capture_output=True,text=True,timeout=600)
        require(p.returncode==0 and "FRESH_SQLCIPHER_BASELINE_PASS tables=130" in p.stdout)
        print("WINENV_STAGE SOURCE",flush=True)
        lines=child("source",env,transfer,code)
        require([x for x in lines if re.fullmatch(r"WINENV_[A-Z_]+_PASS",x)]==["WINENV_REUSED_CODE_PASS","WINENV_SOURCE_SEALED_PASS"])
        values=[json.loads(x.removeprefix("WINENV_RECEIPT ")) for x in lines if x.startswith("WINENV_RECEIPT ")]
        require(len(values)==1)
        receipt=values[0]
        require(set(receipt)=={"cabinet_id","pair_id","pair_sha256","oracle"})
        require(all(re.fullmatch(r"[a-f0-9]{64}",receipt[k]) for k in ("pair_sha256","oracle")))
        require(all(str(__import__("uuid").UUID(receipt[k]))==receipt[k] for k in ("cabinet_id","pair_id")))
        require(set(p.name for p in transfer.iterdir())=={"recovery.json","pair-"+receipt["pair_id"]+".zip"})
        del env
        shutil.rmtree(source)
        require(not source.exists())
        mark("SOURCE_REMOVED")
        target=root_for("target"); roots.append(target)
        print("WINENV_STAGE TARGET",flush=True)
        lines=child("target",environment(target,False),transfer,code,receipt)
        expected=["TARGET_EMPTY_NO_KEYS","WRONG_CODE","WRONG_CABINET","WRONG_POINT","TAMPERED_ENVELOPE","TAMPERED_PAIR","HARDLINK","FOREIGN_ACE","JUNCTION","INDEPENDENT_DB_MEDIA","TARGET_FINAL_ACL"]
        require([x for x in lines if re.fullmatch(r"WINENV_[A-Z_]+_PASS",x)]==["WINENV_"+x+"_PASS" for x in expected])
    finally:
        for root in reversed(roots):
            if root.exists():
                shutil.rmtree(root)
            require(not root.exists())
    mark("CLEANUP")


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1] in ("source","target"):
        try:
            payload=json.loads(sys.stdin.read())
            if sys.argv[1]=="source":
                source_case(Path(sys.argv[2]),payload["code"])
            else:
                target_case(Path(sys.argv[2]),payload["code"],payload["receipt"])
        except BaseException as exc:
            import traceback
            for frame in traceback.extract_tb(exc.__traceback__):
                name=Path(frame.filename).name
                if name in ("lot05_j44full_windows_envelope.py","backup_recovery_lab.py","backup_pair_lab.py","windows_pair_acl_lab.py"):
                    print("WINENV_TRACE "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
            print("WINENV_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
            sys.exit(1)
    else:
        launch()
