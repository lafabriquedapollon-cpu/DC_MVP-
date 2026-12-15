"""D5 GATE02 R1: actual CabinetMultiViewLab, R3/R5/R6, real auth/API and SQLCipher.
Only navigation shell is LAB; no physical monitor or product route activation."""
import copy,hashlib,json,os
from datetime import datetime,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from backend import database,models
from lab.lot07_d5_screen_fixture import install_screen_fixture

def run_integrated(base,p,p2,aid,raw,password,cookie_name,digest,before):
    out=Path(os.environ["DC_EVIDENCE"])/"d5-integrated";out.mkdir()
    report={"head":os.environ["GITHUB_SHA"],"checks":{},"captures":[]}
    def check(name,condition):
        assert name not in report["checks"]
        report["checks"][name]=bool(condition)
        print("D5_INTEGRATED_"+name+"="+("PASS" if condition else "FAIL"),flush=True)
        assert condition,name
    def shot(page,name):
        f=out/(name+".png")
        page.screenshot(path=f,animations="disabled",full_page=True)
        report["captures"].append({"file":f.name,"sha256":hashlib.sha256(f.read_bytes()).hexdigest(),"viewport":page.viewport_size})
    def layout(page,value,count):
        # R8.3 intentionally hides legacy controls whenever the persisted
        # R5 panel is rendered. Exercise the real, visible authority only.
        prefs=page.get_by_test_id("r5-multiview-prefs")
        expect(prefs).to_be_visible(timeout=15000)
        toggle=prefs.get_by_test_id("r5-multiview-toggle")
        if toggle.get_attribute("aria-expanded")!="true":toggle.click()
        select=prefs.get_by_label("Disposition R5")
        expect(select).to_be_visible()
        select.select_option(value)
        prefs.get_by_role("button",name="Aperçu",exact=True).click()
        expect(prefs.get_by_test_id("r5-multiview-preview")).to_be_visible()
        with page.expect_response(lambda r:"/workstation/r5-preferences" in r.url and r.request.method=="PUT",timeout=15000) as saved:
            prefs.get_by_role("button",name="Appliquer",exact=True).click()
        assert saved.value.status==200,"R5 layout persistence refused"
        record=saved.value.json()["record"]
        expect(page.locator("[data-v15-071-viewslot]")).to_have_count(count,timeout=12000)
        expect(toggle).to_have_attribute("aria-expanded","false",timeout=12000)
        return record
    def button(page):return page.get_by_role("button",name="Ouvrir sur un autre écran")
    def opened(page):
        expect(button(page)).to_be_enabled(timeout=15000)
        with page.expect_popup(timeout=12000) as popup:button(page).click()
        child=popup.value
        child.get_by_test_id("r6d-readonly-presenter").wait_for(timeout=12000)
        return child
    def closed(child):
        if not child.is_closed():child.wait_for_event("close",timeout=18000)
        return child.is_closed()
    def no_reopen(ctx,page):
        # Observe a full authorization poll interval; no unsolicited new popup.
        page.wait_for_timeout(10000)
        return len(ctx.pages)==1
    blocked=[];errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            ctx=browser.new_context(viewport={"width":1920,"height":1080},service_workers="block")
            install_screen_fixture(ctx)
            def guard(route):
                if route.request.url.startswith(base+"/"):route.continue_()
                else:
                    blocked.append("non-loopback request")
                    route.abort()
            ctx.route("**/*",guard)
            ctx.add_cookies([{"name":cookie_name,"value":raw,"url":base,"httpOnly":True}])
            login=ctx.request.post(base+"/api/auth/login",form={"username":"d5-actor@example.com","password":password})
            check("REAL_LOGIN",login.status==200 and any(c["name"]=="access_token" and c["httpOnly"] for c in ctx.cookies()))
            page=ctx.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            url=base+f"/d5-integrated/d5-integrated.html?patient={p}&alternative={p2}"
            page.goto(url)
            expect(page.get_by_test_id("multiview-real-dossier")).to_be_visible(timeout=20000)
            expect(page.get_by_test_id("r5-multiview-prefs")).to_be_visible(timeout=15000)
            check("DEFAULT_NO_PRESENTATION",len(ctx.pages)==1 and button(page).count()==0)
            check("R5_SINGLE_VISIBLE_AUTHORITY",page.get_by_test_id("r5-multiview-toggle").is_visible() and not page.get_by_label("Disposition MultiView").is_visible())
            shot(page,"before-two-pane")
            layout(page,"dossier-media-suivi-3cols",3)
            expect(page.get_by_test_id("r6-longitudinal-three-points")).to_be_visible(timeout=15000)
            check("THREE_REAL_SLOTS",page.locator("[data-v15-071-viewslot]").evaluate_all("els=>els.map(e=>e.dataset.v15071Viewslot || e.getAttribute('data-v15-071-viewslot'))")==["dossier","imagerie","suivi"] and page.get_by_test_id("multiview-real-dossier").is_visible())
            check("THREE_NO_AUTO_POPUP",len(ctx.pages)==1)
            shot(page,"three-pane-1920")
            child=opened(page)
            wire=page.evaluate("window.labWire")
            check("REAL_NESTED_PROJECTION",child.evaluate("self.origin")=="null" and child.locator("article").count()==3 and len(wire)>=1 and set(wire[-1]["snapshot"])=={"pair","points"} and all(set(src)=={"kind"} for pt in wire[-1]["snapshot"]["points"] for src in pt["sources"]) and "SYNTHETIC-A" not in child.locator("body").inner_text())
            shot(child,"patient-projection")
            layout(page,"media-focus",1)
            check("MONO_CLOSE",closed(child) and button(page).count()==0 and no_reopen(ctx,page))
            shot(page,"mono-1920")
            layout(page,"dossier-media-suivi-3cols",3)
            expect(button(page)).to_be_enabled(timeout=15000)
            check("RETURN_THREE_EXPLICIT_ONLY",no_reopen(ctx,page))
            child=opened(page)
            page.set_viewport_size({"width":1280,"height":900})
            expect(page.get_by_test_id("multiview-responsive-single-media-fallback")).to_be_visible(timeout=12000)
            check("NARROW_SAFE_FALLBACK_CLOSE",closed(child) and button(page).count()==0 and no_reopen(ctx,page))
            shot(page,"fallback-1280")
            page.set_viewport_size({"width":1920,"height":1080})
            # R5 may safely reset to standard after scope/width change.
            expect(page.get_by_test_id("r5-multiview-prefs")).to_be_visible(timeout=15000)
            layout(page,"dossier-media-suivi-3cols",3)
            expect(button(page)).to_be_enabled(timeout=15000)
            check("RESTORE_WIDTH_NO_REOPEN",no_reopen(ctx,page))
            child=opened(page)
            page.get_by_role("button",name="Changer patient LAB").click()
            expect(page.get_by_test_id("multiview-real-dossier")).to_contain_text("SYNTHETIC-A2",timeout=15000)
            check("PATIENT_SWITCH_CLOSE",closed(child) and no_reopen(ctx,page))
            layout(page,"dossier-media-suivi-3cols",3)
            child=opened(page)
            with database.SessionLocal() as db:
                db.get(models.User,aid).permissions={"patients":True,"clinical":False,"cephalo":False};db.commit()
            page.get_by_role("button",name="Relire profil LAB").click()
            expect(button(page)).to_have_count(0,timeout=15000)
            check("PERMISSION_REVOKED_CLOSE",closed(child) and no_reopen(ctx,page))
            with database.SessionLocal() as db:
                db.get(models.User,aid).permissions={"patients":True,"clinical":True,"cephalo":True};db.commit()
            page.get_by_role("button",name="Relire profil LAB").click()
            expect(page.get_by_test_id("r5-multiview-prefs")).to_be_visible(timeout=15000)
            # Persisted R5 layout, not popup state. Reload real API preference.
            record=layout(page,"dossier-media-suivi-3cols",3)
            check("R5_PERSISTED_METADATA_ONLY",set(record)=={"version","tenantId","userId","workstationId","signature","layout"} and set(record["layout"])=={"version","userId","workstationId","id","geometry","slots","ratio"} and all(set(slot)=={"id","module"} for slot in record["layout"]["slots"]))
            expect(button(page)).to_be_enabled(timeout=15000)
            check("R5_APPLY_NO_REOPEN",no_reopen(ctx,page))
            page.reload()
            expect(button(page)).to_be_enabled(timeout=20000)
            check("R5_RELOAD_NO_REOPEN",no_reopen(ctx,page))
            child=opened(page)
            # Simulate loss of detached window (not physical monitor hotplug).
            child.close()
            check("DETACHED_WINDOW_CLOSE_NO_REOPEN",no_reopen(ctx,page))
            # Make rollback deterministic by saving a known predecessor.
            layout(page,"media-focus",1)
            record=layout(page,"dossier-media-suivi-3cols",3)
            child=opened(page)
            prefs=page.get_by_test_id("r5-multiview-prefs")
            prefs.get_by_test_id("r5-multiview-toggle").click()
            with page.expect_response(lambda r:"/workstation/r5-preferences/rollback" in r.url and r.request.method=="POST",timeout=15000) as undone:
                prefs.get_by_role("button",name="Rollback",exact=True).click()
            assert undone.value.status==200
            expect(page.locator("[data-v15-071-viewslot]")).to_have_count(1,timeout=12000)
            check("R5_ROLLBACK_CLOSE",undone.value.json()["record"]["layout"]["geometry"]=="single" and closed(child) and button(page).count()==0 and no_reopen(ctx,page))
            record=layout(page,"dossier-media-suivi-3cols",3)
            child=opened(page)
            endpoint=base+"/api/workstation/r5-preferences"
            prior=ctx.request.get(endpoint).json()
            assert prior["record"]==record
            invalid=copy.deepcopy(record);invalid["patientId"]=p2
            refused=ctx.request.put(endpoint,data={"record":invalid,"expectedRevision":prior["revision"]})
            check("R5_INVALID_WRITE_REFUSED",refused.status==422 and ctx.request.get(endpoint).json()==prior and not child.is_closed())
            # Corrupt only the disposable synthetic preference row. Exercise
            # real server refusal and real UI boot fallback; always restore it.
            station_id=record["workstationId"]
            with database.SessionLocal() as db:
                row=db.query(models.R5DesktopPreference).filter_by(user_id=aid,workstation_id=station_id).one()
                original=copy.deepcopy(row.payload)
                row.payload={**original,"patientId":p2};db.commit()
            try:
                check("R5_CORRUPT_STORAGE_REFUSED",ctx.request.get(endpoint).status==409)
                with page.expect_response(lambda r:"/workstation/r5-preferences" in r.url and r.request.method=="GET" and r.status==409,timeout=20000):
                    page.reload()
                expect(page.get_by_test_id("multiview-real-dossier")).to_be_visible(timeout=15000)
                expect(page.locator("[data-v15-071-viewslot]")).to_have_count(2,timeout=12000)
                check("R5_INVALID_RESTORE_SAFE_DEFAULT",closed(child) and page.get_by_test_id("r5-multiview-prefs").count()==0 and button(page).count()==0 and no_reopen(ctx,page))
                shot(page,"invalid-r5-safe-default")
            finally:
                with database.SessionLocal() as db:
                    row=db.query(models.R5DesktopPreference).filter_by(user_id=aid,workstation_id=station_id).one()
                    row.payload=original;db.commit()
            check("R5_FIXTURE_RESTORED",ctx.request.get(endpoint).json()==prior)
            page.reload()
            expect(button(page)).to_be_enabled(timeout=20000)
            check("R5_VALID_RESTORE_NO_REOPEN",no_reopen(ctx,page))
            child=opened(page)
            with database.SessionLocal() as db:
                row=db.get(models.WorkstationMode,station_id)
                assert row.revoked_at is None
                row.revoked_at=datetime.now(timezone.utc).replace(tzinfo=None);db.commit()
            try:
                # No UI event required for the ongoing R6 authority poll.
                check("INTEGRATED_POSTE_REVOCATION_CLOSE",closed(child) and no_reopen(ctx,page))
                # Exercise the real existing workstation lifecycle event
                # for the parent composition; this is not monitor hotplug.
                page.evaluate("window.dispatchEvent(new Event('dc-workstation-mode-changed'))")
                expect(page.locator("[data-v15-071-viewslot]")).to_have_count(0,timeout=15000)
                check("REVOKED_POSTE_PARENT_DENIED",button(page).count()==0 and len(ctx.pages)==1)
                shot(page,"revoked-poste-denied")
            finally:
                with database.SessionLocal() as db:
                    db.get(models.WorkstationMode,station_id).revoked_at=None;db.commit()
            page.evaluate("window.dispatchEvent(new Event('dc-workstation-mode-changed'))")
            expect(button(page)).to_be_enabled(timeout=20000)
            check("POSTE_RESTORED_NO_REOPEN",no_reopen(ctx,page))
            child=opened(page)
            page.evaluate("labScreens.unplug()")
            check("INTEGRATED_SCREEN_UNPLUG_CLOSE",closed(child) and no_reopen(ctx,page) and page.locator("[data-v15-071-viewslot]").count()==3)
            page.evaluate("labScreens.replug()")
            check("INTEGRATED_SCREEN_REPLUG_NO_REOPEN",no_reopen(ctx,page) and page.locator("[data-v15-071-viewslot]").count()==3)
            child=opened(page)
            check("INTEGRATED_SCREEN_EXPLICIT_REOPEN",child.locator("article").count()==3)
            child.close()
            shot(page,"screen-replug-practitioner")
            ctx.close();browser.close()
        check("NO_EXTERNAL_REQUEST",not blocked)
        check("NO_PAGE_ERRORS",not errors)
        check("NO_CLINICAL_MUTATION",digest()==before)
    finally:
        report["externalRequests"]=len(blocked);report["pageErrorCount"]=len(errors)
        (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(f"D5_INTEGRATED_TOTAL={sum(report['checks'].values())}/{len(report['checks'])}",flush=True)
    assert len(report["checks"])==31 and all(report["checks"].values())
