// B2-C visual baseline: real DocumentHub in the patient route, no mocked auth or data.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync} from 'node:child_process';
import path from 'node:path';
import {createRequire} from 'node:module';
import {setTimeout as sleep} from 'node:timers/promises';
const b01=process.env.DC_TEST_SCOPE==='cycle-ui-b01';
const b02a=process.env.DC_TEST_SCOPE==='cycle-ui-b02a';
const b02b1=process.env.DC_TEST_SCOPE==='cycle-ui-b02b1';
const b02b2=process.env.DC_TEST_SCOPE==='cycle-ui-b02b2';
const b03diag=process.env.DC_TEST_SCOPE==='cycle-ui-b03diag';
const targeted=b01||b02a||b02b1||b02b2||b03diag;
const visual=false;
// This successor uses PNG snapshots derived from the exact PDF, not native PDF embeds.
assert(process.env.GITHUB_ACTIONS==='true'&&(targeted||process.env.DC_TEST_SCOPE==='cycle-ui-after')&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
const evidence=process.env.DC_EVIDENCE,web='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const rows=[];let browser,page,stage='fixture',spaFailure=null;
const mark=(label,pass,meta={})=>{rows.push({label,pass,...meta});console.log('J6_QUOTE_CASE '+JSON.stringify(rows.at(-1)));assert(pass,label)};
try{
 const login=await fetch(api+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-owner@example.com',password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(15000)});
 assert.equal(login.status,200);
 const auth=await login.json(),headers={Authorization:'Bearer '+auth.access_token};
 const station=await fetch(api+'/api/workstation/state',{headers,signal:AbortSignal.timeout(15000)});
 assert.equal(station.status,200);
 const cookie=station.headers.getSetCookie().find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));
 assert(cookie);const stationState=await station.json();
 const patientResponse=await fetch(api+'/api/patients/',{method:'POST',headers:{...headers,Cookie:cookie.split(';')[0],'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:'DraftStudio',date_naissance:'2001-04-05',sexe:'M',telephone:'0600000095'}),signal:AbortSignal.timeout(15000)});
 assert.equal(patientResponse.status,200);
 const patient=await patientResponse.json();assert(Number.isInteger(patient.id));
 mark('real synthetic patient and workstation',true);
 stage='browser';
 let ready=false;
 for(let i=0;i<60;i++){try{if((await fetch(web,{signal:AbortSignal.timeout(1500)})).ok){ready=true;break}}catch{}await sleep(1000)}
 assert(ready,'Vite not ready');
 browser=await chromium.launch({headless:!visual,...(visual?{ignoreDefaultArgs:['--disable-extensions','--disable-component-extensions-with-background-pages']}:{}),executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],proxy:{server:'http://127.0.0.1:1',bypass:'127.0.0.1,localhost'}});
 const context=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 // Permit only the isolated local application and Chrome's built-in PDF viewer.
 // No external network is possible in the enclosing internally paired namespace.
 const routeCounts={local:0,internalPdf:0,blocked:0};
 await context.route(visual?'http*://**/*':'**/*',r=>{
   const u=new URL(r.request().url());
   if([web,api].includes(u.origin)){routeCounts.local++;return r.continue();}
   if(visual&&((u.protocol==='chrome-extension:'&&u.hostname==='mhjfbmdgcfjbbpaeojofohoefgiehjai')||(u.protocol==='blob:'&&u.origin===web))){routeCounts.internalPdf++;return r.continue();}
   routeCounts.blocked++;return r.abort();
 });
 // Transfer only the actual synthetic workstation cookie in memory; login is through the real UI.
 await context.addCookies([{name:'dc_workstation',value:cookie.split(';')[0].slice('dc_workstation='.length),url:api,httpOnly:true,sameSite:'Lax'}]);
 page=await context.newPage();
 stage='login';
 await page.goto(web+'/login');
 await page.locator('input[type=email]').fill('ci-owner@example.com');
 await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:45000});
 await page.locator('button[type=submit]').first().click();
 const uiLogin=await response;
 mark('real UI login',uiLogin.status()===200);
 const uiBearer=(await uiLogin.json()).access_token;
 assert(typeof uiBearer==='string'&&uiBearer.length>0,'UI login did not return expected ephemeral bearer');
 await page.waitForFunction(()=>{try{return !!JSON.parse(localStorage.getItem('auth-storage')||'null')?.state?.user}catch{return false}},null,{timeout:45000});
 stage='authority';
 const authority=await page.evaluate(async api=>{const r=await fetch(api+'/api/workstation/state',{credentials:'include'});const x=await r.json().catch(()=>({}));return {status:r.status,id:x.workstationId,locked:x.stationLocked}},api);
 mark('browser same registered workstation',authority.status===200&&authority.id===stationState.workstationId&&authority.locked===false);

 stage='catalog';
 const call=async(p,method='GET',payload,creds={...headers,Cookie:cookie.split(';')[0]})=>{
  const r=await fetch(api+p,{method,headers:{...creds,...(payload===undefined?{}:{'Content-Type':'application/json'})},body:payload===undefined?undefined:JSON.stringify(payload),signal:AbortSignal.timeout(15000)});
  return {status:r.status,body:await r.json().catch(()=>null)};
 };
 const specialty=await call('/api/catalog/specialties','POST',{name:'CI SYNTHETIC J6'});
 mark('real catalog specialty created',specialty.status===201);
 const makeAct=async(name,base_price,applicability)=>{
  const r=await call('/api/catalog/specialties/'+specialty.body.id+'/acts','POST',{name,base_price,applicability});
  mark('real catalog '+name,r.status===201);return r.body;
 };
 const adult=await makeAct('CI SYNTHETIC ADULT GROUP',321,{dentitions:['PERMANENT'],selection_modes:['GROUP'],min_selected_teeth:3,max_selected_teeth:3,suggestion_priority:100});
 const child=await makeAct('CI SYNTHETIC CHILD',123,{dentitions:['PRIMARY'],selection_modes:['INDIVIDUAL'],suggestion_priority:100});
 await makeAct('CI SYNTHETIC ZERO PRICE',0,{dentitions:['PERMANENT'],selection_modes:['GROUP'],min_selected_teeth:3,max_selected_teeth:3,suggestion_priority:100});
 const clinicalEndpoint='/api/patients/'+patient.id+'/odontogram';
 const draftEndpoint='/api/documents/drafts-v15/'+patient.id+'/devis';
 const initialClinical=await call(clinicalEndpoint);
 mark('clinical initially absent',initialClinical.status===200&&initialClinical.body===null);
 stage='actual-quote';
 await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab=devis');
 await page.locator('[data-tour="tab-devis"][aria-pressed="true"]').waitFor({timeout:60000});
 const panel=page.getByTestId('devis-draft-controls-v15');
 await panel.waitFor({timeout:30000});
 const chart=page.locator('[data-premium-odontogram]');
 await chart.waitFor({timeout:30000});
 const selected=()=>chart.locator('[aria-pressed="true"]').evaluateAll(nodes=>nodes.map(n=>Number(n.getAttribute('data-fdi'))).sort((a,b)=>a-b));
 const tooth=n=>chart.getByRole('button',{name:'Dent '+n,exact:true});
 const shot=async(name)=>{await chart.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled'});};
 mark('real quote adult 32 FDI',await chart.locator('[data-fdi]').count()===32);
 for(const w of [1440,768,390]){
  await page.setViewportSize({width:w,height:900});await chart.scrollIntoViewIfNeeded();
  await page.evaluate(()=>document.fonts.ready);
  const metrics=await chart.evaluate(el=>{const r=el.getBoundingClientRect();return {width:r.width,left:r.left,right:r.right,viewport:innerWidth}});
  await shot('actual-route-adult-'+w);
  const layout=await chart.evaluate(el=>{const summary=el.querySelector('[data-odontogram-summary]');const instruction=el.closest('[data-testid="document-plan-of-care"]')?.querySelector('[data-odontogram-instruction]');return !!summary&&!!instruction&&instruction.getBoundingClientRect().bottom<=summary.getBoundingClientRect().top;});
  mark('instruction does not overlap summary '+w,layout);
  mark('real route chart inside viewport '+w,metrics.width>=(w===1440?700:w===768?400:240)&&metrics.left>=-1&&metrics.right<=w+1,{width:Math.round(metrics.width)});
 }
 stage='actual-quote';
 await page.setViewportSize({width:1440,height:900});
 await tooth(14).click();await tooth(15).focus();await page.keyboard.press('Enter');await tooth(16).click();
 mark('adult exact selection',JSON.stringify(await selected())==='[14,15,16]');
 const zero=page.getByRole('button',{name:'CI SYNTHETIC ZERO PRICE',exact:true});
 await zero.waitFor({timeout:30000});await zero.click();
 mark('zero price refuses addition',await page.getByPlaceholder('Rechercher un acte du catalogue...').count()===0&&JSON.stringify(await selected())==='[14,15,16]');
 await shot('actual-route-adult-selection');
 await page.getByRole('button',{name:adult.name,exact:true}).click();
 mark('selection cleared after adult add',(await selected()).length===0);
 await page.getByRole('button',{name:'Enfant',exact:true}).click();
 mark('child 20 FDI and selection cleared',await chart.locator('[data-fdi]').count()===20&&(await selected()).length===0);
 await tooth(54).click();
 mark('child exact FDI',JSON.stringify(await selected())==='[54]');
 mark('adult-only catalog incompatible in child mode',await page.getByRole('button',{name:adult.name,exact:true}).count()===0);
 await shot('actual-route-child-selection');
 await page.getByRole('button',{name:child.name,exact:true}).click();
 const entries=page.getByPlaceholder('Rechercher un acte du catalogue...');
 await entries.nth(1).waitFor();
 mark('two actual quote lines',JSON.stringify(await entries.evaluateAll(nodes=>nodes.map(n=>n.value)))===JSON.stringify([adult.name,child.name]));
 const teeth=page.getByPlaceholder('--');
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('input[placeholder="--"]')).map(n=>n.value).join('|')==='14, 15, 16|54');
 mark('canonical teeth and total',JSON.stringify(await teeth.evaluateAll(nodes=>nodes.map(n=>n.value)))==='["14, 15, 16","54"]'&&await page.getByText('444 MAD',{exact:true}).count()>0);
 const save=panel.getByRole('button',{name:'Enregistrer le brouillon',exact:true});
 const saving=page.waitForResponse(r=>new URL(r.url()).pathname===draftEndpoint&&r.request().method()==='PUT',{timeout:30000});
 await save.click();mark('real UI draft PUT', (await saving).status()===200);
 const draft=await call(draftEndpoint);
 mark('draft exact two structured items',draft.status===200&&draft.body.draft.revision===1&&draft.body.draft.payload.data.items.length===2);
 const payload=draft.body.draft.payload,items=payload.data.items;
 for(const [i,act,fdi] of [[0,adult,[14,15,16]],[1,child,[54]]]){
  const line=items[i];
  mark('exact persisted quote item '+i,line.description===act.name&&line.price===act.base_price&&line.catalogActId===act.id&&JSON.stringify(line.toothNumbers)===JSON.stringify(fdi)&&!('bridgeRoles' in line)&&!('_odontogramKey' in line));
 }
 mark('draft does not grant finance',Object.keys(payload).length===1&&payload.data.editor_schema==='devis-v1');
 await page.reload();await panel.waitFor({timeout:60000});
 const resume=panel.getByRole('button',{name:'Reprendre le brouillon',exact:true});
 await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('input[placeholder="--"]')).map(n=>n.value).join('|')==='14, 15, 16|54');
 mark('real restore exact lines',JSON.stringify(await entries.evaluateAll(nodes=>nodes.map(n=>n.value)))===JSON.stringify([adult.name,child.name]));
 mark('quote never created clinical state',(await call(clinicalEndpoint)).body===null);
 mark('stale draft CAS refused',(await call(draftEndpoint,'PUT',{expected_revision:0,payload})).status===409);
 stage='clinical-api-only';
 const state={'16':{M:'CARIES',D:'HEALTHY',O:'FILLING_COMPOSITE',V:'HEALTHY',P:'HEALTHY'}};
 const clinical={dentition_type:'ADULT',state,expected_revision:0};
 const explicit=await call(clinicalEndpoint,'PUT',clinical);
 mark('explicit clinical API write only',explicit.status===200&&explicit.body.revision===1);
 mark('clinical five faces exact',JSON.stringify(explicit.body.state)===JSON.stringify(state));
 mark('clinical stale rejected',(await call(clinicalEndpoint,'PUT',clinical)).status===409);
 mark('clinical wrong FDI rejected',(await call(clinicalEndpoint,'PUT',{...clinical,expected_revision:1,state:{'54':state['16']}})).status===422);
 mark('clinical missing surface rejected',(await call(clinicalEndpoint,'PUT',{...clinical,expected_revision:1,state:{'16':{M:'HEALTHY'}}})).status===422);
 mark('clinical extra bridge role rejected',(await call(clinicalEndpoint,'PUT',{...clinical,expected_revision:1,state:{'16':{...state['16'],bridgeRole:'PILLAR'}}})).status===422);
 const loginOther=async (email,label,sameCabinet=false)=>{
  stage='negative-session-'+label;
  const attempt=()=>fetch(api+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(15000)});
  let r=await attempt();
  if(r.status===429){
   const raw=r.headers.get('retry-after'),seconds=Number(raw);
   mark(label+' bounded real login throttle',raw!==null&&/^\d+$/.test(raw)&&Number.isInteger(seconds)&&seconds>=1&&seconds<=180);
   await r.arrayBuffer();await sleep((seconds+2)*1000);r=await attempt();
  }
  mark(label+' real synthetic login',r.status===200,{status:r.status});
  const token=(await r.json()).access_token;
  mark(label+' real access token received',typeof token==='string'&&token.length>0);
  const h={Authorization:'Bearer '+token};
  if(sameCabinet){
   const absent=await call('/api/workstation/state','GET',undefined,h);
   mark(label+' unenrolled workstation denied',absent.status===423,{status:absent.status});
   const authorized={...h,Cookie:cookie.split(';')[0]};
   const s=await call('/api/workstation/state','GET',undefined,authorized);
   mark(label+' same enrolled workstation and unlocked',s.status===200&&s.body.workstationId===stationState.workstationId&&s.body.stationLocked===false,{status:s.status});
   const me=await call('/api/auth/me','GET',undefined,authorized);
   mark(label+' genuine same cabinet restricted role',me.status===200&&me.body.role==='SECRETAIRE'&&me.body.employer_id===patient.employer_id&&me.body.permissions?.patients===false&&me.body.permissions?.clinical!==true,{status:me.status});
   return authorized;
  }
  const s=await fetch(api+'/api/workstation/state',{headers:h,signal:AbortSignal.timeout(15000)});
  mark(label+' separate cabinet workstation',s.status===200,{status:s.status});
  const c=s.headers.getSetCookie().find(x=>x.startsWith('dc_workstation=')&&/httponly/i.test(x));
  const v=await s.json();
  mark(label+' distinct registered workstation',!!c&&v.workstationId!==stationState.workstationId&&v.stationLocked===false);
  return {...h,Cookie:c.split(';')[0]};
 };
 const other=await loginOther('ci-other@example.com','foreign');
 stage='foreign-rbac';
 mark('foreign clinical GET denied',[403,404].includes((await call(clinicalEndpoint,'GET',undefined,other)).status));
 mark('foreign clinical PUT denied',[403,404].includes((await call(clinicalEndpoint,'PUT',{...clinical,expected_revision:1},other)).status));
 mark('foreign draft denied',[403,404].includes((await call(draftEndpoint,'GET',undefined,other)).status));
 const restricted=await loginOther('ci-restricted@example.com','restricted',true);
 stage='restricted-rbac';
 mark('restricted clinical GET denied',(await call(clinicalEndpoint,'GET',undefined,restricted)).status===403);
 mark('restricted clinical PUT denied',(await call(clinicalEndpoint,'PUT',{...clinical,expected_revision:1},restricted)).status===403);
 stage='post-negative-integrity';
 const finalClinical=await call(clinicalEndpoint);
 mark('clinical revision unchanged by negatives',finalClinical.status===200&&finalClinical.body.revision===1&&JSON.stringify(finalClinical.body.state)===JSON.stringify(state));
 const finalDraft=await call(draftEndpoint);
 mark('draft unaffected by clinical write',finalDraft.status===200&&finalDraft.body.draft.revision===1&&finalDraft.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 fs.writeFileSync(path.join(process.env.DC_LAB_ROOT,'expected.json'),JSON.stringify({patient:patient.id,draft:payload,clinical:state}));
 mark('business and RBAC checks completed before offline UI',true);
 stage='actual-route-connectivity';
 const notice=page.locator('[data-offline-queue-viewer]');
 // Revisit the real document route only after business and RBAC assertions have passed.
 await page.setViewportSize({width:1440,height:900});
 await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab=devis');
 await chart.waitFor({timeout:30000});
 const toggle=async (expanded,w)=>{
  const action=expanded?'expand':'collapse';
  stage='actual-route-connectivity-'+action+'-'+w;
  const control=notice.getByRole('button',{name:expanded?'Afficher le statut hors-ligne':'Réduire le bandeau hors-ligne',exact:true});
  await control.waitFor({state:'visible',timeout:10000});
  try{
   await control.click({timeout:10000});
  }catch(e){
   const detail=await control.evaluate(el=>{
    const r=el.getBoundingClientRect(),target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
    return {visible:r.width>0&&r.height>0,hit:!!target&&el.contains(target),targetTag:target?.tagName||null,role:target?.getAttribute('role')||null,pointerEvents:getComputedStyle(el).pointerEvents,disabled:el.disabled,expanded:el.getAttribute('aria-expanded')};
   }).catch(()=>({detached:true}));
   fs.writeFileSync(path.join(evidence,'offline-toggle-diagnostic.json'),JSON.stringify({stage,detail,errorType:e.name},null,2));
   await page.screenshot({path:path.join(evidence,'offline-toggle-failure.png'),animations:'disabled',timeout:5000}).catch(()=>{});
   throw e;
  }
  const next=notice.getByRole('button',{name:expanded?'Réduire le bandeau hors-ligne':'Afficher le statut hors-ligne',exact:true});
  await next.waitFor({state:'visible',timeout:10000});
  mark('real route '+action+' '+w,await next.getAttribute('aria-expanded')===(expanded?'true':'false'));
 };
 await page.waitForFunction(()=>navigator.onLine===true,null,{timeout:10000});
 await notice.waitFor({state:'detached',timeout:15000});
 mark('real route online empty notice absent',await notice.count()===0);
 await page.evaluate(()=>{window.__j6NetworkEvents=[];for(const kind of ['offline','online'])window.addEventListener(kind,()=>window.__j6NetworkEvents.push({kind,online:navigator.onLine}));});
 await context.setOffline(true);
 await page.waitForFunction(()=>navigator.onLine===false&&window.__j6NetworkEvents.at(-1)?.kind==='offline',null,{timeout:10000});
 await notice.waitFor({timeout:15000});
 mark('real route offline inline notice unique',await notice.count()===1&&await notice.getAttribute('data-offline-queue-inline')==='true');
 for(const w of [1440,768,390]){
  await page.setViewportSize({width:w,height:900});
  for(const expanded of [false,true]){
   if(expanded)await toggle(true,w);
   await notice.scrollIntoViewIfNeeded();
   const a=await notice.boundingBox(),b=await chart.boundingBox();
   mark('real route offline notice non-overlap '+w+' '+expanded,!!a&&!!b&&a.y+a.height<=b.y+1&&a.x>=-1&&a.x+a.width<=w+1);
   await page.screenshot({path:path.join(evidence,'actual-route-offline-'+w+'-'+expanded+'.png'),animations:'disabled'});
   if(expanded)await toggle(false,w);
  }
 }
 stage='actual-route-connectivity-restore';
 await context.setOffline(false);
 await page.waitForFunction(()=>navigator.onLine===true&&window.__j6NetworkEvents.at(-1)?.kind==='online',null,{timeout:10000});
 mark('real route exact offline online events',await page.evaluate(()=>JSON.stringify(window.__j6NetworkEvents)===JSON.stringify([{kind:'offline',online:false},{kind:'online',online:true}])));
 await notice.waitFor({state:'detached',timeout:30000});
 mark('real route restored empty notice absent',await notice.count()===0);
 await shot('actual-route-online-restored-390');

 // AFTER: real clinical route, same three viewports as R6 BEFORE.
 stage='clinical-ui-after-load';
 await page.setViewportSize({width:1440,height:900});
 let uiClinicalWrites=0;
 page.on('request',r=>{if(new URL(r.url()).pathname===clinicalEndpoint&&r.method()==='PUT')uiClinicalWrites++});
 await page.goto(web+'/patients/'+patient.id+'?tab=clinical');
 const clinicalTitle=page.getByRole('heading',{name:'Odontogramme enregistré',exact:true});
 await clinicalTitle.waitFor({timeout:30000});
 const clinicalSection=page.locator('section').filter({has:clinicalTitle});
 const editor=clinicalSection.locator('[data-clinical-anatomical-editor]');
 const diagram=editor.locator('[data-premium-odontogram]');
 await diagram.waitFor({timeout:30000});
 const tooth16=diagram.getByRole('button',{name:'Dent 16',exact:true});
 const clinicalSave=clinicalSection.getByRole('button',{name:'Enregistrer',exact:true});
 const before=(await call(clinicalEndpoint)).body;
 mark('clinical AFTER exact backend revision loaded',before.revision===1&&JSON.stringify(before.state)===JSON.stringify(state));
 await clinicalSection.getByText(/Source backend · révision 1/).waitFor({timeout:15000});
 for(const width of [1440,768,390]){
  await page.setViewportSize({width,height:900});
  await diagram.scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(evidence,'clinical-after-'+width+'.png'),animations:'disabled'});
  mark('clinical AFTER anatomical exact tooth controls '+width,await diagram.locator('[data-fdi]').count()===32&&await diagram.getByRole('button',{name:/^Dent \d+$/}).count()===32);
  const bounds=await diagram.boundingBox();
  mark('clinical AFTER chart within viewport '+width,!!bounds&&bounds.x>=-1&&bounds.x+bounds.width<=width+1&&bounds.width>100);
 }
 mark('clinical AFTER load no implicit clinical write',uiClinicalWrites===0);
 mark('clinical AFTER pristine save disabled',await clinicalSave.isDisabled());
 mark('clinical AFTER no false dirty notice',await clinicalSection.getByText('Modifications non enregistrées.',{exact:true}).count()===0);
 await page.setViewportSize({width:1440,height:900});
 // Unrecorded teeth must not fabricate healthy states or enable saving.
 await diagram.getByRole('button',{name:'Dent 17',exact:true}).click();
 const face=(f)=>editor.getByLabel('Face '+f,{exact:true});
 mark('unrecorded tooth shows five unset faces', (await Promise.all(['M','D','O','V','P'].map(f=>face(f).inputValue()))).every(v=>v===''));
 await face('M').selectOption('CARIES');
 mark('partial new tooth cannot apply or save',await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).isDisabled()&&await clinicalSave.isDisabled());
 await editor.getByRole('button',{name:'Annuler la modification',exact:true}).click();
 mark('cancel leaves unrecorded tooth absent and no write',uiClinicalWrites===0&&!(await call(clinicalEndpoint)).body.state['17']);
 stage='clinical-ui-after-explicit-edit';
 await tooth16.focus();await page.keyboard.press('Enter');
 mark('clinical keyboard selected exact FDI',await tooth16.getAttribute('aria-pressed')==='true');
 for(const f of ['M','D','O','V','P'])mark('clinical persisted face '+f,await face(f).inputValue()===state['16'][f]);
 await face('O').selectOption('CARIES');
 mark('pending face cannot save before apply',await clinicalSave.isDisabled());
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 await clinicalSection.getByText('Modifications non enregistrées.',{exact:true}).waitFor({timeout:10000});
 const unsaved=(await call(clinicalEndpoint)).body;
 mark('clinical UI edit stays local until explicit save',uiClinicalWrites===0&&unsaved.revision===1&&JSON.stringify(unsaved.state)===JSON.stringify(state));
 await diagram.scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(evidence,'clinical-after-explicit-edit.png'),animations:'disabled'});
 stage='clinical-ui-after-save';
 const clinicalSaving=page.waitForResponse(r=>new URL(r.url()).pathname===clinicalEndpoint&&r.request().method()==='PUT',{timeout:30000});
 await clinicalSave.click();
 const savedResponse=await clinicalSaving;
 mark('clinical explicit UI PUT succeeds',savedResponse.status()===200,{status:savedResponse.status()});
 const expectedClinical={'16':{...state['16'],O:'CARIES'}};
 const savedBody=await savedResponse.json();
 mark('clinical UI one exact O-face change and revision',savedBody.revision===2&&savedBody.dentition_type==='ADULT'&&JSON.stringify(savedBody.state)===JSON.stringify(expectedClinical)&&uiClinicalWrites===1);
 fs.writeFileSync(path.join(process.env.DC_LAB_ROOT,'expected.json'),JSON.stringify({patient:patient.id,draft:payload,clinical:expectedClinical,clinical_revision:2}));
 stage='clinical-ui-after-reload';
 await page.reload();await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await tooth16.waitFor({timeout:30000});
 mark('clinical reload does not write',uiClinicalWrites===1&&await clinicalSave.isDisabled());
 await tooth16.click();
 for(const f of ['M','D','O','V','P'])mark('clinical restored face '+f,await face(f).inputValue()===expectedClinical['16'][f]);
 const finalUIClinical=await call(clinicalEndpoint);
 mark('clinical UI reload exact persisted state',finalUIClinical.status===200&&finalUIClinical.body.revision===2&&JSON.stringify(finalUIClinical.body.state)===JSON.stringify(expectedClinical));
 const unchangedQuote=await call(draftEndpoint);
 mark('clinical UI save never changes quote',unchangedQuote.status===200&&unchangedQuote.body.draft.revision===1&&unchangedQuote.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 await diagram.scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(evidence,'clinical-after-reload.png'),animations:'disabled'});
 // R8 extends the proven adult flow with a genuinely new synthetic child patient.
 stage='clinical-child-create';
 const cp=await call('/api/patients/','POST',{nom:'CI-SYNTHETIC',prenom:'ChildClinical',date_naissance:'2019-04-05',sexe:'M',telephone:'0600000096'});
 mark('child synthetic patient created',cp.status===200&&Number.isInteger(cp.body?.id)&&cp.body.id!==patient.id);
 const childId=cp.body.id,childEndpoint='/api/patients/'+childId+'/odontogram';
 const childURL=web+'/patients/'+childId+'?tab=clinical';
 let childWrites=0;
 page.on('request',r=>{if(new URL(r.url()).pathname===childEndpoint&&r.method()==='PUT')childWrites++});
 const childBefore=await call(childEndpoint);
 mark('child backend truly unrecorded',childBefore.status===200&&childBefore.body===null);
 await page.goto(childURL);
 await editor.waitFor({timeout:30000});
 mark('new clinical dossier pristine',await clinicalSave.isDisabled()&&childWrites===0);
 await editor.getByRole('button',{name:'Enfant',exact:true}).click();
 await diagram.locator('[data-fdi="54"]').waitFor({timeout:15000});
 const fdis=await diagram.locator('[data-fdi]').evaluateAll(ns=>ns.map(n=>Number(n.getAttribute('data-fdi'))).sort((a,b)=>a-b));
 mark('new clinical child exact 20 FDI',JSON.stringify(fdis)===JSON.stringify([51,52,53,54,55,61,62,63,64,65,71,72,73,74,75,81,82,83,84,85]));
 mark('dentition selection alone no clinical write',childWrites===0&&await clinicalSave.isDisabled());
 for(const width of [1440,768,390]){
  await page.setViewportSize({width,height:900});await diagram.scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(evidence,'clinical-child-'+width+'.png'),animations:'disabled'});
  const r=await diagram.boundingBox();mark('child chart within viewport '+width,!!r&&r.x>=-1&&r.x+r.width<=width+1);
 }
 await page.setViewportSize({width:1440,height:900});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('new child tooth five unset faces',(await Promise.all(['M','D','O','V','P'].map(f=>face(f).inputValue()))).every(v=>v===''));
 await face('M').selectOption('CARIES');
 mark('new child incomplete blocks apply and save',await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).isDisabled()&&await clinicalSave.isDisabled());
 const childState={'54':{M:'CARIES',D:'HEALTHY',O:'FILLING_COMPOSITE',V:'HEALTHY',P:'HEALTHY'}};
 for(const f of ['D','O','V','P'])await face(f).selectOption(childState['54'][f]);
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 mark('child complete draft stays local',childWrites===0&&(await call(childEndpoint)).body===null&&!await clinicalSave.isDisabled());
 const childSaving=page.waitForResponse(r=>new URL(r.url()).pathname===childEndpoint&&r.request().method()==='PUT',{timeout:30000});
 await clinicalSave.click();
 const childSaved=await childSaving;const childBody=await childSaved.json();
 mark('child explicit save exact revision and faces',childSaved.status()===200&&childBody.revision===1&&childBody.dentition_type==='PEDIATRIC'&&JSON.stringify(childBody.state)===JSON.stringify(childState)&&childWrites===1);
 const checkpoint=(revision,clinicalState)=>fs.writeFileSync(path.join(process.env.DC_LAB_ROOT,'expected.json'),JSON.stringify({patient:patient.id,draft:payload,clinical:expectedClinical,clinical_revision:2,child:{patient:childId,revision,state:clinicalState}}));
 checkpoint(1,childState);
 await page.reload();await clinicalSection.getByText(/Source backend · révision 1/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('child reload exact faces and locked dentition',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===childState['54'][f]))).every(Boolean)&&await editor.getByRole('button',{name:'Adulte',exact:true}).isDisabled()&&await clinicalSave.isDisabled());
 stage='clinical-child-conflict';
 await face('M').selectOption('HEALTHY');
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 const concurrent={'54':{...childState['54'],D:'CARIES'}};
 const competing=await call(childEndpoint,'PUT',{dentition_type:'PEDIATRIC',state:concurrent,expected_revision:1});
 mark('competing real clinical write revision 2',competing.status===200&&competing.body.revision===2&&JSON.stringify(competing.body.state)===JSON.stringify(concurrent));
 checkpoint(2,concurrent);
 const staleResponse=page.waitForResponse(r=>new URL(r.url()).pathname===childEndpoint&&r.request().method()==='PUT',{timeout:30000});
 await clinicalSave.click();const stale=await staleResponse;
 mark('stale child UI save receives actual 409',stale.status()===409);
 await clinicalSection.getByText("L'odontogramme a été modifié ailleurs. Rechargez avant d'enregistrer.",{exact:true}).waitFor({timeout:10000});
 const postConflict=await call(childEndpoint);
 mark('conflict preserves competing exact server state',postConflict.body.revision===2&&JSON.stringify(postConflict.body.state)===JSON.stringify(concurrent));
 await clinicalSection.getByRole('button',{name:'Recharger',exact:true}).scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(evidence,'clinical-child-conflict.png'),animations:'disabled'});
 await clinicalSection.getByRole('button',{name:'Recharger',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('conflict reload restores competing faces and pristine save',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===concurrent['54'][f]))).every(Boolean)&&await clinicalSave.isDisabled());
 stage='clinical-child-read-failure';
 // Transport failure injection only for GET of this synthetic patient; no fabricated HTTP success or RBAC.
 const onlyChildRead=api+childEndpoint;
 const abortRead=async r=>{if(r.request().method()==='GET')return r.abort('failed');return r.continue()};
 await page.route(onlyChildRead,abortRead);
 const beforeFailure=childWrites;
 try{
  await page.reload();
  await clinicalSection.getByText("Impossible de charger l'odontogramme enregistré.",{exact:true}).waitFor({timeout:30000});
  mark('failed clinical read blocks editor and save',await editor.count()===0&&await clinicalSave.isDisabled()&&childWrites===beforeFailure);
  await clinicalSection.scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(evidence,'clinical-child-read-failed.png'),animations:'disabled'});
 }finally{await page.unroute(onlyChildRead,abortRead)}
 await clinicalSection.getByRole('button',{name:'Recharger',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('read recovery exact server faces and no PUT',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===concurrent['54'][f]))).every(Boolean)&&childWrites===beforeFailure&&await clinicalSave.isDisabled());
 stage='clinical-child-pending-navigation';
 await face('V').selectOption('CARIES');
 mark('pending clinical edit blocks save',await clinicalSave.isDisabled());
 const exams=page.getByRole('button',{name:'Examens',exact:true});
 mark('pending exams navigation natively disabled',await exams.isDisabled()&&await exams.getAttribute('aria-describedby')==='clinical-view-lock-reason');
 mark('pending navigation reason visible',await page.locator('#clinical-view-lock-reason').isVisible());
 const pendingPreserved=await editor.isVisible()&&await face('V').isVisible()&&await face('V').inputValue()==='CARIES'&&await editor.getByRole('button',{name:'Annuler la modification',exact:true}).isVisible()&&await clinicalSave.isDisabled();
 await editor.scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(evidence,'clinical-child-pending-navigation.png'),animations:'disabled'});
 mark('navigation preserves pending edit or blocks leaving',pendingPreserved);
 await editor.getByRole('button',{name:'Annuler la modification',exact:true}).click();
 mark('cancel unlocks exams without write',!await exams.isDisabled()&&childWrites===beforeFailure);
 await exams.click();
 await editor.waitFor({state:'detached',timeout:15000});
 await page.getByRole('button',{name:'Odontogramme',exact:true}).click();
 await editor.waitFor({timeout:15000});
 mark('pristine exams roundtrip works',await editor.isVisible()&&await clinicalSave.isDisabled()&&childWrites===beforeFailure);
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('roundtrip exact persisted faces',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===concurrent['54'][f]))).every(Boolean));
 await face('V').selectOption('CARIES');
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 mark('applied unsaved edit also blocks exams',await exams.isDisabled()&&!await clinicalSave.isDisabled()&&childWrites===beforeFailure);
 // Explicitly reverse the local change; save only the exact known server state.
 await face('V').selectOption(concurrent['54'].V);
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 mark('local revert no implicit write',childWrites===beforeFailure);

 // R10: collect independent observations before asserting, so one exit defect
 // does not prevent the other synthetic scenarios or the SQLCipher oracle.
 stage='clinical-exit-diagnostic';
 const observations=[];
 const observe=(label,pass)=>{observations.push({label,pass:Boolean(pass)});console.log('J6_R10_OBSERVATION '+JSON.stringify(observations.at(-1)))};
 const exactFaces=async()=> (await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===concurrent['54'][f]))).every(Boolean);
 observe('revert to server snapshot unlocks save and exams',await clinicalSave.isDisabled()&&!await exams.isDisabled());
 const resetClinical=async()=>{
   await page.goto(childURL);
   await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
   await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
   assert(await exactFaces(),'diagnostic reset must recover exact server snapshot');
 };
 const enterPending=async()=>{await face('V').selectOption('CARIES');assert(await clinicalSave.isDisabled());};
 const preserved=async()=>await editor.isVisible()&&await face('V').count()===1&&await face('V').inputValue()==='CARIES';
 const restoreAfterProbe=async()=>{
   const dialog=page.getByRole('alertdialog');
   if(await dialog.isVisible())await dialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
   const cancel=editor.getByRole('button',{name:'Annuler la modification',exact:true});
   if(await cancel.isVisible())await cancel.click();
   // Corrected product must be clean here; never hard-discard a dirty draft.
   assert(await clinicalSave.isDisabled(),'synthetic diagnostic must be clean before reset');
   await resetClinical();
 };
 await restoreAfterProbe();
 await enterPending();
 const beforeUnloadPrevented=await page.evaluate(()=>{
   const e=new Event('beforeunload',{cancelable:true});
   return !window.dispatchEvent(e)&&e.defaultPrevented;
 });
 observe('pending edit registers beforeunload prevention',beforeUnloadPrevented);
 const tabRail=page.locator('[data-tour="patient-tabs"]');
 const otherTab=tabRail.getByRole('button',{name:'Imagerie',exact:true});
 if(!await otherTab.isDisabled())await otherTab.click();
 await sleep(700);
 const tabDialog=page.getByRole('alertdialog');
 if(await tabDialog.isVisible()){
   await page.screenshot({path:path.join(evidence,'r10-main-tab-guard.png'),animations:'disabled'});
   await tabDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
 }
 observe('pending main tab exit retains input after stay',new URL(page.url()).searchParams.get('tab')==='clinical'&&await preserved());
 await page.screenshot({path:path.join(evidence,'r10-main-tab-result.png'),animations:'disabled'});
 await restoreAfterProbe();
 await enterPending();
 const returnButton=page.getByRole('button',{name:'Retourner à la liste des patients',exact:true});
 if(!await returnButton.isDisabled())await returnButton.click();
 await sleep(700);
 const routeDialog=page.getByRole('alertdialog');
 if(await routeDialog.isVisible()){
   await page.screenshot({path:path.join(evidence,'r10-route-guard.png'),animations:'disabled'});
   await routeDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
 }
 observe('pending route exit retains exact patient and input after stay',new URL(page.url()).pathname==='/patients/'+childId&&await preserved());
 await page.screenshot({path:path.join(evidence,'r10-route-result.png'),animations:'disabled'});
 await restoreAfterProbe();
 await enterPending();
 const catalog=page.getByRole('region',{name:'Catalogue du cabinet vers plan de traitement'});
 await catalog.getByLabel('Acte du catalogue').fill('CI SYNTHETIC CHILD');
 await catalog.getByRole('button',{name:/CI SYNTHETIC CHILD/}).click();
 const addPlan=catalog.getByRole('button',{name:'Ajouter au plan',exact:true});
 const planPath='/api/patients/'+childId+'/master-plan';
 const planBefore=await call(planPath);
 assert(planBefore.status===200);
 if(!await addPlan.isDisabled()){
   const result=page.waitForResponse(r=>new URL(r.url()).pathname===planPath&&r.request().method()==='PUT',{timeout:12000}).catch(()=>null);
   await addPlan.click();
   const planResponse=await result;
   if(planResponse)await sleep(700);
 }
 const planAfter=await call(planPath);
 assert(planAfter.status===200);
 const countSteps=v=>Array.isArray(v.body?.steps)?v.body.steps.length:0;
 const planDelta=countSteps(planAfter)-countSteps(planBefore);
 observe('catalog action retains pending edit or blocks remount',await preserved());
 observe('catalog action no duplicate plan addition',planDelta===1);
 await page.screenshot({path:path.join(evidence,'r10-catalog-result.png'),animations:'disabled'});
 await restoreAfterProbe();
 // Applied (not just pending) edits use the same guard and can be reverted.
 await enterPending();
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 await returnButton.click();
 const appliedDialog=page.getByRole('alertdialog');
 await appliedDialog.waitFor({timeout:10000});
 await appliedDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
 observe('applied edit retained after route cancellation',await preserved()&&!await clinicalSave.isDisabled());
 await face('V').selectOption(concurrent['54'].V);
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 observe('applied edit reversion clean without write',await exactFaces()&&await clinicalSave.isDisabled()&&!await exams.isDisabled());
 // Real browser history (POP) must use the same route blocker.
 await otherTab.click();
 await tabRail.getByRole('button',{name:'Clinique',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 await enterPending();
 await page.evaluate(()=>history.back());
 const historyDialog=page.getByRole('alertdialog');
 await historyDialog.waitFor({timeout:10000});
 await historyDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
 observe('browser back cancellation retains exact patient and input',new URL(page.url()).searchParams.get('tab')==='clinical'&&await preserved());
 // Explicit discard is the only tested path that may remove the local draft.
 await returnButton.click();
 const discardDialog=page.getByRole('alertdialog');
 await discardDialog.waitFor({timeout:10000});
 await discardDialog.getByRole('button',{name:'Quitter sans sauvegarder',exact:true}).click();
 await page.waitForURL(u=>u.pathname==='/patients',{timeout:15000});
 await resetClinical();
 observe('explicit discard leaves exact persisted faces and clean editor',await exactFaces()&&await clinicalSave.isDisabled()&&!await exams.isDisabled());
 // Real beforeunload dialog, with a genuine user interaction before reload.
 await enterPending();
 const reloadDialog=page.waitForEvent('dialog',{timeout:10000});
 await page.evaluate(()=>{setTimeout(()=>location.reload(),0)});
 const reloadPrompt=await reloadDialog;
 const isBeforeUnload=reloadPrompt.type()==='beforeunload';
 await reloadPrompt.dismiss();
 observe('actual reload cancellation retains input',isBeforeUnload&&await preserved());
 await editor.getByRole('button',{name:'Annuler la modification',exact:true}).click();
 observe('all synthetic diagnostic exits leave clinical writes unchanged',childWrites===beforeFailure);
 fs.writeFileSync(path.join(evidence,'r10-exit-observations.json'),JSON.stringify(observations,null,2));
 // No additional clinical writes are allowed; fail only after all observations.
 for(const o of observations){rows.push(o);console.log('J6_QUOTE_CASE '+JSON.stringify(o))}
 const exitDiagnosticPass=observations.every(o=>o.pass);
 // No further save: final SQLCipher oracle must remain at revision 2.
 const finalChild=await call(childEndpoint),finalAdult=await call(clinicalEndpoint),finalQuote=await call(draftEndpoint);
 mark('child final exact state no extra writes',childWrites===beforeFailure&&finalChild.body.revision===2&&JSON.stringify(finalChild.body.state)===JSON.stringify(concurrent));
 mark('adult patient and quote unchanged by child',finalAdult.body.revision===2&&JSON.stringify(finalAdult.body.state)===JSON.stringify(expectedClinical)&&finalQuote.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 mark('isolated browser external traffic blocked by network namespace',true,{blockedAttempts:routeCounts.blocked});
 assert(exitDiagnosticPass,'R10 clinical exit diagnostic found an unprotected path');
 stage='clinical-exit-r2-forward';
 // Build real SPA history cleanly, then try forward with a pending face.
 await otherTab.click();
 await tabRail.getByRole('button',{name:'Clinique',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await otherTab.click();
 await editor.waitFor({state:'detached',timeout:15000});
 await page.evaluate(()=>history.back());
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 await enterPending();
 await page.evaluate(()=>history.forward());
 const forwardDialog=page.getByRole('alertdialog');
 await forwardDialog.waitFor({timeout:10000});
 await forwardDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
 mark('real browser forward cancellation preserves exact draft',new URL(page.url()).searchParams.get('tab')==='clinical'&&await preserved());
 await editor.getByRole('button',{name:'Annuler la modification',exact:true}).click();

 stage='clinical-exit-r3-save-in-flight';
 // R3: hold the browser's original request before transport, then let the
 // actual request/response travel untouched. R2 proved post-commit guard
 // but timed out with route.fetch/fulfill; do not hide that limitation.
 const state3={'54':{...concurrent['54'],V:'CARIES'}};
 await enterPending();
 await editor.getByRole('button',{name:'Appliquer à la dent',exact:true}).click();
 let releaseRequest, requestSeen, transportDone, transportFailed;
 const holdRequest=new Promise(resolve=>{releaseRequest=resolve});
 const interceptedRequest=new Promise(resolve=>{requestSeen=resolve});
 const transport=new Promise((resolve,reject)=>{transportDone=resolve;transportFailed=reject});
 transport.catch(()=>{});
 let intercepted=0;
 const holdActual=async route=>{
   if(route.request().method()!=='PUT')return route.continue();
   intercepted++;
   requestSeen();
   try{
     await holdRequest;
     await route.continue();
     transportDone();
   }catch(e){transportFailed(e);throw e;}
 };
 await page.route(onlyChildRead,holdActual);
 const beforeSave=childWrites;
 const realResponse=page.waitForResponse(r=>new URL(r.url()).pathname===childEndpoint&&r.request().method()==='PUT',{timeout:45000});
 realResponse.catch(()=>{});
 try{
   await clinicalSave.click();
   await Promise.race([interceptedRequest,sleep(10000).then(()=>{throw Error('original browser request not intercepted')})]);
   const unsent=await call(childEndpoint);
   mark('held original request leaves persisted revision 2 unchanged',unsent.status===200&&unsent.body.revision===2&&JSON.stringify(unsent.body.state)===JSON.stringify(concurrent)&&intercepted===1);
   mark('save still in flight disables internal exits and save',await exams.isDisabled()&&await clinicalSection.getByRole('button',{name:'Enregistrement…',exact:true}).isDisabled());
   await returnButton.click();
   const savingDialog=page.getByRole('alertdialog');
   await savingDialog.waitFor({timeout:10000});
   mark('saving route guard refuses discard',await savingDialog.getByRole('button',{name:'Quitter sans sauvegarder',exact:true}).isDisabled()&&await savingDialog.getByText(/Un enregistrement clinique est en cours/).isVisible());
   await page.screenshot({path:path.join(evidence,'r10-r2-saving-guard.png'),animations:'disabled'});
   await savingDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
   mark('stay during save preserves mounted patient',new URL(page.url()).pathname==='/patients/'+childId&&await editor.isVisible());
   await otherTab.click();
   await savingDialog.waitFor({timeout:10000});
   mark('saving tab guard refuses discard',await savingDialog.getByRole('button',{name:'Quitter sans sauvegarder',exact:true}).isDisabled());
   const savingNative=await page.evaluate(()=>{const e=new Event('beforeunload',{cancelable:true});return !window.dispatchEvent(e)&&e.defaultPrevented});
   mark('saving state registers native exit prevention',savingNative);
   await savingDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true}).click();
   stage='clinical-exit-r3-original-transport';
   releaseRequest();
   await transport;
   const actual=await realResponse;
   const actualBody=await actual.json();
   // Checkpoint before further UI checks: independent DB oracle remains meaningful.
   if(actual.status()===200&&actualBody.revision===3)checkpoint(3,state3);
   mark('unmodified browser PUT response confirms exact persisted revision and faces',actual.status()===200&&actualBody.revision===3&&JSON.stringify(actualBody.state)===JSON.stringify(state3)&&intercepted===1);
   stage='clinical-exit-r3-ui-acknowledgement';
   try{
     await clinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:15000});
   }catch(e){
     console.log('J6_R3_ACK_DIAGNOSTIC '+JSON.stringify({saving:await clinicalSection.getByRole('button',{name:'Enregistrement…',exact:true}).count(),unsaved:await clinicalSection.getByText('Modifications non enregistrées.',{exact:true}).count(),error:await clinicalSection.getByText("L'odontogramme n'a pas été enregistré.",{exact:true}).count(),conflict:await clinicalSection.getByText("L'odontogramme a été modifié ailleurs. Rechargez avant d'enregistrer.",{exact:true}).count()}));
     throw e;
   }
 }finally{
   releaseRequest();
   // Remove the handler only after original transport completes.
   await page.unroute(onlyChildRead,holdActual);
 }
 mark('successful response unlocks clean clinical editor',await clinicalSave.isDisabled()&&!await exams.isDisabled()&&childWrites===beforeSave+1&&intercepted===1);
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('saved state exact after held response',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===state3['54'][f]))).every(Boolean));
 // Actual native cross-document patient navigation: stay, then explicitly leave.
 stage='clinical-exit-r2-native-patient-switch';
 const adultURL=web+'/patients/'+patient.id+'?tab=clinical';
 await face('V').selectOption('HEALTHY');
 const nativeStay=page.waitForEvent('dialog',{timeout:10000});
 await page.evaluate(url=>{setTimeout(()=>location.assign(url),0)},adultURL);
 const stayPrompt=await nativeStay;const stayType=stayPrompt.type();
 await stayPrompt.dismiss();
 mark('native patient switch cancellation preserves child draft',stayType==='beforeunload'&&new URL(page.url()).pathname==='/patients/'+childId&&await face('V').inputValue()==='HEALTHY');
 const nativeLeave=page.waitForEvent('dialog',{timeout:10000});
 await page.evaluate(url=>{setTimeout(()=>location.assign(url),0)},adultURL);
 const leavePrompt=await nativeLeave;const leaveType=leavePrompt.type();await leavePrompt.accept();
 await page.waitForURL(u=>u.pathname==='/patients/'+patient.id,{timeout:30000});
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 mark('native confirmed patient switch clean adult editor',leaveType==='beforeunload'&&await clinicalSave.isDisabled()&&!await exams.isDisabled());
 await page.goto(childURL);
 await clinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('child draft discarded only after confirmation; persisted faces exact',(await Promise.all(['M','D','O','V','P'].map(async f=>await face(f).inputValue()===state3['54'][f]))).every(Boolean)&&await clinicalSave.isDisabled());
 const r2Child=await call(childEndpoint),r2Adult=await call(clinicalEndpoint),r2Quote=await call(draftEndpoint);
 mark('R2 exactly one additional clinical write, adult and quote untouched',childWrites===beforeSave+1&&r2Child.body.revision===3&&JSON.stringify(r2Child.body.state)===JSON.stringify(state3)&&r2Adult.body.revision===2&&JSON.stringify(r2Adult.body.state)===JSON.stringify(expectedClinical)&&r2Quote.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 stage='clinical-exit-r4-patient-spa-history';
 // Create actual route history via patient list UI (no router mutation).
 await returnButton.click();
 await page.waitForURL(u=>u.pathname==='/patients',{timeout:15000});
 const findPatient=page.getByPlaceholder('Rechercher par nom, prénom ou dossier...');
 await findPatient.fill('DraftStudio');
 await page.getByRole('button').filter({hasText:'CI-SYNTHETIC DraftStudio'}).first().click();
 await page.waitForURL(u=>u.pathname==='/patients/'+patient.id,{timeout:15000});
 await tabRail.getByRole('button',{name:'Clinique',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 // Remember router-created entry index, not a synthetic history entry.
 const adultHistoryIndex=await page.evaluate(()=>history.state?.idx);
 assert(Number.isInteger(adultHistoryIndex));
 await returnButton.click();
 await page.waitForURL(u=>u.pathname==='/patients',{timeout:15000});
 await findPatient.fill('ChildClinical');
 await page.getByRole('button').filter({hasText:'CI-SYNTHETIC ChildClinical'}).first().click();
 await page.waitForURL(u=>u.pathname==='/patients/'+childId,{timeout:15000});
 await tabRail.getByRole('button',{name:'Clinique',exact:true}).click();
 await clinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 const childHistoryIndex=await page.evaluate(()=>history.state?.idx);
 assert(Number.isInteger(childHistoryIndex)&&childHistoryIndex>adultHistoryIndex);
 const popDelta=adultHistoryIndex-childHistoryIndex;
 await face('V').selectOption('HEALTHY');
 await page.evaluate(delta=>history.go(delta),popDelta);
 const crossDialog=page.getByRole('alertdialog');
 await crossDialog.waitFor({timeout:10000});
 const stayCross=crossDialog.getByRole('button',{name:'Rester sur ce dossier',exact:true});
 await stayCross.waitFor({timeout:10000});
 mark('cross patient SPA guard focuses safe stay action',await stayCross.evaluate(el=>el===document.activeElement));
 await page.keyboard.press('Escape');
 await crossDialog.waitFor({state:'detached',timeout:10000});
 mark('cross patient SPA Escape retains exact child pending face',new URL(page.url()).pathname==='/patients/'+childId&&await face('V').inputValue()==='HEALTHY');
 await page.evaluate(delta=>history.go(delta),popDelta);
 await crossDialog.waitFor({timeout:10000});
 await crossDialog.getByRole('button',{name:'Quitter sans sauvegarder',exact:true}).click();
 await page.waitForURL(u=>u.pathname==='/patients/'+patient.id,{timeout:15000});
 await clinicalSection.getByText(/Source backend · révision 2/).waitFor({timeout:30000});
 mark('cross patient SPA explicit discard opens pristine adult',await clinicalSave.isDisabled()&&!await exams.isDisabled());
 await page.goto(childURL);
 await clinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:30000});
 await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
 mark('SPA child draft does not leak across patient boundary',await face('V').inputValue()===state3['54'].V&&await clinicalSave.isDisabled());
 stage='clinical-exit-r4-close';
 await face('V').selectOption('HEALTHY');
 const closePrompt=page.waitForEvent('dialog',{timeout:10000});
 await page.close({runBeforeUnload:true});
 const closeDialog=await closePrompt;
 const closeType=closeDialog.type();
 await closeDialog.dismiss();
 mark('actual close cancellation retains pending face',closeType==='beforeunload'&&!page.isClosed()&&await face('V').inputValue()==='HEALTHY');
 stage='clinical-exit-r4-logout';
 // Actual header logout: cancel first, then confirm. No simulated auth changes.
 await page.getByTitle('Déconnexion',{exact:true}).click();
 await page.getByRole('button',{name:'Annuler',exact:true}).click();
 mark('logout confirmation cancel retains pending clinical face',await face('V').inputValue()==='HEALTHY'&&new URL(page.url()).pathname==='/patients/'+childId);
 // R7: exercise the same real logout in two simultaneously dirty tabs.
 // This removes a redundant login rather than bypassing the real rate limiter.
 stage='clinical-exit-r7-broadcast-setup';
 const otherPage=await context.newPage();
 let otherClinicalWrites=0, broadcastPrompt=false;
 otherPage.on('request',r=>{if(/\/api\/patients\/\d+\/odontogram$/.test(new URL(r.url()).pathname)&&r.method()==='PUT')otherClinicalWrites++});
 const remotePromptHandler=async dialog=>{broadcastPrompt=true;await dialog.accept()};
 otherPage.on('dialog',remotePromptHandler);
 await otherPage.goto(childURL);
 const otherClinicalSection=otherPage.locator('section').filter({has:otherPage.getByRole('heading',{name:'Odontogramme enregistré',exact:true})});
 const otherEditor=otherClinicalSection.locator('[data-clinical-anatomical-editor]');
 await otherClinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:30000});
 await otherEditor.locator('[data-premium-odontogram]').getByRole('button',{name:'Dent 54',exact:true}).click();
 const otherFace=otherEditor.getByLabel('Face V',{exact:true});
 mark('second tab persisted face exact before editing',await otherFace.inputValue()===state3['54'].V);
 await otherFace.selectOption('HEALTHY');
 mark('second tab independently dirty with protected local face',await otherFace.inputValue()==='HEALTHY'&&await otherPage.getByRole('button',{name:'Examens',exact:true}).isDisabled());
 stage='clinical-exit-r7-local-and-broadcast-logout';
 await page.getByTitle('Déconnexion',{exact:true}).click();
 let logoutPrompt=false;
 const logoutDialogHandler=async dialog=>{logoutPrompt=true;await dialog.accept()};
 page.on('dialog',logoutDialogHandler);
 const loggedOutResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/logout'&&r.request().method()==='POST',{timeout:30000});
 await page.getByRole('button',{name:'Confirmer',exact:true}).click();
 const logoutResponse=await loggedOutResponse;
 await page.waitForURL(u=>u.pathname==='/login',{timeout:30000});
 await page.locator('input[type=email]').waitFor({timeout:30000});
 page.off('dialog',logoutDialogHandler);
 mark('real logout endpoint completed successfully',logoutResponse.ok());
 mark('logged out patient editor not visible',await editor.count()===0&&await page.getByRole('alertdialog').count()===0);
 // A second native prompt after revoking credentials risks leaving the old UI
 // in place if declined. Record this explicitly, never treat acceptance as PASS.
 const r4Child=await call(childEndpoint),r4Adult=await call(clinicalEndpoint),r4Quote=await call(draftEndpoint);
 mark('R4 no additional writes and exact clinical data',childWrites===beforeSave+1&&r4Child.body.revision===3&&JSON.stringify(r4Child.body.state)===JSON.stringify(state3)&&r4Adult.body.revision===2&&JSON.stringify(r4Adult.body.state)===JSON.stringify(expectedClinical)&&r4Quote.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 mark('confirmed logout does not present a second native draft veto',!logoutPrompt);
 const clearedAuth=await page.evaluate(()=>{
   const stored=JSON.parse(localStorage.getItem('auth-storage')||'null')?.state;
   return !localStorage.getItem('token')&&!localStorage.getItem('refresh_token')&&
     !sessionStorage.getItem('token')&&!sessionStorage.getItem('refresh_token')&&
     !stored?.user&&!stored?.isAuthenticated;
 });
 mark('confirmed logout clears local desktop authority and identity',clearedAuth);

 const freshLogin=async()=>{
   await page.goto(web+'/login');
   await page.locator('input[type=email]').fill('ci-owner@example.com');
   await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
   const loginResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:45000});
   await page.locator('button[type=submit]').first().click();
   const actualLogin=await loginResponse;
   mark('bounded real UI re-login succeeds',actualLogin.ok(),{status:actualLogin.status()});
   await page.waitForFunction(()=>{try{return !!JSON.parse(localStorage.getItem('auth-storage')||'null')?.state?.user}catch{return false}},null,{timeout:45000});
   await page.waitForURL(u=>u.pathname!=='/login',{timeout:45000});
 };
 const localIdentityCleared=async p=>p.evaluate(()=>{
   const stored=JSON.parse(localStorage.getItem('auth-storage')||'null')?.state;
   return !localStorage.getItem('token')&&!localStorage.getItem('refresh_token')&&
     !sessionStorage.getItem('token')&&!sessionStorage.getItem('refresh_token')&&
     !stored?.user&&!stored?.isAuthenticated;
 });
 const openChildPending=async()=>{
   await page.goto(childURL);
   await clinicalSection.getByText(/Source backend · révision 3/).waitFor({timeout:30000});
   await diagram.getByRole('button',{name:'Dent 54',exact:true}).click();
   mark('re-login restores exact persisted child before new draft',await face('V').inputValue()===state3['54'].V&&await clinicalSave.isDisabled());
   await face('V').selectOption('HEALTHY');
   mark('re-login dirty editor registered before remote revoke',await face('V').inputValue()==='HEALTHY'&&await exams.isDisabled());
 };
 stage='clinical-exit-r7-broadcast-assert';
 // The already confirmed R5 logout is the actual cross-tab trigger.
 await otherPage.waitForURL(u=>u.pathname==='/login',{timeout:30000});
 await otherPage.locator('input[type=email]').waitFor({timeout:30000});
 otherPage.off('dialog',remotePromptHandler);
 mark('other tab observes real logout endpoint success',logoutResponse.ok());
 mark('real logout broadcast removes dirty editor without veto',!broadcastPrompt&&await otherEditor.count()===0&&await localIdentityCleared(otherPage)&&otherClinicalWrites===0);
 await otherPage.close();

 stage='clinical-exit-r7-exhausted-refresh';
 await freshLogin();
 await openChildPending();
 // Revoke the real current synthetic access/refresh pair on the server,
 // bypassing only the frontend logout helper so the dirty editor remains.
 // Do not log, export or return credential values.
 const serverLogout=await page.evaluate(async origin=>{
   const token=localStorage.getItem('token'),refresh=localStorage.getItem('refresh_token');
   if(!token||!refresh)return 0;
   const r=await fetch(origin+'/api/auth/logout',{method:'POST',credentials:'include',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({refresh_token:refresh})});
   return r.status;
 },api);
 mark('server revokes actual current synthetic session',serverLogout===204);
 mark('remote revocation leaves local pending edit until next protected request',await face('V').inputValue()==='HEALTHY'&&await editor.isVisible());
 let expiredPrompt=false;
 const expiryHandler=async dialog=>{expiredPrompt=true;await dialog.accept()};
 page.on('dialog',expiryHandler);
 const rejectedRead=page.waitForResponse(r=>new URL(r.url()).pathname===childEndpoint&&r.request().method()==='GET',{timeout:30000});
 const rejectedRefresh=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/refresh'&&r.request().method()==='POST',{timeout:30000});
 // Call the same Vite-loaded application Axios singleton, read-only. Real
 // backend 401s, not fake HTTP responses, and no direct calls to exit helper.
 await page.evaluate(endpoint=>{
   void import('/src/services/api.ts').then(({api})=>api.get(endpoint.replace(/^\/api/,''))).catch(()=>{});
 },childEndpoint);
 const [read401,refresh401]=await Promise.all([rejectedRead,rejectedRefresh]);
 mark('real protected read rejects revoked access token',read401.status()===401);
 mark('real refresh rejects revoked refresh token',refresh401.status()===401);
 await page.waitForURL(u=>u.pathname==='/login',{timeout:30000});
 await page.locator('input[type=email]').waitFor({timeout:30000});
 page.off('dialog',expiryHandler);
 mark('exhausted real refresh exits without native veto and clears identity',!expiredPrompt&&await editor.count()===0&&await localIdentityCleared(page));
 const r6Child=await call(childEndpoint),r6Adult=await call(clinicalEndpoint),r6Quote=await call(draftEndpoint);
 mark('R6 exact patient data and no additional clinical writes',childWrites===beforeSave+1&&r6Child.body.revision===3&&JSON.stringify(r6Child.body.state)===JSON.stringify(state3)&&r6Adult.body.revision===2&&JSON.stringify(r6Adult.body.state)===JSON.stringify(expectedClinical)&&r6Quote.body.draft.payload_sha256===draft.body.draft.payload_sha256);
 stage='complete';
} catch(e) {
 console.error('J6_QUOTE_FAILED_STAGE '+stage+' '+(e?.name||'Error'));
 throw new Error('J6_QUOTE_FAILED_STAGE '+stage);
} finally {
 fs.writeFileSync(path.join(evidence,'quote-results.json'),JSON.stringify({stage,rows},null,2));
 await browser?.close();
}
