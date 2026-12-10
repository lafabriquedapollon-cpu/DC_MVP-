"""R25 read-only admission preflight, synthetic CI only.

Enumerate every populated blocker, without extending REVIEWED. The
report is not an admission receipt, an Apply decision or boot authority.
A successful A-only scope check remains a bounded LAB result.
"""
import hashlib,json,os,re,shutil,subprocess,sys,tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from lab.lot05_r22_iam import guard,network_guard,sha,mkdir,uid
from lab.lot05_j44full_families import FAMILIES,EXPECTED_COUNTS

MARKS=("REGISTRY","A_POPULATED","A_SCOPE_ONLY","MIXED_POPULATED","ALL_BLOCKERS",
       "NATIVE_GATE_REFUSED","PAIR_READBACK","RESTORED_REPORT_EXACT","PRE_DB_HOLD",
       "POST_REVOCATION_HOLD","SCHEMA_DRIFT_DENIED","MISSING_MEDIA_DENIED",
       "SOURCE_UNCHANGED","NO_NETWORK")

def need(ok,label):
    if not ok:
        raise AssertionError("R25_"+label)

def mark(label):
    print("R25_"+label+"_PASS",flush=True)

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()

def report(path,media,key,baseline):
    from backend.services import offline_backup_runtime_lab as offline
    root=guard()
    need("r22-r24-r25-" in root.name,"ROOT")
    need(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1
         and root in path.resolve(strict=True).parents and media.is_dir()
         and not media.is_symlink() and root in media.resolve(strict=True).parents,"PATH")
    offline._sidecars(path)
    before=sha(path)
    schema,rows=offline.inventory(path,key,check_scope=False)
    families={name:family for family,names in FAMILIES.items() for name in names}
    need(len(families)==sum(len(x) for x in FAMILIES.values())==130
         and set(FAMILIES["A"])==offline.REVIEWED,"REGISTRY")
    if schema!=baseline or set(rows)!=set(families):
        raise ValueError("R25_SCHEMA_DRIFT")
    for family,names in FAMILIES.items():
        need((len(names),sum(len(schema["table:"+n][2]) for n in names))==EXPECTED_COUNTS[family],"COLUMNS")
    refs,files=offline.references(path,media,key)
    labels={"A":"REVIEWED_SCOPE_ONLY","B":"CANDIDATE_ONLY","C":"CANDIDATE_ONLY",
            "D":"IAM_QUARANTINE","E":"EVIDENCE_ONLY","F":"EVIDENCE_ONLY"}
    tables={name:{"family":families[name],"count":len(rows[name]),
                  "policy":labels[families[name]]} for name in sorted(rows)}
    blockers=[name for name in sorted(rows) if rows[name] and families[name]!="A"]
    offline._sidecars(path)
    need(sha(path)==before,"READ_ONLY")
    return {"status":"HOLD_NON_A" if blockers else "A_SCOPE_ONLY",
            "tables":tables,"blockers":blockers,"db_sha256":before,
            "inventory_sha256":digest([schema,rows]),"media_sha256":digest(files),
            "apply":False,"boot":False,"identity_activation":False,
            "cabinet_backup_verified":False}

def no_authority(value):
    need(all(value[k] is False for k in ("apply","boot","identity_activation","cabinet_backup_verified")),"NO_AUTHORITY")

def native_refused(path,key,blockers):
    from backend.services import offline_backup_runtime_lab as offline
    try:
        offline.inventory(path,key)
    except ValueError as exc:
        need(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:"+blockers[0],"NATIVE_REASON")
    else:
        raise AssertionError("R25_NATIVE_ALLOWED")

def worker():
    from backend.services import offline_backup_runtime_lab as offline,backup_pair_lab as pair
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from lab.lot05_r24_global import prepare_global,STAGES,apply_stage,TABLES
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    root=guard()
    need("r22-r24-r25-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database,models
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    key=sqlcipher_passphrase()
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease:
        baseline,empty=offline.inventory(source,key)
        with closing(offline._conn(source,key)) as c:
            check_schema(describe(c))
        need(set(empty)=={t for names in FAMILIES.values() for t in names}
             and set(FAMILIES["A"])==offline.REVIEWED,"BASELINE")
        mark("REGISTRY")
        if os.name=="nt":
            from lab.lot05_j44full_windows_pair import seed
            seed(media)
        else:
            from lab.lot05_j44a_runtime import seed
            seed()
        database.engine.dispose()
        a_only=report(source,media,key,baseline)
        need({t for t,v in a_only["tables"].items() if v["count"]}==offline.REVIEWED,"A_FIXTURE")
        mark("A_POPULATED")
        need(a_only["status"]=="A_SCOPE_ONLY" and not a_only["blockers"],"A_SCOPE")
        no_authority(a_only)
        offline.inventory(source,key)
        mark("A_SCOPE_ONLY")
        # Reuse the proven integrated IAM fixture. Populate three other
        # families with the existing representative ORM fixtures, not C.
        with database.SessionLocal() as db:
            a,b,_tokens=prepare_global(db)
            db.add(models.DocumentTemplate(id=uid(),type=models.DocumentType.ORDONNANCE,
                style_key="classic",name="Synthetic",user_id=a["tenant"],is_system=False,
                is_default=False,body_html="<p>Synthetic</p>",design_config={}))
            db.add(models.DoctorPrescriptionPreference(doctor_id=a["tenant"],act_code="SYNTHETIC",
                drugs_json={"items":[]}))
            db.add(models.Appointment(patient_id=a["patient"],employer_id=a["tenant"],
                datetime_start=datetime(2030,1,1,12)))
            db.commit()
        database.engine.dispose()
        offline._sidecars(source)
        initial=offline.inventory(source,key,check_scope=False)
        source_hash=sha(source)
        source_media=pair._inventory(media)
        expected=sorted(FAMILIES["D"]+["document_templates","doctor_prescription_preferences","appointments"])
        need(all(initial[1][t] for t in expected),"MIXED_FIXTURE")
        mark("MIXED_POPULATED")
        before=report(source,media,key,baseline)
        need(before["status"]=="HOLD_NON_A" and before["blockers"]==expected
             and len(before["tables"])==130 and len(expected)==26,"BLOCKERS")
        no_authority(before)
        mark("ALL_BLOCKERS")
        native_refused(source,key,expected)
        mark("NATIVE_GATE_REFUSED")
        data=root/"data"
        stage=data/"cabinet.db"
        backups=data/"backups"
        shutil.copyfile(source,stage)
        shutil.copytree(media,data/"media")
        mkdir(backups)
        args={"cabinet_id":uid(),"pair_id":uid(),"passphrase":key}
        built=pair.build_pair(root,**args)
        archive=backups/("pair-"+args["pair_id"]+".zip")
        manifest=pair.verify_pair(root,**args)
        ah=sha(archive)
        need(built["sha256"]==ah and not built["cabinet_backup_verified"]
             and manifest["inventory"]==source_media,"PAIR")
        mark("PAIR_READBACK")
        with pair._scratch_directory(prefix=".r25-admission-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(archive,scratch)
            q=scratch/"dc-restore-quarantine"
            mkdir(q)
            create_marker(q)
            target=q/"restored.db"
            target.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            # SQLCipher export creates a fresh encrypted snapshot, not a
            # byte-for-byte copy of the source. Bind its physical identity
            # to the authenticated pair manifest and compare logical state
            # against the original independently.
            need(sha(target)==manifest["snapshot_sha256"],"RESTORED_SNAPSHOT_HASH")
            need(offline.inventory(target,key,check_scope=False)==initial,"RESTORED_INVENTORY")
            need(pair._inventory(recovered)==source_media,"RESTORED_MEDIA")
            restored=report(target,recovered,key,baseline)
            need(before["db_sha256"]==source_hash and sha(source)==source_hash,"RESTORED_SOURCE_HASH")
            need(restored["db_sha256"]==manifest["snapshot_sha256"],"RESTORED_REPORT_HASH")
            need(restored=={**before,"db_sha256":manifest["snapshot_sha256"]},"RESTORED_REPORT")
            no_authority(restored)
            native_refused(target,key,expected)
            mark("RESTORED_REPORT_EXACT")
            probe(target)
            mark("PRE_DB_HOLD")
            with closing(pair._open_db(target,key)) as c:
                c.execute("PRAGMA foreign_keys=ON")
                c.execute("PRAGMA journal_mode=DELETE")
                c.execute("BEGIN IMMEDIATE")
                now=datetime.utcnow().isoformat(" ")
                for step in STAGES:
                    apply_stage(c,step,a["tenant"],now)
                c.commit()
            post=report(target,recovered,key,baseline)
            need(post["status"]=="HOLD_NON_A" and post["blockers"]==expected
                 and post["tables"]==before["tables"] and post["inventory_sha256"]!=before["inventory_sha256"],"POST_SCOPE")
            _,after_rows=offline.inventory(target,key,check_scope=False)
            need({t for t in after_rows if after_rows[t]!=initial[1][t]}==TABLES,"POST_DELTA")
            no_authority(post)
            native_refused(target,key,expected)
            probe(target)
            mark("POST_REVOCATION_HOLD")
            drift=q/"drift.db"
            shutil.copyfile(target,drift)
            with closing(pair._open_db(drift,key)) as c:
                c.execute("CREATE TABLE r25_unknown_empty(id INTEGER PRIMARY KEY)")
                c.commit()
            dh=sha(drift)
            try:
                report(drift,recovered,key,baseline)
            except ValueError as exc:
                need(str(exc)=="R25_SCHEMA_DRIFT","DRIFT_REASON")
            else:
                raise AssertionError("R25_DRIFT_ACCEPTED")
            need(sha(drift)==dh,"DRIFT_CHANGED")
            mark("SCHEMA_DRIFT_DENIED")
            missing=q/"missing-media"
            mkdir(missing)
            th=sha(target)
            try:
                report(target,missing,key,baseline)
            except ValueError as exc:
                need(str(exc)=="OFFLINE_MISSING_REFERENCE","MEDIA_REASON")
            else:
                raise AssertionError("R25_MISSING_MEDIA_ACCEPTED")
            need(sha(target)==th,"MEDIA_DB_CHANGED")
            mark("MISSING_MEDIA_DENIED")
        need(sha(source)==source_hash and sha(stage)==source_hash and sha(archive)==ah
             and offline.inventory(source,key,check_scope=False)==initial
             and pair._inventory(media)==source_media,"SOURCE")
        mark("SOURCE_UNCHANGED")
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        need(not attempts,"NETWORK")
        mark("NO_NETWORK")
    print("R25_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r24-r25-" if os.name=="nt" else "dc-j41-r22-r24-r25-",dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r25_admission","worker"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R25_"+x+"_PASS" for x in MARKS]+["R25_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R25_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R25_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R25_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R25_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R25_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R25_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R25_[A-Z_]+",str(exc)):
            print("R25_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
