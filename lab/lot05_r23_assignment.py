"""R23 residual assignment LAB: independently verify the real GET fails closed.

Regression for the narrowly scoped GET fix; no patient data, migration,
permissions or admission expansion.
A FK-valid cross-tenant corruption is injected only in a disposable copy.
"""
import shutil
from datetime import datetime
from pathlib import Path
from lab.lot05_r23_ef import need,mark
from lab.lot05_r23_extensions import check_queries,negative_cases

TABLES=("patient_practitioner_assignments",)
DEPS=set()
SEMANTIC=("ASSIGNMENT_READ","ASSIGNMENT_POLICY_NEGATIVES","ASSIGNMENT_RELATIONS",
          "ASSIGNMENT_NEGATIVE_ROLLBACK","ASSIGNMENT_GET_FAIL_CLOSED",
          "QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")

def seed(db):
    from backend import models
    from backend.models_clinic_p2 import PatientPractitionerAssignment
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    owners=[]
    now=datetime(2026,1,2,12)
    for i in (1,2):
        owner=_make_user(db,f"r23-assign-owner-{i}@example.invalid")
        practitioner=_make_user(db,f"r23-assign-dentist-{i}@example.invalid",owner.id)
        patient=_make_patient(db,owner.id,f"R23-ASSIGN-{i}")
        owners.append({"tenant":owner.id,"patient":patient.id,"practitioner":practitioner.id,
                       "row":i,"tag":f"SYNTHETIC-{i}"})
        db.add(PatientPractitionerAssignment(id=i,patient_id=patient.id,employer_id=owner.id,
                   practitioner_id=practitioner.id if i==1 else None,updated_by=owner.id,updated_at=now))
    db.commit()
    return owners

def relations(c):
    check_queries(c,{
      "ASSIGN_PATIENT_SCOPE":"SELECT 1 FROM patient_practitioner_assignments a JOIN patients p ON a.patient_id=p.id WHERE a.employer_id<>p.employer_id",
      "ASSIGN_PRACTITIONER_SCOPE":"SELECT 1 FROM patient_practitioner_assignments a JOIN users u ON a.practitioner_id=u.id WHERE a.employer_id<>coalesce(u.employer_id,u.id) OR u.is_active<>1 OR u.role<>'DENTISTE' OR u.approval_status<>'approved'",
      "ASSIGN_ACTOR_SCOPE":"SELECT 1 FROM patient_practitioner_assignments a JOIN users u ON a.updated_by=u.id WHERE a.employer_id<>coalesce(u.employer_id,u.id)",
    })

def consumer_checks(db,owners):
    from backend import models
    from backend.routers.patient_practitioner_p2 import get_patient_practitioner,list_patient_practitioners
    from backend.services.practitioner_policy import validate_practitioner
    from fastapi import HTTPException
    for d,other in ((owners[0],owners[1]),(owners[1],owners[0])):
        owner=db.get(models.User,d["tenant"])
        expected=d["practitioner"] if d["row"]==1 else None
        result=get_patient_practitioner(d["patient"],db,owner)
        need(result["patient_id"]==d["patient"] and
             (result["practitioner"]["id"] if result["practitioner"] else None)==expected,"ASSIGNMENT_READ")
        directory={item["id"] for item in list_patient_practitioners(db,owner)}
        need(d["practitioner"] in directory and other["practitioner"] not in directory,"ASSIGNMENT_DIRECTORY")
        need(validate_practitioner(db,d["tenant"],d["practitioner"]).id==d["practitioner"],"ASSIGNMENT_POLICY")
        try:
            validate_practitioner(db,d["tenant"],other["practitioner"])
        except HTTPException as exc:
            need(exc.status_code==403,"ASSIGNMENT_POLICY_REASON")
        else:
            raise AssertionError("R23_ASSIGNMENT_POLICY_ACCEPTED")
    mark("ASSIGNMENT_READ")
    mark("ASSIGNMENT_POLICY_NEGATIVES")

def negative_scope(root,restored,key,owners):
    from backend import models,database
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from backend.routers.patient_practitioner_p2 import get_patient_practitioner
    from fastapi import HTTPException
    from sqlalchemy import create_engine,text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    a,b=owners
    negative_cases(root,restored,key,relations,(
        ("UPDATE patient_practitioner_assignments SET employer_id=? WHERE id=1",(b["tenant"],),"ASSIGN_PATIENT_SCOPE"),
        ("UPDATE patient_practitioner_assignments SET practitioner_id=? WHERE id=1",(b["practitioner"],),"ASSIGN_PRACTITIONER_SCOPE"),
        ("UPDATE patient_practitioner_assignments SET updated_by=? WHERE id=1",(b["tenant"],),"ASSIGN_ACTOR_SCOPE"),
    ),"ASSIGNMENT_NEGATIVE_ROLLBACK")
    with pair._scratch_directory(prefix=".r23-assignment-consumer-",dir=root) as tmp:
        copy=Path(tmp)/"negative.db"
        shutil.copyfile(restored,copy)
        original=offline.inventory(copy,key,check_scope=False)
        def connect():
            c=pair._open_db(copy,key)
            c.execute("PRAGMA foreign_keys=ON")
            return c
        engine=create_engine(database.engine.url.set(database=str(copy)),module=cipher,
                  creator=connect,poolclass=NullPool,hide_parameters=True)
        cases=(
            ("UPDATE patient_practitioner_assignments SET practitioner_id=:p WHERE id=1",
             {"p":b["practitioner"]},"ASSIGNMENT_CROSS_TENANT_EXPOSED"),
            ("UPDATE users SET is_active=0 WHERE id=:p",
             {"p":a["practitioner"]},"ASSIGNMENT_INACTIVE_EXPOSED"),
            ("UPDATE users SET approval_status='pending' WHERE id=:p",
             {"p":a["practitioner"]},"ASSIGNMENT_UNAPPROVED_EXPOSED"),
            ("UPDATE users SET role='ADMIN' WHERE id=:p",
             {"p":a["practitioner"]},"ASSIGNMENT_NON_DENTIST_EXPOSED"),
        )
        try:
            for sql,params,reason in cases:
                with Session(engine) as db:
                    try:
                        need(db.execute(text(sql),params).rowcount==1,"ASSIGNMENT_CORRUPTION")
                        need(db.execute(text("PRAGMA foreign_key_check")).first() is None,"ASSIGNMENT_FK_VALID")
                        owner=db.get(models.User,a["tenant"])
                        result=get_patient_practitioner(a["patient"],db,owner)
                        need(result=={"patient_id":a["patient"],"practitioner":None},reason)
                        # The GET must not clear or rewrite the historical assignment.
                        retained=db.execute(text("SELECT practitioner_id FROM patient_practitioner_assignments WHERE id=1")).scalar_one()
                        expected=b["practitioner"] if reason=="ASSIGNMENT_CROSS_TENANT_EXPOSED" else a["practitioner"]
                        need(retained==expected,"ASSIGNMENT_READ_MUTATION")
                    finally:
                        db.rollback()
                need(offline.inventory(copy,key,check_scope=False)==original,"ASSIGNMENT_CONSUMER_ROLLBACK")
                with Session(engine) as db:
                    owner=db.get(models.User,a["tenant"])
                    result=get_patient_practitioner(a["patient"],db,owner)
                    need(result["practitioner"]["id"]==a["practitioner"],"ASSIGNMENT_POSITIVE_AFTER_ROLLBACK")
        finally:
            engine.dispose()
    mark("ASSIGNMENT_GET_FAIL_CLOSED")
