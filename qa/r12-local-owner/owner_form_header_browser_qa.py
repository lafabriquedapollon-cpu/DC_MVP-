import sys,types,threading,socket,time,contextlib,hashlib
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import uvicorn,httpx
from fastapi.responses import HTMLResponse
from fastapi import FastAPI
from pathlib import Path
p=Path("qa/r12-local-owner")
source_names=("platform_owner_google_candidate.py","platform_first_start_controller_candidate.py","platform_first_start_ui_candidate.py")
pins=("ab2d5aeb7d7e873da285290080f88d4bb4d8a4680f5dd16100621fa245f3c82e","094e777831bfd26e4210f8ddfc731bd538a1841bba6173e6d6ad9ced3ade6b5c","3fdd87b3b71a87c5fbe6b6b1458e6d92241ceb871e4e8d87a3022497847006a9")
raws=[(p/n).read_bytes() for n in source_names]
assert tuple(hashlib.sha256(x).hexdigest() for x in raws)==pins
sources=[x.decode("utf-8") for x in raws]
old='        r.headers["Referrer-Policy"]="no-referrer"'
new='        r.headers["Referrer-Policy"]=("same-origin" if req.method=="GET" and req.url.path==BASE+"/" and r.status_code==200 else "no-referrer")'
assert sources[2].count(old)==1
patched=sources[2].replace(old,new)
assert hashlib.sha256(patched.encode()).hexdigest()=="b3f521736c82eb5559d4d8ea885d194d60ace111ecee60203d17880bcfc7d045"
for name,source in zip(("platform_owner_google_candidate","platform_first_start_controller_candidate","ui_before","ui_after"),sources+[patched]):
    m=types.ModuleType(name);sys.modules[name]=m;exec(compile(source,name+'.py','exec'),m.__dict__)
from platform_owner_google_candidate import Refused
from platform_first_start_controller_candidate import Config,CALLBACK_PATH
B="/platform-first-start"
class Inert:
    def __init__(self):self.begins=0
    def status(self,token):raise Refused("INERT_NOT_LINKED")
    def begin(self):
        self.begins+=1
        return "https://accounts.google.com/o/oauth2/v2/auth?state=FIXTURE_NOT_A_REAL_STATE"
    def complete(self,*a):raise Refused("INERT_NO_TOKEN")
    def logout(self,*a):raise Refused("INERT")
def launch(ui):
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen();port=sock.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    ctl=Inert(); app=ui._app(Config("SYNTHETIC_ONLY","never-real","fixture@gmail.com",origin+CALLBACK_PATH),ctl)
    events=[]
    async def wrapper(scope,receive,send):
        if scope["type"]!="http":return await app(scope,receive,send)
        hdr=dict(scope.get("headers",[]));ov=hdr.get(b"origin",b"")
        cls="MISSING" if not ov else "NULL" if ov==b"null" else "EXACT" if ov==origin.encode() else "OTHER"
        async def wrapped(msg):
            if msg["type"]=="http.response.start":events.append((scope["method"],scope["path"],cls,msg["status"]))
            await send(msg)
        return await app(scope,receive,wrapped)
    config=uvicorn.Config(wrapper,host="127.0.0.1",port=port,access_log=False,log_config=None,proxy_headers=False)
    server=uvicorn.Server(config);thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.03)
    assert server.started
    return origin,ctl,events,server,thread
runs=[launch(sys.modules["ui_before"]),launch(sys.modules["ui_after"])]
try:
 with sync_playwright() as pw:
    engines_run=0
    for name in ["chromium","webkit"]:
        engine=getattr(pw,name)
        try:
            browser=engine.launch(chromium_sandbox=True,args=["--disable-background-networking"]) if name=="chromium" else engine.launch()
        except Exception as exc:
            print(name,"BROWSER_UNAVAILABLE",type(exc).__name__,flush=True);continue
        engines_run+=1
        try:
            for i,(origin,ctl,events,_,__) in enumerate(runs):
                ctx=browser.new_context();page=ctx.new_page();external=[];csp=[]
                def route(r):
                    u=urlsplit(r.request.url)
                    if u.scheme=="http" and (u.netloc==urlsplit(origin).netloc):r.continue_()
                    elif u.scheme=="https" and u.netloc=="accounts.google.com" and u.path=="/o/oauth2/v2/auth":
                        external.append("INTERCEPTED_INERT");r.fulfill(status=200,content_type="text/html",body="<html><title>INERT ONLY</title></html>")
                    else:r.abort()
                ctx.route("**/*",route)
                page.on("console",lambda x:csp.append(True) if "content security policy" in x.text.lower() or "form-action" in x.text.lower() else None)
                before=ctl.begins;start=len(events);resp=page.goto(origin+B+"/",wait_until="domcontentloaded");assert resp.status==200
                policy=resp.headers.get("referrer-policy")
                try:page.get_by_role("button",name="Vérifier mon compte Google").click(timeout=5000);page.wait_for_load_state("domcontentloaded",timeout=5000)
                except Exception:pass
                page.wait_for_timeout(200)
                posts=[q for q in events[start:] if q[0]=="POST" and q[1]==B+"/begin"]
                assert len(posts)==1,(name,i,posts)
                expect=("NULL",403) if i==0 else ("EXACT",303)
                assert posts[0][2:]==expect,(name,i,posts)
                assert ctl.begins-before==(0 if i==0 else 1)
                assert policy==("no-referrer" if i==0 else "same-origin")
                print(name,"BEFORE" if i==0 else "AFTER","real_form",posts[0][2],posts[0][3],"inert_google_intercept",len(external),"csp_report",bool(csp),flush=True)
                ctx.close()
        finally:browser.close()
    assert engines_run==2,"BOTH_REAL_BROWSERS_REQUIRED"
    origin,ctl,events,_,__=runs[1]
    with httpx.Client(base_url=origin,follow_redirects=False,trust_env=False) as c:
        p=c.get(B+"/");assert p.status_code==200 and p.headers["referrer-policy"]=="same-origin"
        csrf=c.cookies.get("dc_platform_csrf");assert csrf
        n=ctl.begins
        for label,headers,token in [("NULL",{"Origin":"null"},csrf),("WRONG",{"Origin":"http://127.0.0.1:1"},csrf),("MISSING",{},csrf),("BAD_CSRF",{"Origin":origin},"wrong-inert")]:
            r=c.post(B+"/begin",headers=headers,data={"csrf":token});assert r.status_code==403 and r.headers["referrer-policy"]=="no-referrer"; print("GUARD",label,"403",flush=True)
        assert ctl.begins==n
        r=c.get(B+"/begin");assert r.status_code==405;print("GUARD GET_BEGIN 405",flush=True)
        r=c.get(CALLBACK_PATH);assert r.status_code==403 and r.headers["referrer-policy"]=="no-referrer";print("GUARD CALLBACK_MISSING 403",flush=True)
        r=c.post(B+"/begin",headers={"Origin":origin},data={"csrf":csrf});assert r.status_code==303 and r.headers["referrer-policy"]=="no-referrer";assert ctl.begins==n+1;print("GUARD EXACT_FORM 303 NO_REFERRER",flush=True)
finally:
 for _,__,___,s,t in runs:s.should_exit=True;t.join(3)