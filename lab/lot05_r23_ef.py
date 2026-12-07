"""R23 G1 clinical pilot. CI-only encrypted evidence; no admission or runtime release.

20 explicit populated tables; patient_practitioner_assignments remains schema-only
until its real semantics are identified. No clinical recommendation or effect.
Per-table policy exclusion is not an independent execution of the first-error
admission gate; the real gate is exercised separately on source and readback.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime,timedelta
from decimal import Decimal

from lab.lot05_r22_iam import guard,network_guard,sha,mkdir,uid

TABLES=tuple(sorted("""
clinical_drugs clinical_protocols clinical_protocols_db clinical_act_catalog
clinical_categories clinical_conclusions clinical_contraindications medications
patient_clinical_contexts patient_odontograms dossiers_cliniques ortho_cases
ortho_controls ortho_phase_events ortho_timepoints treatment_master_plans
treatment_master_plan_revisions treatment_plan_catalog_snapshots treatment_plan_steps
journey_milestones
""".split()))
PENDING="patient_practitioner_assignments"
COMMON=("REGISTRY","TWO_TENANTS","POPULATED","SOURCE_ADMISSION_REFUSED",
        "PAIR_READBACK","RESTORED_EXACT","RESTORED_ADMISSION_REFUSED",
        "PRE_DB_HOLD","RESTART_HOLD")
SEMANTIC=("CONTEXT_READ","ODONTOGRAM_READ","CONCLUSION_READ","PLAN_READ",
          "CONTEXT_NEGATIVES","ODONTOGRAM_NEGATIVES","RELATIONS_AND_CHRONOLOGY",
          "SCOPE_NEGATIVES","QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")
EXPECTED=COMMON+tuple("ROW_"+t.upper() for t in TABLES)+tuple("EXCLUDED_"+t.upper() for t in TABLES)+SEMANTIC

def need(ok,label):
    if not ok:
        raise AssertionError("R23_"+label)

def mark(label):
    print("R23_"+label+"_PASS",flush=True)

def seed(db):
    from backend import models
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    from backend.schemas.odontogram import OdontogramUpdate
    from backend.schemas.patient_clinical_context import PatientClinicalContextUpdate
    now=datetime(2026,1,2,12)
    owners=[]
    def insert(table,**values):
        db.execute(models.Base.metadata.tables[table].insert().values(**values))
    for i in (1,2):
        owner=_make_user(db,f"r23-clinical-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R23-CLINICAL-{i}")
        t,p=owner.id,patient.id
        tag=f"SYNTHETIC-{i}"
        owners.append({"tenant":t,"patient":p,"row":i,"tag":tag})
        # Synthetic inert catalogue values; no real medication or treatment instruction.
        insert("medications",id=i,nom=tag,dosage=None,forme=None,usage_count=0)
        insert("clinical_categories",id=i,label=tag)
        insert("clinical_protocols",id=i,category_id=i,variant_name=tag,medications_json=[])
        insert("clinical_act_catalog",id=i,name=tag,base_price=0,usage_count=0)
        insert("clinical_drugs",id=i,molecule=tag,brand_names=[],dosages=[],form=None,
               is_active=False,created_at=now,updated_at=now)
        insert("clinical_contraindications",id=i,antecedent=tag,molecule=tag,is_active=False,
               created_at=now,updated_at=now)
        insert("clinical_protocols_db",id=i,procedure=tag,molecules=[],advice=None,
               is_active=False,created_at=now,updated_at=now)
        context=PatientClinicalContextUpdate(weight_kg=40.5+i)
        insert("patient_clinical_contexts",patient_id=p,employer_id=t,
               updated_by_user_id=t,updated_at=now,**context.model_dump())
        odo=OdontogramUpdate(dentition_type="ADULT",expected_revision=0,
            state={11:{s:"HEALTHY" for s in ("M","D","O","V","P")}})
        insert("patient_odontograms",id=i,patient_id=p,dentition_type=odo.dentition_type.value,
               state={str(k):v.model_dump(mode="json") for k,v in odo.state.items()},
               revision=1,updated_by=t,created_at=now,updated_at=now)
        insert("clinical_conclusions",id=i,patient_id=p,conclusion_text=tag+" retained",
               proposal_text=tag+" provenance only",proposal_source="SYNTHETIC",
               validated_by=t,created_at=now)
        insert("dossiers_cliniques",id=i,patient_id=p,is_ortho_active=True,note_honnetete=None)
        insert("ortho_cases",id=i,employer_id=t,patient_id=p,started_at=now,
               lifecycle_status="ACTIVE",current_phase_key="DIAGNOSTIC",created_by=t,
               created_at=now,updated_at=now)
        insert("ortho_phase_events",id=i,ortho_case_id=i,employer_id=t,patient_id=p,
               event_type="START",phase_key="DIAGNOSTIC",effective_at=now,
               created_by=t,created_at=now)
        insert("ortho_controls",id=i,ortho_case_id=i,employer_id=t,patient_id=p,
               occurred_at=now,phase_key="DIAGNOSTIC",observations=tag,
               next_control_at=now+timedelta(days=7),created_by=t,created_at=now)
        insert("ortho_timepoints",id=i,ortho_case_id=i,employer_id=t,patient_id=p,
               ordinal=0,occurred_at=now,created_by=t,created_at=now)
        insert("journey_milestones",id=i,patient_id=p,employer_id=t,milestone_type="CONTROLE",
               milestone_date=now,note=tag,created_by=t,created_at=now)
        insert("treatment_master_plans",id=i,patient_id=p,created_at=now,updated_at=now)
        insert("treatment_plan_steps",id=i,plan_id=i,title=tag,assistant="SYNTHETIC",
               status=models.PlanStatus.PENDING,date_str="2026-01-02",order_index=0)
        snap={"act_id":1000+i,"code":tag,"name":tag,"price":12.34+i}
        insert("treatment_plan_catalog_snapshots",id=i,step_id=i,created_at=now,
               **{**snap,"price":Decimal(str(snap["price"]))})
        insert("treatment_master_plan_revisions",id=i,plan_id=i,patient_id=p,revision=1,
               steps_snapshot=[{"title":tag,"assistant":"SYNTHETIC","status":"pending",
                                "date_str":"2026-01-02","order_index":0,"catalog_snapshot":snap}],
               updated_by=t,created_at=now)
    db.commit()
    return owners

def relations(conn):
    # Narrow LAB oracle for these fixtures, not a general clinical validator.
    checks={
        "CONTEXT_TENANT":"""SELECT 1 FROM patient_clinical_contexts c JOIN patients p ON p.id=c.patient_id
                            WHERE c.employer_id<>p.employer_id OR c.updated_by_user_id<>p.employer_id""",
        "CONCLUSION_OWNER":"""SELECT 1 FROM clinical_conclusions c JOIN patients p ON p.id=c.patient_id
                              WHERE c.validated_by<>p.employer_id""",
        "ODONTOGRAM_OWNER":"""SELECT 1 FROM patient_odontograms o JOIN patients p ON p.id=o.patient_id
                              WHERE o.updated_by<>p.employer_id OR o.revision<1""",
        "ORTHO_CASE_OWNER":"""SELECT 1 FROM ortho_cases c JOIN patients p ON p.id=c.patient_id
                              WHERE c.employer_id<>p.employer_id""",
        "ORTHO_EVENT_SCOPE":"""SELECT 1 FROM ortho_phase_events e JOIN ortho_cases c ON c.id=e.ortho_case_id
                               WHERE e.employer_id<>c.employer_id OR e.patient_id<>c.patient_id OR e.effective_at<c.started_at""",
        "ORTHO_CONTROL_SCOPE":"""SELECT 1 FROM ortho_controls e JOIN ortho_cases c ON c.id=e.ortho_case_id
                                 WHERE e.employer_id<>c.employer_id OR e.patient_id<>c.patient_id OR e.occurred_at<c.started_at
                                 OR e.next_control_at<e.occurred_at""",
        "ORTHO_TIMEPOINT_SCOPE":"""SELECT 1 FROM ortho_timepoints e JOIN ortho_cases c ON c.id=e.ortho_case_id
                                   WHERE e.employer_id<>c.employer_id OR e.patient_id<>c.patient_id OR e.occurred_at<c.started_at""",
        "PLAN_SCOPE":"""SELECT 1 FROM treatment_master_plan_revisions r JOIN treatment_master_plans p ON p.id=r.plan_id
                         JOIN patients a ON a.id=r.patient_id WHERE r.patient_id<>p.patient_id
                         OR r.updated_by<>a.employer_id OR r.revision<1""",
        "MILESTONE_SCOPE":"""SELECT 1 FROM journey_milestones m JOIN patients p ON p.id=m.patient_id
                              WHERE m.employer_id<>p.employer_id OR m.created_by<>p.employer_id""",
        "INERT_CATALOG":"""SELECT 1 FROM clinical_drugs WHERE is_active<>0
                          UNION ALL SELECT 1 FROM clinical_contraindications WHERE is_active<>0
                          UNION ALL SELECT 1 FROM clinical_protocols_db WHERE is_active<>0"""
    }
    for label,sql in checks.items():
        if conn.execute(sql).fetchone() is not None:
            raise ValueError(label)

def consumer_checks(db,owners):
    from backend import models
    from backend.routers import patient_odontogram,patient_clinical_context,patient_clinical_conclusions,patient_master_plan_p3
    from backend.schemas.odontogram import OdontogramUpdate
    from backend.schemas.patient_clinical_context import PatientClinicalContextUpdate
    from pydantic import ValidationError
    for d in owners:
        t,p,i,tag=d["tenant"],d["patient"],d["row"],d["tag"]
        user=db.get(models.User,t)
        ctx=patient_clinical_context.read_patient_clinical_context(p,db,user)
        model=PatientClinicalContextUpdate(**{k:getattr(ctx,k) for k in PatientClinicalContextUpdate.model_fields})
        need(ctx.employer_id==t and model.weight_kg==40.5+i and model.medication_allergy_status=="UNKNOWN","CONTEXT")
        odo=patient_odontogram.get_patient_odontogram(p,db,user)
        val=OdontogramUpdate(dentition_type=odo.dentition_type,state=odo.state,expected_revision=odo.revision)
        need(odo.patient_id==p and odo.revision==1 and set(val.state)=={11},"ODONTOGRAM")
        conclusion=patient_clinical_conclusions.list_clinical_conclusions(p,20,db,user)
        need(len(conclusion)==1 and conclusion[0].validated_by==t and conclusion[0].conclusion_text==tag+" retained"
             and conclusion[0].proposal_text==tag+" provenance only","CONCLUSION")
        plan=patient_master_plan_p3.get_master_plan_p3(p,db,user)
        rev=patient_master_plan_p3.list_master_plan_revisions_p3(p,20,db,user)
        need(plan["patient_id"]==p and len(plan["steps"])==1 and plan["steps"][0]["title"]==tag
             and len(rev)==1 and rev[0]["revision"]==1 and rev[0]["patient_id"]==p
             and rev[0]["steps_snapshot"][0]["catalog_snapshot"]==plan["steps"][0]["catalog_snapshot"]
             and Decimal(str(plan["steps"][0]["catalog_snapshot"]["price"]))==Decimal("12.34")+i,
             "PLAN")
    for label in ("CONTEXT_READ","ODONTOGRAM_READ","CONCLUSION_READ","PLAN_READ"):
        mark(label)
    def rejected(fn):
        try:
            fn()
        except ValidationError:
            return
        raise AssertionError("R23_SCHEMA_ACCEPTED")
    rejected(lambda:PatientClinicalContextUpdate(weight_kg=-1))
    rejected(lambda:PatientClinicalContextUpdate(medication_allergy_status="PRESENT",medication_allergies=[]))
    rejected(lambda:PatientClinicalContextUpdate(medication_allergy_status="UNKNOWN",medication_allergies=["SYNTHETIC"]))
    mark("CONTEXT_NEGATIVES")
    rejected(lambda:OdontogramUpdate(dentition_type="ADULT",state={},expected_revision=1))
    rejected(lambda:OdontogramUpdate(dentition_type="ADULT",state={51:{s:"HEALTHY" for s in ("M","D","O","V","P")}},expected_revision=1))
    mark("ODONTOGRAM_NEGATIVES")

def negative_scope(root,restored,key,owners):
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from sqlalchemy import text
    a,b=owners
    # Copy only inside verified disposable LAB. Real FK-valid cross-tenant changes,
    # checked by the narrow independent relational oracle; rollback every change.
    with pair._scratch_directory(prefix=".r23-negative-",dir=root) as tmp:
        path=Path(tmp)/"negative.db"
        shutil.copyfile(restored,path)
        initial=offline.inventory(path,key,check_scope=False)
        with closing(pair._open_db(path,key)) as c:
            c.execute("PRAGMA foreign_keys=ON")
            relations(c)
            cases=(
                ("UPDATE patient_clinical_contexts SET employer_id=? WHERE patient_id=?", (b["tenant"],a["patient"]),"CONTEXT_TENANT"),
                ("UPDATE clinical_conclusions SET validated_by=? WHERE patient_id=?", (b["tenant"],a["patient"]),"CONCLUSION_OWNER"),
                ("UPDATE ortho_phase_events SET patient_id=? WHERE id=1",(b["patient"],),"ORTHO_EVENT_SCOPE"),
                ("UPDATE ortho_controls SET employer_id=? WHERE id=1",(b["tenant"],),"ORTHO_CONTROL_SCOPE"),
                ("UPDATE ortho_timepoints SET patient_id=? WHERE id=1",(b["patient"],),"ORTHO_TIMEPOINT_SCOPE"),
                ("UPDATE treatment_master_plan_revisions SET patient_id=? WHERE id=1",(b["patient"],),"PLAN_SCOPE"),
                ("UPDATE journey_milestones SET employer_id=? WHERE id=1",(b["tenant"],),"MILESTONE_SCOPE"),
            )
            for sql,args,reason in cases:
                c.execute("BEGIN IMMEDIATE")
                try:
                    need(c.execute(sql,args).rowcount==1 and c.execute("PRAGMA foreign_key_check").fetchone() is None,"NEGATIVE_FIXTURE")
                    try:
                        relations(c)
                    except ValueError as exc:
                        need(str(exc)==reason,"NEGATIVE_REASON")
                    else:
                        raise AssertionError("R23_SCOPE_ACCEPTED")
                finally:
                    c.rollback()
                relations(c)
        need(offline.inventory(path,key,check_scope=False)==initial,"NEGATIVE_ROLLBACK")
    mark("SCOPE_NEGATIVES")

def profile(group):
    if group=="clinical":
        return TABLES,set(),SEMANTIC,seed,consumer_checks,relations,negative_scope,"RELATIONS_AND_CHRONOLOGY"
    if group=="catalog":
        from lab import lot05_r23_g2 as g2
        return g2.TABLES,g2.DEPS,g2.SEMANTIC,g2.seed,g2.consumer_checks,g2.relations,g2.negative_scope,"CATALOG_RELATIONS"
    if group in ("agenda","finance","effects"):
        from lab import lot05_r23_g3 as g3,lot05_r23_g4 as g4,lot05_r23_g5 as g5
        mod,label={"agenda":(g3,"AGENDA_RELATIONS"),"finance":(g4,"FINANCE_RELATIONS"),"effects":(g5,"EFFECT_RELATIONS")}[group]
        return mod.TABLES,mod.DEPS,mod.SEMANTIC,mod.seed,mod.consumer_checks,mod.relations,mod.negative_scope,label
    if group=="assignment":
        from lab import lot05_r23_assignment as assignment
        return assignment.TABLES,assignment.DEPS,assignment.SEMANTIC,assignment.seed,assignment.consumer_checks,assignment.relations,assignment.negative_scope,"ASSIGNMENT_RELATIONS"
    raise AssertionError("R23_GROUP")

def expected_markers(group):
    tables,_,semantic,*_=profile(group)
    return COMMON+tuple("ROW_"+t.upper() for t in tables)+tuple("EXCLUDED_"+t.upper() for t in tables)+semantic

def worker(group):
    from backend.services import offline_backup_runtime_lab as offline
    from backend.services import backup_pair_lab as pair
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from backend.core.restore_provenance import MARKER
    root=guard()
    need("r22-r23-" in root.name and group in ("clinical","catalog","agenda","finance","effects","assignment"),"LAB_CONTEXT")
    tables,deps,semantic,seed_fn,consumer_fn,relations_fn,negative_fn,relation_label=profile(group)
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from sqlalchemy import create_engine,text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    db=root/"fresh-rehearsal.db"
    key=sqlcipher_passphrase()
    media=root/"rehearsal-media"
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease:
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            schema=describe(c)
        check_schema(schema)
        ef=set(FAMILIES["E"]+FAMILIES["F"])
        expected=set(tables)
        counts={"station_print_claim_events":4} if group=="effects" else {}
        need(len(expected)==len(tables),"GROUP_UNIQUE")
        need(len(ef)==90 and len(expected)==({"clinical":20,"catalog":17,"agenda":13,"finance":21,"effects":18,"assignment":1}[group]) and
             expected<=ef and deps.isdisjoint(ef) and expected|deps<=set(schema) and ef<=set(schema),"REGISTRY")
        mark("REGISTRY")
        with database.SessionLocal() as session:
            owners=seed_fn(session)
        database.engine.dispose()
        offline._sidecars(db)
        need(owners[0]["tenant"]!=owners[1]["tenant"] and owners[0]["patient"]!=owners[1]["patient"],"TENANTS")
        mark("TWO_TENANTS")
        source_hash=sha(db)
        source_schema,source_rows=offline.inventory(db,key,check_scope=False)
        need({t for t in ef if source_rows[t]}==expected and all(len(source_rows[t])==counts.get(t,2) for t in expected|deps),"POPULATED")
        mark("POPULATED")
        def refused(path):
            try:
                offline.inventory(path,key)
            except ValueError as exc:
                need(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:"+min(expected|deps),"ADMISSION")
            else:
                raise AssertionError("R23_ADMISSION_ALLOWED")
        refused(db)
        mark("SOURCE_ADMISSION_REFUSED")
        data=root/"data"
        stage=data/"cabinet.db"
        stage_media=data/"media"
        backups=data/"backups"
        need(not any(p.exists() for p in (stage,stage_media,backups,data/"backup.key")),"STAGE")
        shutil.copyfile(db,stage)
        shutil.copytree(media,stage_media)
        mkdir(backups)
        args={"cabinet_id":uid(),"pair_id":uid(),"passphrase":key}
        built=pair.build_pair(root,**args)
        bundle=backups/("pair-"+args["pair_id"]+".zip")
        manifest=pair.verify_pair(root,**args)
        need(built["status"]==("LAB_PAIR_WINDOWS_READBACK_VERIFIED" if os.name=="nt" else "LAB_PAIR_VERIFIED")
             and not built["cabinet_backup_verified"] and built["sha256"]==sha(bundle)
             and manifest["inventory"]==pair._inventory(media),"PAIR")
        mark("PAIR_READBACK")
        archive_hash,stage_hash=sha(bundle),sha(stage)
        with pair._scratch_directory(prefix=".r23-readback-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(bundle,scratch)
            quarantine=scratch/"dc-restore-quarantine"
            mkdir(quarantine)
            create_marker(quarantine)
            restored=quarantine/"restored.db"
            restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            before=sha(restored)
            restored_schema,restored_rows=offline.inventory(restored,key,check_scope=False)
            need((restored_schema,restored_rows)==(source_schema,source_rows) and
                 pair._inventory(recovered)==manifest["inventory"],"RESTORED")
            mark("RESTORED_EXACT")
            refused(restored)
            mark("RESTORED_ADMISSION_REFUSED")
            probe(restored)
            mark("PRE_DB_HOLD")
            probe(restored)
            mark("RESTART_HOLD")
            for t in tables:
                need(len(restored_rows[t])==counts.get(t,2) and restored_rows[t]==source_rows[t],"ROW_"+t.upper())
                mark("ROW_"+t.upper())
            need(len(offline.REVIEWED)==8 and set(FAMILIES["A"])==offline.REVIEWED,"WHITELIST")
            for t in tables:
                need(t not in offline.REVIEWED and bool(restored_rows[t]),"EXCLUDED_"+t.upper())
                mark("EXCLUDED_"+t.upper())
            engine=create_engine(database.engine.url.set(database=str(restored)),module=cipher,
                creator=lambda:offline._conn(restored,key),poolclass=NullPool,hide_parameters=True)
            try:
                with Session(engine) as session:
                    need(session.execute(text("PRAGMA query_only")).scalar()==1,"READ_ONLY")
                    consumer_fn(session,owners)
            finally:
                engine.dispose()
            with closing(offline._conn(restored,key)) as c:
                relations_fn(c)
            mark(relation_label)
            negative_fn(root,restored,key,owners)
            mark("QUERY_ONLY")
            offline._sidecars(restored)
            need(sha(restored)==before and offline.inventory(restored,key,check_scope=False)==(source_schema,source_rows)
                 and (quarantine/MARKER).read_bytes()==b"RESTORED_EVIDENCE_ONLY_V1\n"
                 and pair._inventory(recovered)==manifest["inventory"]
                 and sha(bundle)==archive_hash and sha(stage)==stage_hash and sha(db)==source_hash,"IMMUTABLE")
        offline._sidecars(db)
        offline._sidecars(stage)
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        mark("EVIDENCE_UNCHANGED")
        need(not attempts,"NETWORK_ATTEMPTS")
        mark("NO_NETWORK")
    print("R23_"+group.upper()+"_COMPLETE_KEEP_HOLD",flush=True)

def launch(group):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r23-" if os.name=="nt" else "dc-j41-r22-r23-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (root/name).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],
                         env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        allowed=re.compile(r"(?:PINNED_FONT_ASSETS_PASS 12 faces \+ notice|FASTAPI_IMPORT_PASS|OPERATOR_BASELINE_METADATA_PASS|PRINT_AUDIT_[A-Z_]+_PASS (?:count|tables)=\d+|SQLCIPHER_WRONG_KEY_DENIED_PASS|NONEMPTY_BASELINE_REFUSED_PASS|SYNTHETIC_FIXTURE_FK_INTEGRITY_PASS|FRESH_SQLCIPHER_BASELINE_PASS tables=\d+ revision=[a-z0-9]+ users=\d+ patients=\d+|R22_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R22_[A-Z_]+|ERRNO \d+|WINERROR \d+))")
        for line in p.stdout.splitlines()+p.stderr.splitlines():
            if allowed.fullmatch(line):
                print(line,flush=True)
        print("R22DIAG_BASELINE_EXIT "+str(p.returncode),flush=True)
        need(p.returncode==0 and "PINNED_FONT_ASSETS_PASS 12 faces + notice" in p.stdout.splitlines() and "FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0" in p.stdout.splitlines(),"BASELINE")
        print("R22_BASELINE_PASS",flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r23_ef","worker",group],
                         env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R23_"+x+"_PASS" for x in expected_markers(group)]
        expected.append("R23_"+group.upper()+"_COMPLETE_KEEP_HOLD")
        observed=[line for line in p.stdout.splitlines() if line in expected]
        for line in observed:
            print(line,flush=True)
        for line in p.stderr.splitlines():
            if re.fullmatch(r"R23_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R23_[A-Z_]+|ERRNO \d+|WINERROR \d+)",line):
                print(line,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R23_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if len(sys.argv)==3 and sys.argv[1]=="worker" and sys.argv[2] in ("clinical","catalog","agenda","finance","effects","assignment"):
            worker(sys.argv[2])
        elif len(sys.argv)==2 and sys.argv[1] in ("clinical","catalog","agenda","finance","effects","assignment"):
            launch(sys.argv[1])
        else:
            raise AssertionError("R23_GROUP")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print( "R23_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print( "R23_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        for attr,label in (("errno","ERRNO"),("winerror","WINERROR")):
            number=getattr(exc,attr,None)
            if isinstance(number,int) and number>=0:
                print("R23_SAFE_"+label+" "+str(number),file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R23_[A-Z_]+",str(exc)):
            print( "R23_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
