"""R30-A: executable bounded B/C reference test on mixed-family SQLCipher fixture."""
import io,json,os,re,shutil,subprocess,sys,tempfile
from pathlib import Path
from contextlib import closing
from lab.lot05_r22_iam import guard,network_guard,sha
from lab.lot05_r29_convergence import seed_extra,native_hold
from lab.lot05_r30_reference_contract import references
MARKS=("MIXED","CANONICAL_SOURCE","BC_SOURCE","ENTRY","READBACK","NATIVE_HOLD",
       "MISSING_ATTACHMENT","CORRUPT_ATTACHMENT","LEGACY_REFUSED","CROSS_PATIENT",
       "UNKNOWN_SHARE","SOURCE_UNCHANGED","NO_NETWORK")
def need(ok,label):
    if not ok:
        raise AssertionError("R30_"+label)
def mark(label):
    print("R30_"+label+"_PASS",flush=True)

B_MARKS=("DOCUMENT_CONTEXT_SOURCE","TEMPLATE_EXTERNAL","TEMPLATE_DESIGN","DOCUMENT_JSON_UNKNOWN","CONTEXT_CROSS_TENANT","CONTEXT_UNKNOWN")

C_MARKS=("ENVELOPE_ENTRY","TRANSFER_BOUND","TARGET_EMPTY","WRONG_CODE","WRONG_IDENTITY","INDEPENDENT_READBACK","PRIVATE_MEDIA","PRODUCT_ATTACHMENT","TARGET_HOLD","OLD_ARCHIVES","INDEPENDENT_SOURCE_UNCHANGED")

def worker(documents=False,independent=False):
    root=guard()
    need("r28-r30-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline,acte_attachment_storage as storage
    from backend.services.backup_service import BackupService
    from lab.lot05_r24_global import prepare_global
    from lab.lot05_r26_bc import seed_clinical,seed_bc
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from PIL import Image
    source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
    key=sqlcipher_passphrase()
    with database.SessionLocal() as db:
        a,b,_=prepare_global(db)
    database.engine.dispose()
    seed_clinical(media,a)
    seed_bc(source,media,key,a)
    seed_extra(a)
    database.engine.dispose()
    binding=(a["tenant"],a["patient"],901)
    out=io.BytesIO()
    Image.new("RGB",(48,48),(40,80,120)).save(out,format="PNG")
    plain=out.getvalue()
    if os.name=="nt":
        # Python 3.12's special mkdir(0700) DACL differs from the LAB's
        # single-SID inheritance contract. Prepare only the disposable
        # fixture directory via the existing private-child helper.
        from backend.services.windows_pair_acl_lab import mkdir_private_child,assert_private_tree
        mkdir_private_child(media,"acte-attachments")
        assert_private_tree(root)
    url=storage.stage_attachment(binding,plain)
    if os.name=="nt":
        assert_private_tree(root)
    name=url[len(storage.PREFIX):]
    need(storage.read_attachment(binding,name)[0]==plain,"PRODUCT_READER")
    path,_=storage._location(binding,name)
    def write(sql,args):
        with closing(pair._open_db(source,key)) as c:
            need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"JOURNAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute(sql,args)
            c.commit()
        offline._sidecars(source)
    write("UPDATE actes SET attachments=? WHERE id=901",(json.dumps([url]),))
    os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1")
    if documents:
        os.environ["DC_R30B_DOCUMENT_CONTEXT_LAB"]="1"
    schema,rows=offline.inventory(source,key,check_scope=False)
    populated={n for n,v in rows.items() if v}
    need(len(rows)==130 and len(populated)==51 and all(populated.intersection(v) for v in FAMILIES.values()),"MIXED")
    mark("MIXED")
    mark("CANONICAL_SOURCE")
    refs,files=references(source,media,key)
    need(refs["bc.canonical_attachments"]==1 and refs["bc.trash"]==1 and refs["bc.ortho_evidence"]==1
         and refs["bc.consent_requests"]==2 and refs["bc.consent_evidence"]==1
         and refs["bc.photo_assembled"]==1 and refs["bc.photo_received"]==1 and refs["bc.shares"]==1,"BC_SOURCE")
    mark("BC_SOURCE")
    if documents:
        need(refs["b.templates"]==1 and refs["b.document_json"]==1 and refs["d.context_resources"]==2,"DOCUMENT_CONTEXT_SOURCE")
        mark("DOCUMENT_CONTEXT_SOURCE")
    original=sha(source)
    with closing(offline._conn(source,key)) as c:
        cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
    blockers=sorted(populated-offline.REVIEWED)
    from backend.services import backup_entry_pair_lab as entry
    # Surface guard failures as bounded diagnostics before capture masks them.
    try:
        entry._guard()
    except (ValueError,RuntimeError) as exc:
        if re.fullmatch(r"(?:WINPAIR|R27|OFFLINE)_[A-Z_]+",str(exc)):
            print("R30_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        raise
    result=BackupService.backup_active_database()
    need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["references_scope"]==("A_PLUS_BC_DOCUMENT_CONTEXT_BOUNDED" if documents else "A_PLUS_BC_BOUNDED")
         and result["blockers"]==blockers and all(result.get(n) is False for n in
         ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"ENTRY")
    mark("ENTRY")
    backups=data/"backups"
    target=backups/result["backup_filename"]
    manifest=pair._verify(target,backups,cabinet,result["pair"],key)
    need(sha(target)==result["checksum"] and manifest["inventory"]==files,"ARCHIVE")
    with pair._scratch_directory(prefix=".r30-readback-",dir=root) as tmp:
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
        mark("READBACK")
        native_hold(source,key,blockers[0])
        native_hold(restored,key,blockers[0])
        probe(restored)
        need(sha(restored)==manifest["snapshot_sha256"],"HOLD")
        mark("NATIVE_HOLD")
    def archives():
        return {p.name:sha(p) for p in backups.iterdir() if p.is_file()}
    old=archives()
    def refused(reason):
        try:
            references(source,media,key)
        except ValueError as e:
            need(str(e)==reason,"NEGATIVE_REASON")
        else:
            raise AssertionError("R30_REFERENCE_ACCEPTED")
        value=BackupService.backup_active_database()
        need(value["status"]=="FAILED" and value["backup_filename"] is None
             and not value["database_verified"] and not value["media_pair_verified"]
             and not value["cabinet_backup_verified"] and archives()==old,"NEGATIVE_ENTRY")
    moved=root/"held-r30-attachment"
    path.rename(moved)
    try:
        refused("R30_ATTACHMENT_MISSING")
    finally:
        moved.rename(path)
    mark("MISSING_ATTACHMENT")
    raw=path.read_bytes()
    path.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
    try:
        refused("R30_ATTACHMENT_AUTH")
    finally:
        path.write_bytes(raw)
    mark("CORRUPT_ATTACHMENT")
    with pair._scratch_directory(prefix=".r30-negative-",dir=root) as tmp:
        saved=Path(tmp)/"original.db"
        shutil.copyfile(source,saved)
        def db_case(label,sql,args,reason):
            try:
                write(sql,args)
                refused(reason)
            finally:
                shutil.copyfile(saved,source)
            mark(label)
        db_case("LEGACY_REFUSED","UPDATE actes SET attachments=? WHERE id=901",
                (json.dumps([storage.PREFIX+"acte_901_1893456000_fixture.pdf"]),),"R30_LEGACY_UNCAPTURED")
        db_case("CROSS_PATIENT","UPDATE imaging_trash_records SET patient_id=? WHERE id=901",
                (b["patient"],),"A3_RESOURCE_PATIENT")
        db_case("UNKNOWN_SHARE","UPDATE patient_companion_share_grants SET resource_id=? WHERE id=901",
                (999999,),"A3_CONSENT_SHARE_BINDING")
        if documents:
            db_case("TEMPLATE_EXTERNAL","UPDATE document_templates SET body_html=?",("<img src='file:///fixture'>",),"HTML_UNQUALIFIED")
            db_case("TEMPLATE_DESIGN","UPDATE document_templates SET design_config=?",("{}",),"DESIGN_UNQUALIFIED")
            db_case("DOCUMENT_JSON_UNKNOWN","UPDATE document_archives SET clinical_data=json_set(clinical_data, '$.unreviewed_locator', 'synthetic')",(),"R30_DOCUMENT_JSON_UNQUALIFIED")
            db_case("CONTEXT_CROSS_TENANT","UPDATE mobile_bridge_contexts SET resource_id=? WHERE employer_id=?",(b["patient"],a["tenant"]),"A3_PATIENT_TENANT")
            db_case("CONTEXT_UNKNOWN","UPDATE mobile_bridge_contexts SET resource_type=? WHERE employer_id=?",("unknown",a["tenant"]),"R30_CONTEXT_RESOURCE_KIND")
    need(sha(source)==original and offline.inventory(source,key,check_scope=False)==(schema,rows)
         and references(source,media,key)==(refs,files) and archives()==old,"SOURCE")
    mark("SOURCE_UNCHANGED")
    if independent:
        from lab.lot05_r30c_recovery import convergence
        convergence(root,source,media,key,cabinet,blockers,schema,rows,refs,files,binding,name,plain,old)
        need(sha(source)==original and offline.inventory(source,key,check_scope=False)==(schema,rows)
             and references(source,media,key)==(refs,files),"INDEPENDENT_SOURCE_UNCHANGED")
        mark("INDEPENDENT_SOURCE_UNCHANGED")
    need(not attempts,"NETWORK")
    mark("NO_NETWORK")
    print("R30_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)

def launch(documents=False,independent=False):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    prefix="dc-j41-win-r22-r28-r30-" if os.name=="nt" else "dc-j41-r22-r28-r30-"
    root=Path(tempfile.mkdtemp(prefix=prefix+("c-" if independent else ""),dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r30_references","worker"]+(["independent"] if independent else ["documents"] if documents else []),env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        marks=list(MARKS)
        if documents:
            marks.insert(marks.index("BC_SOURCE")+1,B_MARKS[0])
            at=marks.index("SOURCE_UNCHANGED")
            marks[at:at]=B_MARKS[1:]
        if independent:
            at=marks.index("NO_NETWORK")
            marks[at:at]=C_MARKS
        expected=["R30_"+x+"_PASS" for x in marks]+["R30_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28|29|30)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R30_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R30_CLEANUP_PASS",flush=True)



if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif sys.argv[1:]==["worker","independent"]:
            worker(True,True)
        elif sys.argv[1:]==["independent"]:
            launch(True,True)
        elif sys.argv[1:]==["worker","documents"]:
            worker(True)
        elif sys.argv[1:]==["documents"]:
            launch(True)
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R30_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R30_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R30_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R30_[A-Z_]+",str(exc)):
            print("R30_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
