"""R28 preservation only: seven previously qualified synthetic cohorts."""
import os,re,shutil,subprocess,sys,tempfile,zipfile
from pathlib import Path
from contextlib import closing
from lab.lot05_r22_iam import guard,network_guard,sha,uid
GROUPS=("bc","clinical","catalog","agenda","finance","effects","assignment")
MARKS=("REGISTRY","POPULATED","NATIVE_SOURCE_HOLD","CONFLICT_REFUSED","ENTRY",
       "REPORT","READBACK","RESTORED_EXACT","NATIVE_RESTORED_HOLD","PRE_DB_HOLD",
       "WRONG_CABINET","TAMPER","SCHEMA_DRIFT","BUSY","MISSING_REFERENCE",
       "SOURCE_UNCHANGED","NO_NETWORK")
def need(ok,label):
    if not ok:
        raise AssertionError("R28_"+label)
def mark(label):
    print("R28_"+label+"_PASS",flush=True)

def worker(group):
    root=guard()
    need("r22-r28-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.services.backup_service import BackupService
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from lab.lot05_r23_ef import profile
    from lab.lot05_r24_global import prepare_global
    from lab.lot05_r26_bc import seed_clinical,seed_bc
    data,source,media=root/"data",root/"fresh-rehearsal.db",root/"rehearsal-media"
    backups=data/"backups"
    flag="DC_R28_PRESERVATION_LAB"
    key=sqlcipher_passphrase()
    baseline,_=offline.inventory(source,key)
    with closing(offline._conn(source,key)) as c:
        check_schema(describe(c))
    registry={n for names in FAMILIES.values() for n in names}
    need(len(registry)==130 and set(FAMILIES["A"])==offline.REVIEWED,"REGISTRY")
    mark("REGISTRY")
    if group=="bc":
        with database.SessionLocal() as db:
            a,b,_tokens=prepare_global(db)
        database.engine.dispose()
        seed_clinical(media,a)
        seed_bc(source,media,key,a)
        expected=set(FAMILIES["A"]+FAMILIES["B"]+FAMILIES["C"]+FAMILIES["D"])|{"catalog_acts","specialties","ortho_cases","ortho_timepoints"}
    else:
        tables,deps,_,seed,*_=profile(group)
        with database.SessionLocal() as db:
            owners=seed(db)
        database.engine.dispose()
        seed_clinical(media,owners[0])
        expected=set(tables)|set(deps)|set(FAMILIES["A"])
    database.engine.dispose()
    with closing(pair._open_db(source,key)) as c:
        need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"JOURNAL")
    offline._sidecars(source)
    schema,rows=offline.inventory(source,key,check_scope=False)
    need(schema==baseline and set(rows)==registry and {n for n,v in rows.items() if v}==expected,"POPULATED")
    mark("POPULATED")
    blockers=sorted(expected-offline.REVIEWED)
    need(bool(blockers),"BLOCKERS")
    def native_refused(path):
        try:
            offline.inventory(path,key)
        except ValueError as exc:
            need(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:"+blockers[0],"NATIVE_REASON")
        else:
            raise AssertionError("R28_NATIVE_ALLOWED")
    native_refused(source)
    mark("NATIVE_SOURCE_HOLD")
    before=sha(source)
    refs,files=offline.references(source,media,key)
    with closing(offline._conn(source,key)) as c:
        cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
    def archives():
        return {p.name:sha(p) for p in backups.iterdir() if p.is_file()} if backups.exists() else {}
    os.environ[flag]="1"
    def no_authority(value):
        need(all(value.get(n) is False for n in ("cabinet_backup_verified","apply_permitted","boot_permitted")),"AUTHORITY")
    def refused():
        old=archives()
        value=BackupService.backup_active_database()
        need(value["status"]=="FAILED" and value["error_code"]=="R28_PRESERVATION_REFUSED"
             and not value["database_verified"] and not value["media_pair_verified"]
             and value["backup_filename"] is None and archives()==old,"REFUSAL")
        no_authority(value)
    os.environ["DC_R27_PAIR_LAB"]="1"
    try:
        refused()
    finally:
        os.environ.pop("DC_R27_PAIR_LAB")
    mark("CONFLICT_REFUSED")
    result=BackupService.backup_active_database()
    need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["backup_scope"]=="LAB_EVIDENCE_ONLY"
         and result["database_verified"] and result["media_pair_verified"],"ENTRY")
    no_authority(result)
    need(result["identity_activation"] is False,"IAM")
    mark("ENTRY")
    need(result["table_counts"]=={n:len(v) for n,v in rows.items()}
         and result["blockers"]==blockers and result["references_scope"]=="A_ONLY","REPORT")
    mark("REPORT")
    target=backups/result["backup_filename"]
    point=result["pair"]
    manifest=pair._verify(target,backups,cabinet,point,key)
    need(manifest["inventory"]==files and sha(target)==result["checksum"],"READBACK")
    mark("READBACK")
    with pair._scratch_directory(prefix=".r28-readback-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(target,scratch)
        q=scratch/"dc-restore-quarantine"
        q.mkdir()
        create_marker(q)
        restored=q/"restored.db"
        restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        recovered=pair._recover_media(scratch/"media.enc",scratch,files)
        need(sha(restored)==manifest["snapshot_sha256"] and offline.inventory(restored,key,check_scope=False)==(schema,rows)
             and offline.references(restored,recovered,key)==(refs,files),"RESTORED")
        with closing(offline._conn(restored,key)) as c:
            check_schema(describe(c))
        mark("RESTORED_EXACT")
        native_refused(restored)
        mark("NATIVE_RESTORED_HOLD")
        probe(restored)
        probe(restored)
        need(sha(restored)==manifest["snapshot_sha256"],"PROBE_IMMUTABLE")
        mark("PRE_DB_HOLD")
    try:
        pair._verify(target,backups,uid(),point,key)
    except ValueError as exc:
        need(str(exc)=="PAIR_MANIFEST_IDENTITY","CABINET_REASON")
    else:
        raise AssertionError("R28_WRONG_CABINET")
    mark("WRONG_CABINET")
    with pair._scratch_directory(prefix=".r28-tamper-",dir=root) as tmp:
        clone=Path(tmp)/"tampered.zip"
        with zipfile.ZipFile(target) as original,zipfile.ZipFile(clone,"x",compression=zipfile.ZIP_STORED) as z:
            for name in sorted(pair.MEMBERS):
                value=original.read(name)
                if name=="database.enc":
                    value=bytes([value[0]^1])+value[1:]
                z.writestr(name,value)
        try:
            pair._verify(clone,Path(tmp),cabinet,point,key)
        except ValueError as exc:
            need(str(exc)=="PAIR_COMPONENT_MISMATCH","TAMPER_REASON")
        else:
            raise AssertionError("R28_TAMPER")
    mark("TAMPER")
    old=archives()
    with pair._scratch_directory(prefix=".r28-drift-",dir=root) as tmp:
        original=Path(tmp)/"original.db"
        shutil.copyfile(source,original)
        try:
            with closing(pair._open_db(source,key)) as c:
                c.execute("CREATE TABLE r28_drift(id INTEGER)")
                c.commit()
            from unittest.mock import patch
            from lab import lot05_j44a3_r3_photos as checker
            seen=[]
            real=checker.check_schema
            def witness(value):
                try:
                    return real(value)
                except Exception:
                    seen.append(True)
                    raise
            with patch.object(checker,"check_schema",side_effect=witness):
                refused()
            need(seen==[True],"SCHEMA_REASON")
        finally:
            shutil.copyfile(original,source)
    mark("SCHEMA_DRIFT")
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"BUSY_SETUP")
    with lease:
        refused()
    mark("BUSY")
    missing=media/"documents/fake.pdf"
    moved=root/"held-media.bin"
    missing.rename(moved)
    try:
        from unittest.mock import patch
        seen=[]
        real=offline.references
        def witness(*args,**kwargs):
            try:
                return real(*args,**kwargs)
            except ValueError as exc:
                if str(exc)=="OFFLINE_MISSING_REFERENCE":
                    seen.append(True)
                raise
        with patch.object(offline,"references",side_effect=witness):
            refused()
        need(seen==[True],"REFERENCE_REASON")
    finally:
        moved.rename(missing)
    mark("MISSING_REFERENCE")
    need(sha(source)==before and offline.inventory(source,key,check_scope=False)==(schema,rows)
         and pair._inventory(media)==files and archives()==old
         and not (data/"cabinet.db").exists() and not (data/"media").exists(),"SOURCE")
    mark("SOURCE_UNCHANGED")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    need(not attempts,"NETWORK")
    mark("NO_NETWORK")
    print("R28_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)

def launch(group):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-" if os.name=="nt" else "dc-j41-r22-r28-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (root/name).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        required=("PINNED_FONT_ASSETS_PASS 12 faces + notice","FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0")
        need(p.returncode==0 and all(x in p.stdout.splitlines() for x in required),"BASELINE")
        for x in required:
            print(x,flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r28_preservation","worker",group],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R28_"+x+"_PASS" for x in MARKS]+["R28_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R28_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R28_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if len(sys.argv)==3 and sys.argv[1]=="worker" and sys.argv[2] in GROUPS:
            worker(sys.argv[2])
        elif len(sys.argv)==2 and sys.argv[1] in GROUPS:
            launch(sys.argv[1])
        else:
            raise AssertionError("R28_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R28_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R28_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R28_[A-Z_]+",str(exc)):
            print("R28_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
