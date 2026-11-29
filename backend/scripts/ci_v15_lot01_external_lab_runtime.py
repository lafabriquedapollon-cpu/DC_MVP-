"""End-to-end isolated HTTPS LAB with real Desktop login and two browser engines.
No production routes, credentials or patient records. Evidence is booleans only.
"""
import os,json,ssl,urllib.request,urllib.error,re
from pathlib import Path
from datetime import timedelta
from playwright.sync_api import sync_playwright, expect as pw_expect
from backend import database,models
from backend.routers.external_lab_rehearsal import assert_lab,ORIGIN,PREFIX
from backend.services.pocket_external_device_candidate import now_utc
assert_lab()
rows=[]
def check(label,result):
    row={"label":label,"pass":bool(result)};rows.append(row);print(json.dumps(row),flush=True);assert row["pass"],label
ctx=ssl.create_default_context(cafile=os.environ["DC_LAB_ROOT"]+"/lab-cert.pem")
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx))
password=os.environ["DC_SYNTH_PASSWORD"]
def http(path,body=None,headers=None,form=False):
    from urllib.parse import urlencode
    h={"Origin":ORIGIN,**(headers or {})}
    data=None
    if body is not None:
        data=(urlencode(body) if form else json.dumps(body)).encode()
        h["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
    req=urllib.request.Request(ORIGIN+path,data=data,headers=h)
    try:
        with opener.open(req,timeout=15) as response:
            return response.status,json.loads(response.read()),response.headers
    except urllib.error.HTTPError as exc:
        return exc.code,None,exc.headers
def login(email):
    code,body,_=http("/api/auth/login",{"username":email,"password":password},form=True)
    assert code==200 and body["access_token"]
    h={"Authorization":"Bearer "+body["access_token"]}
    code,_,headers=http("/api/workstation/state",headers=h)
    assert code==200
    cookie=next(c.split(";")[0] for c in headers.get_all("Set-Cookie",[]) if c.startswith("dc_workstation="))
    return {**h,"Cookie":cookie}
def prepare_payload(lab,pub,fp):
    return dict(lab_id=lab,public_key_hex=pub,verified_fingerprint=fp,password=password,confirm=True)
def intent(msg):return json.loads(bytes.fromhex(msg["message_hex"]))
def expect(page,path,data):
    return page.evaluate("""async ({path,data})=>{const r=await fetch(path,{method:'POST',credentials:'omit',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});return {status:r.status,body:r.ok?await r.json():null,cache:r.headers.get('cache-control')};}""",dict(path=PREFIX+path,data=data))
def signed(page,key_id,pub,msg,expected):
    return page.evaluate("""async x=>{const k=await import('/api/external-lab-rehearsal/client.mjs');return await k.signBoundDeviceProof(x.id,x.hex,x.pub,x.expected);}""",dict(id=key_id,hex=msg["message_hex"],pub=pub,expected=expected))
def refused_sign(page,key_id,pub,msg,expected):
    return page.evaluate("""async x=>{try{const k=await import('/api/external-lab-rehearsal/client.mjs');await k.signBoundDeviceProof(x.id,x.hex,x.pub,x.expected);return false;}catch{return true;}}""",dict(id=key_id,hex=msg["message_hex"],pub=pub,expected=expected))
try:
    check("verified TLS certificate and real health",http("/health")[0]==200)
    owner=login("ci-owner@example.com")
    with database.SessionLocal() as db:
        with db.begin():
            u=db.query(models.User).filter_by(email="ci-owner@example.com").one()
            ca=u.id
            other=db.query(models.User).filter_by(email="ci-other@example.com").one().id
            fixtures={}
            for name in ("chromium","webkit"):
                p=models.Patient(nom="SYNTH_RUNTIME_"+name,prenom="SYNTH",date_naissance=now_utc(),sexe="M",employer_id=ca)
                db.add(p);db.flush()
                act=models.Acte(patient_id=p.id,praticien_id=ca,type_acte=models.ActeType.PROTHESE,libelle="SYNTH_RUNTIME",montant=999)
                db.add(act);db.flush()
                lab=models.Lab(employer_id=ca,name="SYNTH_RUNTIME_"+name);db.add(lab);db.flush()
                job=models.LabJob(patient_id=p.id,act_id=act.id,lab_id=lab.id,material="SYNTH",type="SYNTH",notes="SYNTH_PRIVATE",deadline=now_utc()+timedelta(days=1),status=models.LabJobStatus.SENT)
                db.add(job);db.flush();fixtures[name]=(lab.id,job.id)
    check("owner route refuses anonymous",http(PREFIX+"/owner/prepare",{})[0]==401)
    check("external route refuses foreign origin",http(PREFIX+"/session/challenge",{"device_id":"missing","cabinet_id":ca},{"Origin":"https://foreign.invalid"})[0]==403)
    with sync_playwright() as pw:
        for name in ("chromium","webkit"):
            browser=getattr(pw,name).launch(headless=True)
            try:
                # Ephemeral self-signed LAB certificate already verified above with Python TLS.
                # Browser flag is scoped to this disposable test context, not product.
                context=browser.new_context(ignore_https_errors=True,service_workers="block")
                page=context.new_page()
                response=page.goto(ORIGIN+"/mobile/laboratory")
                check(name+" external Pocket has independent product entry",response.status==200 and page.get_by_role("heading",name="Accès laboratoire").is_visible() and page.locator("#root").count()==0)
                check(name+" CSP delivered",response.status==200 and "script-src 'self'" in response.headers["content-security-policy"])
                check(name+" inline script blocked",page.evaluate("""async()=>{const s=document.createElement('script');s.textContent='window.labInjection=true';document.body.append(s);await new Promise(r=>setTimeout(r,50));return window.labInjection!==true;}"""))
                page.set_viewport_size({"width":390,"height":844})
                page.screenshot(path=str(Path(os.environ["DC_EVIDENCE"],name+"-pocket-empty.png")),full_page=True)
                # Distinct browser context with real Desktop credentials established by login().
                desktop_context=browser.new_context(ignore_https_errors=True,viewport={"width":1280,"height":900},service_workers="block")
                desktop_context.add_cookies([
                    {"name":"access_token","value":owner["Authorization"].split(" ",1)[1],"url":ORIGIN,"httpOnly":True,"secure":True,"sameSite":"Strict"},
                    {"name":"dc_workstation","value":owner["Cookie"].split("=",1)[1],"url":ORIGIN,"httpOnly":True,"secure":True,"sameSite":"Strict"},
                ])
                desktop=desktop_context.new_page()
                response=desktop.goto(ORIGIN+"/labo")
                pw_expect(desktop.locator('[data-external-lab-entry="ready"]')).to_be_visible(timeout=60000)
                check(name+" actual React route verifies Desktop authority",response.status==200 and desktop.url.endswith("/labo"))
                with desktop.expect_navigation() as navigation:
                    desktop.get_by_role("link",name="Gérer les accès laboratoire").click()
                check(name+" owner-only Desktop shell",navigation.value.status==200 and desktop.get_by_role("heading",name="Accès des laboratoires").is_visible())
                check(name+" unauthenticated Pocket availability denied",context.request.get(ORIGIN+PREFIX+"/owner/availability").status==401)
                desktop.screenshot(path=str(Path(os.environ["DC_EVIDENCE"],name+"-desktop-empty.png")),full_page=True)
                check(name+" Desktop 1280 no horizontal overflow",desktop.evaluate("document.documentElement.scrollWidth<=innerWidth"))
                check(name+" Pocket context cannot open owner Desktop",context.request.get(ORIGIN+PREFIX+"/desktop").status==401)
                key_id="deviceA"
                page.locator("#key-id").fill(key_id)
                page.get_by_role("button",name="Créer une clé").click()
                pw_expect(page.locator("#key-fingerprint")).to_have_text(re.compile(r"^[0-9a-f]{64}$"))
                pub=page.locator("#public-key").input_value()
                import hashlib
                fp=hashlib.sha256(bytes.fromhex(pub)).hexdigest()
                lab,order=fixtures[name]
                check(name+" Pocket fingerprint matches local public key",page.locator("#key-fingerprint").inner_text()==fp)
                for field,v in {"owner-lab":str(lab),"owner-public":pub,"owner-fingerprint":fp,"owner-order":str(order)}.items():
                    desktop.locator("#"+field).fill(v)
                def owner_click(action):
                    desktop.locator("#owner-action").select_option(action)
                    desktop.locator("#owner-password").fill(password)
                    desktop.locator("#owner-confirm").check()
                    with desktop.expect_response(lambda r:r.url.endswith(PREFIX+"/owner/"+action) and r.request.method=="POST") as response:
                        desktop.locator('[data-owner-action="'+action+'"]').click()
                    res=response.value
                    pw_expect(desktop.locator('[data-owner-action="prepare"]')).to_be_enabled()
                    assert desktop.locator("#owner-password").input_value()=="" and not desktop.locator("#owner-confirm").is_checked()
                    return res.status,res.json() if res.ok else None
                # Refuse before server call without explicit confirmation.
                desktop.locator('[data-owner-action="prepare"]').click()
                pw_expect(desktop.locator("#owner-state")).to_have_text("Action refusée ou indisponible")
                check(name+" Desktop requires explicit confirmation",desktop.locator("#handoff").input_value()=="")
                desktop.locator("#owner-action").select_option("revoke")
                desktop.locator("#owner-password").fill(password)
                desktop.locator("#owner-confirm").check()
                desktop.locator('[data-owner-action="prepare"]').click()
                pw_expect(desktop.locator("#owner-state")).to_have_text("Action refusée ou indisponible")
                check(name+" Desktop confirmation cannot authorize different action",desktop.locator("#handoff").input_value()=="")
                desktop.locator("#owner-action").select_option("prepare")
                desktop.locator("#owner-password").fill(password)
                desktop.locator("#owner-confirm").check()
                desktop.locator("#owner-order").fill(str(order+1))
                check(name+" Desktop target edit invalidates confirmation",not desktop.locator("#owner-confirm").is_checked() and desktop.locator("#owner-password").input_value()=="")
                desktop.locator("#owner-order").fill(str(order))
                code,row=owner_click("prepare")
                check(name+" Desktop owner prepares exact binding",code==200 and json.loads(desktop.locator("#handoff").input_value())==row)
                i=intent(row)
                expected=["dc/external-lab-enrollment/v1",row["nonce"],ca,lab,pub,row["principal_id"],row["organization_id"],row["device_id"],i[-1]]
                bad=expected.copy();bad[2]=other
                check(name+" altered approved cabinet refused before signature",refused_sign(page,key_id,pub,row,bad))
                sig=signed(page,key_id,pub,row,expected)
                proof={"nonce":row["nonce"],"signature_hex":sig}
                for field,v in {"cabinet-id":str(other),"lab-id":str(lab)}.items():
                    page.locator("#"+field).fill(v)
                page.locator("#received-invitation").fill(json.dumps(row))
                page.locator("#preview-invitation").click()
                pw_expect(page.locator("#state")).to_have_text("Accès refusé ou indisponible")
                check(name+" Pocket preview rejects wrong independently entered cabinet",page.locator("#invitation-preview").inner_text()=="")
                page.locator("#cabinet-id").fill(str(ca))
                page.locator("#preview-invitation").click()
                pw_expect(page.locator("#state")).to_have_text("Invitation prête à confirmer")
                check(name+" Pocket preview fills exact technical identifiers",page.locator("#device-id").input_value()==row["device_id"] and page.locator("#principal-id").input_value()==row["principal_id"])
                page.locator("#accept-invitation").click()
                pw_expect(page.locator("#state")).to_have_text("Accès refusé ou indisponible")
                check(name+" Pocket invitation requires explicit confirmation",page.locator("#state").inner_text()=="Accès refusé ou indisponible")
                page.locator("#confirm-invitation").check()
                with page.expect_response(lambda r:r.url.endswith(PREFIX+"/enrollment/complete") and r.request.method=="POST") as response:
                    page.locator("#accept-invitation").click()
                res=response.value
                pw_expect(page.locator("#state")).to_have_text(re.compile(r"^Invitation acceptée"))
                check(name+" browser signature accepted by actual server",res.status==200 and res.json()["device_id"]==row["device_id"])
                check(name+" Pocket clears accepted invitation",page.locator("#received-invitation").input_value()=="" and not page.locator("#confirm-invitation").is_checked())
                check(name+" enrollment replay refused",expect(page,"/enrollment/complete",proof)["status"]==403)
                sc={"device_id":row["device_id"],"cabinet_id":ca}
                r=expect(page,"/session/challenge",sc);assert r["status"]==200
                m=r["body"];i=intent(m)
                exp=["dc/external-lab-session/v1",m["nonce"],row["device_id"],row["principal_id"],ca,lab,i[-1]]
                sig=signed(page,key_id,pub,m,exp)
                r=expect(page,"/session/issue",{"nonce":m["nonce"],"signature_hex":sig})
                check(name+" real session minted no-store",r["status"]==200 and r["cache"]=="no-store")
                raw=r["body"]["token"]
                rd={"raw_token":raw,"device_id":row["device_id"],"cabinet_id":ca,"resource_id":order}
                check(name+" read denied before explicit grant",expect(page,"/read/challenge",rd)["status"]==403)
                check(name+" owner grant",owner_click("grant")[0]==200 and desktop.locator("#owner-state").inner_text()=="Commande attribuée")
                r=expect(page,"/read/challenge",rd);assert r["status"]==200
                m=r["body"];digest=hashlib.sha256(("dc/external-session/v1:"+raw).encode()).hexdigest()
                exp=["dc/external-device-read/v1",digest,row["device_id"],"assigned-order.read",ca,order,m["nonce"]]
                sig=signed(page,key_id,pub,m,exp)
                read={**rd,"nonce":m["nonce"],"signature_hex":sig}
                r=expect(page,"/read/complete",read)
                check(name+" minimized actual order projection",r["status"]==200 and set(r["body"])=={"order_id","status","deadline"} and r["body"]["order_id"]==order)
                check(name+" signed read replay refused",expect(page,"/read/complete",read)["status"]==403)
                check(name+" cross cabinet session denied",expect(page,"/session/challenge",{**sc,"cabinet_id":other})["status"]==403)
                page.reload()
                check(name+" key survives page reload",page.evaluate("""async()=>{const k=await import('/api/external-lab-rehearsal/client.mjs');return await k.getDevicePublicKey('deviceA');}""")==pub)
                r=expect(page,"/session/challenge",sc);assert r["status"]==200
                m=r["body"];i=intent(m)
                exp=["dc/external-lab-session/v1",m["nonce"],row["device_id"],row["principal_id"],ca,lab,i[-1]]
                page.evaluate("""async()=>{const k=await import('/api/external-lab-rehearsal/client.mjs');await k.deleteDeviceKey('deviceA');}""")
                check(name+" lost key fails closed",refused_sign(page,key_id,pub,m,exp))
                replacement=page.evaluate("""async()=>{const k=await import('/api/external-lab-rehearsal/client.mjs');return await k.createDeviceKey('replacement');}""")
                replacement_fp=hashlib.sha256(bytes.fromhex(replacement)).hexdigest()
                check(name+" recovery refused before owner revocation",http(PREFIX+"/owner/recover",prepare_payload(lab,replacement,replacement_fp),owner)[0]==403)
                check(name+" Desktop revocation commits",owner_click("revoke")[0]==200 and desktop.locator("#owner-state").inner_text()=="Identité révoquée")
                check(name+" revoked token cannot challenge",expect(page,"/read/challenge",rd)["status"]==403)
                check(name+" revoked device cannot issue session",expect(page,"/session/challenge",sc)["status"]==403)
                desktop.locator("#owner-public").fill(replacement)
                desktop.locator("#owner-fingerprint").fill(replacement_fp)
                code,recovered=owner_click("recover")
                check(name+" explicit owner recovery creates distinct identity",code==200 and all(recovered[k]!=row[k] for k in ("device_id","principal_id","organization_id")))
                ri=intent(recovered)
                exp=["dc/external-lab-enrollment/v1",recovered["nonce"],ca,lab,replacement,recovered["principal_id"],recovered["organization_id"],recovered["device_id"],ri[-1]]
                sig=signed(page,"replacement",replacement,recovered,exp)
                check(name+" replacement browser proof completes",expect(page,"/enrollment/complete",{"nonce":recovered["nonce"],"signature_hex":sig})["status"]==200)
                new_sc={"device_id":recovered["device_id"],"cabinet_id":ca}
                r=expect(page,"/session/challenge",new_sc);assert r["status"]==200
                m=r["body"];i=intent(m)
                exp=["dc/external-lab-session/v1",m["nonce"],recovered["device_id"],recovered["principal_id"],ca,lab,i[-1]]
                sig=signed(page,"replacement",replacement,m,exp)
                r=expect(page,"/session/issue",{"nonce":m["nonce"],"signature_hex":sig})
                check(name+" replacement session issued",r["status"]==200)
                new_raw=r["body"]["token"]
                new_rd={"raw_token":new_raw,"device_id":recovered["device_id"],"cabinet_id":ca,"resource_id":order}
                check(name+" recovery inherits no previous assignment",expect(page,"/read/challenge",new_rd)["status"]==403)
                check(name+" old generation remains denied",expect(page,"/session/challenge",sc)["status"]==403 and expect(page,"/read/challenge",rd)["status"]==403)
                check(name+" owner explicitly regrants new generation",owner_click("grant")[0]==200)
                r=expect(page,"/read/challenge",new_rd);assert r["status"]==200
                m=r["body"];digest=hashlib.sha256(("dc/external-session/v1:"+new_raw).encode()).hexdigest()
                exp=["dc/external-device-read/v1",digest,recovered["device_id"],"assigned-order.read",ca,order,m["nonce"]]
                sig=signed(page,"replacement",replacement,m,exp)
                r=expect(page,"/read/complete",{**new_rd,"nonce":m["nonce"],"signature_hex":sig})
                check(name+" replacement reads only explicit minimized order",r["status"]==200 and set(r["body"])=={"order_id","status","deadline"} and r["body"]["order_id"]==order)
                # Real UI action, not direct JS invocation, with a fresh session.
                page.set_viewport_size({"width":390,"height":844})
                page.locator("#technical-binding").evaluate("(el) => {el.open=true}")
                for field,v in {"key-id":"replacement","public-key":replacement,"device-id":recovered["device_id"],"principal-id":recovered["principal_id"],"cabinet-id":str(ca),"lab-id":str(lab),"order-id":str(order)}.items():
                    page.locator("#"+field).fill(v)
                page.get_by_role("button",name="Ouvrir une session").click()
                pw_expect(page.locator("#state")).to_have_text("Session active")
                check(name+" UI opens bound session by real click",page.locator("#state").inner_text()=="Session active")
                page.get_by_role("button",name="Consulter").click()
                pw_expect(page.locator("#state")).to_have_text("Lecture autorisée")
                check(name+" UI displays only minimal assigned order",page.locator("#result").inner_text().startswith("Commande "+str(order)+" · ") and "SYNTH_PRIVATE" not in page.locator("body").inner_text())
                check(name+" UI mobile no horizontal overflow",page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
                page.get_by_role("button",name="Verrouiller").click()
                check(name+" UI lock clears projection",page.locator("#result").inner_text()=="" and page.locator("#state").inner_text()=="Verrouillé")
                page.get_by_role("button",name="Consulter").click()
                pw_expect(page.locator("#state")).to_have_text("Accès refusé ou indisponible")
                check(name+" UI locked read denied",page.locator("#result").inner_text()=="")
                from sqlalchemy import select
                from backend.services.pocket_external_actor_audit_candidate import external_audit
                with database.SessionLocal() as db:
                    actor_rows=db.execute(select(external_audit).where(external_audit.c.principal_id==recovered["principal_id"])).mappings().all()
                    check(name+" audit external actor distinct and exact",len(actor_rows)==5 and all(a["device_id"]==recovered["device_id"] and a["cabinet_id"]==ca for a in actor_rows) and sorted(a["action"] for a in actor_rows)==["ENROLLMENT_COMPLETED","ORDER_READ","ORDER_READ","SESSION_ISSUED","SESSION_ISSUED"])
                    check(name+" audit exact resource projection",all(a["resource_id"]==(order if a["action"]=="ORDER_READ" else lab) for a in actor_rows))
                check(name+" owner revokes replacement",owner_click("revoke")[0]==200)
                check(name+" replacement denied after revocation",expect(page,"/read/challenge",new_rd)["status"]==403)
                desktop_context.close()
                context.close()
                # Real React registration and OTP on independent anonymous browser.
                signup_context=browser.new_context(ignore_https_errors=True,service_workers="block",viewport={"width":390,"height":844})
                signup_page=signup_context.new_page()
                signup_page.goto(ORIGIN+"/register")
                pw_expect(signup_page.locator("#register-email")).to_be_visible(timeout=60000)
                signup_page.screenshot(path=str(Path(os.environ["DC_EVIDENCE"],name+"-register-before.png")),full_page=True)
                applicant="ci-otp-ui-"+name+"@example.com"
                signup_page.locator("#register-full-name").fill("CI Synthetic Applicant")
                signup_page.locator("#register-email").fill(applicant)
                signup_page.locator("#register-password").fill(password)
                signup_page.get_by_role("checkbox").nth(0).check()
                signup_page.get_by_role("checkbox").nth(1).check()
                with signup_page.expect_response(lambda r:r.url.endswith("/api/auth/signup") and r.request.method=="POST") as signup_response:
                    signup_page.get_by_role("button",name="Créer mon compte").click()
                pw_expect(signup_page.get_by_role("heading",name="Vérifiez votre adresse e-mail")).to_be_visible()
                check(name+" real signup transitions to OTP not activation",signup_response.value.status==202 and signup_page.locator("#signup-otp-password").input_value()=="")
                signup_page.evaluate("window.dispatchEvent(new Event('offline'))")
                pw_expect(signup_page.locator("[data-public-connectivity]")).to_be_visible()
                check(name+" auth offline notice without staff queue",signup_page.locator("[data-offline-queue-viewer]").count()==0 and signup_page.locator("[data-public-connectivity]").evaluate("(el)=>getComputedStyle(el).position!=='fixed'"))
                signup_page.screenshot(path=str(Path(os.environ["DC_EVIDENCE"],name+"-register-otp.png")),full_page=True)
                resend=signup_page.get_by_role("button",name="Renvoyer le code")
                resend.scroll_into_view_if_needed()
                check(name+" OTP resend not covered at 390",resend.evaluate("""el=>{const r=el.getBoundingClientRect();const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return r.height>=44&&!!hit&&el.contains(hit)}"""))
                signup_page.set_viewport_size({"width":320,"height":568})
                resend.scroll_into_view_if_needed()
                check(name+" OTP narrow viewport remains operable",signup_page.evaluate("document.documentElement.scrollWidth<=innerWidth") and resend.evaluate("""el=>{const r=el.getBoundingClientRect();const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return !!hit&&el.contains(hit)}"""))
                signup_page.set_viewport_size({"width":390,"height":844})
                signup_page.evaluate("window.dispatchEvent(new Event('online'))")
                pw_expect(signup_page.locator("[data-public-connectivity]")).to_have_count(0)
                check(name+" reconnect removes advisory without staff queue",signup_page.locator("[data-offline-queue-viewer]").count()==0)
                check(name+" OTP fields have accessible labels",signup_page.get_by_label("Confirmez votre mot de passe").count()==1 and signup_page.get_by_label("Code à six chiffres").count()==1)
                check(name+" OTP screen reflows at 390",signup_page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
                check(name+" OTP submit disabled without valid input",signup_page.get_by_role("button",name="Vérifier le code").is_disabled())
                mailbox=Path(os.environ["DC_LAB_ROOT"])/("otp-ui-"+name)
                code=mailbox.read_text();mailbox.unlink()
                assert re.fullmatch(r"[0-9]{6}",code)
                wrong="000000" if code!="000000" else "111111"
                signup_page.locator("#signup-otp-password").fill(password)
                signup_page.locator("#signup-otp-code").fill(wrong)
                signup_page.get_by_role("button",name="Vérifier le code").click()
                pw_expect(signup_page.get_by_role("alert")).to_have_text(re.compile("Code non validé"))
                check(name+" real OTP wrong code denied",signup_page.get_by_role("heading",name="Vérifiez votre adresse e-mail").is_visible())
                pw_expect(signup_page.locator("#signup-otp-password")).to_have_value("")
                check(name+" OTP failure clears password and code",signup_page.locator("#signup-otp-code").input_value()=="")
                # Age only this synthetic row to exercise actual resend after server cooldown.
                from backend.services.signup_email_otp_candidate import email_verifications, _now, COOLDOWN, _row
                from sqlalchemy import update
                with database.SessionLocal() as db:
                    with db.begin():
                        u=db.query(models.User).filter_by(email=applicant).one()
                        previous=_row(db,u.id)
                        db.execute(update(email_verifications).where(email_verifications.c.user_id==u.id).values(sent_at=_now()-COOLDOWN-timedelta(seconds=1)))
                signup_page.locator("#signup-otp-password").fill(password)
                signup_page.locator("#signup-otp-code").fill(code)
                signup_page.locator("#signup-otp-code").focus()
                signup_page.keyboard.press("Tab")
                check(name+" OTP keyboard reaches verify",signup_page.get_by_role("button",name="Vérifier le code").evaluate("(el)=>el===document.activeElement"))
                signup_page.keyboard.press("Tab")
                check(name+" OTP keyboard reaches resend",resend.evaluate("(el)=>el===document.activeElement"))
                with signup_page.expect_response(lambda r:r.url.endswith("/api/auth/signup-email/resend") and r.request.method=="POST") as resend_response:
                    resend.click()
                pw_expect(signup_page.get_by_role("button",name=re.compile("Renvoyer dans"))).to_be_disabled()
                pw_expect(signup_page.locator("#signup-otp-password")).to_have_value("")
                replacement_code=mailbox.read_text();mailbox.unlink()
                with database.SessionLocal() as db:
                    u=db.query(models.User).filter_by(email=applicant).one()
                    current=_row(db,u.id)
                    check(name+" OTP real resend rotates persisted challenge",resend_response.value.status==202 and replacement_code!=code and current["generation"]!=previous["generation"] and current["send_count"]==2)
                check(name+" OTP resend clears code and enforces countdown",signup_page.locator("#signup-otp-code").input_value()=="" and signup_page.get_by_role("button",name=re.compile("Renvoyer dans")).is_disabled())
                signup_page.locator("#signup-otp-password").fill(password)
                signup_page.locator("#signup-otp-code").fill(code)
                signup_page.get_by_role("button",name="Vérifier le code").click()
                pw_expect(signup_page.get_by_role("alert")).to_have_text(re.compile("Code non validé"))
                pw_expect(signup_page.locator("#signup-otp-password")).to_have_value("")
                check(name+" previous code denied after real resend",signup_page.locator("#signup-otp-code").input_value()=="")
                signup_page.locator("#signup-otp-password").fill(password)
                signup_page.locator("#signup-otp-code").fill(replacement_code)
                signup_page.get_by_role("button",name="Vérifier le code").click()
                pw_expect(signup_page.get_by_role("heading",name="Adresse e-mail vérifiée")).to_be_visible()
                check(name+" OTP success explicitly awaits approval",signup_page.locator('section[aria-labelledby="otp-success"]').get_by_role("status").inner_text().startswith("Votre demande reste en attente"))
                with database.SessionLocal() as db:
                    from backend.services.signup_email_otp_candidate import has_verified_email
                    u=db.query(models.User).filter_by(email=applicant).one()
                    check(name+" OTP UI proof persisted without activating",has_verified_email(db,user_id=u.id,email=u.email) and not u.is_active and not u.is_licensed and u.approval_status=="pending")
                signup_page.screenshot(path=str(Path(os.environ["DC_EVIDENCE"],name+"-register-verified.png")),full_page=True)
                signup_context.close()
            finally:browser.close()
    # 2 prior owner prepare successes, use wrong keys to exhaust the same fixed budget.
    for _ in range(3):
        code,_,_=http(PREFIX+"/owner/prepare",prepare_payload(fixtures["chromium"][0],"0"*64,"0"*64),owner)
        assert code==403
    code,_,headers=http(PREFIX+"/owner/prepare",prepare_payload(fixtures["chromium"][0],"0"*64,"0"*64),owner)
    check("owner prepare sixth request rate limited",code==429 and int(headers["Retry-After"])>0)
    assert [r['label'] for r in rows]==["verified TLS certificate and real health","owner route refuses anonymous","external route refuses foreign origin","chromium external Pocket has independent product entry","chromium CSP delivered","chromium inline script blocked","chromium actual React route verifies Desktop authority","chromium owner-only Desktop shell","chromium unauthenticated Pocket availability denied","chromium Desktop 1280 no horizontal overflow","chromium Pocket context cannot open owner Desktop","chromium Pocket fingerprint matches local public key","chromium Desktop requires explicit confirmation","chromium Desktop confirmation cannot authorize different action","chromium Desktop target edit invalidates confirmation","chromium Desktop owner prepares exact binding","chromium altered approved cabinet refused before signature","chromium Pocket preview rejects wrong independently entered cabinet","chromium Pocket preview fills exact technical identifiers","chromium Pocket invitation requires explicit confirmation","chromium browser signature accepted by actual server","chromium Pocket clears accepted invitation","chromium enrollment replay refused","chromium real session minted no-store","chromium read denied before explicit grant","chromium owner grant","chromium minimized actual order projection","chromium signed read replay refused","chromium cross cabinet session denied","chromium key survives page reload","chromium lost key fails closed","chromium recovery refused before owner revocation","chromium Desktop revocation commits","chromium revoked token cannot challenge","chromium revoked device cannot issue session","chromium explicit owner recovery creates distinct identity","chromium replacement browser proof completes","chromium replacement session issued","chromium recovery inherits no previous assignment","chromium old generation remains denied","chromium owner explicitly regrants new generation","chromium replacement reads only explicit minimized order","chromium UI opens bound session by real click","chromium UI displays only minimal assigned order","chromium UI mobile no horizontal overflow","chromium UI lock clears projection","chromium UI locked read denied","chromium audit external actor distinct and exact","chromium audit exact resource projection","chromium owner revokes replacement","chromium replacement denied after revocation","chromium real signup transitions to OTP not activation","chromium auth offline notice without staff queue","chromium OTP resend not covered at 390","chromium OTP narrow viewport remains operable","chromium reconnect removes advisory without staff queue","chromium OTP fields have accessible labels","chromium OTP screen reflows at 390","chromium OTP submit disabled without valid input","chromium real OTP wrong code denied","chromium OTP failure clears password and code","chromium OTP keyboard reaches verify","chromium OTP keyboard reaches resend","chromium OTP real resend rotates persisted challenge","chromium OTP resend clears code and enforces countdown","chromium previous code denied after real resend","chromium OTP success explicitly awaits approval","chromium OTP UI proof persisted without activating","webkit external Pocket has independent product entry","webkit CSP delivered","webkit inline script blocked","webkit actual React route verifies Desktop authority","webkit owner-only Desktop shell","webkit unauthenticated Pocket availability denied","webkit Desktop 1280 no horizontal overflow","webkit Pocket context cannot open owner Desktop","webkit Pocket fingerprint matches local public key","webkit Desktop requires explicit confirmation","webkit Desktop confirmation cannot authorize different action","webkit Desktop target edit invalidates confirmation","webkit Desktop owner prepares exact binding","webkit altered approved cabinet refused before signature","webkit Pocket preview rejects wrong independently entered cabinet","webkit Pocket preview fills exact technical identifiers","webkit Pocket invitation requires explicit confirmation","webkit browser signature accepted by actual server","webkit Pocket clears accepted invitation","webkit enrollment replay refused","webkit real session minted no-store","webkit read denied before explicit grant","webkit owner grant","webkit minimized actual order projection","webkit signed read replay refused","webkit cross cabinet session denied","webkit key survives page reload","webkit lost key fails closed","webkit recovery refused before owner revocation","webkit Desktop revocation commits","webkit revoked token cannot challenge","webkit revoked device cannot issue session","webkit explicit owner recovery creates distinct identity","webkit replacement browser proof completes","webkit replacement session issued","webkit recovery inherits no previous assignment","webkit old generation remains denied","webkit owner explicitly regrants new generation","webkit replacement reads only explicit minimized order","webkit UI opens bound session by real click","webkit UI displays only minimal assigned order","webkit UI mobile no horizontal overflow","webkit UI lock clears projection","webkit UI locked read denied","webkit audit external actor distinct and exact","webkit audit exact resource projection","webkit owner revokes replacement","webkit replacement denied after revocation","webkit real signup transitions to OTP not activation","webkit auth offline notice without staff queue","webkit OTP resend not covered at 390","webkit OTP narrow viewport remains operable","webkit reconnect removes advisory without staff queue","webkit OTP fields have accessible labels","webkit OTP screen reflows at 390","webkit OTP submit disabled without valid input","webkit real OTP wrong code denied","webkit OTP failure clears password and code","webkit OTP keyboard reaches verify","webkit OTP keyboard reaches resend","webkit OTP real resend rotates persisted challenge","webkit OTP resend clears code and enforces countdown","webkit previous code denied after real resend","webkit OTP success explicitly awaits approval","webkit OTP UI proof persisted without activating","owner prepare sixth request rate limited"]
    assert all(r['pass'] is True for r in rows)
finally:
    Path(os.environ["DC_EVIDENCE"],"external-lab-runtime.json").write_text(json.dumps(rows,indent=2))
