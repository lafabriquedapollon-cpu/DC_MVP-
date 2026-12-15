"""D5 R4: real React controller and sender, real HTTP shell, synthetic authority HTTP.
Not full application authentication/RBAC or workstation server proof."""
import asyncio, importlib.util, os, socket, threading, time
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
import uvicorn
from playwright.sync_api import sync_playwright
from lot07_d5_screen_fixture import install_screen_fixture

spec=importlib.util.spec_from_file_location("r6_shell","backend/routers/ortho_presenter_sandbox.py")
shell=importlib.util.module_from_spec(spec); spec.loader.exec_module(shell)
app=FastAPI()
app.include_router(shell.router,prefix="/api/ortho")
state={}
actor={"id":101,"employer_id":201,"role":"DENTISTE","permissions":{"patients":True,"clinical":True},"is_active":True}
def reset():
    state.clear()
    state.update(profile=dict(actor),station="SYNTHETIC-STATION-A",locked=False,deny=False,delay=0,flip=False,compare_count=0,profile_count=0,station_count=0,authority_count=0,authority_deny=False,authority_extra=False,authority_mismatch=False)
reset()
def points(patient):
    return [{"id":patient*10+i,"ordinal":i,"patient_id":patient,"ortho_case_id":patient+100,
             "occurred_at":f"2025-01-0{i+1}T12:00:00Z","note":None,
             "evidences":[{"id":patient*100+i,"cephalo_analysis_id":patient*1000+i,"clinical_asset_id":None,"panoramic_analysis_id":None,"created_by":None,"created_at":"2025-01-01"}]} for i in range(3)]
@app.get("/")
def index():
    return HTMLResponse("<!doctype html><html><body><div id='root'></div><script type='module' src='/controller.js'></script></body></html>")
@app.get("/controller.js")
def module():
    return Response(Path(os.environ["RUNNER_TEMP"],"r6-controller.js").read_text(),media_type="text/javascript")
@app.get("/api/auth/me")
def profile():
    state["profile_count"]+=1
    if state["deny"]:raise HTTPException(403)
    return state["profile"]
@app.get("/api/workstation/bootstrap")
def station():
    state["station_count"]+=1
    return {"authenticated":True,"enrollmentRequired":False,"stationLocked":state["locked"],"defaultExperience":"station" if state["locked"] else "cabinet","workstationId":state["station"]}
@app.get("/api/patients/{patient}/ortho-case")
def case(patient:int):
    return {"id":patient+100,"patient_id":patient}
@app.get("/api/patients/{patient}/ortho-case/{case_id}/timepoints")
def timepoints(patient:int,case_id:int):
    assert case_id==patient+100
    return points(patient)
@app.get("/api/patients/{patient}/ortho-case/{case_id}/compare")
async def compare(patient:int,case_id:int,from_ordinal:int,to_ordinal:int):
    state["compare_count"]+=1
    delay=state["delay"]
    if delay:await asyncio.sleep(delay)
    if state["flip"]:
        state["station"]="SYNTHETIC-STATION-B"
    values=points(patient)
    return {"patient_id":patient,"ortho_case_id":case_id,"from_timepoint":values[from_ordinal],"to_timepoint":values[to_ordinal],"interpretation_policy":"NUMERIC_ONLY_CLINICIAN_INTERPRETATION","measurements":[],"measurement_status":"NO_COMMON_MEASUREMENTS"}
@app.get("/api/ortho/presenter-authority/{patient}/{case_id}")
def authority(patient:int,case_id:int,from_ordinal:int,to_ordinal:int):
    state["authority_count"]+=1
    if state["authority_deny"]:raise HTTPException(403)
    data={"scope":{"actorId":str(state["profile"]["id"]),"tenantId":str(state["profile"]["employer_id"]),"workstationId":state["station"]},
          "projection":{"pair":[from_ordinal,to_ordinal],"points":[{"ordinal":i,"occurred_at":f"2025-01-0{i+1}T12:00:00Z","sources":[{"kind":"CEPHALO"}]} for i in range(3)]}}
    if state["authority_extra"]:data["projection"]["points"][0]["sources"][0]["refId"]=123
    if state["authority_mismatch"]:data["projection"]["points"][0]["occurred_at"]="2025-01-01T11:00:00Z"
    return data
sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(128)
base=f"http://127.0.0.1:{sock.getsockname()[1]}"
server=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
for _ in range(100):
    if server.started:break
    time.sleep(.05)
assert server.started
results={}
def check(name,condition):
    assert name not in results
    results[name]=bool(condition)
    print("D5_CONTROL_"+name+"="+("PASS" if condition else "FAIL"),flush=True)
def new(browser):
    reset();ctx=browser.new_context();install_screen_fixture(ctx);p=ctx.new_page();p.goto(base)
    p.get_by_role("button",name="Ouvrir sur un autre écran").wait_for()
    return ctx,p
def click(p):
    p.get_by_role("button",name="Ouvrir sur un autre écran").click()
def open_child(p):
    with p.expect_popup(timeout=12000) as info:click(p)
    c=info.value;c.get_by_test_id("r6d-readonly-presenter").wait_for(timeout=5000)
    return c
def no_popup(ctx,p):
    p.get_by_role("alert").wait_for(timeout=12000)
    return len(ctx.pages)==1 and p.evaluate("window.labWire.length")==0
def closed(c,p,timeout=12000):
    if not c.is_closed():c.wait_for_event("close",timeout=timeout)
    return c.is_closed()
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        ctx,p=new(browser);c=open_child(p)
        check("REAL_REACT_OPEN",c.locator("article").count()==3)
        check("AUTHORITY_BRACKETS",state["profile_count"]==1 and state["station_count"]==1 and state["compare_count"]==1 and state["authority_count"]==1)
        check("WIRE_MINIMAL",p.evaluate("window.labWire.length")==1 and "11000" not in str(p.evaluate("window.labWire")))
        p.wait_for_function("window.labWire.length===2",timeout=14000)
        check("FRESH_POLL",state["profile_count"]==2 and state["station_count"]==2 and state["compare_count"]==2 and state["authority_count"]==2)
        p.get_by_role("button",name="Fermer la présentation").click()
        check("MANUAL_CLOSE",closed(c,p));ctx.close()

        ctx,p=new(browser);state["deny"]=True;click(p)
        check("SERVER_DENIAL",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["profile"]={**actor,"employer_id":202};click(p)
        check("TENANT_MISMATCH",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["profile"]={**actor,"id":102};click(p)
        check("ACTOR_MISMATCH",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["locked"]=True;click(p)
        check("LOCKED_WORKSTATION",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["station"]=None;click(p)
        check("UNENROLLED_WORKSTATION",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["flip"]=True;click(p)
        check("WORKSTATION_CHANGED_DURING_VERIFY",no_popup(ctx,p));ctx.close()

        ctx,p=new(browser);c=open_child(p)
        p.evaluate("window.labRender(12,[0,1])")
        check("PATIENT_CHANGE_CLOSE",closed(c,p))
        p.wait_for_timeout(300)
        check("NO_AUTO_REOPEN",len(ctx.pages)==1);ctx.close()
        ctx,p=new(browser);c=open_child(p)
        p.evaluate("window.labRender(11,[1,2])")
        check("PAIR_CHANGE_CLOSE",closed(c,p));ctx.close()
        ctx,p=new(browser);c=open_child(p)
        p.evaluate("window.labSetAuth(null)")
        check("LOGOUT_CLOSE",closed(c,p));ctx.close()
        ctx,p=new(browser);c=open_child(p)
        p.evaluate("window.dispatchEvent(new Event('dc-workstation-mode-changed'))")
        check("WORKSTATION_EVENT_CLOSE",closed(c,p));ctx.close()
        ctx,p=new(browser);c=open_child(p)
        p.evaluate("window.dispatchEvent(new Event('digitalcrown:desktop-session-exit'))")
        check("SESSION_EXIT_CLOSE",closed(c,p));ctx.close()

        ctx,p=new(browser);state["delay"]=1.2
        with p.expect_request(lambda r:"/compare?" in r.url,timeout=5000):click(p)
        p.evaluate("window.labRender(12,[0,1]);window.labRender(11,[0,1])")
        p.wait_for_timeout(1700)
        check("ABA_LATE_RESPONSE_REFUSED",len(ctx.pages)==1 and p.evaluate("window.labWire.length")==0);ctx.close()

        ctx,p=new(browser);c=open_child(p);state["deny"]=True
        check("REMOTE_REVOCATION_CLOSE",closed(c,p,timeout=14000))
        check("NO_REVOKED_UPDATE",p.evaluate("window.labWire.length")==1);ctx.close()
        ctx,p=new(browser);state["authority_deny"]=True;click(p)
        check("DEDICATED_DENIAL_NO_FALLBACK",no_popup(ctx,p) and state["compare_count"]==1 and state["authority_count"]==1);ctx.close()
        ctx,p=new(browser);state["authority_extra"]=True;click(p)
        check("DEDICATED_EXTRA_FIELD_DENIED",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);state["authority_mismatch"]=True;click(p)
        check("DEDICATED_STALE_PROJECTION_DENIED",no_popup(ctx,p));ctx.close()
        ctx,p=new(browser);c=open_child(p);state["authority_deny"]=True
        check("DEDICATED_REVOKED_CLOSE",closed(c,p,timeout=14000) and p.evaluate("window.labWire.length")==1);ctx.close()
        # All display scenarios below use injected API fixtures, not physical
        # screens. Real React controller, real browser popup and CSP shell.
        ctx,p=new(browser)
        check("SCREEN_PERMISSION_NOT_REQUESTED_ON_MOUNT",p.evaluate("labScreens.requests()")==0)
        p.evaluate("labScreens.unsupported()");click(p)
        check("SCREEN_API_UNAVAILABLE_DENIED",no_popup(ctx,p) and state["authority_count"]==0);ctx.close()
        for action,name in [("reject","SCREEN_PERMISSION_REFUSED"),("deny","SCREEN_PERMISSION_NOT_GRANTED"),("unplug","SCREEN_MONO_DENIED"),("ambiguous","SCREEN_AMBIGUOUS_DENIED"),("overlap","SCREEN_OVERLAP_DENIED")]:
            ctx,p=new(browser);p.evaluate("labScreens."+action+"()");click(p)
            check(name,no_popup(ctx,p) and state["authority_count"]==0);ctx.close()
        ctx,p=new(browser);c=open_child(p)
        p.evaluate("labScreens.unplug()")
        check("SCREEN_UNPLUG_CLOSE",closed(c,p) and p.evaluate("labWire.length")==1)
        p.evaluate("labScreens.replug()");p.wait_for_timeout(10000)
        check("SCREEN_REPLUG_NO_AUTO_REOPEN",len(ctx.pages)==1 and p.evaluate("labWire.length")==1)
        c=open_child(p);check("SCREEN_EXPLICIT_REOPEN",c.locator("article").count()==3);ctx.close()
        for action,name in [("deny","SCREEN_PERMISSION_REVOKED_CLOSE"),("moveParent","SCREEN_PARENT_MOVED_CLOSE"),("change","SCREEN_DPI_CHANGE_CLOSE"),("silent","SCREEN_SILENT_CHANGE_CLOSE"),("ambiguous","SCREEN_THIRD_DISPLAY_CLOSE")]:
            ctx,p=new(browser);c=open_child(p);p.evaluate("labScreens."+action+"()")
            check(name,closed(c,p) and p.evaluate("labWire.length")==1);ctx.close()
        ctx,p=new(browser);state["delay"]=1.2
        with p.expect_request(lambda r:"/compare?" in r.url,timeout=5000):click(p)
        p.evaluate("labScreens.unplug();labScreens.replug()")
        p.wait_for_timeout(1700)
        check("SCREEN_ABA_DURING_AUTHORITY_DENIED",len(ctx.pages)==1 and p.evaluate("labWire.length")==0);ctx.close()
        ctx,p=new(browser);p.evaluate("labScreens.late()");click(p)
        p.wait_for_function("labScreens.requests()===1")
        p.evaluate("labRender(12,[0,1]);labRender(11,[0,1])");p.wait_for_timeout(1600)
        check("SCREEN_LATE_PERMISSION_DENIED",len(ctx.pages)==1 and p.evaluate("labWire.length")==0 and state["authority_count"]==0);ctx.close()
        browser.close()
finally:
    server.should_exit=True;worker.join(timeout=5)
print(f"D5_CONTROL_TOTAL={sum(results.values())}/{len(results)}",flush=True)
assert len(results)==41 and all(results.values()),"controller qualification failed"
