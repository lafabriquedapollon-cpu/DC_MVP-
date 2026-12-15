"""D5 R8: real application middleware/routes, JWT login/logout, fresh SQLCipher.
R6 route and harness assets mounted only in this isolated process. No lifespan,
full frontend/auth store, production activation or physical device qualification."""
import os, secrets, sqlite3, socket, threading, time, hashlib
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
path=root/"r6-fresh.db"
assert os.environ["GITHUB_ACTIONS"]=="true"
assert root.parent==Path(os.environ["RUNNER_TEMP"]).resolve() and root.name.startswith("dc-r6auth.")
assert os.environ["ENVIRONMENT"]=="test" and os.environ["DATABASE_URL"]=="sqlite:///"+str(path)
assert not path.exists() and not path.is_symlink()
import sqlalchemy as sa
import httpx, uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from lab.lot07_d5_integrated_browser import run_integrated
from lab.lot07_d5_screen_fixture import install_screen_fixture
from playwright.sync_api import sync_playwright
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed, DEV_BOOTSTRAP
assert assert_runtime_startup_allowed(settings)==DEV_BOOTSTRAP
from backend.main import app as registry_app
from backend import models, database
from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
from backend.security import create_access_token, get_password_hash
from backend.services.signup_email_otp_rehearsal import desktop_claims
from backend.routers import auth, patients, workstation_mode, ortho_presenter_sandbox, ortho_presenter_authority
from backend.routers.workstation_mode import WORKSTATION_COOKIE,_token_hash

app=registry_app
unmounted=not any("/presenter-authority/" in getattr(r,"path","") for r in app.routes)
assert unmounted
original_route_count=len(app.routes)
app.include_router(ortho_presenter_authority.router,prefix="/api/ortho")
ALT03 = os.environ.get("DC_D5_ALT03") == "1"
R3 = os.environ.get("DC_D5_R3") == "1"
assert not R3 or ALT03
if ALT03:
    from lab.lot07_d5_lease_http import router as lease_router, run_lease_tests
    assert not any("/presenter-lease/" in getattr(r,"path","") for r in app.routes)
    app.include_router(lease_router,prefix="/api/ortho")
else:
    app.mount("/d5-integrated",StaticFiles(directory=Path(os.environ["RUNNER_TEMP"],"d5-integrated-dist"),html=True),name="d5-integrated-lab")
@app.get("/d5-lab")
def index():
    return HTMLResponse("<!doctype html><html><body><div id='root'></div><script type='module' src='/d5-lab-controller.js'></script></body></html>")
@app.get("/d5-lab-controller.js")
def js():
    return Response(Path(os.environ["RUNNER_TEMP"],"r6-controller.js").read_text(),media_type="text/javascript")
# Explicit lab endpoints precede any SPA catch-all; existing routes/middleware unchanged.
app.router.routes[:]=app.router.routes[original_route_count:]+app.router.routes[:original_route_count]
results={}
login_password=secrets.token_urlsafe(24)
def check(name,condition):
    assert name not in results
    results[name]=bool(condition)
    print("D5_AUTH_"+name+"="+("PASS" if condition else "FAIL"),flush=True)
    assert condition,name
def account(db,label,employer=None,permissions=None):
    row=models.User(email="d5-"+label+"@example.com",hashed_password="SYNTHETIC-NOT-A-LOGIN",
        role=models.UserRole.DENTISTE,is_active=True,is_licensed=True,
        approval_status=models.ApprovalStatus.APPROVED.value,employer_id=employer,permissions=permissions)
    db.add(row);db.flush()
    # Validate synthetic fixture against the exact response schema before the HTTP gate.
    from backend.schemas.auth import UserOut
    UserOut(id=row.id,email=row.email,role='DENTISTE',is_active=True,employer_id=employer,permissions=permissions)
    return row
def station(db,owner,mode="cabinet",revoked=False):
    raw=secrets.token_hex(32)
    row=models.WorkstationMode(id=str(uuid4()),employer_id=owner.id,token_hash=_token_hash(raw),
        display_name="D5-SYNTHETIC",default_experience=mode,
        revoked_at=datetime.now(timezone.utc).replace(tzinfo=None) if revoked else None)
    db.add(row);db.flush();return row.id,raw
def patient_case(db,owner,label):
    p=models.Patient(nom="SYNTHETIC-"+label,prenom="LAB",numero_dossier="D5-LAB-"+label,date_naissance=datetime(2000,1,1),sexe="M",employer_id=owner.id)
    db.add(p);db.flush()
    c=models.OrthoCase(employer_id=owner.id,patient_id=p.id,started_at=datetime(2025,1,1),lifecycle_status="ACTIVE",created_by=owner.id)
    db.add(c);db.flush()
    for i in range(3):
        date=datetime(2025,1,i+1,12)
        point=models.OrthoTimepoint(ortho_case_id=c.id,employer_id=owner.id,patient_id=p.id,ordinal=i,occurred_at=date,created_by=owner.id)
        ceph=models.CephaloAnalysis(patient_id=p.id,image_original_path="SYNTHETIC-NO-MEDIA",landmarks_data={},angles_data={},is_calibrated=False,created_at=date)
        db.add_all([point,ceph]);db.flush()
        db.add(models.OrthoTimepointEvidence(ortho_timepoint_id=point.id,employer_id=owner.id,patient_id=p.id,cephalo_analysis_id=ceph.id,created_by=owner.id))
    db.flush();return p.id,c.id
def token(db,u):return create_access_token(desktop_claims(db,u))
def hdr(t,raw):
    return {"Authorization":"Bearer "+t,"Cookie":WORKSTATION_COOKIE+"="+raw}
def request(route,h=None):
    with httpx.Client(base_url=base,timeout=15,trust_env=False) as c:
        return c.get("/api"+route,headers=h)
def code(route,h,expected):return request(route,h).status_code==expected
def clinical_digest():
    names=["patients","ortho_cases","ortho_timepoints","ortho_timepoint_evidences","cephalo_analyses"]
    with database.engine.connect() as c:
        return hashlib.sha256(repr([(n,sorted(map(repr,c.execute(sa.text('SELECT * FROM "'+n+'"')).fetchall()))) for n in names]).encode()).hexdigest()
def browser_context(browser,t,raw,pid):
    ctx=browser.new_context()
    install_screen_fixture(ctx)
    ctx.add_cookies([{"name":"access_token","value":t,"url":base,"httpOnly":True},{"name":WORKSTATION_COOKIE,"value":raw,"url":base,"httpOnly":True}])
    page=ctx.new_page();page.goto(base+"/d5-lab?patient="+str(pid))
    page.get_by_role("button",name="Ouvrir sur un autre écran").wait_for(timeout=12000)
    return ctx,page
def open_child(page):
    with page.expect_popup(timeout=12000) as info:
        page.get_by_role("button",name="Ouvrir sur un autre écran").click()
    child=info.value
    child.get_by_test_id("r6d-readonly-presenter").wait_for(timeout=5000)
    return child
def wait_close(child):
    if not child.is_closed():child.wait_for_event("close",timeout=18000)
    return child.is_closed()
server=None;worker=None
try:
    engine=database.engine
    assert registry_app is not None and engine.dialect.driver=="pysqlcipher" and Path(engine.url.database).resolve()==path
    register_operator_baseline_metadata(models.Base.metadata)
    with engine.begin() as c:
        assert c.execute(sa.text("PRAGMA cipher_version")).scalar()
        assert c.execute(sa.text("PRAGMA foreign_keys")).scalar()==1
        assert bootstrap_empty_sqlite_to_head(c,models.Base.metadata,[CURRENT_ALEMBIC_HEAD])
    assert_database_at_current_head(engine)
    with sqlite3.connect(path) as plain:
        try:plain.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError:encrypted=True
        else:encrypted=False
    check("FRESH_SQLCIPHER",encrypted)
    with database.SessionLocal() as db:
        a=account(db,"a");b=account(db,"b")
        actor=account(db,"actor",a.id,{"patients":True,"clinical":True,"cephalo":True})
        limited=account(db,"limited",a.id,{"patients":True,"clinical":False})
        denied=account(db,"denied",a.id,{"patients":False,"clinical":False})
        clinical_only=account(db,"clinical-only",a.id,{"patients":False,"clinical":True})
        actor.hashed_password=get_password_hash(login_password)
        aid=actor.id;tenant_id=a.id
        p,cid=patient_case(db,a,"A")
        p2,cid2=patient_case(db,a,"A2")
        fp,fc=patient_case(db,b,"B")
        sid,raw=station(db,a);sid2,raw2=station(db,a)
        fsid,fraw=station(db,b);_,locked=station(db,a,"station");_,revoked=station(db,a,revoked=True)
        t,ft,lt,dt,ct=(token(db,u) for u in (actor,b,limited,denied,clinical_only))
        alien_source=models.CephaloAnalysis(patient_id=fp,image_original_path="SYNTHETIC-UNLINKED",landmarks_data={},angles_data={},is_calibrated=False)
        db.add(alien_source);db.flush();alien_id=alien_source.id
        db.commit()
    before=clinical_digest()
    check("SERVER_CANDIDATE_NOT_MOUNTED_IN_PRODUCT",unmounted)
    sock=socket.socket();sock.bind(("127.0.0.1",8005));sock.listen(128)
    base="http://127.0.0.1:"+str(sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(app,log_level="critical",access_log=False,lifespan="off"))
    worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
    end=time.monotonic()+15
    while not server.started and time.monotonic()<end:time.sleep(.05)
    assert server.started
    h=hdr(t,raw);route=f"/patients/{p}/ortho-case";cp=route+f"/{cid}"
    comp=cp+"/compare?from_ordinal=0&to_ordinal=1"
    profile=request("/auth/me",h)
    print("D5_AUTH_PROFILE_HTTP_STATUS="+str(profile.status_code),flush=True)
    check("REAL_JWT_PROFILE",profile.status_code==200 and profile.json()["id"]==aid and profile.json()["permissions"]["clinical"] is True)
    boot=request("/workstation/bootstrap",h)
    check("REAL_COOKIE_BOUND_POSTE",boot.status_code==200 and boot.json()["workstationId"]==sid and boot.json()["defaultExperience"]=="cabinet")
    case=request(route,h);points=request(cp+"/timepoints",h);comparison=request(comp,h)
    check("CANONICAL_REAL_TRIPLE",case.status_code==200 and case.json()["id"]==cid and points.status_code==200 and [x["ordinal"] for x in points.json()]==[0,1,2] and all(len(x["evidences"])==1 for x in points.json()) and comparison.status_code==200 and comparison.json()["interpretation_policy"]=="NUMERIC_ONLY_CLINICIAN_INTERPRETATION")
    check("NO_TOKEN_DENIED",all(code(x,None,401) for x in (route,cp+"/timepoints",comp)))
    check("PATIENT_PERMISSION_DENIED",all(code(x,hdr(dt,raw),403) for x in (route,cp+"/timepoints",comp)))
    check("FOREIGN_TENANT_DENIED",all(code(x,hdr(ft,fraw),403) for x in (route,cp+"/timepoints",comp)))
    check("FOREIGN_CASE_DENIED",code(route+f"/{fc}/timepoints",h,404) and code(route+f"/{fc}/compare?from_ordinal=0&to_ordinal=1",h,404))
    check("FOREIGN_COOKIE_DENIED",code(comp,hdr(t,fraw),423) and request("/workstation/bootstrap",hdr(t,fraw)).json()["workstationId"] is None)
    check("LOCKED_POSTE_DENIED",code(comp,hdr(t,locked),423))
    check("REVOKED_POSTE_DENIED",code(comp,hdr(t,revoked),423))
    # Existing routes require patients, not clinical. R6 itself must deny the
    # presentation, based on the genuine backend profile, not pretend 403 here.
    limited_profile=request("/auth/me",hdr(lt,raw)).json()
    check("CLINICAL_PERMISSION_PROFILE",limited_profile["permissions"]["clinical"] is False and code(comp,hdr(lt,raw),200))
    authority_route=f"/ortho/presenter-authority/{p}/{cid}?from_ordinal=0&to_ordinal=1"
    ar=request(authority_route,h)
    body=ar.json()
    expected_projection={"pair":[0,1],"points":[{"ordinal":i,"occurred_at":f"2025-01-0{i+1}T12:00:00","sources":[{"kind":"CEPHALO"}]} for i in range(3)]}
    check("SERVER_AUTHORITY_MINIMAL",ar.status_code==200 and body=={"scope":{"actorId":str(aid),"tenantId":str(tenant_id),"workstationId":sid},"projection":expected_projection} and "no-store" in ar.headers.get("cache-control",""))
    check("REAL_MAIN_SECURITY_HEADERS",ar.headers.get("x-content-type-options")=="nosniff" and ar.headers.get("x-frame-options")=="DENY" and ar.headers.get("referrer-policy")=="no-referrer")
    with httpx.Client(base_url=base,timeout=15,trust_env=False) as client:
        allowed=client.options("/api"+authority_route,headers={"Origin":"http://127.0.0.1:5173","Access-Control-Request-Method":"GET"})
        refused=client.options("/api"+authority_route,headers={"Origin":"https://untrusted.example.com","Access-Control-Request-Method":"GET"})
        check("REAL_MAIN_CORS",allowed.status_code==200 and allowed.headers.get("access-control-allow-origin")=="http://127.0.0.1:5173" and refused.status_code==400 and "access-control-allow-origin" not in refused.headers)
        bad=client.post("/api/auth/login",data={"username":"d5-actor@example.com","password":"SYNTHETIC-WRONG-PASSWORD"})
        check("REAL_LOGIN_WRONG_PASSWORD_DENIED",bad.status_code==401 and "access_token" not in client.cookies)
    check("SERVER_CLINICAL_DENIED",code(authority_route,hdr(lt,raw),403))
    check("SERVER_PATIENTS_DENIED",code(authority_route,hdr(ct,raw),403))
    check("SERVER_NO_JWT",code(authority_route,None,401))
    check("SERVER_FOREIGN_TENANT",code(authority_route,hdr(ft,fraw),403))
    check("SERVER_FOREIGN_CASE",code(f"/ortho/presenter-authority/{p}/{fc}?from_ordinal=0&to_ordinal=1",h,404))
    check("SERVER_FOREIGN_POSTE",code(authority_route,hdr(t,fraw),423))
    check("SERVER_REVOKED_POSTE",code(authority_route,hdr(t,revoked),423))
    check("SERVER_LOCKED_POSTE",code(authority_route,hdr(t,locked),423))
    check("SERVER_NO_POSTE",code(authority_route,{"Authorization":"Bearer "+t},423))
    check("SERVER_BAD_PAIR",code(f"/ortho/presenter-authority/{p}/{cid}?from_ordinal=2&to_ordinal=0",h,422))
    ar2=request(authority_route,hdr(t,raw2))
    check("SERVER_SCOPE_SWITCH",ar2.status_code==200 and ar2.json()=={"scope":{"actorId":str(aid),"tenantId":str(tenant_id),"workstationId":sid2},"projection":expected_projection})
    with database.SessionLocal() as db:
        tp=db.query(models.OrthoTimepoint).filter_by(patient_id=p,ordinal=2).one()
        evidence=tp.evidences[0];eid=evidence.id;original_source=evidence.cephalo_analysis_id
        evidence.cephalo_analysis_id=alien_id;db.commit()
    check("SERVER_FOREIGN_CANONICAL_SOURCE_DENIED",code(authority_route,h,409))
    with database.SessionLocal() as db:
        db.get(models.OrthoTimepointEvidence,eid).cephalo_analysis_id=original_source
        db.get(models.Patient,p).deleted_at=datetime(2026,1,1);db.commit()
    check("SERVER_SOFT_DELETED_PATIENT_DENIED",code(authority_route,h,404))
    with database.SessionLocal() as db:
        db.get(models.Patient,p).deleted_at=None;db.commit()
    # Patient/clinical rows were temporarily mutated only in these synthetic
    # negative fixtures. The original snapshot is restored before browser tests.
    check("SERVER_FIXTURE_RESTORED",clinical_digest()==before)
    if ALT03:
        if R3:
            from lab.lot07_d5_lease_http import run_native_binding
            run_native_binding(base,raw,login_password,p,cid,aid,clinical_digest,before)
        else:
            run_lease_tests(base,h,hdr,t,raw,raw2,ft,fraw,lt,p,cid,p2,cid2,
                            aid,sid,login_password,token,clinical_digest,before)
        with engine.connect() as conn:
            assert conn.execute(sa.text("PRAGMA integrity_check")).scalar()=="ok"
            assert not conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
        raise SystemExit(0)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        ctx,page=browser_context(browser,lt,raw,p)
        check("REAL_PROFILE_CLINICAL_UI_DENIAL",page.get_by_role("button",name="Ouvrir sur un autre écran").is_disabled() and len(ctx.pages)==1)
        ctx.close()
        ctx,page=browser_context(browser,t,raw,p)
        with page.expect_response(lambda r:"/presenter-authority/" in r.url and r.status==200,timeout=12000) as authority_response:
            child=open_child(page)
        check("BROWSER_DEDICATED_REAL_AUTHORITY",authority_response.value.json()["projection"]==expected_projection)
        check("REAL_BACKEND_REACT_POPUP",child.locator("article").count()==3 and child.evaluate("self.origin")== "null")
        wire=page.evaluate("window.labWire")
        check("REAL_BACKEND_WIRE_MINIMAL",len(wire)==1 and set(wire[0]["snapshot"])=={"pair","points"} and all(set(s)=={"kind"} for x in wire[0]["snapshot"]["points"] for s in x["sources"]))
        check("WIRE_EQUALS_SERVER_PROJECTION",wire[0]["snapshot"]==expected_projection)
        # Revocation of the actual database permission, no mock response.
        with database.SessionLocal() as db:
            row=db.get(models.User,aid);row.permissions={"patients":True,"clinical":False};db.commit()
        check("SERVER_PERMISSION_REVOKED",code(authority_route,h,403))
        check("DB_PERMISSION_REVOCATION_CLOSE",wait_close(child) and page.evaluate("window.labWire.length")==1)
        ctx.close()
        with database.SessionLocal() as db:
            db.get(models.User,aid).permissions={"patients":True,"clinical":True,"cephalo":True};db.commit()
        ctx,page=browser_context(browser,t,raw2,p);child=open_child(page)
        with database.SessionLocal() as db:
            db.get(models.WorkstationMode,sid2).revoked_at=datetime.now(timezone.utc).replace(tzinfo=None);db.commit()
        check("SERVER_POSTE_REVOKED_RUNTIME",code(authority_route,hdr(t,raw2),423))
        check("DB_POSTE_REVOCATION_CLOSE",wait_close(child) and page.evaluate("window.labWire.length")==1 and code(comp,hdr(t,raw2),423))
        ctx.close()
        # Real login through application middleware; only enrolled synthetic
        # workstation cookie is supplied by the harness, not access/refresh.
        ctx=browser.new_context()
        install_screen_fixture(ctx)
        ctx.add_cookies([{"name":WORKSTATION_COOKIE,"value":raw,"url":base,"httpOnly":True}])
        login=ctx.request.post(base+"/api/auth/login",form={"username":"d5-actor@example.com","password":login_password})
        cookies={c["name"]:c for c in ctx.cookies()}
        check("REAL_LOGIN_HTTPONLY_COOKIES",login.status==200 and all(cookies.get(k,{}).get("httpOnly") is True for k in ("access_token","refresh_token")))
        tokens=login.json()
        check("REAL_LOGIN_COOKIE_PROFILE",ctx.request.get(base+"/api/auth/me").json()["id"]==aid)
        page=ctx.new_page();page.goto(base+"/d5-lab?patient="+str(p))
        page.get_by_role("button",name="Ouvrir sur un autre écran").wait_for(timeout=12000)
        child=open_child(page)
        check("REAL_LOGIN_TO_PRESENTATION",page.evaluate("window.labWire[0].snapshot")==expected_projection and child.locator("article").count()==3)
        logged_out=ctx.request.post(base+"/api/auth/logout",data={"refresh_token":tokens["refresh_token"]})
        check("REAL_LOGOUT_CLEARS_COOKIES",logged_out.status==204 and not ({"access_token","refresh_token"} & {c["name"] for c in ctx.cookies()}))
        check("REAL_LOGOUT_REPLAY_DENIED",code(authority_route,hdr(tokens["access_token"],raw),401))
        check("REAL_LOGOUT_CLOSES_PRESENTATION",wait_close(child) and page.evaluate("window.labWire.length")==1)
        ctx.close();browser.close()
    run_integrated(base,p,p2,aid,raw,login_password,WORKSTATION_COOKIE,clinical_digest,before)
    engine.dispose()
    check("NO_CLINICAL_MUTATION",clinical_digest()==before)
    with engine.connect() as c:
        check("DB_INTEGRITY",c.execute(sa.text("PRAGMA integrity_check")).scalar()=="ok" and not c.execute(sa.text("PRAGMA foreign_key_check")).fetchall())
finally:
    if server:server.should_exit=True
    if worker:worker.join(timeout=10)
    database.engine.dispose()
print(f"D5_AUTH_TOTAL={sum(results.values())}/{len(results)}",flush=True)
assert len(results)==48 and all(results.values())
