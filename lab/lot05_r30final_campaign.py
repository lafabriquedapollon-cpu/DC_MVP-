"""R30 FINAL first consolidated tranche: schema register + real legacy pair.
Existing product capture unchanged; private synthetic staging only.
"""
import io,json,os,re,shutil,subprocess,sys,tempfile
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from lab.lot05_r22_iam import guard,network_guard,sha
from lab.lot05_r29_convergence import seed_extra,native_hold
MARKS=("REGISTER","OPAQUE_SOURCE","MIXED","CONTEXT_TYPES","SOURCE_PLAN","LEGACY_DEFAULT_REFUSED","MISSING_SOURCE",
       "EXTERNAL_ROOT_REFUSED","SOURCE_STAGE","CHANGED_SOURCE_REFUSED","CROSS_TENANT_REFUSED","CONTEXT_ABSENT_REFUSED","CONTEXT_CROSS_TENANT_REFUSED","ARCHIVE_LEGACY_REFUSED",
       "ENTRY","READBACK","LEGACY_PRODUCT_PATH","CORRUPT_RESTORED_REFUSED","HOLD","ENVELOPE_ENTRY","TRANSFER_BOUND","TARGET_EMPTY","WRONG_CODE","WRONG_IDENTITY","INDEPENDENT_READBACK","OPAQUE_INDEPENDENT_READBACK","PRIVATE_MEDIA","PRODUCT_ATTACHMENT","INDEPENDENT_LEGACY_PATH","TARGET_HOLD","OLD_ARCHIVES","SOURCE_UNCHANGED","NO_NETWORK")
def need(ok,label):
    if not ok:
        raise AssertionError("R30FINAL_"+label)
def mark(label):
    print("R30FINAL_"+label+"_PASS",flush=True)
def refused(fn,reason):
    try:
        fn()
    except ValueError as exc:
        need(str(exc)==reason,"REASON")
    else:
        raise AssertionError("R30FINAL_NEGATIVE_ALLOWED")
def worker(runtime=None,backup_callback=None):
    root=guard()
    need("r28-r30-c-final-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline,acte_attachment_storage as storage
    from backend.services.backup_service import BackupService
    capture=backup_callback if backup_callback is not None else BackupService.backup_active_database
    from backend.services.acte_attachment_access import legacy_attachment_path
    from lab.lot05_r24_global import prepare_global
    from lab.lot05_r26_bc import seed_clinical,seed_bc
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from lab.lot05_j44a3_r4_attachments import plan
    from lab.lot05_r30_reference_contract import references
    from lab.lot05_r30final_legacy import mkdir,stage,inventory
    from lab.lot05_r30final_registry import check,opaque_witness,OPAQUE_KEYS,OPAQUE_META
    from PIL import Image
    import fitz
    source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
    key=sqlcipher_passphrase()
    stats=check(source,key)
    need(sum(stats.values())==195,"REGISTER_COUNT")
    mark("REGISTER")
    with (runtime.db_session() if runtime is not None else database.SessionLocal()) as db:
        a,b,_=prepare_global(db)
    database.engine.dispose()
    seed_clinical(media,a)
    seed_bc(source,media,key,a)
    seed_extra(a)
    database.engine.dispose()
    from backend import models
    with (runtime.db_session() if runtime is not None else database.SessionLocal()) as db:
        need(db.query(models.DoctorTriggerHabit).count()==0 and
             db.query(models.PartnerSupplier).count()==0,"OPAQUE_EMPTY")
        for i,owner in enumerate((a,b)):
            db.add(models.DoctorTriggerHabit(
                id=940+i,doctor_id=owner["tenant"],trigger_type="R30_SYNTHETIC",
                context_key=OPAQUE_KEYS[i],action_suggestion="R30_NO_ACTION",
                priority=1,is_active=False))
            db.add(models.PartnerSupplier(
                id=940+i,employer_id=owner["tenant"],supplier_key=OPAQUE_KEYS[i],
                name=OPAQUE_KEYS[i],sync_mode="manual",is_active=False,meta_json=OPAQUE_META[i]))
        db.commit()
    database.engine.dispose()
    offline._sidecars(source)
    with closing(offline._conn(source,key)) as c:
        witness=opaque_witness(c)
        need([row[1] for row in witness[0]]==[a["tenant"],b["tenant"]],"OPAQUE_OWNERS")
    mark("OPAQUE_SOURCE")
    binding=(a["tenant"],a["patient"],901)
    buf=io.BytesIO()
    Image.new("RGB",(48,48),(40,80,120)).save(buf,format="PNG")
    png=buf.getvalue()
    if os.name=="nt":
        mkdir(media/"acte-attachments")
    if runtime is not None:
        with runtime.db_session() as db:
            owner=db.get(models.User,a["tenant"])
            need(owner is not None,"APPEND_OWNER")
            url,new=storage.append_upload(db,owner,901,png)
            need(new==[url],"APPEND_REFERENCE")
            need(storage.read_attachment(binding,url[len(storage.PREFIX):])==(png,"image/png"),"APPEND_READBACK")
        database.engine.dispose()
        print("R33_COMBINED_APPEND_PASS",flush=True)
    else:
        url=storage.stage_attachment(binding,png)
    n1="acte_902_1893456000_fixture.pdf"
    n2="acte_902_1893456000_fixture.png"
    oldroot=root/"legacy-actes-fixture"
    mkdir(oldroot)
    mkdir(oldroot/"actes")
    with fitz.open() as doc:
        doc.new_page().insert_text((72,72),"SYNTHETIC R30 FINAL LEGACY")
        pdf=doc.tobytes()
    for n,content in ((n1,pdf),(n2,png)):
        p=oldroot/"actes"/n
        p.write_bytes(content)
        if os.name!="nt":
            p.chmod(0o600)
    def write(sql,args):
        with closing(pair._open_db(source,key)) as c:
            need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"JOURNAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute(sql,args)
            c.commit()
        offline._sidecars(source)
    write("UPDATE actes SET attachments=? WHERE id=901",(json.dumps([url]),))
    write("UPDATE actes SET attachments=? WHERE id=902",(json.dumps([storage.PREFIX+n1,storage.PREFIX+n2]),))
    # Add three historical context witnesses, one per resource kind, under
    # distinct already-used synthetic pairing rows. Never create live rights.
    with closing(pair._open_db(source,key)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        resources={}
        for kind,table in (("panoramic","panoramic_analyses"),("document","document_archives"),("appointment","appointments")):
            rid,=c.execute("SELECT id FROM "+table+" WHERE patient_id=?",(a["patient"],)).fetchone()
            resources[kind]=rid
        original_pair,=c.execute("SELECT pairing_id FROM mobile_bridge_contexts WHERE employer_id=?",(a["tenant"],)).fetchone()
        for i,(kind,rid) in enumerate(resources.items(),930):
            c.execute("""INSERT INTO zka_pairing_tokens
                (id,token,employer_id,user_id,public_id,master_key,role,expires_at,used_at,created_at)
                SELECT ?,?,employer_id,user_id,?,master_key,role,expires_at,created_at,created_at
                FROM zka_pairing_tokens WHERE id=?""",(i,str(uuid4()),uuid4().hex[:16],original_pair))
            need(c.execute("""INSERT INTO mobile_bridge_contexts
                (id,context_key,pairing_id,employer_id,target_user_id,device_id,resource_type,resource_id,created_at)
                SELECT ?,?,?,employer_id,target_user_id,device_id,?,?,created_at
                FROM mobile_bridge_contexts WHERE employer_id=? AND resource_type='patient'""",
                (i,str(uuid4()),i,kind,rid,a["tenant"])).rowcount==1,"CONTEXT_INSERT")
        c.commit()
    offline._sidecars(source)
    if os.environ.get("DC_R33_BASE_ARCHIVE_LAB")=="1":
        from backend.services import backup_base_archive_lab as historical
        with closing(offline._conn(source,key)) as conn:
            doc_id,old_path,size,digest=conn.execute(
                "SELECT id,file_path,file_size,file_hash FROM document_archives WHERE patient_id=?",(a["patient"],)).fetchone()
        need(old_path=="static/documents/fake.pdf","BASE_FIXTURE")
        original_path=media/"documents"/"fake.pdf"
        payload=historical.verified(original_path,size,digest,root)
        base=root/"legacy-base-fixture"
        mkdir(base)
        mkdir(base/"legacy-archives")
        relative="legacy-archives/fake.pdf"
        old_file=base/relative
        with old_file.open("xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if os.name!="nt":
            old_file.chmod(0o600)
        write("UPDATE document_archives SET file_path=? WHERE id=?",(relative,doc_id))
        staged=historical.stage(media,relative,size,digest)
        need(staged=="legacy-base-v1/legacy-archives/fake.pdf","BASE_MAP")
        # Only the known synthetic canonical fixture is removed, so restoration
        # cannot accidentally succeed by falling back to the old path.
        original_path.unlink()
        with closing(offline._conn(source,key)) as conn:
            expected=historical.validate_source(conn,media)
            need(expected=={staged:[size,digest]},"BASE_SOURCE")
            for bad in ("legacy-archives/../fake.pdf","legacy-archives//fake.pdf","legacy-archives/a/b.pdf","/legacy-archives/fake.pdf"):
                try:
                    historical.mapped(bad)
                except ValueError:
                    pass
                else:
                    raise AssertionError("R33_BASE_PATH_ALLOWED")
            old_file.write_bytes(bytes([payload[0]^1])+payload[1:])
            try:
                refused(lambda:historical.validate_source(conn,media),"R33_BASE_ARCHIVE_HASH")
            finally:
                old_file.write_bytes(payload)
            held=base/"held.pdf"
            old_file.rename(held)
            try:
                try:
                    historical.validate_source(conn,media)
                except FileNotFoundError:
                    pass
                else:
                    raise AssertionError("R33_BASE_MISSING_ALLOWED")
            finally:
                held.rename(old_file)
            need(historical.validate_source(conn,media)==expected,"BASE_RESET")
        print("R33_BASE_SOURCE_STAGE_PASS",flush=True)
    os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1",DC_R30B_DOCUMENT_CONTEXT_LAB="1")
    schema,rows=offline.inventory(source,key,check_scope=False)
    populated={n for n,v in rows.items() if v}
    need(len(rows)==130 and len(populated)==53 and {"doctor_trigger_habits","partner_suppliers"}<=populated,"MIXED")
    mark("MIXED")
    with closing(offline._conn(source,key)) as c:
        from lab.lot05_r30_reference_contract import document_context
        need(document_context(c)["d.context_resources"]==5,"CONTEXT_COUNT")
        actual=dict(c.execute("SELECT resource_type,resource_id FROM mobile_bridge_contexts WHERE employer_id=?",(a["tenant"],)))
        need(actual=={"patient":a["patient"],**resources},"CONTEXT_EXACT")
    mark("CONTEXT_TYPES")
    with closing(offline._conn(source,key)) as c:
        bindings={n:v for n,v in plan(c).items() if not storage.CANON.fullmatch(n)}
        cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
    need(bindings=={n:(a["tenant"],a["patient"],902) for n in (n1,n2)},"BINDINGS")
    original=sha(source)
    originals=inventory(root,media,oldroot,bindings)
    mark("SOURCE_PLAN")
    refused(lambda:references(source,media,key),"R30_LEGACY_UNCAPTURED")
    from backend.services import backup_entry_pair_lab as entry
    entry._guard()
    fail=capture()
    need(fail["status"]=="FAILED" and fail["backup_filename"] is None and not fail["cabinet_backup_verified"],"DEFAULT")
    mark("LEGACY_DEFAULT_REFUSED")
    held=root/"held-legacy.pdf"
    (oldroot/"actes"/n1).rename(held)
    try:
        refused(lambda:inventory(root,media,oldroot,bindings),"R30FINAL_FILE_SET")
    finally:
        held.rename(oldroot/"actes"/n1)
    mark("MISSING_SOURCE")
    refused(lambda:inventory(root,media,root/"data",bindings),"R30FINAL_LEGACY_ROOT")
    mark("EXTERNAL_ROOT_REFUSED")
    staged=stage(root,media,bindings)
    need(staged==originals,"STAGE")
    mark("SOURCE_STAGE")
    os.environ["DC_R30FINAL_LEGACY_LAB"]="1"
    refs,files=references(source,media,key)
    need(refs["d.context_resources"]==5 and refs["bc.legacy_attachments"]==2 and refs["bc.canonical_attachments"]==1 and
         all(files[n]==v for n,v in originals.items()),"SOURCE_REFS")
    changed=oldroot/"actes"/n1
    changed.write_bytes(pdf+b"x")
    try:
        need(inventory(root,media,oldroot,bindings)!=originals,"CHANGED_ORACLE")
    finally:
        changed.write_bytes(pdf)
    need(inventory(root,media,oldroot,bindings)==originals,"SOURCE_RESET")
    mark("CHANGED_SOURCE_REFUSED")
    with pair._scratch_directory(prefix=".r30final-negative-",dir=root) as tmp:
        saved=Path(tmp)/"source.db"
        shutil.copyfile(source,saved)
        try:
            write("UPDATE actes SET praticien_id=? WHERE id=902",(b["tenant"],))
            refused(lambda:references(source,media,key),"A3_LEGACY_PRACTITIONER_TENANT")
        finally:
            shutil.copyfile(saved,source)
        need(sha(source)==original,"SOURCE_RESET_DB")
        mark("CROSS_TENANT_REFUSED")
        for i in (930,931,932):
            try:
                write("UPDATE mobile_bridge_contexts SET resource_id=? WHERE id=?",(999999999,i))
                refused(lambda:references(source,media,key),"A3_RESOURCE_MISSING")
            finally:
                shutil.copyfile(saved,source)
        mark("CONTEXT_ABSENT_REFUSED")
        for kind,rid in resources.items():
            try:
                write("UPDATE mobile_bridge_contexts SET resource_type=?,resource_id=? WHERE employer_id=?",
                      (kind,rid,b["tenant"]))
                refused(lambda:references(source,media,key),
                        "R30_CONTEXT_APPOINTMENT_TENANT" if kind=="appointment" else "A3_PATIENT_TENANT")
            finally:
                shutil.copyfile(saved,source)
        mark("CONTEXT_CROSS_TENANT_REFUSED")
        for historical in ("static/legacy-documents/fixture.pdf",str(root/"historical-fixture.pdf")):
            try:
                write("UPDATE document_archives SET file_path=?",(historical,))
                refused(lambda:references(source,media,key),"OFFLINE_LEGACY_REFERENCE")
                result=capture()
                need(result["status"]=="FAILED" and result["backup_filename"] is None and not result["cabinet_backup_verified"],"ARCHIVE_FAIL_CLOSED")
            finally:
                shutil.copyfile(saved,source)
        mark("ARCHIVE_LEGACY_REFUSED")
    need(sha(source)==original,"SOURCE_RESET_DB")
    entry._guard()
    result=capture()
    blockers=sorted(populated-offline.REVIEWED)
    need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["blockers"]==blockers and
         all(result.get(n) is False for n in ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"ENTRY")
    target=data/"backups"/result["backup_filename"]
    manifest=pair._verify(target,data/"backups",cabinet,result["pair"],key)
    need(manifest["inventory"]==files and sha(target)==result["checksum"],"MANIFEST")
    mark("ENTRY")
    with pair._scratch_directory(prefix=".r30final-readback-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(target,scratch)
        q=scratch/"dc-restore-quarantine"
        q.mkdir()
        create_marker(q)
        restored=q/"restored.db"
        restored.write_bytes(BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        recovered=pair._recover_media(scratch/"media.enc",scratch,files)
        need(sha(restored)==manifest["snapshot_sha256"] and offline.inventory(restored,key,check_scope=False)==(schema,rows)
             and references(restored,recovered,key)==(refs,files),"READBACK")
        with closing(offline._conn(restored,key)) as c:
            need(opaque_witness(c)==witness,"OPAQUE_LOCAL_READBACK")
        mark("READBACK")
        for n,content in ((n1,pdf),(n2,png)):
            need(legacy_attachment_path(str(recovered/"legacy-actes-v1"),n).read_bytes()==content,"LEGACY_READ")
        mark("LEGACY_PRODUCT_PATH")
        p=recovered/"legacy-actes-v1"/"actes"/n1
        p.write_bytes(pdf+b"x")
        try:
            # Old format has no row hash: the authenticated archive inventory
            # is the independent oracle. No claim of detecting preexisting corruption.
            actual=references(restored,recovered,key)
            need(actual!=(refs,files) and pair._inventory(recovered)!=manifest["inventory"],"CORRUPTION_ORACLE")
        finally:
            p.write_bytes(pdf)
        need(references(restored,recovered,key)==(refs,files),"RESTORED_RESET")
        mark("CORRUPT_RESTORED_REFUSED")
        native_hold(source,key,blockers[0])
        native_hold(restored,key,blockers[0])
        probe(restored)
        mark("HOLD")
    from lab.lot05_r30final_recovery import convergence
    old={p.name:sha(p) for p in (data/"backups").iterdir() if p.is_file()}
    convergence(root,source,media,key,cabinet,blockers,schema,rows,refs,files,binding,url[len(storage.PREFIX):],png,old,originals,backup_callback=backup_callback)
    need(sha(source)==original and offline.inventory(source,key,check_scope=False)==(schema,rows)
         and references(source,media,key)==(refs,files) and inventory(root,media,oldroot,bindings)==originals,"UNCHANGED")
    mark("SOURCE_UNCHANGED")
    need(not attempts,"NETWORK")
    mark("NO_NETWORK")
    print("R30FINAL_COMPLETE_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-final-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for n in ("data","rehearsal-media","runtime","home"):
                (root/n).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        required=("PINNED_FONT_ASSETS_PASS 12 faces + notice","FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0")
        need(p.returncode==0 and all(x in p.stdout.splitlines() for x in required),"BASELINE")
        for x in required:
            print(x,flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r30final_campaign","worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R30FINAL_"+x+"_PASS" for x in MARKS]+["R30FINAL_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R30FINAL_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON [A-Z_0-9]+)",x):
                print(x,file=sys.stderr,flush=True)
        need(p.returncode==0 and observed==expected,"MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R30FINAL_CLEANUP_PASS",flush=True)
if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R30FINAL_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R30FINAL_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R30FINAL_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,(AssertionError,ValueError)) and re.fullmatch(r"(?:R30FINAL|R30|A3)_[A-Z_0-9]+",str(exc)):
            print("R30FINAL_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
