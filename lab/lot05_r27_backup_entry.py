"""R27 actual BackupService entry and daily wrapper, isolated synthetic fixture."""
import os,re,shutil,subprocess,sys,tempfile
from pathlib import Path
from contextlib import closing
from lab.lot05_r22_iam import guard,network_guard,sha,uid
MARKS=("DEFAULT_DB_ONLY","OUTSIDE_GUARD_REFUSED","PAIR_ENTRY","PAIR_READBACK",
       "DAILY_ENTRY","NO_OVERWRITE","RUNTIME_BUSY","WRITER_BUSY","MISSING_MEDIA",
       "STAGE_RESIDUE_REFUSED","WRONG_CABINET","WRONG_KEY","TAMPER_REFUSED",
       "NON_A_REFUSED","SOURCE_UNCHANGED","NO_NETWORK")
def need(ok,label):
    if not ok:
        raise AssertionError("R27_"+label)
def mark(label):
    print("R27_"+label+"_PASS",flush=True)

def worker():
    root=guard()
    need("r22-r27-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database,models
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.services.backup_service import BackupService
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from lab.lot05_j44full_windows_pair import seed
    from sqlcipher3 import dbapi2 as cipher
    import zipfile
    data,source,media=root/"data",root/"fresh-rehearsal.db",root/"rehearsal-media"
    backups=data/"backups"
    flag="DC_R27_PAIR_LAB"
    key=sqlcipher_passphrase()
    seed(media)
    database.engine.dispose()
    with closing(pair._open_db(source,key)) as c:
        c.execute("PRAGMA journal_mode=DELETE").fetchone()
    offline._sidecars(source)
    initial=offline.inventory(source,key)
    files=pair._inventory(media)
    with closing(offline._conn(source,key)) as c:
        cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
    os.environ.pop(flag,None)
    legacy=BackupService.backup_active_database()
    need(legacy["status"]=="SUCCESS" and legacy["backup_scope"]=="DATABASE_ONLY"
         and legacy["database_verified"] and not legacy["media_pair_verified"]
         and not legacy["cabinet_backup_verified"],"DEFAULT")
    database.engine.dispose()
    mark("DEFAULT_DB_ONLY")
    before=sha(source)
    def archives():
        return {p.name:sha(p) for p in backups.glob("pair-*.zip")}
    def refused(expected=None):
        # The actual entry must refuse, without even changing legacy DB archives.
        # Record the native inventory exception only for the specific scope test;
        # preserve the real function and its exception unchanged.
        from unittest.mock import patch
        observed=[]
        original=offline.inventory
        def witness(*args,**kwargs):
            try:
                return original(*args,**kwargs)
            except ValueError as exc:
                if expected is not None and str(exc)==expected:
                    observed.append(expected)
                raise
        old={p.name:sha(p) for p in backups.iterdir() if p.is_file()}
        with patch.object(offline,"inventory",side_effect=witness):
            value=BackupService.backup_active_database()
        need(value["status"]=="FAILED" and value["error_code"]=="R27_PAIR_REFUSED"
            and not value["database_verified"] and not value["media_pair_verified"]
            and not value["cabinet_backup_verified"] and value["backup_filename"] is None
            and {p.name:sha(p) for p in backups.iterdir() if p.is_file()}==old,"FAILED_CLOSED")
        if expected is not None:
            need(observed==[expected],"EXACT_SCOPE_REFUSAL")
    os.environ[flag]="1"
    actual=os.environ["DC_LAB_ROOT"]
    os.environ["DC_LAB_ROOT"]=str(root/"outside")
    try:
        refused()
    finally:
        os.environ["DC_LAB_ROOT"]=actual
    mark("OUTSIDE_GUARD_REFUSED")
    result=BackupService.backup_active_database()
    need(result["status"]=="LAB_PAIR_ENTRY_VERIFIED" and result["backup_scope"]=="LAB_DB_MEDIA_PAIR"
         and result["database_verified"] and result["media_pair_verified"]
         and not result["cabinet_backup_verified"] and not result["apply_permitted"]
         and not result["boot_permitted"],"PAIR")
    mark("PAIR_ENTRY")
    point=result["pair"]
    target=backups/result["backup_filename"]
    manifest=pair._verify(target,backups,cabinet,point,key)
    need(manifest["inventory"]==files and sha(target)==result["checksum"],"READBACK")
    mark("PAIR_READBACK")
    old=archives()
    # Existing scheduler wrapper uses the exact product entry. It must not
    # advertise a production SUCCESS for a synthetic pair.
    need(BackupService.run_daily_backup() is False,"DAILY_FALSE_AUTHORITY")
    new=archives()
    need(len(new)==len(old)+1,"DAILY_CAPTURE")
    mark("DAILY_ENTRY")
    need(all(new.get(k)==v for k,v in old.items()),"NO_OVERWRITE")
    mark("NO_OVERWRITE")
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"BUSY_SETUP")
    with lease:
        refused()
    mark("RUNTIME_BUSY")
    with closing(pair._open_db(source,key)) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            refused()
        finally:
            c.rollback()
    mark("WRITER_BUSY")
    missing=media/"documents/fake.pdf"
    moved=root/"held-media.bin"
    missing.rename(moved)
    try:
        refused()
    finally:
        moved.rename(missing)
    mark("MISSING_MEDIA")
    stage=data/"cabinet.db"
    stage.write_bytes(b"synthetic interruption residue")
    try:
        refused()
        need(stage.read_bytes()==b"synthetic interruption residue","RESIDUE")
    finally:
        stage.unlink()
    mark("STAGE_RESIDUE_REFUSED")
    try:
        pair._verify(target,backups,uid(),point,key)
    except ValueError as exc:
        need(str(exc)=="PAIR_MANIFEST_IDENTITY","CABINET_REASON")
    else:
        raise AssertionError("R27_WRONG_CABINET")
    mark("WRONG_CABINET")
    try:
        pair._verify(target,backups,cabinet,point,uid())
    except (ValueError,cipher.DatabaseError):
        pass
    else:
        raise AssertionError("R27_WRONG_KEY")
    mark("WRONG_KEY")
    with pair._scratch_directory(prefix=".r27-tamper-",dir=root) as tmp:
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
            raise AssertionError("R27_TAMPER")
    mark("TAMPER_REFUSED")
    need(sha(source)==before and offline.inventory(source,key)==initial and pair._inventory(media)==files
         and archives()==new,"SOURCE")
    # The extra B row exists only in this disposable fixture. No whitelist
    # expansion, nor silent fallback to DB-only capture.
    with database.SessionLocal() as db:
        owner=db.query(models.User).one()
        db.add(models.DocumentTemplate(id=uid(),type=models.DocumentType.ORDONNANCE,
            style_key="classic",name="Synthetic",user_id=owner.id,is_system=False,
            is_default=False,body_html="<p>Synthetic</p>",design_config={}))
        db.commit()
    database.engine.dispose()
    # ORM reconnect enables WAL. Reuse the exact offline DELETE-mode fixture
    # preparation from the positive path, rather than counting a sidecar
    # refusal as proof of the populated-table policy.
    with closing(pair._open_db(source,key)) as c:
        need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"MIXED_JOURNAL")
    offline._sidecars(source)
    mixed=offline.inventory(source,key,check_scope=False)
    offline._sidecars(source)
    mixed_hash=sha(source)
    need(len(mixed[1]["document_templates"])==1,"MIXED")
    refused("OFFLINE_UNREVIEWED_POPULATED_TABLE:document_templates")
    mark("NON_A_REFUSED")
    need(sha(source)==mixed_hash and offline.inventory(source,key,check_scope=False)==mixed
         and pair._inventory(media)==files and archives()==new
         and not (data/"cabinet.db").exists() and not (data/"media").exists(),"FINAL_SOURCE")
    mark("SOURCE_UNCHANGED")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    need(not attempts,"NETWORK")
    mark("NO_NETWORK")
    print("R27_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r27-" if os.name=="nt" else "dc-j41-r22-r27-",dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r27_backup_entry","worker"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R27_"+x+"_PASS" for x in MARKS]+["R27_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R27_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R27_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R27_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R27_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R27_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R27_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R27_[A-Z_]+",str(exc)):
            print("R27_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
