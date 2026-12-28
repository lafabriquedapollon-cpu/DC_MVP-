"""Inert real browser QA only. Product source remains unchanged. No real provider request."""
import sys,types,threading,socket,time,hashlib,html
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright
import uvicorn
p=Path("qa/r12-local-owner")
names=("platform_owner_google_candidate.py","platform_first_start_controller_candidate.py","platform_first_start_ui_candidate.py")
pins=("ab2d5aeb7d7e873da285290080f88d4bb4d8a4680f5dd16100621fa245f3c82e","094e777831bfd26e4210f8ddfc731bd538a1841bba6173e6d6ad9ced3ade6b5c","3fdd87b3b71a87c5fbe6b6b1458e6d92241ceb871e4e8d87a3022497847006a9")
raw=[(p/n).read_bytes() for n in names]
assert tuple(hashlib.sha256(x).hexdigest() for x in raw)==pins
src=[x.decode("utf-8") for x in raw]
oldheader="        r.headers[\"Referrer-Policy\"]=\"no-referrer\""
newheader="        r.headers[\"Referrer-Policy\"]=(\"same-origin\" if req.method==\"GET\" and req.url.path==BASE+\"/\" and r.status_code==200 else \"no-referrer\")"
oldbegin="        response=RedirectResponse(target,status_code=303)"
newbegin="        response=HTMLResponse(\"<!doctype html><html lang='fr'><meta charset='utf-8'>\"\n            \"<meta name='viewport' content='width=device-width, initial-scale=1'>\"\n            \"<title>Digital Crown – vérification Google</title>\"\n            \"<style>body{font:18px system-ui;background:#f4f6f8;color:#17354b;margin:12vh auto;max-width:520px;padding:24px}\"\n            \"main{background:white;border-radius:18px;padding:28px}a{display:inline-block;padding:12px;border-radius:10px;background:#17354b;color:white}</style>\"\n            \"<main><h1>Digital Crown</h1><h2>Continuer avec Google</h2>\"\n            \"<p>Vérifiez votre compte propriétaire sur la page officielle Google.</p>\"\n            \"<a href='\"+html.escape(target,quote=True)+\"' rel='noreferrer' referrerpolicy='no-referrer'>Continuer avec Google</a></main></html>\")"
assert src[2].count(oldheader)==1 and src[2].count(oldbegin)==1
candidate=src[2].replace(oldheader,newheader).replace(oldbegin,newbegin)
assert hashlib.sha256(candidate.encode()).hexdigest()=="de1556fcfb2133025bd2e0a91d715960f2623be4db7168be1dd433f8ebc8e817"
for name,source in zip(("platform_owner_google_candidate","platform_first_start_controller_candidate","ui_candidate"),src[:2]+[candidate]):
    mod=types.ModuleType(name);sys.modules[name]=mod;exec(compile(source,name+".py","exec"),mod.__dict__)
from platform_owner_google_candidate import Refused
from platform_first_start_controller_candidate import Config,CALLBACK_PATH
from ui_candidate import _app,BASE
TARGET="https://accounts.google.com/o/oauth2/v2/auth?state=INERT_STATE&scope=openid+email"
class Inert:
    def __init__(self):self.pending=False;self.linked=False;self.begins=0;self.completed=0
    def status(self,token):
        if self.linked and token=="INERT_SESSION":return {"scope":"PLATFORM_FIRST_START_STATUS_ONLY","owner_linked":True}
        raise Refused("INERT_NOT_LINKED")
    def begin(self):
        if self.pending:raise Refused("INERT_PENDING")
        self.pending=True;self.begins+=1;return TARGET
    def complete(self,state,code):
        if not self.pending or state!="INERT_STATE" or code!="INERT_CODE":raise Refused("INERT_REFUSED")
        self.pending=False;self.linked=True;self.completed+=1;return "INERT_SESSION"
    def logout(self,token):
        self.status(token);self.linked=False
def serve():
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen()
    port=sock.getsockname()[1];origin=f"http://127.0.0.1:{port}"
    cfg=Config("SYNTHETIC_ONLY","not-real-audience","fixture@gmail.com",origin+CALLBACK_PATH)
    ctl=Inert();app=_app(cfg,ctl);events=[];cookie_events=[]
    async def wrapper(scope,receive,send):
        if scope["type"]!="http":return await app(scope,receive,send)
        hdr=dict(scope.get("headers",[]));ov=hdr.get(b"origin",b"")
        cls="MISSING" if not ov else "NULL" if ov==b"null" else "EXACT" if ov==origin.encode() else "OTHER"
        async def wrapped(msg):
            if msg["type"]=="http.response.start":
                events.append((scope["method"],scope["path"],cls,msg["status"]))
                if scope["path"] in (CALLBACK_PATH,BASE+"/",BASE+"/status"):
                    cookie=hdr.get(b"cookie",b"")
                    cookie_events.append((scope["method"],scope["path"],msg["status"],b"dc_platform_oauth_state=" in cookie,b"dc_platform_first_start=" in cookie))
            await send(msg)
        return await app(scope,receive,wrapped)
    server=uvicorn.Server(uvicorn.Config(wrapper,host="127.0.0.1",port=port,access_log=False,log_config=None,proxy_headers=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.03)
    assert server.started
    return origin,ctl,events,cookie_events,server,thread
def run_browser(browser,name):
    origin,ctl,events,cookie_events,server,thread=serve()
    ctx=browser.new_context();page=ctx.new_page()
    intercepted=[];csp=[];blocked=[]
    callback=origin+CALLBACK_PATH+"?state=INERT_STATE&code=INERT_CODE"
    def route(r):
        u=urlsplit(r.request.url)
        if u.scheme=="http" and u.netloc==urlsplit(origin).netloc:r.continue_()
        elif r.request.url==TARGET:
            intercepted.append("NO_REFERRER" if "referer" not in r.request.headers else "REFERRER_PRESENT")
            r.fulfill(status=200,content_type="text/html; charset=utf-8",headers={"referrer-policy":"no-referrer"},body="<html><meta charset='utf-8'><title>INERT PROVIDER</title><a id='inert-return' href='"+html.escape(callback,quote=True)+"' rel='noreferrer'>INERT_RETURN</a></html>")
        else:
            blocked.append("PROVIDER_PATH_QUERY_MISMATCH" if u.scheme=="https" and u.netloc=="accounts.google.com" and u.path=="/o/oauth2/v2/auth" else "OTHER_BLOCKED")
            r.abort()
    ctx.route("**/*",route)
    page.on("console",lambda x:csp.append(True) if "content security policy" in x.text.lower() or "form-action" in x.text.lower() else None)
    try:
        r=page.goto(origin+BASE+"/",wait_until="domcontentloaded");assert r.status==200 and r.headers["referrer-policy"]=="same-origin"
        page.get_by_role("button",name="Vérifier mon compte Google").click()
        page.get_by_role("link",name="Continuer avec Google").wait_for()
        assert ("POST",BASE+"/begin","EXACT",200) in events and ctl.begins==1
        assert page.get_by_role("link",name="Continuer avec Google").get_attribute("href")==TARGET
        assert page.get_by_role("link",name="Continuer avec Google").get_attribute("rel")=="noreferrer"
        assert page.request.get(origin+BASE+"/status").status==401
        print(name,"BEGIN_REAL_FORM_EXACT_200_PLATFORM_NOT_LINKED",flush=True)
        try:
            page.get_by_role("link",name="Continuer avec Google").click()
            page.locator("#inert-return").wait_for(timeout=10000)
        finally:
            def classify(u):
                z=urlsplit(u)
                return "LOCAL" if z.netloc==urlsplit(origin).netloc else "INERT_PROVIDER" if z.netloc=="accounts.google.com" else "OTHER"
            print(name,"NAV_DIAG", "intercept_count",len(intercepted),"blocked_count",len(blocked),"blocked_categories",sorted(set(blocked)),"host_class",classify(page.url),"csp",bool(csp),"pages",len(ctx.pages),flush=True)
        assert intercepted==["NO_REFERRER"] and not csp
        print(name,"INERT_PROVIDER_TOP_LEVEL_REACHED_NO_REFERRER_CSP_INTACT",flush=True)
        count_before=len(cookie_events)
        try:
            page.locator("#inert-return").click(timeout=5000)
            page.wait_for_load_state("domcontentloaded",timeout=5000)
        except Exception as exc:
            print(name,"CALLBACK_NAV_EXCEPTION",type(exc).__name__,flush=True)
        page.wait_for_timeout(600)
        observed=cookie_events[count_before:]
        callback_events=[e for e in observed if e[1]==CALLBACK_PATH]
        landing_events=[e for e in observed if e[1]==BASE+"/"]
        z=urlsplit(page.url)
        local_landing=(z.netloc==urlsplit(origin).netloc and z.path==BASE+"/")
        local_callback=(z.netloc==urlsplit(origin).netloc and z.path==CALLBACK_PATH)
        linked_now=page.get_by_text("Propriétaire plateforme vérifié",exact=True).is_visible() if local_landing else False
        print(name,"CALLBACK_DIAG", "callback_events",callback_events,"landing_events",landing_events,
              "completed",ctl.completed,"local_landing",local_landing,"local_callback",local_callback,"linked_ui",linked_now,flush=True)
        assert ctl.completed==1 and len(callback_events)==1 and callback_events[0][2]==303 and callback_events[0][3],"CALLBACK_GUARD_NOT_COMPLETED"
        assert local_landing,"CALLBACK_DID_NOT_RETURN_TO_LOCAL_STATUS"
        if not linked_now:
            # One ordinary same-origin status navigation in this inert browser, no OAuth retry.
            n=len(cookie_events)
            page.goto(origin+BASE+"/",wait_until="domcontentloaded")
            linked_now=page.get_by_text("Propriétaire plateforme vérifié",exact=True).is_visible()
            print(name,"SAME_ORIGIN_STATUS_DIAG", "events",cookie_events[n:],"linked_ui",linked_now,flush=True)
            assert linked_now,"SESSION_NOT_VISIBLE_ON_SAME_ORIGIN_STATUS"
            print(name,"FIRST_LANDING_NOT_LINKED_SAME_ORIGIN_STATUS_LINKED",flush=True)
        st=page.request.get(origin+BASE+"/status");assert st.status==200 and st.json()=={"scope":"PLATFORM_FIRST_START_STATUS_ONLY","owner_linked":True}
        print(name,"INERT_CALLBACK_303_PLATFORM_ONLY_STATUS",flush=True)
        rr=page.goto(callback);assert rr.status==403 and ctl.completed==1
        print(name,"CALLBACK_REPLAY_REFUSED",flush=True)
        page.goto(origin+BASE+"/")
        page.get_by_role("button",name="Se déconnecter").click()
        page.get_by_text("Installation vierge – propriétaire",exact=True).wait_for()
        assert page.request.get(origin+BASE+"/status").status==401
        assert page.request.get(origin+"/api/patients").status==404
        print(name,"LOGOUT_REVOKED_NO_CLINICAL_ROUTE",flush=True)
    finally:ctx.close();server.should_exit=True;thread.join(3)
with sync_playwright() as pw:
    # WebKit is mandatory. Chromium is optional ONLY if its ordinary sandbox is supported.
    webkit=pw.webkit.launch()
    try:run_browser(webkit,"webkit")
    finally:webkit.close()
    try:
        chromium=pw.chromium.launch(chromium_sandbox=True,args=["--disable-background-networking"])
    except Exception as exc:
        print("chromium STANDARD_SANDBOX_UNAVAILABLE",type(exc).__name__,flush=True)
    else:
        try:run_browser(chromium,"chromium")
        finally:chromium.close()
print("MANDATORY_WEBKIT_INERT_BROWSER_QA_PASS",flush=True)
