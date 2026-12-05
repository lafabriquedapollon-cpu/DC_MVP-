"""Real Chromium + FastAPI + SQLCipher in disposable loopback-only LAB."""
import json,os,subprocess,threading,time
from pathlib import Path
import uvicorn
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from backend import database,models
from backend.main import app
from backend.models_clinical_p3 import PatientOdontogram
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.security import create_refresh_token
from backend.scripts.ci_v15_lot04_j4_http import token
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
        actor=db.get(models.User,ids['actor'])
        for user_id in (actor.id, actor.employer_id, ids['denied']):
            db.get(models.User,user_id).nom_complet=f'SYNTHETIC LAB USER {user_id}'
        db.add(models.CabinetConfig(owner_id=actor.employer_id,nom_cabinet='SYNTHETIC LAB',is_initialized=True))
        for patient in patients:
            db.add(PatientOdontogram(patient_id=patient,dentition_type="ADULT",state={"14":{f:"HEALTHY" for f in "MDOVP"}},revision=1,updated_by=ids["actor"]))
        db.commit()
    app.include_router(make_router())
    app.mount("/bridge-ui",StaticFiles(directory="frontend/labs/odontogram-bridge-http/dist",html=True),name="bridge-lab-ui")
    # Any recovered product SPA catch-all must not swallow this explicit LAB route.
    # Exact browser paths for the real App, served only by this disposable LAB.
    @app.get("/patients/{patient_id:int}",include_in_schema=False)
    def lab_patient_entry(patient_id:int):
        return FileResponse("frontend/labs/odontogram-bridge-http/dist/index.html",headers={"Cache-Control":"no-store"})
    @app.get("/login",include_in_schema=False)
    def lab_login_entry():
        return FileResponse("frontend/labs/odontogram-bridge-http/dist/index.html",headers={"Cache-Control":"no-store"})
    for prefix in ("/bridge-ui","/api/patients/bridge-lab/{patient_id}","/patients/{patient_id:int}","/login"):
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
            actor=db.get(models.User,ids['actor'])
            dossier_refresh=create_refresh_token(desktop_claims(db,actor))
            shell_token=token(db,actor)
            shell_refresh=create_refresh_token(desktop_claims(db,actor))
            fue_token=token(db,actor)
            fue_refresh=create_refresh_token(desktop_claims(db,actor))
        data=json.dumps(dict(token=ids['tok'],refresh=ids['refresh'],dossier_token=ids['fresh'],dossier_refresh=dossier_refresh,shell_token=shell_token,shell_refresh=shell_refresh,fue_token=fue_token,fue_refresh=fue_refresh,denied_token=ids['denied_tok'],station=ids['raw'],cookie=WORKSTATION_COOKIE,patients=patients))
        run=subprocess.run(["node","frontend/labs/odontogram-bridge-http/test.mjs"],input=data,text=True,timeout=600)
        assert run.returncode==0,"browser qualification failed"
    finally:
        server.should_exit=True
        worker.join(20)
        assert not worker.is_alive()
    with database.SessionLocal() as db:
        assert db.query(models.AuditLog).filter_by(action="BRIDGE_SNAPSHOT_WRITE").count()==4
        assert db.query(PatientOdontogram).filter(PatientOdontogram.patient_id.in_(patients),PatientOdontogram.revision==1).count()==2
        assert db.query(models.AuditLog).filter_by(resource_type="PatientOdontogram").count()==0, "Rejected legacy write must not create success audit"
    with database.engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert c.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("BRIDGE_UI_DB_AUDIT_INTEGRITY_PASS",flush=True)
if __name__=="__main__":main()
