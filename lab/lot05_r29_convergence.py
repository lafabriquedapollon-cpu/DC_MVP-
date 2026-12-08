"""R29: mixed-family capture, independently sealed transfer, recovery and crash.
Synthetic CI only. The real entry is exercised; no cabinet release or activation.
"""
import json,os,re,secrets,shutil,subprocess,sys,tempfile
from contextlib import closing
from datetime import datetime,timedelta
from pathlib import Path
from lab.lot05_r22_iam import guard,network_guard,sha,uid
from lab.lot05_j44full_windows_envelope import environment,digest
MARKS=("MIXED_FAMILIES","NATIVE_SOURCE_HOLD","ENTRY","ENVELOPE_BOUND","PRIVATE_TRANSFER",
       "TARGET_EMPTY","WRONG_CODE","WRONG_IDENTITY","INDEPENDENT_READBACK","TARGET_HOLD",
       "CRASH_PREPUBLICATION","RESIDUE_REFUSED","OLD_ARCHIVES_UNCHANGED",
       "SOURCE_UNCHANGED","NO_NETWORK")
TARGET_MARKS=("TARGET_EMPTY","WRONG_CODE","WRONG_IDENTITY","INDEPENDENT_READBACK","TARGET_HOLD")

def need(ok,label):
    if not ok:
        raise AssertionError("R29_"+label)
def mark(label):
    print("R29_"+label+"_PASS",flush=True)

def new_root(prefix):
    root=Path(tempfile.mkdtemp(prefix=prefix,dir=os.environ["RUNNER_TEMP"])).resolve(strict=True)
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import protect_new_root
        protect_new_root(root)
    else:
        root.chmod(0o700)
    return root

def transfer_root():
    return new_root("dc-j41-win-transfer-" if os.name=="nt" else "dc-j43b-")

def native_hold(path,key,blocker):
    from backend.services import offline_backup_runtime_lab as offline
    try:
        offline.inventory(path,key)
    except ValueError as exc:
        need(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:"+blocker,"NATIVE_REASON")
    else:
        raise AssertionError("R29_NATIVE_ALLOWED")

def seed_extra(a):
    from backend import database,models
    now=datetime.utcnow()
    past=now-timedelta(days=1)
    t,p=a["tenant"],a["patient"]
    tag="R29 SYNTHETIC"
    with database.SessionLocal() as db:
        def insert(table,**v):
            db.execute(models.Base.metadata.tables[table].insert().values(**v))
        insert("appointments",patient_id=p,employer_id=t,datetime_start=now)
        insert("actes",id=902,patient_id=p,praticien_id=t,type_acte=models.ActeType.PROTHESE,libelle=tag,montant=52,
               date_debut=past,statut_paiement=models.PaiementStatut.PAYE,is_accounted=True,is_collected=True)
        insert("installment_plans",id=902,patient_id=p,acte_id=902,title=tag,total_amount=52,created_at=past,updated_at=now)
        insert("installments",id=902,plan_id=902,label=tag,amount=52,due_date=now,paid_date=now,status="PAYE")
        insert("payments",id=902,patient_id=p,acte_id=902,installment_id=902,amount=52,payment_method=models.PaymentMethod.ESPECES,payment_date=now)
        insert("audit_logs",id=902,user_id=t,employer_id=t,action="ACCESS_DENIED",resource_type="Synthetic",resource_id=tag,severity="INFO",timestamp=now)
        session,action=uid(),uid()
        insert("bot_sessions",id=session,employer_id=t,user_id=t,patient_id=p,title=tag,is_archived=True,created_at=past,updated_at=now)
        insert("bot_pending_actions",id=action,session_id=session,user_id=t,employer_id=t,action_type="SYNTHETIC_UNKNOWN",params_json={},
               status="expired",expires_at=past+timedelta(minutes=30),created_at=past)
        db.commit()
    database.engine.dispose()

def target_case(transfer,receipt,code):
    root=Path(os.environ["DC_LAB_ROOT"])
    need(root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) and root.resolve(strict=True)==root
         and root.name.startswith(("dc-j41-r22-r29-target-","dc-j41-win-r22-r29-target-"))
         and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","TARGET_GUARD")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        need(root.stat().st_mode & 0o777==0o700,"TARGET_PRIVATE")
    attempts=network_guard()
    data=root/"data"
    need(not any(os.environ.get(k) for k in ("CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","SECRET_KEY","MOBILE_PAIRING_KEY_HEX"))
         and not any(data.iterdir()) and not (root/"fresh-rehearsal.db").exists(),"TARGET_EMPTY")
    mark("TARGET_EMPTY")
    from backend.services import backup_pair_lab as pair,backup_recovery_lab as recovery,offline_backup_runtime_lab as offline
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    args={k:receipt[k] for k in ("cabinet_id","pair_id","pair_sha256")}
    def recover(**changes):
        return recovery.open_envelope(transfer,**{**args,"recovery_code":code,**changes})
    def refused(reason,**changes):
        try:
            recover(**changes)
        except ValueError as exc:
            need(str(exc)==reason,"RECOVERY_REASON")
        else:
            raise AssertionError("R29_RECOVERY_ALLOWED")
    refused("RECOVERY_AUTHENTICATION",recovery_code=secrets.token_hex(32))
    mark("WRONG_CODE")
    refused("RECOVERY_IDENTITY",cabinet_id=uid())
    mark("WRONG_IDENTITY")
    material=recover()
    (data/"media").mkdir()
    (data/"backups").mkdir()
    archive=transfer/("pair-"+args["pair_id"]+".zip")
    local=data/"backups"/archive.name
    shutil.copyfile(archive,local)
    with os.fdopen(os.open(data/"backup.key",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(material.backup_key)
        f.flush()
        os.fsync(f.fileno())
    os.environ["CABINET_MASTER_KEY_HEX"]=material.master_hex
    key=material.sqlcipher_passphrase
    manifest=pair.verify_pair(root,cabinet_id=args["cabinet_id"],pair_id=args["pair_id"],passphrase=key)
    with pair._scratch_directory(prefix=".r29-independent-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(local,scratch)
        quarantine=scratch/"dc-restore-quarantine"
        quarantine.mkdir()
        create_marker(quarantine)
        restored=quarantine/"restored.db"
        restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
        schema,rows=offline.inventory(restored,key,check_scope=False)
        refs,files=offline.references(restored,media,key)
        with closing(offline._conn(restored,key)) as c:
            check_schema(describe(c))
        need(sha(restored)==manifest["snapshot_sha256"] and sha(local)==args["pair_sha256"]
             and digest([schema,rows,refs,files])==receipt["oracle"],"INDEPENDENT")
        mark("INDEPENDENT_READBACK")
        native_hold(restored,key,receipt["blocker"])
        probe(restored)
        probe(restored)
        need(sha(restored)==manifest["snapshot_sha256"] and not attempts,"TARGET_HOLD")
        mark("TARGET_HOLD")
    if os.name=="nt":
        assert_private_tree(root)

def crash_case():
    root=guard()
    need("r28-r29-" in root.name and os.environ.get("DC_R29_ENVELOPE_LAB")=="1","CRASH_GUARD")
    attempts=network_guard()
    from backend.services import backup_pair_lab as pair
    from backend.services.backup_service import BackupService
    from backend.main import app
    # Stop the actual process after the real source staging is complete and
    # immediately before the existing engine begins publication. No mocked
    # success, no exception cleanup and no bypass of the entry guards.
    def crash(*args,**kwargs):
        data=root/"data"
        need((data/"cabinet.db").is_file() and (data/"media").is_dir() and not attempts,"CRASH_STAGE")
        os._exit(83)
    pair.build_pair=crash
    BackupService.backup_active_database()
    raise AssertionError("R29_CRASH_NOT_REACHED")

def worker():
    root=guard()
    need("r28-r29-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services.backup_service import BackupService
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline,backup_recovery_lab as recovery
    from lab.lot05_r24_global import prepare_global
    from lab.lot05_r26_bc import seed_clinical,seed_bc
    from lab.lot05_j44full_families import FAMILIES
    source,media,data=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data"
    key=sqlcipher_passphrase()
    with database.SessionLocal() as db:
        a,b,_tokens=prepare_global(db)
    database.engine.dispose()
    seed_clinical(media,a)
    seed_bc(source,media,key,a)
    seed_extra(a)
    with closing(pair._open_db(source,key)) as c:
        need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"JOURNAL")
    offline._sidecars(source)
    schema,rows=offline.inventory(source,key,check_scope=False)
    expected=set(FAMILIES["A"]+FAMILIES["B"]+FAMILIES["C"]+FAMILIES["D"])|{"catalog_acts","specialties","ortho_cases","ortho_timepoints",
        "appointments","installment_plans","installments","payments","audit_logs","bot_sessions","bot_pending_actions"}
    populated={n for n,v in rows.items() if v}
    need(populated==expected and all(populated.intersection(names) for names in FAMILIES.values())
         and len(rows)==130,"MIXED")
    mark("MIXED_FAMILIES")
    blockers=sorted(populated-offline.REVIEWED)
    native_hold(source,key,blockers[0])
    mark("NATIVE_SOURCE_HOLD")
    original=sha(source)
    refs,files=offline.references(source,media,key)
    with closing(offline._conn(source,key)) as c:
        cabinet,=c.execute("SELECT id FROM cabinet_configs").fetchone()
    transfer=transfer_root()
    target=None
    crash_transfer=None
    try:
        code=secrets.token_hex(32)
        os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R29_ENVELOPE_LAB="1",
                          DC_R29_TRANSFER=str(transfer),DC_R29_RECOVERY_CODE=code)
        result=BackupService.backup_active_database()
        need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["lab_envelope_verified"] is True
             and result["table_counts"]=={n:len(v) for n,v in rows.items()} and result["blockers"]==blockers
             and all(result.get(n) is False for n in ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"ENTRY")
        mark("ENTRY")
        archive=data/"backups"/result["backup_filename"]
        args={"cabinet_id":cabinet,"pair_id":result["pair"],"pair_sha256":result["checksum"]}
        copied=transfer/archive.name
        envelope=transfer/"recovery.json"
        need(sha(archive)==sha(copied)==args["pair_sha256"] and envelope.is_file(),"BOUND")
        material=recovery.open_envelope(transfer,**args,recovery_code=code)
        need(material.backup_key==(data/"backup.key").read_bytes() and material.sqlcipher_passphrase==key
             and material.master_hex==os.environ["CABINET_MASTER_KEY_HEX"],"MATERIAL")
        mark("ENVELOPE_BOUND")
        raw=envelope.read_bytes()
        need(all(x not in raw for x in (material.backup_key,key.encode(),material.master_hex.encode(),code.encode()))
             and {x.name for x in transfer.iterdir()}=={archive.name,"recovery.json"}
             and not (data/"cabinet.db").exists() and not (data/"media").exists(),"PRIVATE")
        mark("PRIVATE_TRANSFER")
        target=new_root("dc-j41-win-r22-r29-target-" if os.name=="nt" else "dc-j41-r22-r29-target-")
        env=environment(target,False)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (target/name).chmod(0o700)
        receipt={**args,"oracle":digest([schema,rows,refs,files]),"blocker":blockers[0]}
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r29_convergence","target",str(transfer)],
            env=env,input=json.dumps({"receipt":receipt,"code":code}),capture_output=True,text=True,
            encoding="utf-8",errors="replace",timeout=1800)
        target_marks=["R29_"+x+"_PASS" for x in TARGET_MARKS]
        observed=[x for x in p.stdout.splitlines() if x in target_marks]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R29_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R29_[A-Z_]+)",x):
                print(x,file=sys.stderr,flush=True)
        need(p.returncode==0 and observed==target_marks,"TARGET")
        old={x.name:sha(x) for x in (data/"backups").iterdir() if x.is_file()}
        transfer_before={x.name:sha(x) for x in transfer.iterdir()}
        crash_transfer=transfer_root()
        os.environ["DC_R29_TRANSFER"]=str(crash_transfer)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r29_convergence","crash"],
            env=os.environ.copy(),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        need(p.returncode==83 and not any(crash_transfer.iterdir())
             and sha(data/"cabinet.db")==original and pair._inventory(data/"media")==files,"CRASH")
        mark("CRASH_PREPUBLICATION")
        refusal=BackupService.backup_active_database()
        need(refusal["status"]=="FAILED" and refusal["backup_filename"] is None
             and not refusal["database_verified"] and not refusal["media_pair_verified"]
             and sha(data/"cabinet.db")==original and pair._inventory(data/"media")==files,"RESIDUE")
        mark("RESIDUE_REFUSED")
        need(old=={x.name:sha(x) for x in (data/"backups").iterdir() if x.is_file()}
             and transfer_before=={x.name:sha(x) for x in transfer.iterdir()} and not any(crash_transfer.iterdir()),"OLD")
        mark("OLD_ARCHIVES_UNCHANGED")
        # Only remove exact staging created by this known disposable crash.
        (data/"cabinet.db").unlink()
        shutil.rmtree(data/"media")
        offline._sidecars(source)
        need(sha(source)==original and offline.inventory(source,key,check_scope=False)==(schema,rows)
             and pair._inventory(media)==files,"SOURCE")
        mark("SOURCE_UNCHANGED")
        need(not attempts,"NETWORK")
        mark("NO_NETWORK")
        print("R29_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)
    finally:
        for name in ("DC_R29_RECOVERY_CODE","DC_R29_TRANSFER","DC_R29_ENVELOPE_LAB","DC_R28_PRESERVATION_LAB"):
            os.environ.pop(name,None)
        for path in (target,crash_transfer,transfer):
            if path is not None:
                shutil.rmtree(path)
                need(not path.exists(),"SECONDARY_CLEANUP")

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r29-" if os.name=="nt" else "dc-j41-r22-r28-r29-",dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r29_convergence","worker"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R29_"+x+"_PASS" for x in MARKS]+["R29_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R(?:27|28|29)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R29_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R29_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif sys.argv[1:]==["crash"]:
            crash_case()
        elif len(sys.argv)==3 and sys.argv[1]=="target":
            request=json.loads(sys.stdin.read())
            target_case(Path(sys.argv[2]),request["receipt"],request["code"])
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R29_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R29_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R29_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R29_[A-Z_]+",str(exc)):
            print("R29_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
