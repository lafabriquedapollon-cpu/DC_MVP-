// B2-C visual baseline: real DocumentHub in the patient route, no mocked auth or data.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {setTimeout as sleep} from 'node:timers/promises';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_TEST_SCOPE==='cycle-ui-before'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
const evidence=process.env.DC_EVIDENCE,web='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const rows=[];let browser,stage='fixture';
const mark=(label,pass,meta={})=>{rows.push({label,pass,...meta});console.log('J3_UI_BEFORE_CASE '+JSON.stringify(rows.at(-1)));assert(pass,label)};
try{
 const login=await fetch(api+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-owner@example.com',password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(15000)});
 assert.equal(login.status,200);
 const auth=await login.json(),headers={Authorization:'Bearer '+auth.access_token};
 const station=await fetch(api+'/api/workstation/state',{headers,signal:AbortSignal.timeout(15000)});
 assert.equal(station.status,200);
 const cookie=station.headers.getSetCookie().find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));
 assert(cookie);const state=await station.json();
 const patientResponse=await fetch(api+'/api/patients/',{method:'POST',headers:{...headers,Cookie:cookie.split(';')[0],'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:'DraftStudio',date_naissance:'2001-04-05',sexe:'M',telephone:'0600000095'}),signal:AbortSignal.timeout(15000)});
 assert.equal(patientResponse.status,200);
 const patient=await patientResponse.json();assert(Number.isInteger(patient.id));
 mark('real synthetic patient and workstation',true);
 stage='browser';
 let ready=false;
 for(let i=0;i<60;i++){try{if((await fetch(web,{signal:AbortSignal.timeout(1500)})).ok){ready=true;break}}catch{}await sleep(1000)}
 assert(ready,'Vite not ready');
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],proxy:{server:'http://127.0.0.1:1',bypass:'127.0.0.1,localhost'}});
 const context=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 await context.route('**/*',r=>[web,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 // Transfer only the actual synthetic workstation cookie in memory; login is through the real UI.
 await context.addCookies([{name:'dc_workstation',value:cookie.split(';')[0].slice('dc_workstation='.length),url:api,httpOnly:true,sameSite:'Lax'}]);
 const page=await context.newPage();
 stage='login';
 await page.goto(web+'/login');
 await page.locator('input[type=email]').fill('ci-owner@example.com');
 await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:45000});
 await page.locator('button[type=submit]').first().click();
 mark('real UI login',(await response).status()===200);
 await page.waitForFunction(()=>{try{return !!JSON.parse(localStorage.getItem('auth-storage')||'null')?.state?.user}catch{return false}},null,{timeout:45000});
 stage='authority';
 const authority=await page.evaluate(async api=>{const r=await fetch(api+'/api/workstation/state',{credentials:'include'});const x=await r.json().catch(()=>({}));return {status:r.status,id:x.workstationId,locked:x.stationLocked}},api);
 mark('browser same registered workstation',authority.status===200&&authority.id===state.workstationId&&authority.locked===false);
 for(const kind of ['ordonnance','certificat','devis','honoraires','libre']){
  stage='studio-'+kind;
  await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab='+kind);
  const tabs=page.locator('[data-tour="document-tabs"]');
  await tabs.waitFor({timeout:60000});
  await tabs.locator('[data-tour="tab-'+kind+'"][aria-pressed="true"]').waitFor({timeout:30000});
  mark(kind+' real DocumentHub route',new URL(page.url()).pathname==='/patients/'+patient.id);
  // Capture the actual editor rather than an auto-open preview modal or skeleton.
  const content=page.locator('[data-tour="document-hub-content"]');
  await content.waitFor({state:'visible',timeout:30000});
  if(kind==='certificat'||kind==='libre'){
   const preview=page.locator('[data-ordonnance-desktop-preview="inline"]');
   await preview.waitFor({state:'visible',timeout:30000});
   await preview.getByRole('button',{name:'Fermer',exact:true}).click();
   await preview.waitFor({state:'hidden',timeout:30000});
  }
  for(const width of [1440,1280,768,390]){
   await page.setViewportSize({width,height:900});
   await page.evaluate(()=>document.fonts.ready);
   // On compact screens the header and tabs occupy most of the viewport.
   // Scroll the actual editor into view, without hiding banners or changing DOM/CSS.
   await content.evaluate(el=>el.scrollIntoView({block:'start',inline:'nearest',behavior:'instant'}));
   await page.waitForTimeout(700);
   const selected=tabs.locator('[data-tour="tab-'+kind+'"][aria-pressed="true"]');
   const visibility=await content.evaluate(el=>{
    const selector='button:not([disabled]),input:not([type="hidden"]):not([disabled]),textarea:not([disabled]),select:not([disabled]),[contenteditable="true"]';
    const controls=[...el.querySelectorAll(selector)];
    let reachable=0, visible=0;
    for(const c of controls){
     const r=c.getBoundingClientRect(),style=getComputedStyle(c);
     if(r.width<=0||r.height<=0||style.visibility==='hidden'||style.display==='none')continue;
     const x=r.left+r.width/2,y=r.top+r.height/2;
     if(x<0||x>=innerWidth||y<0||y>=innerHeight)continue;
     visible++;
     const hit=document.elementFromPoint(x,y);
     if(hit&&(hit===c||c.contains(hit)))reachable++;
    }
    return {controls:controls.length,visible,reachable};
   });
   const previewVisible=await page.locator('[aria-labelledby="document-studio-live-preview-title"],[data-ordonnance-desktop-preview="inline"]').filter({visible:true}).count();
   const active=await selected.count()===1;
   const passed=active&&visibility.reachable>0&&previewVisible===0;
   // Retain the failing viewport, not just successful screenshots.
   await page.screenshot({path:path.join(evidence,'before-'+kind+'-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
   mark(kind+' visible editor '+width,passed,{width,height:900,active,previewVisible,...visibility});
   mark(kind+' BEFORE '+width,true,{width,height:900});
  }
  await page.setViewportSize({width:1440,height:900});
 }
 await context.close();
}catch(error){
 console.log('J3_UI_BEFORE_DIAGNOSTIC '+JSON.stringify({stage,errorType:error?.name==='TimeoutError'?'TimeoutError':'Other'}));
 throw Error('J3_UI_BEFORE_FAILED_'+stage);
}finally{
 if(browser)await browser.close();
 fs.writeFileSync(path.join(evidence,'j3-b2-c-before-results.json'),JSON.stringify(rows,null,2));
}
assert.equal(rows.length,48);
