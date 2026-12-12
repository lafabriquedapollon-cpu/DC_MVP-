// Real Desktop photo editor, no request mocks or injected auth.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import path from 'node:path';
import fs from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
const root=process.env.DC_G4_ROOT;
const patient=Number(process.env.DC_G4_PATIENT);
const origin='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&root&&Number.isSafeInteger(patient));
const req=createRequire(path.join(process.env.DC_G4_BROWSER,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
for(let i=0;i<60;i++){try{if((await fetch(origin+'/login')).ok)break;}catch{}await sleep(500);}
const browser=await chromium.launch({executablePath:process.env.DC_G4_CHROME,headless:true,args:['--no-sandbox','--disable-background-networking','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
try{
 const ctx=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 await ctx.route('**/*',r=>[origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const page=await ctx.newPage();
 // Bounded synthetic diagnostics: no query strings, bodies, cookies, tokens or external URLs.
 const classify=req=>{
   const u=new URL(req.url());
   if(![origin,api].includes(u.origin))return 'EXTERNAL_BLOCKED';
   if(!/^\/api\/[a-zA-Z0-9_./-]+$/.test(u.pathname))return 'OTHER_LOCAL';
   return u.pathname.replace(/\/\d+(?=\/|$)/g,'/:id');
 };
 page.on('requestfailed',req=>console.log('B06_UX_REQUEST_FAILED',req.method(),classify(req),req.failure()?.errorText?.match(/^net::ERR_[A-Z_]+$/)?.[0]||'FAILED'));
 page.on('response',res=>{if(res.status()>=400)console.log('B06_UX_HTTP_ERROR',res.request().method(),classify(res.request()),res.status());});
 await page.goto(origin+'/login');
 await page.locator('input[type=email]').fill('g4-a@example.com');
 await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST');
 await page.locator('button[type=submit]').first().click();const loginResponse=await login;assert.equal(loginResponse.status(),200);
 const access=(await loginResponse.json()).access_token;assert(typeof access==='string'&&access.length>0,'Real login token required');
 await page.goto(origin+'/hub?enroll=1');
 const enrollment=page.locator('[data-workstation-enrollment]');
 await enrollment.waitFor({timeout:45000});
 await enrollment.getByText('Récupération propriétaire sans code',{exact:true}).click();
 await enrollment.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
 const enroll=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST');
 await enrollment.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();
 assert.equal((await enroll).status(),200);
 await enrollment.waitFor({state:'hidden',timeout:30000});
 console.log('G4_RUNTIME_DESKTOP_LOGIN_ENROLL_PASS');
 // Real authenticated API on the browser's own enrolled cookie jar. No UI auth override.
 const headers={Authorization:'Bearer '+access};
 const hub=await ctx.request.get(api+'/api/workstation/bootstrap',{headers});assert.equal(hub.status(),200);assert.equal((await hub.json()).defaultExperience,null);
 const pin=process.env.DC_B06_SYNTH_PIN;assert(/^\d{6}$/.test(pin||''));
 const mode=await ctx.request.post(api+'/api/workstation/mode',{headers,data:{mode:'cabinet',ownerPin:pin}});
 assert.equal(mode.status(),200);assert.equal((await mode.json()).defaultExperience,'cabinet');
 const state=await ctx.request.get(api+'/api/workstation/bootstrap',{headers});assert.equal(state.status(),200);assert.equal((await state.json()).defaultExperience,'cabinet');
 console.log('B06_DESKTOP_EXPLICIT_CABINET_PASS');
 const practitionerResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/patients/'+patient+'/practitioner'&&r.request().method()==='GET'&&r.status()===200,{timeout:30000});
 await page.goto(origin+'/patients/'+patient+'?tab=radiology');
 assert.deepEqual(await (await practitionerResponse).json(),{patient_id:patient,practitioner:null});
 console.log('B06_UX_PRACTITIONER_HTTP_PASS');
 const review=page.locator('[data-b06-review]');await review.waitFor({timeout:30000});
 const image=review.getByRole('img',{name:'Capture de test non attribuée'});await image.waitFor({timeout:15000});
 await page.waitForFunction(()=>{const e=document.querySelector('[data-b06-review] img');return e&&e.complete&&e.naturalWidth>0;});
 const confirm=review.getByRole('button',{name:'Confirmer la revue synthétique'});assert(await confirm.isDisabled());
 const panelFits=()=>review.evaluate(e=>e.scrollWidth<=e.clientWidth+2&&Array.from(e.querySelectorAll('input,button')).every(x=>x.getBoundingClientRect().width<=e.clientWidth+2));
 assert(await panelFits(),'B06 panel desktop overflow');
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-before.png')});
 await page.setViewportSize({width:768,height:900});
 await page.waitForFunction(()=>innerWidth===768);
 assert(await panelFits(),'B06 panel 768 overflow');
 if(process.env.DC_EVIDENCE){await review.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-768.png')});}
 await page.setViewportSize({width:1440,height:900});
 await page.waitForFunction(()=>innerWidth===1440);
 console.log('B06_UX_REFLOW_1440_768_PASS');
 // 720 CSS pixels is a responsive reflow probe, not proof of native browser zoom.
 await page.setViewportSize({width:720,height:900});
 await page.waitForFunction(()=>innerWidth===720);
 assert(await panelFits(),'B06 panel 720 overflow');
 if(process.env.DC_EVIDENCE){await review.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-720.png')});}
 await page.setViewportSize({width:1440,height:900});
 await page.waitForFunction(()=>innerWidth===1440);
 console.log('B06_UX_REFLOW_720_PASS');
 await review.getByLabel('Numéro de dossier').fill('B06-TEST-a');
 await review.getByLabel('Date de naissance (JJ/MM/AAAA)').fill('01012000');
 await review.getByRole('checkbox').check();assert(await confirm.isEnabled());
 const reviewed=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/imaging/acquisition/synthetic-review/'+patient&&r.request().method()==='POST');
 await confirm.click();const rr=await reviewed;assert.equal(rr.status(),200);const result=await rr.json();assert.equal(result.status,'SYNTHETIC_REVIEWED');assert.equal(result.clinical_enabled,false);assert.equal(result.server_confirmed,false);
 await review.getByRole('status').waitFor();
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-after.png')});
 console.log('B06_ACTUAL_DESKTOP_SYNTHETIC_REVIEW_PASS');
 const transfer=review.getByRole('button',{name:'Stocker dans Media Core (test)'});
 const isTransfer=r=>new URL(r.url()).pathname==='/api/imaging/acquisition/synthetic-review/'+patient+'/transfer'&&r.request().method()==='POST';
 const refused=page.waitForResponse(isTransfer);await transfer.click();assert.equal((await refused).status(),503);
 await review.getByRole('alert').filter({hasText:'Stockage synthétique non confirmé'}).waitFor();
 assert.equal(await review.locator('[data-b06-transfer-receipt]').count(),0);
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-media-refused.png')});
 fs.writeFileSync(path.join(root,'b06-ui-transfer-refused'),'refused',{flag:'wx'});
 // The parent verifies rollback in real PG, then restores only its test fault.
 const deadline=Date.now()+45000;
 while(!fs.existsSync(path.join(root,'b06-ui-transfer-retry'))&&Date.now()<deadline)await sleep(100);
 assert(fs.existsSync(path.join(root,'b06-ui-transfer-retry')),'B06 rollback verification timeout');
 const stored=page.waitForResponse(isTransfer);await transfer.click();const sr=await stored;assert.equal(sr.status(),200);
 const receipt=await sr.json();assert.equal(receipt.status,'SYNTHETIC_MEDIA_STORED');
 assert.equal(receipt.capture,result.capture);assert.equal(receipt.sha256,result.sha256);
 assert.equal(receipt.server_confirmed,false);assert.equal(receipt.clinical_enabled,false);
 await review.locator('[data-b06-transfer-receipt]').waitFor();
 assert.equal(await review.getByRole('alert').count(),0,'B06 stale local error after successful retry');
 console.log('B06_UX_LOCAL_ERROR_CLEARED_PASS');
 // Do not dismiss or suppress unrelated toasts; report actual observed UI state.
 const networkToast=await page.getByText('Serveur injoignable',{exact:true}).count();
 console.log('B06_UX_NETWORK_TOAST_COUNT',networkToast);
 const retry=await ctx.request.post(api+'/api/imaging/acquisition/synthetic-review/'+patient+'/transfer',{headers,data:{capture:receipt.capture,sha256:receipt.sha256}});
 assert.equal(retry.status(),200);assert.deepEqual(await retry.json(),receipt);
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-media-after.png')});
 console.log('B06_ACTUAL_DESKTOP_SYNTHETIC_TRANSFER_PASS');
 await page.goto(origin+'/patients/'+patient+'/edit');
 const editor=page.locator('[data-patient-photo-editor]');await editor.waitFor({timeout:30000});
 await editor.getByLabel('Importer une photo du patient').setInputFiles(path.join(root,'green.png'));
 const dialog=page.getByRole('dialog',{name:'Recadrer la photo'});await dialog.waitFor({timeout:15000});
 const save=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/patients/'+patient+'/photo'&&r.request().method()==='POST');
 await dialog.getByRole('button',{name:'Enregistrer la photo'}).click();
 assert.equal((await save).status(),200);await dialog.waitFor({state:'hidden'});
 await page.waitForFunction(()=>{const e=document.querySelector('[data-patient-photo-editor] img');if(!e||!e.complete||!e.naturalWidth)return false;const c=document.createElement('canvas');c.width=c.height=1;c.getContext('2d').drawImage(e,0,0,1,1);const p=c.getContext('2d').getImageData(0,0,1,1).data;return p[1]>90&&p[0]<60&&p[2]<60;},{},{timeout:30000});
 console.log('G4_RUNTIME_DESKTOP_CROP_RENDER_PASS');
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'g4-profile-after.png')});
}finally{await browser.close();}
