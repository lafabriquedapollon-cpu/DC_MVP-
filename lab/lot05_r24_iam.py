"""R24 Pocket revocation pilot, isolated synthetic LAB only.
The independent local anchor binds evidence, never grants startup authority.
Simultaneous rollback of both stores is outside its guarantee.
"""
import os,re,shutil,sqlite3,subprocess,sys,tempfile
from contextlib import closing,ExitStack
from datetime import datetime
from pathlib import Path
from lab.lot05_r22_iam import guard,network_guard,sha,mkdir,uid,seed

MARKS=("REGISTRY","SHARED_IDENTITY_ACTIVE","PAIR_READBACK","SOURCE_EXACT",
       "PRE_DB_HOLD","ANCHOR_PENDING","CRASH_BEFORE_COMMIT","ROLLBACK_EXACT",
       "CRASH_AFTER_COMMIT","PENDING_RESTART_DENIED","TENANT_SCOPE",
       "ACCESS_REVOKED","INVITATION_REVOKED","OTHER_TENANT_ACTIVE",
       "HISTORY_PRESERVED","ANCHOR_SEALED","OLD_DB_DENIED","MISSING_ANCHOR_DENIED",
       "WRONG_ID_DENIED","CORRUPT_ANCHOR_DENIED","RESTART_HOLD",
       "SOURCE_UNCHANGED","NO_NETWORK")

def need(ok,label):
    if not ok:
        raise AssertionError("R24_"+label)

def mark(label):
    print("R24_"+label+"_PASS",flush=True)

def anchor_open(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1,"ANCHOR_PATH")
    c=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=0)
    try:
        need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"ANCHOR_JOURNAL")
        c.execute("PRAGMA synchronous=FULL")
        need(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"ANCHOR_INTEGRITY")
        return c
    except BaseException:
        c.close()
        raise

def anchor_create(path,identity):
    with path.open("xb"):
        pass
    with closing(anchor_open(path)) as c:
        c.execute("CREATE TABLE anchor (id TEXT PRIMARY KEY, generation INTEGER NOT NULL, state TEXT NOT NULL, digest TEXT)")
        c.execute("INSERT INTO anchor VALUES (?,1,'PENDING',NULL)",(identity,))
        c.commit()

def anchor_seal(path,identity,target):
    with closing(anchor_open(path)) as c:
        c.execute("BEGIN IMMEDIATE")
        need(c.execute("UPDATE anchor SET state='SEALED',digest=? WHERE id=? AND generation=1 AND state='PENDING' AND digest IS NULL",
                       (sha(target),identity)).rowcount==1,"ANCHOR_TRANSITION")
        c.commit()

def bound_evidence(path,identity,target):
    try:
        with closing(anchor_open(path)) as c:
            return c.execute("SELECT id,generation,state,digest FROM anchor").fetchall()==[(identity,1,"SEALED",sha(target))]
    except (OSError,sqlite3.Error,AssertionError):
        return False

def marks(group):
    if group=="trust":
        base=marks("global")
        a=base.index("ANCHOR_PENDING")+1
        b=base.index("ANCHOR_SEALED")+1
        return (base[:a]+("TPM_BASELINE","TPM_PENDING","TPM_PENDING_REPLAY_DENIED")
                +base[a:b]+("TPM_SEALED","TPM_LOCAL_TRIPLE_REPLAY_DENIED","TPM_SAME_GENERATION_TAMPER_DENIED",
                           "TPM_RESTART","TPM_NV_WRITE_DENIED","TPM_NV_DELETE_DENIED",
                           "TPM_INTERCOMMIT_DENIED","TPM_UNAVAILABLE_DENIED")+base[b:])
    if group=="global":
        from lab.lot05_r24_global import STAGES
        checks=tuple(g.upper()+"_"+label for g in ("mobile","station","remote","pocket")
                     for label in ("TARGET_CONSUMER_DENIED","SECONDARY_DENIED","OTHER_TENANT_ACTIVE"))
        return (MARKS[:1]+("ACTIVE_CONTROL","ALL_D_POPULATED")+MARKS[2:6]
                +tuple("ROLLBACK_AFTER_"+g.upper() for g in STAGES)
                +("CRASH_AFTER_COMMIT","PENDING_RESTART_DENIED","TENANT_SCOPE")
                +checks+MARKS[14:])
    if group=="pocket":
        return MARKS
    rename={"SHARED_IDENTITY_ACTIVE":"ACTIVE_CONTROL","ACCESS_REVOKED":"TARGET_CONSUMER_DENIED",
            "INVITATION_REVOKED":"SECONDARY_DENIED"}
    return tuple(rename.get(x,x) for x in MARKS)

def mutate(mode,tenant,group):
    from backend.services import backup_pair_lab as pair
    from backend.core.key_material import sqlcipher_passphrase
    root=guard()
    need("r22-r24-" in root.name,"ROOT")
    attempts=network_guard()
    base=root/"r24"
    path=base/"dc-restore-quarantine"/"restored.db"
    need(root in path.resolve(strict=True).parents and path.is_file()
         and not path.is_symlink() and path.stat().st_nlink==1,"TARGET")
    with closing(anchor_open(base/"anchor.sqlite")) as ac:
        need(ac.execute("SELECT state FROM anchor").fetchall()==[("PENDING",)],"PENDING_REQUIRED")
    with closing(pair._open_db(path,sqlcipher_passphrase())) as c:
        c.execute("PRAGMA foreign_keys=ON")
        need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"JOURNAL")
        c.execute("PRAGMA synchronous=FULL")
        c.execute("BEGIN IMMEDIATE")
        now=datetime.utcnow().isoformat(" ")
        if group=="global":
            from lab.lot05_r24_global import STAGES,apply_stage
            for stage in STAGES:
                apply_stage(c,stage,tenant,now)
                if mode==stage:
                    need(c.in_transaction and c.execute("PRAGMA foreign_key_check").fetchone() is None
                         and not attempts,"GLOBAL_STAGE")
                    os._exit(73)
            need(c.in_transaction,"GLOBAL_TRANSACTION")
        elif group=="pocket":
            need(c.execute("UPDATE patient_companion_accesses SET revoked_at=? WHERE employer_id=? AND revoked_at IS NULL",
                           (now,tenant)).rowcount==1,"ACCESS_COUNT")
            need(c.execute("UPDATE patient_companion_invitations SET revoked_at=? WHERE employer_id=? AND revoked_at IS NULL AND consumed_at IS NULL",
                           (now,tenant)).rowcount==2,"INVITE_COUNT")
        else:
            from lab.lot05_r24_profiles import apply
            apply(c,group,tenant,now)
        need(c.execute("PRAGMA foreign_key_check").fetchone() is None and not attempts,"FK")
        if mode=="before":
            os._exit(73)
        need(mode=="after","MODE")
        c.commit()
        os._exit(74)

def run_child(mode,tenant,group):
    p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r24_iam","mutate",mode,str(tenant),group],
                     capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=180)
    for line in p.stderr.splitlines():
        if re.fullmatch(r"R24_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R24_[A-Z_]+)",line):
            print(line,file=sys.stderr,flush=True)
    need(p.returncode==(74 if mode=="after" else 73),"CHILD_EXIT")

def worker(group):
    trust=group=="trust"
    if trust:
        group="global"
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_r22_iam import GROUPS,expect_http
    root=guard()
    need("r22-r24-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.models_patient_companion import PatientCompanionIdentity,PatientCompanionAccess
    from backend.routers import patient_companion_common as pc,patient_companion_pairing as pairing
    from sqlalchemy import create_engine,text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    from fastapi import Request,Response
    key=sqlcipher_passphrase()
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease,ExitStack() as stack:
        need(set(FAMILIES["D"])=={t for g in GROUPS.values() for t in g} and len(FAMILIES["D"])==23,"REGISTRY")
        mark("REGISTRY")
        with database.SessionLocal() as db:
            if group=="global":
                from lab.lot05_r24_global import prepare_global
                a,b,ta=prepare_global(db)
                tb=None
            elif group=="pocket":
                a,b=seed("pocket",db)
                db.execute(text("UPDATE patient_companion_accesses SET identity_id=:i,revoked_at=NULL WHERE id=:a"),
                           {"i":a["identity"],"a":b["access"]})
                db.commit()
                identity=db.get(PatientCompanionIdentity,a["identity"])
                aa=db.get(PatientCompanionAccess,a["access"])
                ab=db.get(PatientCompanionAccess,b["access"])
                ta,tb=pc.create_patient_device_token(identity,aa),pc.create_patient_device_token(identity,ab)
                need(a["tenant"]!=b["tenant"] and pc._patient_device_identity(ta,db).id==identity.id
                     and pc._patient_device_identity(tb,db).id==identity.id
                     and pc.principal_for_access(db,identity,a["public"])[0].employer_id==a["tenant"]
                     and pc.principal_for_access(db,identity,b["public"])[0].employer_id==b["tenant"],"ACTIVE")
            else:
                from lab.lot05_r24_profiles import prepare
                a,b,ta,tb=prepare(group,db)
        database.engine.dispose()
        offline._sidecars(source)
        before=sha(source)
        initial=offline.inventory(source,key,check_scope=False)
        mark("SHARED_IDENTITY_ACTIVE" if group=="pocket" else "ACTIVE_CONTROL")
        if group=="global":
            need(all(len(initial[1][t])>=2 for t in FAMILIES["D"]),"GLOBAL_POPULATED")
            mark("ALL_D_POPULATED")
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
             and manifest["inventory"]==pair._inventory(media),"PAIR")
        mark("PAIR_READBACK")
        base=root/"r24"
        mkdir(base)
        q=base/"dc-restore-quarantine"
        mkdir(q)
        create_marker(q)
        target=q/"restored.db"
        with pair._scratch_directory(prefix=".r24-pair-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(archive,scratch)
            target.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        old=q/"old.db"
        shutil.copyfile(target,old)
        need(offline.inventory(target,key,check_scope=False)==initial,"RESTORE")
        mark("SOURCE_EXACT")
        probe(target)
        mark("PRE_DB_HOLD")
        anchor=base/"anchor.sqlite"
        installation=uid()
        anchor_create(anchor,installation)
        need(not bound_evidence(anchor,installation,target),"PENDING")
        mark("ANCHOR_PENDING")
        if trust:
            from lab.lot05_r24_trust import Trust
            trust_lab=Trust(base,installation,old,target,anchor)
            stack.callback(trust_lab.close)
        boundaries=("mobile","station","pocket","remote") if group=="global" else ("before",)
        for boundary in boundaries:
            run_child(boundary,a["tenant"],group)
            if group!="global":
                mark("CRASH_BEFORE_COMMIT")
            # SQLite may retain a non-hot rollback journal after an abrupt exit.
            # First verify logical rollback on the existing DB, without deleting
            # or bypassing the journal. If retained, let SQLite retire it through
            # a real, deliberately rolled-back write on this synthetic copy.
            with closing(pair._open_db(target,key)) as c:
                need(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"RECOVERY")
            need(offline.inventory(target,key,check_scope=False)==initial,"ROLLBACK_BEFORE_RECOVERY")
            journal=Path(str(target)+"-journal")
            need(not any(os.path.lexists(str(target)+s) for s in ("-wal","-shm")),"UNEXPECTED_SIDECARS")
            if os.path.lexists(journal):
                need(journal.is_file() and not journal.is_symlink() and journal.stat().st_nlink==1,"JOURNAL_PATH")
                with closing(pair._open_db(target,key)) as c:
                    c.execute("PRAGMA foreign_keys=ON")
                    need(c.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",),"RECOVERY_JOURNAL_MODE")
                    c.execute("PRAGMA synchronous=FULL")
                    c.execute("BEGIN IMMEDIATE")
                    try:
                        if group=="pocket":
                            need(c.execute("UPDATE patient_companion_accesses SET revoked_at=? WHERE id=? AND employer_id=? AND revoked_at IS NULL",
                                           ("2000-01-01 00:00:00",a["access"],a["tenant"])).rowcount==1,"RECOVERY_WRITE")
                        else:
                            from lab.lot05_r24_profiles import recover_write
                            recover_write(c,"mobile" if group=="global" else group,a["tenant"])
                    finally:
                        c.rollback()
            offline._sidecars(target)
            need(offline.inventory(target,key,check_scope=False)==initial,"ROLLBACK")
            mark("ROLLBACK_AFTER_"+boundary.upper() if group=="global" else "ROLLBACK_EXACT")
        run_child("after",a["tenant"],group)
        mark("CRASH_AFTER_COMMIT")
        need(not bound_evidence(anchor,installation,target),"PENDING_RESTART")
        mark("PENDING_RESTART_DENIED")
        offline._sidecars(target)
        after=offline.inventory(target,key,check_scope=False)
        changed={t for t in initial[1] if initial[1][t]!=after[1][t]}
        if group=="global":
            from lab.lot05_r24_global import TABLES
            expected_tables=TABLES
        elif group=="pocket":
            expected_tables={"patient_companion_accesses","patient_companion_invitations"}
        else:
            from lab.lot05_r24_profiles import SPECS
            expected_tables={item[0] for item in SPECS[group]}
        need(after[0]==initial[0] and changed==expected_tables,"SCOPE")
        with closing(offline._conn(old,key)) as c,closing(offline._conn(target,key)) as d:
            if group=="global":
                from lab.lot05_r24_global import verify_global
                verify_global(c,d,a,b)
            elif group=="pocket":
                for table in changed:
                    cols=[x[1] for x in c.execute("PRAGMA table_info("+table+")")]
                    select=",".join('"'+x+'"' for x in cols if x!="revoked_at")
                    need(c.execute("SELECT "+select+" FROM "+table+" ORDER BY id").fetchall()==
                         d.execute("SELECT "+select+" FROM "+table+" ORDER BY id").fetchall(),"HISTORY")
                    need(c.execute("SELECT * FROM "+table+" WHERE employer_id=? ORDER BY id",(b["tenant"],)).fetchall()==
                         d.execute("SELECT * FROM "+table+" WHERE employer_id=? ORDER BY id",(b["tenant"],)).fetchall(),"OTHER_TENANT")
            else:
                from lab.lot05_r24_profiles import verify_scope
                verify_scope(c,d,group,a,b)
        mark("TENANT_SCOPE")
        engine=create_engine(database.engine.url.set(database=str(target)),module=cipher,
                  creator=lambda:offline._conn(target,key),poolclass=NullPool,hide_parameters=True)
        try:
            with Session(engine) as db:
                if group=="global":
                    from lab.lot05_r24_global import check_consumers
                    check_consumers(db,a,b,ta)
                elif group=="pocket":
                    identity=db.get(PatientCompanionIdentity,a["identity"])
                    expect_http(401,lambda:pc._patient_device_identity(ta,db))
                    expect_http(404,lambda:pc.principal_for_access(db,identity,a["public"]))
                    mark("ACCESS_REVOKED")
                    req=Request({"type":"http","method":"POST","scheme":"http","path":"/synthetic","headers":[],
                                 "client":("127.0.0.1",12345),"server":("127.0.0.1",8765)})
                    expect_http(400,lambda:pairing.pair_local_patient_device(
                        pairing.LocalPairRequest(token=a["invites"][0]),req,Response(),db))
                    mark("INVITATION_REVOKED")
                    need(pc._patient_device_identity(tb,db).id==identity.id and
                         pc.principal_for_access(db,identity,b["public"])[0].employer_id==b["tenant"],"OTHER_ACTIVE")
                    mark("OTHER_TENANT_ACTIVE")
                else:
                    from lab.lot05_r24_profiles import consumers
                    consumers(group,db,a,b,ta,tb)
        finally:
            engine.dispose()
        need(offline.inventory(target,key,check_scope=False)==after,"HISTORY_READ")
        mark("HISTORY_PRESERVED")
        anchor_seal(anchor,installation,target)
        need(bound_evidence(anchor,installation,target),"SEALED")
        mark("ANCHOR_SEALED")
        if trust:
            trust_lab.after_commit()
        need(not bound_evidence(anchor,installation,old),"OLD_DB")
        mark("OLD_DB_DENIED")
        need(not bound_evidence(base/"missing.sqlite",installation,target),"MISSING")
        mark("MISSING_ANCHOR_DENIED")
        need(not bound_evidence(anchor,uid(),target),"WRONG_ID")
        mark("WRONG_ID_DENIED")
        corrupt=base/"corrupt.sqlite"
        corrupt.write_bytes(b"not a database")
        need(not bound_evidence(corrupt,installation,target),"CORRUPT")
        mark("CORRUPT_ANCHOR_DENIED")
        probe(target)
        need(bound_evidence(anchor,installation,target),"REOPEN")
        mark("RESTART_HOLD")
        need(sha(source)==before and sha(stage)==before and sha(archive)==ah
             and offline.inventory(source,key,check_scope=False)==initial
             and pair._inventory(media)==manifest["inventory"],"SOURCE")
        mark("SOURCE_UNCHANGED")
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        need(not attempts,"NETWORK")
        mark("NO_NETWORK")
    print("R24_"+("TRUST" if trust else group.upper())+"_COMPLETE_KEEP_HOLD",flush=True)

def launch(group):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r24-" if os.name=="nt" else "dc-j41-r22-r24-",dir=base)).resolve(strict=True)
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
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r24_iam","worker",group],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R24_"+x+"_PASS" for x in marks(group)]+["R24_"+group.upper()+"_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R24_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R24_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R24_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        groups=("pocket","mobile","station","remote","global","trust")
        if len(sys.argv)==3 and sys.argv[1]=="worker" and sys.argv[2] in groups:
            worker(sys.argv[2])
        elif len(sys.argv)==5 and sys.argv[1]=="mutate" and sys.argv[4] in groups:
            mutate(sys.argv[2],int(sys.argv[3]),sys.argv[4])
        elif len(sys.argv)==2 and sys.argv[1] in groups:
            launch(sys.argv[1])
        else:
            raise AssertionError("R24_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R24_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R24_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R24_[A-Z_]+",str(exc)):
            print("R24_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
