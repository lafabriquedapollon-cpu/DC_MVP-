"""Real Chromium + FastAPI + SQLCipher in disposable loopback-only LAB."""
import json,os,subprocess,threading,time
from pathlib import Path
import uvicorn
from fastapi.staticfiles import StaticFiles
from backend import database,models
from backend.main import app
from backend.models_clinical_p3 import PatientOdontogram
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.security import create_refresh_token
from backend.services.signup_email_otp_rehearsal import desktop_claims
from backend.services import odontogram_bridges_lab as b
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts.j6_bridge_http_lab_router import make_router

def main():
    b.guard()
    b.install_schema()
    ids=j4.seed(email_domain="example.com")
    patients=[ids["patient"],ids["second"]]
    with database.SessionLocal() as db:
        for patient in patients:
            db.add(PatientOdontogram(patient_id=patient,dentition_type="ADULT",state={"14":{f:"HEALTHY" for f in "MDOVP"}},revision=1,updated_by=ids["actor"]))
        db.commit()
    app.include_router(make_router())
    app.mount("/bridge-ui",StaticFiles(directory="frontend/labs/odontogram-bridge-http/dist",html=True),name="bridge-lab-ui")
    # Any recovered product SPA catch-all must not swallow this explicit LAB route.
    for prefix in ("/bridge-ui","/api/patients/bridge-lab/{patient_id}"):
        selected=[r for r in app.router.routes if getattr(r,"path",None)==prefix]
        for r in selected: app.router.routes.remove(r)
        app.router.routes[0:0]=selected
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=5173,lifespan="off",access_log=False,log_level="warning",proxy_headers=False))
    worker=threading.Thread(target=server.run,daemon=True)
    worker.start()
    try:
        deadline=time.monotonic()+20
        while not server.started and worker.is_alive() and time.monotonic()<deadline:time.sleep(.05)
        assert server.started and worker.is_alive()
        with database.SessionLocal() as db:
            dossier_refresh=create_refresh_token(desktop_claims(db,db.get(models.User,ids['actor'])))
        data=json.dumps(dict(token=ids['tok'],refresh=ids['refresh'],dossier_token=ids['fresh'],dossier_refresh=dossier_refresh,station=ids['raw'],cookie=WORKSTATION_COOKIE,patients=patients))
        run=subprocess.run(["node","frontend/labs/odontogram-bridge-http/test.mjs"],input=data,text=True,timeout=300)
        assert run.returncode==0,"browser qualification failed"
    finally:
        server.should_exit=True
        worker.join(20)
        assert not worker.is_alive()
    with database.SessionLocal() as db:
        assert db.query(models.AuditLog).filter_by(action="BRIDGE_SNAPSHOT_WRITE").count()==4
        assert db.query(PatientOdontogram).filter(PatientOdontogram.patient_id.in_(patients),PatientOdontogram.revision==1).count()==2
    with database.engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert c.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("BRIDGE_UI_DB_AUDIT_INTEGRITY_PASS",flush=True)
if __name__=="__main__":main()
