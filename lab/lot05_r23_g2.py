"""R23 G2 synthetic catalog/preferences evidence; no release or activation."""
import json
import shutil
import hashlib
from contextlib import closing
from datetime import datetime
from pathlib import Path
from lab.lot05_r23_ef import need, mark
from lab.lot05_r22_iam import uid

TABLES=tuple(sorted("""
cabinet_catalog_acts cabinet_catalog_act_preferences cabinet_catalog_reference_state
cabinet_motifs cabinet_pathologies cabinet_specialties catalog_acts specialties pathologies
ngap_catalog_mappings cabinet_settings doctor_prescription_preferences doctor_act_correlations
doctor_act_habits doctor_medication_habits doctor_trigger_habits r5_desktop_preferences
""".split()))
DEPS={"workstation_modes"}
SEMANTIC=("CATALOG_SCOPE_READ","R5_PAYLOAD_READ","R5_PAYLOAD_NEGATIVES",
          "CATALOG_RELATIONS","CATALOG_NEGATIVE_ROLLBACK","QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")

def seed(db):
    from backend import models
    from backend.services import cabinet_catalog_store
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    from backend.routers.r5_preferences import PreferencePayload
    now=datetime(2026,1,2,12)
    owners=[]
    def insert(table,**values):
        db.execute(models.Base.metadata.tables[table].insert().values(**values))
    for i in (1,2):
        owner=_make_user(db,f"r23-catalog-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R23-CATALOG-{i}")
        t,p=owner.id,patient.id
        tag=f"SYNTHETIC-{i}"
        station=uid()
        owners.append({"tenant":t,"patient":p,"row":i,"tag":tag,"station":station})
        insert("specialties",id=i,name=tag)
        insert("pathologies",id=i,specialty_id=i,name=tag,is_active=False)
        insert("catalog_acts",id=i,specialty_id=i,name=tag,code=tag,base_price=12.25+i,is_active=False)
        insert("cabinet_specialties",id=i,employer_id=t,name=tag)
        insert("cabinet_pathologies",id=i,employer_id=t,specialty_id=i,name=tag,is_active=False)
        insert("cabinet_catalog_acts",id=i,employer_id=t,specialty_id=i,name=tag,
               code=tag,base_price=12.25+i,is_active=False,applicability_json="{}")
        insert("cabinet_catalog_act_preferences",employer_id=t,user_id=t,act_id=i,
               is_favorite=bool(i%2),usage_count=i,last_used_at=now)
        insert("cabinet_catalog_reference_state",employer_id=t,version=tag)
        insert("cabinet_motifs",id=i,public_id=uid(),employer_id=t,label=tag,
               category_id="CABINET",urgency="normal",is_active=False,created_at=now,updated_at=now)
        insert("ngap_catalog_mappings",id=i,catalog_act_id=i,code_kind="INTERNAL",
               reference_version=tag,mapping_rule_id=tag,verification_status="PRIMARY_HASH_PENDING",
               source_authority="SYNTHETIC-NOT-AUTHORITY",source_url="https://example.invalid/",
               requires_prior_approval=False,requires_radiograph=False,created_at=now)
        insert("cabinet_settings",id=i,employer_id=t,opening_time_morning="09:00",
               closing_time_morning="13:00",opening_time_afternoon="14:00",
               closing_time_afternoon="18:00",agenda_mode=models.AgendaMode.EXACT,
               is_continuous=False,use_tickets=False)
        insert("doctor_prescription_preferences",id=i,doctor_id=t,act_code=tag,
               label=tag,preference_type="PROTOCOL",is_favorite=False,usage_count=0,
               drugs_json={"items":[]},updated_at=now)
        insert("doctor_act_correlations",id=i,doctor_id=t,act_a=tag,act_b=tag+"-B",
               occurrence_count=i,last_detected=now)
        insert("doctor_act_habits",id=i,doctor_id=t,act_name=tag,base_price=12.25+i,
               usage_count=i,last_used=now)
        insert("doctor_medication_habits",id=i,doctor_id=t,medication_name=tag,
               dosage=None,posologie=None,usage_count=i,last_used=now)
        insert("doctor_trigger_habits",id=i,doctor_id=t,trigger_type="PHASE_END",
               context_key=tag,action_suggestion=tag,priority=i,is_active=False)
        insert("workstation_modes",id=station,employer_id=t,
               token_hash=hashlib.sha256(("synthetic-disabled-"+station).encode()).hexdigest(),
               default_experience="cabinet",revoked_at=now,mode_revision=0,
               created_at=now,updated_at=now)
        payload=PreferencePayload(version=1,tenantId=str(t),userId=str(t),
                   workstationId=station,signature="core",layout=None).model_dump()
        insert("r5_desktop_preferences",id=i,employer_id=t,user_id=t,
               workstation_id=station,payload=payload,previous_payload={**payload,"signature":"iconic"},
               revision=2,updated_at=now)
    db.commit()
    return owners

def relations(c):
    queries={
      "ACT_SCOPE":"SELECT 1 FROM cabinet_catalog_acts a JOIN cabinet_specialties s ON a.specialty_id=s.id WHERE a.employer_id<>s.employer_id",
      "PATH_SCOPE":"SELECT 1 FROM cabinet_pathologies a JOIN cabinet_specialties s ON a.specialty_id=s.id WHERE a.employer_id<>s.employer_id",
      "FAVORITE_SCOPE":"SELECT 1 FROM cabinet_catalog_act_preferences p JOIN cabinet_catalog_acts a ON p.act_id=a.id JOIN users u ON p.user_id=u.id WHERE p.employer_id<>a.employer_id OR p.employer_id<>coalesce(u.employer_id,u.id) OR p.usage_count<0",
      "R5_SCOPE":"SELECT 1 FROM r5_desktop_preferences p JOIN workstation_modes w ON p.workstation_id=w.id JOIN users u ON p.user_id=u.id WHERE p.employer_id<>w.employer_id OR p.employer_id<>coalesce(u.employer_id,u.id) OR p.revision<>2 OR w.revoked_at IS NULL",
      "NGAP_INERT":"SELECT 1 FROM ngap_catalog_mappings WHERE verification_status<>'PRIMARY_HASH_PENDING' OR source_hash IS NOT NULL OR validated_at IS NOT NULL OR validated_by_practitioner_id IS NOT NULL",
      "HABITS_INERT":"SELECT 1 FROM doctor_trigger_habits WHERE is_active<>0 UNION ALL SELECT 1 FROM doctor_prescription_preferences WHERE usage_count<>0 OR is_favorite<>0",
      "CATALOG_INERT":"SELECT 1 FROM cabinet_catalog_acts WHERE is_active<>0 OR base_price<0 UNION ALL SELECT 1 FROM catalog_acts WHERE is_active<>0 OR base_price<0",
    }
    for label,sql in queries.items():
        if c.execute(sql).fetchone() is not None:
            raise ValueError(label)
    for t,u,w,raw,old in c.execute("SELECT employer_id,user_id,workstation_id,payload,previous_payload FROM r5_desktop_preferences"):
        for body in (json.loads(raw),json.loads(old)):
            if (body["tenantId"],body["userId"],body["workstationId"])!=(str(t),str(u),w):
                raise ValueError("R5_JSON_SCOPE")

def consumer_checks(db,owners):
    from backend import models
    from backend.services import cabinet_catalog_store as store
    from backend.routers.r5_preferences import PreferencePayload,_validate_payload,_record
    from fastapi import HTTPException
    from pydantic import ValidationError
    for d,other in ((owners[0],owners[1]),(owners[1],owners[0])):
        i,t,station=d["row"],d["tenant"],d["station"]
        for table in (store.acts,store.pathologies,store.specialties):
            row=store.get_owned(db,table,i,t)
            need(row is not None and row["name"]==d["tag"],"G2_CATALOG_READ")
            need(store.get_owned(db,table,i,other["tenant"]) is None,"G2_CATALOG_CROSS_SCOPE")
        user=db.get(models.User,t)
        workstation=db.get(models.WorkstationMode,station)
        row=_record(db,user,workstation)
        need(row is not None and row.revision==2 and row.previous_payload["signature"]=="iconic"
             and _validate_payload(PreferencePayload.model_validate(row.payload),user,workstation)==row.payload,
             "G2_R5_READ")
        try:
            _validate_payload(PreferencePayload.model_validate({**row.payload,"tenantId":str(other["tenant"])}),user,workstation)
        except HTTPException as exc:
            need(exc.status_code==403,"G2_R5_SCOPE")
        else:
            raise AssertionError("R23_G2_R5_SCOPE_ACCEPTED")
        try:
            PreferencePayload.model_validate({**row.payload,"patientId":"FORBIDDEN"})
        except ValidationError:
            pass
        else:
            raise AssertionError("R23_G2_R5_EXTRA_ACCEPTED")
    for label in ("CATALOG_SCOPE_READ","R5_PAYLOAD_READ","R5_PAYLOAD_NEGATIVES"):
        mark(label)

def negative_scope(root,restored,key,owners):
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    with pair._scratch_directory(prefix=".r23-g2-negative-",dir=root) as tmp:
        path=Path(tmp)/"negative.db"
        shutil.copyfile(restored,path)
        before=offline.inventory(path,key,check_scope=False)
        a,b=owners
        cases=(
          ("UPDATE cabinet_catalog_acts SET specialty_id=2 WHERE id=1",(),"ACT_SCOPE"),
          ("UPDATE cabinet_pathologies SET specialty_id=2 WHERE id=1",(),"PATH_SCOPE"),
          ("UPDATE cabinet_catalog_act_preferences SET act_id=2 WHERE user_id=?",(a["tenant"],),"FAVORITE_SCOPE"),
          ("UPDATE r5_desktop_preferences SET workstation_id=? WHERE id=1",(b["station"],),"R5_SCOPE"),
          ("UPDATE doctor_trigger_habits SET is_active=1 WHERE id=1",(),"HABITS_INERT"),
          ("UPDATE cabinet_catalog_acts SET is_active=1 WHERE id=1",(),"CATALOG_INERT"),
        )
        with closing(pair._open_db(path,key)) as c:
            c.execute("PRAGMA foreign_keys=ON")
            relations(c)
            for sql,args,expected in cases:
                c.execute("BEGIN IMMEDIATE")
                try:
                    need(c.execute(sql,args).rowcount==1 and c.execute("PRAGMA foreign_key_check").fetchone() is None,"G2_NEGATIVE_FIXTURE")
                    try:
                        relations(c)
                    except ValueError as exc:
                        need(str(exc)==expected,"G2_NEGATIVE_REASON")
                    else:
                        raise AssertionError("R23_G2_NEGATIVE_ACCEPTED")
                finally:
                    c.rollback()
                relations(c)
        need(offline.inventory(path,key,check_scope=False)==before,"G2_ROLLBACK")
    mark("CATALOG_NEGATIVE_ROLLBACK")
