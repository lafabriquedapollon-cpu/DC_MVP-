"""GATE04 capability diagnostic, no patient payload, no API mocking.
Browser-owned virtual displays are not physical LOT10 evidence."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import threading
import time
import uuid
from urllib.parse import urlsplit, parse_qs

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from playwright.sync_api import sync_playwright, Error
import uvicorn

spec = importlib.util.spec_from_file_location(
    "r6_shell", "backend/routers/ortho_presenter_sandbox.py")
shell = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shell)
app = FastAPI()
app.include_router(shell.router, prefix="/api/ortho")

@app.get("/")
def parent():
    return HTMLResponse("<!doctype html><html><body>GATE04 synthetic placement probe</body></html>")

PROBE = """async()=>{
 const result={origin:self.origin,secure:isSecureContext,api:typeof getScreenDetails,
   extended:screen.isExtended??null,window:[screenX,screenY,outerWidth,outerHeight],
   screen:[screen.width,screen.height,screen.availWidth,screen.availHeight],dpr:devicePixelRatio};
 try{localStorage.getItem('gate04');result.storage='READABLE';}
 catch(e){result.storage=e.name;}
 try{result.permission=(await navigator.permissions.query({name:'window-management'})).state;}
 catch(e){result.permission=e.name;}
 if(result.api==='function'){
   try{
     const d=await Promise.race([getScreenDetails(),new Promise((_,reject)=>
       setTimeout(()=>reject(new Error('PROBE_TIMEOUT')),1200))]);
     const rect=s=>[s.left,s.top,s.width,s.height,s.availLeft,s.availTop,s.availWidth,s.availHeight,s.devicePixelRatio];
     result.details={screens:d.screens.map(rect),current:rect(d.currentScreen)};
   }catch(e){result.detailsError=e.name;result.timeout=e.message==='PROBE_TIMEOUT';}
 }
 return result;
}"""

def cdp_attempt(session, method, args=None):
    try:
        return {"ok": True, "value": session.send(method, args or {})}
    except Error as e:
        return {"ok": False, "error": str(e).splitlines()[0][:250]}

def probe(browser, base, result):
    ctx = browser.new_context(no_viewport=True)
    try:
        p = ctx.new_page()
        p.goto(base)
        session = ctx.new_cdp_session(p)
        result["initialScreens"] = cdp_attempt(session, "Emulation.getScreenInfos")
        # Prefer the browser's native virtual screen API; never replace page APIs.
        initial = result["initialScreens"]
        screens = initial.get("value", {}).get("screenInfos", [])
        # Start only from the browser's normal single virtual screen.
        target_left = max((s.get("left", 0) + s.get("width", 0)
                           for s in screens), default=1920)
        result["addScreen"] = cdp_attempt(session, "Emulation.addScreen", {
            "left": target_left, "top": 0, "width": 1600, "height": 1000,
            "devicePixelRatio": 1, "label": "GATE04 virtual target",
        })
        result["screensAfter"] = cdp_attempt(session, "Emulation.getScreenInfos")
        info = cdp_attempt(session, "Target.getTargetInfo")
        cid = info.get("value", {}).get("targetInfo", {}).get("browserContextId")
        # Grant ONLY to synthetic loopback parent in this disposable context.
        # Never grant an opaque origin or relax the shell CSP.
        grant = {"origin": base, "permissions": ["windowManagement"]}
        if cid:
            grant["browserContextId"] = cid
        result["parentGrant"] = cdp_attempt(session, "Browser.grantPermissions", grant)
        if not result["parentGrant"]["ok"]:
            grant["permissions"] = ["windowPlacement"]
            result["parentGrantLegacy"] = cdp_attempt(session, "Browser.grantPermissions", grant)
        result["parent"] = p.evaluate(PROBE)
        channel = str(uuid.uuid4())
        # Do not initiate the R6 MessageChannel. The shell receives NO payload.
        with p.expect_popup(timeout=5000) as popup:
            p.evaluate("""({base,channel,left})=>{
              const url=new URL(base+'/api/ortho/presenter-window');
              url.searchParams.set('origin',location.origin);
              url.searchParams.set('channel',channel);
              window.open(url.href,'_blank','popup,left='+left+',top=40,width=800,height=600');
            }""", {"base": base, "channel": channel, "left": target_left + 40})
        child = popup.value
        # Popup may initially be about:blank, especially on newer Chrome.
        # Bind the final document to the exact URL, channel and actual shell DOM.
        def expected_url(url):
            u = urlsplit(str(url))
            q = parse_qs(u.query)
            return (u.scheme + "://" + u.netloc == base
                    and u.path == "/api/ortho/presenter-window"
                    and q.get("origin") == [base] and q.get("channel") == [channel])
        child.wait_for_url(expected_url, wait_until="domcontentloaded", timeout=5000)
        child.locator("main[role=status]").wait_for(state="visible", timeout=3000)
        assert child.title() == "Digital Crown · Présentation du suivi"
        result["shellLoaded"] = True
        result["opaque"] = child.evaluate(PROBE)
        assert result["opaque"]["origin"] == "null", "opaque origin lost"
        assert result["opaque"]["storage"] == "SecurityError", "storage unexpectedly accessible"
        assert child.locator("article").count() == 0, "unexpected projection"
        cs = ctx.new_cdp_session(child)
        bounds = cdp_attempt(cs, "Browser.getWindowForTarget")
        result["childBounds"] = bounds
        parent_bounds = cdp_attempt(session, "Browser.getWindowForTarget")
        result["parentBounds"] = parent_bounds
        # Move using the browser's own independent CDP oracle only in the lab.
        # No product placement logic or test override is installed in page JS.
        if result["addScreen"]["ok"] and bounds["ok"]:
            result["moveToPractitioner"] = cdp_attempt(cs, "Browser.setWindowBounds", {
                "windowId": bounds["value"]["windowId"],
                "bounds": {"left": 20, "top": 20, "width": 800, "height": 600},
            })
            child.wait_for_timeout(300)
            result["opaqueAfterMove"] = child.evaluate(PROBE)
            result["childBoundsAfterMove"] = cdp_attempt(cs, "Browser.getWindowForTarget")
            assert child.locator("article").count() == 0
        result["noPayload"] = True
        details = result["opaque"].get("details")
        after = result.get("opaqueAfterMove", {}).get("details")
        parent_details = result["parent"].get("details")
        # This is a capability observation, NOT GATE04 implementation proof.
        candidate = bool(
            result["addScreen"]["ok"] and parent_details and details and after
            and len(parent_details["screens"]) == 2
            and details["current"] in parent_details["screens"]
            and after["current"] in parent_details["screens"]
            and details["current"] != parent_details["current"]
            and after["current"] == parent_details["current"]
            and result["opaque"].get("permission") == "granted"
            and result.get("moveToPractitioner", {}).get("ok")
        )
        result["verdict"] = ("CAPABILITY_OBSERVED_NOT_QUALIFIED" if candidate
                             else "HOLD_TARGET_AUTHORITY_UNPROVEN")
        return result
    finally:
        ctx.close()

def main():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    assert server.started, "loopback startup failed"
    results = []
    errors = []
    def write_report():
        report = {"head": os.environ.get("GITHUB_SHA"),
                  "scope": "VIRTUAL_BROWSER_NO_PAYLOAD", "results": results,
                  "errors": errors, "product_modified": False, "physical": False}
        out = Path(os.environ["RUNNER_TEMP"]) / "d5-gate04-probe.json"
        out.write_text(json.dumps(report, indent=2))
    try:
        with sync_playwright() as pw:
            # Pinned baseline then installed runner Chrome, recorded versions.
            for label, kwargs in [("pinned-chromium", {"channel": "chromium"}),
                                  ("runner-chrome", {"channel": "chrome"})]:
                try:
                    browser = pw.chromium.launch(headless=True, **kwargs)
                except Error as exc:
                    results.append({"browser": label, "verdict": "UNTESTABLE_BROWSER",
                                    "error": str(exc).splitlines()[0][:250]})
                    continue
                row = {"browser": label, "version": browser.version}
                results.append(row)
                try:
                    probe(browser, base, row)
                except Exception as exc:
                    # Keep failed browser evidence without converting failures to PASS.
                    row["verdict"] = "ERROR_DIAGNOSTIC"
                    row["error"] = str(exc)[:500]
                    errors.append(label)
                finally:
                    print("D5_GATE04_PROBE " + json.dumps(row, sort_keys=True), flush=True)
                    write_report()
                    browser.close()
    finally:
        server.should_exit = True
        worker.join(timeout=5)
        write_report()
    assert not errors, "Browser diagnostic failed: " + ", ".join(errors)
    assert any(r.get("noPayload") for r in results), "No browser diagnostic completed"
    print("D5_GATE04_DIAGNOSTIC_COMPLETE; implementation gate remains OPEN", flush=True)

if __name__ == "__main__":
    main()
