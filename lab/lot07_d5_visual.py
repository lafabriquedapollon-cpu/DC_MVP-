"""R10 after: actual opaque shell, synthetic data, real Chromium tab zoom.
Same dimensions as R9; no physical display or visual score claimed."""
import base64, hashlib, importlib.util, json, os, socket, struct, tempfile, threading, time, uuid
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from playwright.sync_api import sync_playwright
import uvicorn

assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("DISPLAY")
out=Path(os.environ["RUNNER_TEMP"])/"d5-visual-evidence"
out.mkdir(exist_ok=False)
spec=importlib.util.spec_from_file_location("r6_shell","backend/routers/ortho_presenter_sandbox.py")
shell=importlib.util.module_from_spec(spec);spec.loader.exec_module(shell)
app=FastAPI()
app.include_router(shell.router,prefix="/api/ortho")
@app.get("/")
def parent():return HTMLResponse("<!doctype html><html lang='fr'><body>Synthetic parent only</body></html>")
sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(128)
base=f"http://127.0.0.1:{sock.getsockname()[1]}"
server=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False,lifespan="off"))
thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
for _ in range(100):
    if server.started:break
    time.sleep(.05)
assert server.started
report={"head":os.environ["GITHUB_SHA"],"scope":"R10 improved opaque shell only","checks":{},"captures":[]}
def check(name,ok):
    assert name not in report["checks"]
    report["checks"][name]=bool(ok)
    print("D5_VISUAL_"+name+"="+("PASS" if ok else "FAIL"),flush=True)
def snapshot(count=3):
    return {"pair":[0,2],"points":[{"ordinal":i,"occurred_at":f"2025-09-0{i+1}T12:00:00Z","sources":[{"kind":["CEPHALO","PANORAMIC","CLINICAL_ASSET"][j%3]} for j in range(count)]} for i in range(3)]}
def opened(ctx,count=3):
    p=ctx.new_page();p.goto(base)
    ch=str(uuid.uuid4())
    p.evaluate("""channel=>{
      window.ready=false;window.channel=channel;
      window.addEventListener('message',e=>{
        if(e.source!==window.child || e.origin!=='null' || e.data?.type!=='DC_PRESENTER_HELLO' || e.data.channel!==channel)return;
        const mc=new MessageChannel();window.port=mc.port1;
        window.port.onmessage=m=>{if(m.data?.type==='DC_PRESENTER_READY')window.ready=true};
        window.port.start();
        e.source.postMessage({type:'DC_PRESENTER_INIT',channel},'*',[mc.port2]);
      });
    }""",ch)
    with p.expect_popup() as info:
        p.evaluate("""({base,channel})=>{
          const u=new URL(base+'/api/ortho/presenter-window');u.searchParams.set('origin',location.origin);u.searchParams.set('channel',channel);
          window.child=window.open(u.href,'_blank','popup,width=1120,height=720');
        }""",{"base":base,"channel":ch})
    c=info.value
    p.wait_for_function("window.ready===true",timeout=5000)
    p.evaluate("""data=>{
      window.seq=0;
      const send=()=>window.port.postMessage({type:'DC_PRESENTER_UPDATE',channel:window.channel,seq:++window.seq,snapshot:data});
      send();window.interval=setInterval(()=>window.port.postMessage({type:'DC_PRESENTER_HEARTBEAT',channel:window.channel}),1000);
      window.refresh=setInterval(send,10000);
    }""",snapshot(count))
    c.get_by_test_id("r6d-readonly-presenter").wait_for(timeout=5000)
    return p,c
def measure(c):
    return c.evaluate("""()=>{
      const root=document.documentElement;
      const rgb=s=>{const m=s.match(/[\\d.]+/g);return m?.slice(0,3).map(Number)};
      const lum=s=>rgb(s).map(v=>{v/=255;return v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
      const nodes=[...document.querySelectorAll('small,h1,h2,p,li,footer')];
      const contrast=nodes.map(el=>{
        let bg=el;
        while(bg && (getComputedStyle(bg).backgroundColor==='rgba(0, 0, 0, 0)' || getComputedStyle(bg).backgroundColor==='transparent'))bg=bg.parentElement;
        const a=lum(getComputedStyle(el).color),b=lum(getComputedStyle(bg||root).backgroundColor);
        return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
      });
      return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollWidth:root.scrollWidth,clientWidth:root.clientWidth,
        articles:document.querySelectorAll('article').length,items:document.querySelectorAll('li').length,sourceCount:[...document.querySelectorAll('li')].reduce((n,e)=>n+Number(e.dataset.sourceCount||1),0),counts:[...document.querySelectorAll('article')].map(a=>[...a.querySelectorAll('li')].map(e=>Number(e.dataset.sourceCount||1))),
        headings:[...document.querySelectorAll('h1,h2')].map(e=>e.textContent),
        minContrast:Math.min(...contrast),
        clipped:nodes.some(e=>{const r=e.getBoundingClientRect();return r.width<=0||r.height<=0||r.left<-.5||r.right>innerWidth+.5||e.scrollWidth>e.clientWidth+1&&getComputedStyle(e).display!=='inline'}),
        footerBottom:document.querySelector('footer').getBoundingClientRect().bottom+scrollY,scrollHeight:root.scrollHeight,
        text:document.body.innerText};
    }""")
def good(m,items=9):
    return m["articles"]==3 and m["sourceCount"]==items and m["items"]==9 and m["headings"]==["Suivi orthodontique · T0 → T1 → T2","T0","T1","T2"] and m["scrollWidth"]<=m["clientWidth"]+1 and not m["clipped"] and m["minContrast"]>=4.5 and m["footerBottom"]<=m["scrollHeight"]+1
def capture(c,name,m):
    c.bring_to_front()
    c.evaluate("document.fonts.ready.then(()=>undefined)")
    # Explicit CSS clip via CDP: avoid Playwright full_page crop at native zoom.
    c.evaluate("scrollTo(0,0)")
    session=c.context.new_cdp_session(c)
    try:
        size=session.send("Page.getLayoutMetrics")["cssContentSize"]
        data=base64.b64decode(session.send("Page.captureScreenshot",{"format":"png","captureBeyondViewport":True,"fromSurface":True,"clip":{"x":0,"y":0,"width":size["width"],"height":size["height"],"scale":1}})["data"])
    finally:session.detach()
    (out/(name+".png")).write_bytes(data)
    assert len(data)>1000 and data[:8]==b"\x89PNG\r\n\x1a\n"
    pw,ph=struct.unpack(">II",data[16:24])
    # Verify entire document aspect ratio and CSS extent, regardless of raster scale.
    assert pw>=m["clientWidth"]-2 and ph>=m["scrollHeight"]-2 and abs((pw/ph)/(m["clientWidth"]/m["scrollHeight"])-1)<.06, (name,pw,ph,m["clientWidth"],m["scrollHeight"])
    report["captures"].append({"file":name+".png","sha256":hashlib.sha256(data).hexdigest(),"metrics":m,"raster":[pw,ph]})
def capture_native(c,name,m):
    # Capture the physical viewport surface, never a CSS-coordinate clip.
    # At native 200%, a clip in CSS units silently crops half the raster.
    # Retain overlapping scroll tiles and prove coverage of every text block.
    c.bring_to_front()
    session=c.context.new_cdp_session(c)
    tiles=[];covered=set()
    try:
        top=0
        for i in range(12):
            c.evaluate("y=>scrollTo(0,y)",top)
            c.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            pos=c.evaluate("""()=>{
                const els=[...document.querySelectorAll('small,h1,h2,p,li,footer')];
                return {x:scrollX,y:scrollY,w:innerWidth,h:innerHeight,dpr:devicePixelRatio,
                    content:document.documentElement.scrollHeight,
                    visible:els.map((e,i)=>({i,r:e.getBoundingClientRect().toJSON()})).filter(({r})=>r.top>=-1&&r.bottom<=innerHeight+1&&r.left>=-1&&r.right<=document.documentElement.clientWidth+1).map(x=>x.i),
                    total:els.length};
            }""")
            data=base64.b64decode(session.send("Page.captureScreenshot",{"format":"png","fromSurface":True,"captureBeyondViewport":False})["data"])
            assert data[:8]==b"\x89PNG\r\n\x1a\n"
            pw,ph=struct.unpack(">II",data[16:24])
            # A real viewport screenshot must contain the complete physical
            # surface, not merely the CSS pixel width/height at zoom 200%.
            assert abs(pw-pos["w"]*pos["dpr"])<=4 and abs(ph-pos["h"]*pos["dpr"])<=4,(name,pw,ph,pos)
            assert pos["x"]==0 and (not tiles or pos["y"]>tiles[-1]["scrollY"])
            f=f"{name}-tile-{i+1}.png";(out/f).write_bytes(data)
            covered.update(pos["visible"])
            tiles.append({"file":f,"sha256":hashlib.sha256(data).hexdigest(),"raster":[pw,ph],"scrollY":pos["y"],"viewport":pos})
            if pos["y"]+pos["h"]>=pos["content"]-1:break
            top=min(pos["y"]+int(pos["h"]*.65),pos["content"]-pos["h"])
        assert tiles and tiles[0]["scrollY"]==0 and pos["y"]+pos["h"]>=pos["content"]-1
        assert covered==set(range(pos["total"])),("uncovered text blocks",sorted(set(range(pos["total"]))-covered))
        assert all(b["scrollY"]<=a["scrollY"]+a["viewport"]["h"] for a,b in zip(tiles,tiles[1:]))
        report.setdefault("nativeTiles",[]).append({"name":name,"metrics":m,"tiles":tiles,"coveredTextBlocks":len(covered)})
    finally:
        session.detach()
        c.evaluate("scrollTo(0,0)")
def close(p,c):
    if not c.is_closed():c.close()
    p.close()
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for w,h in [(390,844),(430,932),(768,1024),(1280,720),(1366,700),(1440,900)]:
            ctx=browser.new_context(viewport={"width":w,"height":h})
            p,c=opened(ctx);c.set_viewport_size({"width":w,"height":h})
            m=measure(c);capture(c,f"after-{w}x{h}",m)
            check(f"VIEWPORT_{w}",good(m) and m["width"]==w)
            if w==390:
                aria=c.locator("body").aria_snapshot()
                (out/"after-aria.txt").write_text(aria,encoding="utf-8")
                check("SEMANTIC_TREE",all(x in aria for x in ["heading","main","article","list","Céphalo","Panoramique","Média"]) and c.locator("html").get_attribute("lang")=="fr")
                c.locator("footer").scroll_into_view_if_needed()
                check("FOOTER_REACHABLE",c.locator("footer").evaluate("e=>{const r=e.getBoundingClientRect();return r.bottom<=innerHeight+1 && r.top>=-1}"))
            close(p,c);ctx.close()
        ctx=browser.new_context(viewport={"width":390,"height":844},forced_colors="active",reduced_motion="reduce")
        p,c=opened(ctx);c.set_viewport_size({"width":390,"height":844})
        m=measure(c);capture(c,"after-forced-colors",m)
        check("FORCED_COLORS_REDUCED_MOTION",good(m) and c.evaluate("matchMedia('(forced-colors: active)').matches && matchMedia('(prefers-reduced-motion: reduce)').matches"))
        close(p,c);ctx.close()
        ctx=browser.new_context(viewport={"width":390,"height":844})
        p,c=opened(ctx,32);c.set_viewport_size({"width":390,"height":844})
        m=measure(c);capture(c,"after-max-sources",m)
        check("MAX_SOURCES_REFLOW",good(m,96))
        check("MAX_SOURCES_GROUP_COUNTS",m["counts"]==[[11,11,10]]*3 and m["items"]==9)
        c.locator("footer").scroll_into_view_if_needed()
        check("MAX_SOURCES_FOOTER_REACHABLE",c.locator("footer").evaluate("e=>e.getBoundingClientRect().bottom<=innerHeight+1"))
        close(p,c);ctx.close();browser.close()
        with tempfile.TemporaryDirectory(prefix="d5-native-") as lab:
            lab=Path(lab);ext=lab/"extension";ext.mkdir()
            # Public, synthetic extension identity only; no signing/private key.
            public_key="MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsNyV85JiOPIX5y1LCsH6QJtuY3XEYmqM7tQKUeXfEMLfC0Hb+tn4NmKWq8hGIynDRbG50PR+VnpG6m+DrHS5GvGk0avGA/4rNxrvaRMgjDR499Z9412stngYBhoCAO5dRccL45a9c/UOEr8JDbgXwyndeSMvCFsjQGU2B8CMDLCdi6PwvAgf/j9KrHSxpqFfAVSz018ooWf7RRKRmIl9ujkKD+0CVI3wRtRge+nJEXxV178DfwbYClKj2AGs/nweSYpEMIqXa0/15eBM/aHUjJ/AAjlGByL4JfyAQ+5l8soZ2h4klH6Q5JY/wMe7b+vNJPGKjShfiNgvZi+k0bxm/wIDAQAB"
            extension_id=hashlib.sha256(base64.b64decode(public_key)).hexdigest()[:32].translate(str.maketrans("0123456789abcdef","abcdefghijklmnop"))
            (ext/"manifest.json").write_text(json.dumps({"manifest_version":3,"name":"D5 synthetic zoom","version":"1.0","key":public_key,"permissions":["tabs"],"host_permissions":["http://127.0.0.1/*"]}))
            (ext/"zoom.html").write_text("<!doctype html><html lang='en'><title>Isolated zoom probe</title><body>Native zoom probe</body></html>")
            ctx=pw.chromium.launch_persistent_context(lab/"profile",executable_path=pw.chromium.executable_path,headless=False,no_viewport=True,ignore_default_args=["--disable-extensions"],args=["--disable-extensions-except="+str(ext),"--load-extension="+str(ext),"--disable-background-networking","--disable-sync","--disable-quic","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--window-size=1440,900"])
            try:
                # A stable extension page replaces the transient MV3 worker.
                # Fail explicitly if Chromium did not load the unpacked extension.
                probe=ctx.new_page()
                probe.goto("chrome-extension://"+extension_id+"/zoom.html",timeout=15000)
                assert probe.evaluate("typeof chrome.tabs.setZoom==='function' && typeof chrome.tabs.getZoom==='function'")
                p,c=opened(ctx)
                def zoom(factor):
                    return probe.evaluate("""async({url,factor})=>{
                      const tab=(await chrome.tabs.query({})).find(t=>t.url===url);
                      if(!tab||tab.id===undefined)throw Error('popup tab not found');
                      if(factor!==null)await chrome.tabs.setZoom(tab.id,factor);
                      return chrome.tabs.getZoom(tab.id);
                    }""",{"url":c.url,"factor":factor})
                assert zoom(1)==1
                c.bring_to_front();before=measure(c);capture_native(c,"after-native-100",before)
                check("NATIVE_ZOOM_100",good(before) and zoom(None)==1)
                assert zoom(2)==2
                c.wait_for_function("w=>innerWidth/w>=.47&&innerWidth/w<=.53",arg=before["width"],timeout=5000)
                after=measure(c);capture_native(c,"after-native-200",after)
                check("NATIVE_ZOOM_200",good(after) and 1.95<=after["dpr"]/before["dpr"]<=2.05 and after["text"]==before["text"] and zoom(None)==2)
                assert zoom(1)==1
                c.wait_for_function("w=>Math.abs(innerWidth-w)<=2",arg=before["width"],timeout=5000)
                restored=measure(c)
                check("NATIVE_ZOOM_RESTORED",good(restored) and restored["text"]==before["text"] and zoom(None)==1)
                check("NATIVE_RASTER_FULL_COVERAGE",len(report["nativeTiles"])==2 and all(x["coveredTextBlocks"]==x["tiles"][0]["viewport"]["total"] for x in report["nativeTiles"]))
                close(p,c)
            finally:ctx.close()
finally:
    server.should_exit=True;thread.join(timeout=5)
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
print(f"D5_VISUAL_TOTAL={sum(report['checks'].values())}/{len(report['checks'])}",flush=True)
assert len(report["checks"])==16 and all(report["checks"].values())
