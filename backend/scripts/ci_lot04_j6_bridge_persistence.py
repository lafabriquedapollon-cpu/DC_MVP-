"""Real SQLCipher B3 candidate qualification; fresh synthetic DB only."""
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sqlite3
from sqlalchemy import text, inspect
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException
from backend import database, models
from backend.models_clinical_p3 import PatientOdontogram
from backend.services import odontogram_bridges_lab as b
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture

rows=[]
def check(label, ok):
    rows.append({"label":label,"pass":bool(ok)})
    print("BRIDGE_PERSIST_CASE "+json.dumps(rows[-1]),flush=True)
    assert ok,label

def status(code, fn):
    try:
        fn()
    except HTTPException as exc:
        return exc.status_code == code
    return False

def payload(r=0, empty=False, gid="11111111-1111-4111-8111-111111111111"):
    return {"schema_version":1,"dentition_type":"ADULT","expected_revision":r,"groups":[] if empty else [{"group_id":gid,"members":[{"fdi":14,"role":"pillar"},{"fdi":15,"role":"pontic"},{"fdi":16,"role":"pillar"}]}]}

def race(actor,p,rev,remove=False):
    barrier=Barrier(2)
    def worker(i):
        barrier.wait(timeout=10)
        try:
            b.write(actor,p,payload(rev,empty=(remove and i==0),gid=("11111111-1111-4111-8111-111111111111" if i==0 else "22222222-2222-4222-8222-222222222222")))
            return 200
        except HTTPException as exc:
            return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(worker,range(2)))

def main():
    b.guard()
    with database.engine.connect() as c:
        check("real cipher and foreign keys",bool(c.exec_driver_sql("PRAGMA cipher_version").scalar_one()) and c.exec_driver_sql("PRAGMA foreign_keys").scalar_one()==1)
        check("no automatic schema install",not inspect(c).has_table(b.TABLE))
    b.install_schema()
    b.uninstall_empty_schema()
    with database.engine.connect() as c:
        check("empty migration rollback",not inspect(c).has_table(b.TABLE) and not c.execute(text("SELECT name FROM sqlite_master WHERE name LIKE 'bridge_v1_guard_%'")).fetchall())
    b.install_schema()
    with database.SessionLocal() as db:
        a=fixture._make_user(db,"bridge-owner-a@example.test")
        other=fixture._make_user(db,"bridge-owner-b@example.test")
        secretary=fixture._make_user(db,"bridge-secretary@example.test",a.id)
        secretary.role=models.UserRole.SECRETAIRE
        ids=[fixture._make_patient(db,a.id,"BRIDGE-"+str(i)).id for i in range(4)]
        outside=fixture._make_patient(db,other.id,"BRIDGE-OTHER").id
        owner,foreign,denied=a.id,other.id,secretary.id
        for p,kind in [(ids[0],"ADULT"),(ids[1],"ADULT"),(ids[2],"PEDIATRIC"),(outside,"ADULT")]:
            fdi="54" if kind=="PEDIATRIC" else "14"
            db.add(PatientOdontogram(patient_id=p,dentition_type=kind,state={fdi:{f:"HEALTHY" for f in "MDOVP"}},revision=1,updated_by=owner))
        db.commit()
    p,q,child,missing=ids
    names=("patient_odontograms","actes","payments","document_archives","treatment_master_plans")
    with database.SessionLocal() as db:
        before=fixture._table_snapshot(db,names)
    check("initial absent snapshot",b.read(owner,p) is None)
    check("pediatric rejected",status(409,lambda:b.write(owner,child,payload())))
    check("missing dentition rejected",status(409,lambda:b.write(owner,missing,payload())))
    check("clinical permission denied read/write",status(403,lambda:b.read(denied,p)) and status(403,lambda:b.write(denied,p,payload())))
    check("foreign cabinet denied read/write",status(403,lambda:b.read(foreign,p)) and status(403,lambda:b.write(foreign,p,payload())))
    created=b.write(owner,p,payload())
    check("create revision actor",created["revision"]==1 and created["updated_by"]==owner)
    database.engine.dispose()
    check("reopen persists exact snapshot",b.read(owner,p)==created)
    check("separate patient same cabinet",b.read(owner,q) is None)
    check("separate cabinet own patient",b.read(foreign,outside) is None)
    check("stale create rejected",status(409,lambda:b.write(owner,p,payload())))
    check("concurrent create CAS",race(owner,q,0)==[200,409] and b.read(owner,q)["revision"]==1)
    check("concurrent update CAS",race(owner,p,1)==[200,409] and b.read(owner,p)["revision"]==2)
    stable=b.read(owner,p)
    with database.SessionLocal() as db:
        b._stage(db,owner,p,payload(2,True))
        db.rollback()
    check("transaction rollback exact",b.read(owner,p)==stable)
    try:
        with database.engine.begin() as c:
            c.execute(text("UPDATE patient_odontograms SET dentition_type='PEDIATRIC' WHERE patient_id=:p"),{"p":p})
    except IntegrityError:
        check("legacy incompatible dentition blocked",True)
    else:
        check("legacy incompatible dentition blocked",False)
    removed=b.write(owner,p,payload(2,True))
    check("explicit removal preserves revision",removed["revision"]==3 and removed["snapshot"]["groups"]==[])
    check("stale resurrection rejected",status(409,lambda:b.write(owner,p,payload(2))))
    with database.SessionLocal() as db:
        check("clinical and financial rows unchanged",fixture._table_snapshot(db,names)==before)
    with database.engine.begin() as c:
        c.execute(text("UPDATE patient_odontograms SET dentition_type='PEDIATRIC' WHERE patient_id=:p"),{"p":p})
    check("empty bridge permits legacy dentition change",status(409,lambda:b.read(owner,p)))
    # Race a removal against a competing edit; either wins, never both.
    check("concurrent remove versus update CAS",race(owner,q,1,remove=True)==[200,409] and b.read(owner,q)["revision"]==2)
    # Concurrent first bridge versus switching the existing adult odontogram.
    barrier=Barrier(2)
    def create_bridge():
        barrier.wait(timeout=10)
        try:
            b.write(foreign,outside,payload())
            return 200
        except HTTPException as exc:
            return exc.status_code
    def switch_dentition():
        barrier.wait(timeout=10)
        try:
            with database.engine.begin() as c:
                c.execute(text("UPDATE patient_odontograms SET dentition_type='PEDIATRIC' WHERE patient_id=:p"),{"p":outside})
            return 200
        except IntegrityError:
            return 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        x=pool.submit(create_bridge)
        y=pool.submit(switch_dentition)
        outcomes=[x.result(timeout=20),y.result(timeout=20)]
    with database.engine.connect() as c:
        kind=c.execute(text("SELECT dentition_type FROM patient_odontograms WHERE patient_id=:p"),{"p":outside}).scalar_one()
        count=c.execute(text("SELECT count(*) FROM patient_odontogram_bridges_v1 WHERE patient_id=:p"),{"p":outside}).scalar_one()
    check("concurrent bridge and dentition exclusion",sorted(outcomes)==[200,409] and ((kind=="ADULT" and count==1) if outcomes[0]==200 else (kind=="PEDIATRIC" and count==0)))
    try:
        with database.engine.begin() as c:
            c.execute(text("DELETE FROM patient_odontograms WHERE patient_id=:p"),{"p":q})
    except IntegrityError:
        check("hard delete with bridge history denied",True)
    else:
        check("hard delete with bridge history denied",False)
    try:
        b.uninstall_empty_schema()
    except RuntimeError:
        check("nonempty revision history rollback refused",True)
    else:
        check("nonempty revision history rollback refused",False)
    with database.engine.connect() as c:
        check("cipher integrity and FK",c.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok" and not c.exec_driver_sql("PRAGMA foreign_key_check").fetchall())
    database.engine.dispose()
    try:
        with sqlite3.connect(database.engine.url.database) as c:
            c.execute("SELECT name FROM sqlite_master").fetchall()
    except sqlite3.DatabaseError:
        check("plaintext reader denied",True)
    else:
        check("plaintext reader denied",False)

if __name__=="__main__":
    try:
        main()
    finally:
        Path(os.environ["DC_EVIDENCE"],"bridge-persistence-results.json").write_text(json.dumps(rows,indent=2))
