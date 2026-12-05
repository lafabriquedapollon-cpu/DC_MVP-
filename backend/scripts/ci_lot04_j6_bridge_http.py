"""B4-A real loopback HTTP on production app with explicit isolated LAB router."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from backend import database, models
from backend.main import app
from backend.models_clinical_p3 import PatientOdontogram
from backend.security import token_blacklist
from backend.services import odontogram_bridges_lab as b
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts.ci_lot04_j6_bridge_persistence import payload
from backend.scripts.j6_bridge_http_lab_router import PREFIX,make_router

rows=[]
def check(label,ok):
    rows.append({"label":label,"pass":bool(ok)})
    print("BRIDGE_HTTP_CASE "+json.dumps(rows[-1]),flush=True)
    assert ok,label
def main():
    b.guard()
    check("candidate absent from product routing",not any(str(getattr(r,"path","")).startswith(PREFIX) for r in app.routes))
    b.install_schema()
    ids=j4.seed()
    with database.SessionLocal() as db:
        for p in (ids["patient"],ids["second"],ids["foreign"]):
            db.add(PatientOdontogram(patient_id=p,dentition_type="ADULT",state={"14":{f:"HEALTHY" for f in "MDOVP"}},revision=1,updated_by=ids["actor"]))
        db.commit()
    app.include_router(make_router())
    url=PREFIX+"/"+str(ids["patient"])
    second=PREFIX+"/"+str(ids["second"])
    foreign=PREFIX+"/"+str(ids["foreign"])
    h=j4.headers(ids["tok"],ids["raw"])
    def count_audit():
        with database.SessionLocal() as db:
            return db.query(models.AuditLog).filter_by(action="BRIDGE_SNAPSHOT_WRITE").count()
    with j4.server() as client:
        def put(headers=h,body=None,path=url):
            return client.put(path,headers=headers,json=payload() if body is None else body)
        check("anonymous expired refresh denied",all(put(j4.headers(t,ids["raw"])).status_code==401 for t in (None,ids["expired"],ids["refresh"])))
        check("missing foreign locked station denied",all(put(j4.headers(ids["tok"],s)).status_code==423 for s in (None,ids["foreign_raw"],ids["locked"])))
        check("clinical RBAC denied",put(j4.headers(ids["denied_tok"],ids["raw"])).status_code==403)
        check("cross cabinet read and write denied",put(path=foreign).status_code==403 and client.get(foreign,headers=h).status_code==403)
        check("forged actor patient station denied",all(put(body=dict(payload(),**{k:1})).status_code==422 for k in ("actor_id","patient_id","workstation_id")))
        check("foreign origin denied",put(dict(h,Origin="https://invalid.example")).status_code==403)
        ambiguous=dict(h,Cookie=h["Cookie"]+"; access_token="+ids["fresh"],Origin="http://127.0.0.1:5173")
        check("ambiguous cookie denied",put(ambiguous).status_code==401)
        check("denials no bridge or success audit",client.get(url,headers=h).json() is None and count_audit()==0)
        r=put()
        saved=r.json()
        check("create with no-store",r.status_code==200 and saved["revision"]==1 and saved["updated_by"]==ids["actor"] and r.headers["cache-control"]=="no-store, private")
        check("separate patient and exact saved read",client.get(second,headers=h).json() is None and client.get(url,headers=h).json()==saved)
        check("stale write no duplicate audit",put().status_code==409 and count_audit()==1)
        with database.engine.begin() as c:
            c.exec_driver_sql("CREATE TRIGGER bridge_lab_fail_audit BEFORE INSERT ON audit_logs WHEN NEW.action='BRIDGE_SNAPSHOT_WRITE' BEGIN SELECT RAISE(ABORT,'synthetic audit failure'); END")
        check("audit failure rolls back snapshot",put(body=payload(1,True)).status_code==503 and client.get(url,headers=h).json()==saved and count_audit()==1)
        with database.engine.begin() as c:
            c.exec_driver_sql("DROP TRIGGER bridge_lab_fail_audit")
        r=put(body=payload(1,True))
        check("explicit removal and second audit",r.status_code==200 and r.json()["revision"]==2 and r.json()["snapshot"]["groups"]==[] and count_audit()==2)
        with database.SessionLocal() as db:
            token_blacklist.revoke(ids["tok"],db)
        check("revoked access denied",client.get(url,headers=h).status_code==401)
        with database.SessionLocal() as db:
            db.get(models.WorkstationMode,ids["station"]).revoked_at=datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        check("revoked workstation denied",client.get(url,headers=j4.headers(ids["fresh"],ids["raw"])).status_code==423)
    database.engine.dispose()
    with database.engine.connect() as c:
        check("SQLCipher integrity after HTTP",c.exec_driver_sql("PRAGMA cipher_version").scalar_one() and c.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok" and not c.exec_driver_sql("PRAGMA foreign_key_check").fetchall())
if __name__=="__main__":
    try:
        main()
    finally:
        Path(os.environ["DC_EVIDENCE"],"bridge-http-results.json").write_text(json.dumps(rows,indent=2))
