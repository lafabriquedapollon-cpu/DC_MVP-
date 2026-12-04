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
const visual=!targeted||b03diag;
// This successor uses PNG snapshots derived from the exact PDF, not native PDF embeds.
assert(process.env.GITHUB_ACTIONS==='true'&&(targeted||process.env.DC_TEST_SCOPE==='cycle-ui-after')&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
const evidence=process.env.DC_EVIDENCE,web='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const rows=[];let browser,page,stage='fixture',spaFailure=null;
const mark=(label,pass,meta={})=>{rows.push({label,pass,...meta});console.log('J3_UI_AFTER_CASE '+JSON.stringify(rows.at(-1)));assert(pass,label)};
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
 browser=await chromium.launch({headless:!visual,...(visual?{ignoreDefaultArgs:['--disable-extensions','--disable-component-extensions-with-background-pages']}:{}),executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],proxy:{server:'http://127.0.0.1:1',bypass:'127.0.0.1,localhost'}});
 const context=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 // Permit only the isolated local application and Chrome's built-in PDF viewer.
 // No external network is possible in the enclosing loopback-only namespace.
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
 mark('browser same registered workstation',authority.status===200&&authority.id===state.workstationId&&authority.locked===false);
 for(const kind of (targeted?[]:['libre','certificat','ordonnance','devis','honoraires'])){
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
  const panel=page.getByTestId(kind+'-draft-controls-v15');
  const save=panel.getByRole('button',{name:'Enregistrer le brouillon',exact:true});
  const resume=panel.getByRole('button',{name:'Reprendre le brouillon',exact:true});
  const endpoint='/api/documents/drafts-v15/'+patient.id+'/'+kind;
  const call=async(path,method='GET',payload=null)=>page.evaluate(async({api,path,method,payload})=>{
    const r=await fetch(api+path,{method,credentials:'include',cache:'no-store',headers:payload===null?{}:{'Content-Type':'application/json'},body:payload===null?undefined:JSON.stringify(payload)});
    return {status:r.status,body:await r.json()};
  },{api,path,method,payload});
  const readDraft=async()=>{const r=await call(endpoint);assert.equal(r.status,200);return r.body.draft};
  const getStatus=async(text)=>{await page.waitForFunction(({kind,text})=>document.querySelector('[data-testid="'+kind+'-draft-status"]')?.textContent?.includes(text),{kind,text},{timeout:30000});};
  // A previous success message can still be displayed while the next PUT is in flight.
  // Synchronize against the exact real request AND its acknowledged editor state.
  const saveConfirmed=async(target=endpoint)=>{
    const response=page.waitForResponse(r=>new URL(r.url()).pathname===target&&r.request().method()==='PUT',{timeout:15000});
    await save.click();
    assert.equal((await response).status(),200,'draft PUT must succeed');
    await getStatus('Brouillon enregistré');
    await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-controls-v15"] button')?.disabled===true,kind,{timeout:10000});
  };
  await getStatus('Aucun brouillon enregistré');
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
   await page.screenshot({path:path.join(evidence,'after-'+kind+'-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
   mark(kind+' visible editor '+width,passed,{width,height:900,active,previewVisible,...visibility});
   mark(kind+' AFTER '+width,true,{width,height:900});
   await save.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
   await page.waitForTimeout(400);
   const target=await save.evaluate(el=>{
     const r=el.getBoundingClientRect(), hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
     return !!hit&&(hit===el||el.contains(hit))&&r.height>=44&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight;
   });
   await page.screenshot({path:path.join(evidence,'after-'+kind+'-panel-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
   mark(kind+' save button reachable '+width,target,{width,height:900});
   await save.click({trial:true,timeout:5000});
  }
  await page.setViewportSize({width:1440,height:900});
  const closePreview=async()=>{
    const p=page.locator('[data-ordonnance-desktop-preview="inline"]');
    await p.waitFor({state:'visible',timeout:30000});
    await p.getByRole('button',{name:'Fermer',exact:true}).click();
    await p.waitFor({state:'hidden'});
  };
  if(kind==='devis'){
    stage='devis-empty-save';
    await saveConfirmed();
    const empty=await readDraft();
    mark('quote empty editor saved without financial flags',empty.revision===1&&empty.payload.data.editor_schema==='devis-v1'&&empty.payload.data.items.length===0&&Object.keys(empty.payload).length===1);
    // Synthetic fixture inserted through the real draft endpoint only, not the catalogue or ledger.
    const fixture={editor_schema:'devis-v1',doc_date:'2026-11-26',items:[
      {id:901,description:'--- CI SYNTHETIC PHASE ---',dent:'0',price:0},
      {id:902,description:'CI-SYNTHETIC QUOTE STRUCTURED',dent:'16',price:125.5,toothNumbers:[16],_odontogramKey:'16::ci-synthetic',category:'CI SYNTHETIC',catalogActId:990001,odontogramSurfaces:['O'],odontogramNotes:'CI-SYNTHETIC QUOTE NOTE',odontogramTreatmentCode:'CI-SYNTHETIC'},
      {id:903,description:'CI-SYNTHETIC QUOTE MANUAL',dent:'24',price:250}
    ]};
    const seeded=await call(endpoint,'PUT',{expected_revision:1,payload:{data:fixture}});
    mark('quote real API fixture saved',seeded.status===200&&seeded.body.draft.revision===2);
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    mark('quote restore required',await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    const inputs=page.getByPlaceholder('Rechercher un acte du catalogue...');
    await inputs.nth(2).waitFor({timeout:30000});
    mark('quote visible line order and restored total',JSON.stringify(await inputs.evaluateAll(nodes=>nodes.map(n=>n.value)))===JSON.stringify(fixture.items.map(i=>i.description))&&await page.getByText('375.5 MAD',{exact:true}).count()>0&&await save.isDisabled());
    const manual=page.getByPlaceholder('--').nth(2);
    await manual.fill('25');
    await saveConfirmed();
    const revised=await readDraft();
    const canon=v=>JSON.stringify(v,(_k,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
    const expected={...fixture,items:fixture.items.map(i=>i.id===903?{...i,dent:'25'}:i)};
    mark('quote exact full editor payload after save',revised.revision===3&&canon(revised.payload)===canon({data:expected}));
    await manual.fill('26');
    const server={...expected,items:expected.items.map(i=>i.id===903?{...i,dent:'27'}:i)};
    const competitor=await call(endpoint,'PUT',{expected_revision:3,payload:{data:server}});
    assert.equal(competitor.status,200);
    const conflict=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();mark('quote stale save HTTP409',(await conflict).status()===409);
    await getStatus('Conflit de révision');
    mark('quote conflict keeps input and exact server state',await manual.inputValue()==='26'&&(await readDraft()).revision===4&&canon((await readDraft()).payload)===canon({data:server})&&await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('quote latest revision restored',await manual.inputValue()==='27'&&await save.isDisabled());
    const fees=await call('/api/documents/drafts-v15/'+patient.id+'/honoraires');
    mark('quote no honoraires draft',fees.status===200&&fees.body.draft===null);
    const archive=await call('/api/documents/?patient_id='+patient.id);
    mark('quote no issued document',archive.status===200&&archive.body.total===0&&archive.body.documents.length===0);
    mark('quote no restored content in web storage',await page.evaluate(()=>![...Object.values(localStorage),...Object.values(sessionStorage)].some(v=>v.includes('CI-SYNTHETIC QUOTE NOTE')||v.includes('CI-SYNTHETIC QUOTE MANUAL')||v.includes('CI-SYNTHETIC QUOTE STRUCTURED'))));
    // Real second patient in the same synthetic cabinet, browser full navigation.
    const other=await call('/api/patients/','POST',{nom:'CI-SYNTHETIC',prenom:'QuoteOther',date_naissance:'2001-04-06',sexe:'M',telephone:'0600000096'});
    assert.equal(other.status,200);assert(Number.isInteger(other.body.id)&&other.body.id!==patient.id);
    const otherEndpoint='/api/documents/drafts-v15/'+other.body.id+'/devis';
    const otherBefore=await call(otherEndpoint);
    mark('quote independent patient draft absent',otherBefore.status===200&&otherBefore.body.draft===null);
    await page.goto(web+'/patients/'+other.body.id+'?tab=admin&documentTab=devis');
    await panel.waitFor({timeout:60000});await getStatus('Aucun brouillon enregistré');
    mark('quote other patient editor contains no previous rows',await page.getByPlaceholder('Rechercher un acte du catalogue...').count()===0);
    await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab=devis');
    await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    mark('quote original patient draft remains exact',await save.isDisabled()&&canon((await readDraft()).payload)===canon({data:server}));
    // Explicit synthetic catalogue setup, then real catalogue selection and price editing.
    stage='devis-catalogue';
    const spec=await call('/api/catalog/specialties','POST',{name:'CI SYNTHETIC QUOTE CATALOG'});
    assert.equal(spec.status,201);
    const actName='CI SYNTHETIC QUOTE CATALOG ACT';
    const created=await call('/api/catalog/specialties/'+spec.body.id+'/acts','POST',{name:actName,base_price:430.5,is_active:true});
    assert.equal(created.status,201);
    const catalogBefore=await call('/api/catalog/specialties');
    assert.equal(catalogBefore.status,200);
    await page.goto(web+'/patients/'+other.body.id+'?tab=admin&documentTab=devis');
    await panel.waitFor({timeout:60000});await getStatus('Aucun brouillon enregistré');
    await page.getByText('Sélection rapide',{exact:true}).click();
    await page.getByRole('button',{name:'Maxillaire',exact:true}).click();
    const query=page.getByPlaceholder('Rechercher un acte pour cette sélection…');
    await query.fill(actName);
    await page.getByRole('button',{name:actName+' 430.5 MAD',exact:true}).click({timeout:30000});
    const quoteInputs=page.getByPlaceholder('Rechercher un acte du catalogue...');
    await quoteInputs.first().waitFor();
    const price=page.getByPlaceholder('0.00').first();
    mark('quote real selected catalogue act and price',await quoteInputs.first().inputValue()===actName&&Number(await price.inputValue())===430.5);
    const quoteRead=async()=>{const r=await call(otherEndpoint);assert.equal(r.status,200);return r.body.draft;};
    await price.fill('-1');await save.click();await getStatus('Saisie incompatible');
    mark('quote negative price rejected without creating draft',(await quoteRead())===null);
    await price.fill('455.25');await saveConfirmed(otherEndpoint);
    const actual=await quoteRead(), line=actual.payload.data.items[0];
    mark('quote actual group catalogue identity and edited price persisted',actual.revision===1&&actual.payload.data.items.length===1&&line.description===actName&&line.catalogActId===created.body.id&&line.price===455.25&&line.toothNumbers.length===16&&line.dent===line.toothNumbers.join(', '));
    mark('quote real editor generated numeric identity preserved',typeof line.id==='number'&&line.id>0&&Number.isFinite(line.id));
    const catalogAfter=await call('/api/catalog/specialties');
    mark('quote selection and price edit do not rewrite catalogue',catalogAfter.status===200&&canon(catalogAfter.body)===canon(catalogBefore.body));
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('quote real catalogue draft restores edited amount and tooth group',await quoteInputs.first().inputValue()===actName&&Number(await price.inputValue())===455.25&&await page.getByPlaceholder('--').first().inputValue()===line.dent&&await save.isDisabled());
    // Same-document SPA navigation, intentional transfer but no draft or payment write.
    await tabs.locator('[data-tour="tab-honoraires"]').click();
    await tabs.locator('[data-tour="tab-honoraires"][aria-pressed="true"]').waitFor();
    mark('quote explicit SPA honoraires transfer retains lines but not quote controls',await quoteInputs.first().inputValue()===actName&&Number(await price.inputValue())===455.25&&await panel.count()===0);
    stage='devis-return-target';
    const reverse=tabs.locator('[data-tour="tab-devis"]');
    await reverse.waitFor({state:'visible',timeout:15000});
    // Use the real visible tab, with ordinary click actionability; never force or dispatch a synthetic click.
    await reverse.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
    await page.waitForTimeout(600);
    await page.screenshot({path:path.join(evidence,'devis-return-before.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
    stage='devis-return-click';
    await reverse.click({timeout:10000});
    stage='devis-return-active';
    await tabs.locator('[data-tour="tab-devis"][aria-pressed="true"]').waitFor({timeout:10000});
    stage='devis-return-server-status';
    await getStatus('Un brouillon existe');
    stage='devis-return-api-oracle';
    const otherFees=await call('/api/documents/drafts-v15/'+other.body.id+'/honoraires');
    mark('quote SPA transfer never writes honoraires or changes quote revision',otherFees.status===200&&otherFees.body.draft===null&&canon((await quoteRead()).payload)===canon(actual.payload)&&(await quoteRead()).revision===1&&await save.isDisabled());
    // A SPA-specific failure must not prevent independent fees tests from running.
    // Preserve the failure and fail the whole suite afterwards; never waive a gate.
    try {
    stage='devis-spa-patient-boundary';
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    const origin=await page.evaluate(()=>performance.timeOrigin);
    const back=page.getByRole('button',{name:'Retourner à la liste des patients'});
    await back.click();
    const guard=page.getByRole('alertdialog',{name:'Brouillon non enregistré'});
    await guard.waitFor({timeout:15000});
    await guard.getByRole('button',{name:'Rester sur ce dossier'}).click();
    mark('quote SPA cancel exit preserves editor',new URL(page.url()).pathname==='/patients/'+other.body.id&&await quoteInputs.first().inputValue()===actName);
    stage='devis-spa-discard';
    await back.click();await guard.getByRole('button',{name:'Quitter sans sauvegarder'}).click();
    await page.waitForURL(web+'/patients');
    stage='devis-spa-select-patient';
    // The real POST normalizes nom/firstname (upper/capitalize); use its returned identity.
    assert.equal(typeof patient.nom,'string');assert.equal(typeof patient.prenom,'string');
    const search=page.getByPlaceholder('Rechercher par nom, prénom ou dossier...');
    await search.fill(patient.prenom);
    const patientName=patient.nom.toUpperCase()+' '+patient.prenom;
    const matching=page.getByText(patientName,{exact:true}).filter({visible:true});
    await matching.first().waitFor({timeout:30000});
    assert.equal(await matching.count(),1,'synthetic patient must be unambiguous');
    await matching.click({timeout:15000});
    await page.waitForURL(web+'/patients/'+patient.id);
    stage='devis-spa-document-tab';
    const patientRail=page.locator('[data-tour="patient-tabs"]');
    const documents=patientRail.getByRole('button',{name:'Document',exact:true});
    await documents.waitFor({state:'visible',timeout:15000});
    assert.equal(await documents.count(),1);
    await documents.click({timeout:15000});
    await page.waitForURL(u=>u.pathname==='/patients/'+patient.id&&u.searchParams.get('tab')==='admin');
    await tabs.waitFor({state:'visible',timeout:15000});
    await tabs.locator('[data-tour="tab-devis"]').click({timeout:15000});
    stage='devis-spa-existing-draft';
    await getStatus('Un brouillon existe');
    mark('quote real SPA patient boundary clears previous editor',await page.evaluate(()=>performance.timeOrigin)===origin&&await quoteInputs.count()===0&&await save.isDisabled());
    mark('quote SPA patient boundary preserves separate server revisions',canon((await readDraft()).payload)===canon({data:server})&&canon((await quoteRead()).payload)===canon(actual.payload));
    }catch(error){
      spaFailure={stage,errorType:error?.name==='TimeoutError'?'TimeoutError':error?.name==='AssertionError'?'AssertionError':'Other',strictLocator:/strict mode violation/i.test(String(error?.message||''))};
      try{
        spaFailure.ui=await page.evaluate(()=>({patientRoute:/^\/patients\/\d+$/.test(location.pathname),tab:new URL(location.href).searchParams.get('tab'),documentTab:new URL(location.href).searchParams.get('documentTab'),rail:!!document.querySelector('[data-tour="patient-tabs"]'),documentControls:[...document.querySelectorAll('button[aria-label="Document"]')].filter(x=>x.getClientRects().length).length}));
        await page.screenshot({path:path.join(evidence,'devis-spa-failure.png'),animations:'disabled',mask:[page.locator('input[type=password]')],timeout:5000});
      }catch{spaFailure.diagnosticCaptureFailed=true;}
      fs.writeFileSync(path.join(evidence,'j3-spa-diagnostic.json'),JSON.stringify(spaFailure));
      console.log('J3_SPA_DIAGNOSTIC '+JSON.stringify(spaFailure));
    }
    continue;
  }
  if(kind==='honoraires'){
    stage='fees-empty';
    const canon=v=>JSON.stringify(v,(_k,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
    await saveConfirmed();
    const empty=await readDraft();
    mark('fees empty editor draft only',empty.revision===1&&empty.payload.data.editor_schema==='honoraires-v1'&&empty.payload.data.items.length===0&&empty.payload.data.payment_status==='EN_ATTENTE'&&empty.payload.data.payment_mode===''&&Object.keys(empty.payload).length===1);
    const quoteBefore=await call('/api/documents/drafts-v15/'+patient.id+'/devis');
    const fixture={editor_schema:'honoraires-v1',items:[{id:801,description:'CI-SYNTHETIC FEES ACT',dent:'16',price:600}],doc_date:'2026-11-25',payment_status:'EN_ATTENTE',payment_mode:'',is_accounted:true,is_global_note:false,installments:[]};
    const seeded=await call(endpoint,'PUT',{expected_revision:1,payload:{data:fixture}});
    mark('fees real API fixture only',seeded.status===200&&seeded.body.draft.revision===2);
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    mark('fees explicit restore mandatory',await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    const act=page.getByPlaceholder('Rechercher un acte du catalogue...').first();
    await act.waitFor({timeout:30000});
    mark('fees restored line and amount',await act.inputValue()===fixture.items[0].description&&await page.getByText('600 MAD',{exact:true}).count()>0&&await save.isDisabled());
    stage='fees-options';
    const openOptions=page.getByRole('button',{name:'Échéances & options',exact:true});
    // Scope every payment interaction to the actual modal. Footer has duplicate payment buttons.
    const heading=page.getByRole('heading',{name:'Encaissement',exact:true});
    const modal=heading.locator('xpath=ancestor::div[.//button[normalize-space(.)="Appliquer à la note"]][1]');
    const openModal=async()=>{await openOptions.click();await modal.waitFor({state:'visible',timeout:10000});assert.equal(await modal.count(),1);};
    const closeOptions=async()=>{await modal.getByRole('button',{name:'Appliquer à la note',exact:true}).click();await heading.waitFor({state:'hidden',timeout:10000});};
    await openModal();
    stage='fees-partial-guard';
    await modal.getByRole('button',{name:'Partiel',exact:true}).click();
    const partial=modal.getByText("Le paiement partiel doit être enregistré avec un montant encaissé explicite dans le flux d'encaissement dédié.",{exact:true});
    await partial.waitFor({timeout:10000});
    mark('fees partial payment guard remains active',await partial.isVisible()&&await modal.getByRole('button',{name:'Attente',exact:true}).getAttribute('class').then(x=>x.includes('text-warning')));
    await modal.getByRole('button',{name:'Compris',exact:true}).click();
    await modal.getByRole('button',{name:'Réglé',exact:true}).click();
    await closeOptions();
    stage='fees-paid-without-mode';
    await save.click();await getStatus('Saisie incompatible');
    mark('fees paid without mode rejected without revision', (await readDraft()).revision===2);
    stage='fees-payment-and-plan';
    await openModal();
    await modal.getByRole('button',{name:'Chèque',exact:true}).click();
    const accounted=modal.getByText('Comptabiliser CA',{exact:true}).locator('xpath=..').getByRole('button');
    await accounted.click();
    await modal.getByRole('button',{name:'Global / Planifié',exact:true}).click();
    await modal.getByRole('button',{name:'Nouvelle Échéance'}).click();
    const plan=modal.getByText('Configuration des Échéances',{exact:true}).locator('xpath=../..');
    await plan.locator('input[type=text]').fill('CI-SYNTHETIC FEE PLAN');
    await plan.locator('input[type=date]').fill('2026-12-20');
    await plan.locator('input[type=number]').fill('600');
    await closeOptions();
    stage='fees-save-options';
    await saveConfirmed();
    const revised=await readDraft(), d=revised.payload.data, inst=d.installments[0];
    const expected={...fixture,payment_status:'PAYE',payment_mode:'Chèque',is_accounted:false,is_global_note:true,installments:[{id:inst.id,date:'2026-12-20',amount:600,label:'CI-SYNTHETIC FEE PLAN'}]};
    mark('fees full intended payment settings and schedule persisted exactly',revised.revision===3&&canon(revised.payload)===canon({data:expected}));
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    stage='fees-restore-options';
    await openModal();
    mark('fees restore payment options and schedule in real editor',await modal.getByRole('button',{name:'Réglé',exact:true}).getAttribute('class').then(x=>x.includes('text-success'))&&await modal.getByRole('button',{name:'Chèque',exact:true}).getAttribute('class').then(x=>x.includes('shadow-sm'))&&await accounted.getAttribute('class').then(x=>x.includes('bg-input-field'))&&await plan.locator('input[type=text]').inputValue()==='CI-SYNTHETIC FEE PLAN'&&await plan.locator('input[type=date]').inputValue()==='2026-12-20'&&await plan.locator('input[type=number]').inputValue()==='600');
    await closeOptions();
    mark('fees restored fingerprint unchanged',await save.isDisabled());
    stage='fees-conflict';
    const dent=page.getByPlaceholder('--').first();
    await dent.fill('17');
    const server={...expected,items:expected.items.map(i=>({...i,dent:'18'}))};
    assert.equal((await call(endpoint,'PUT',{expected_revision:3,payload:{data:server}})).status,200);
    const conflict=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();mark('fees stale save HTTP409',(await conflict).status()===409);
    await getStatus('Conflit de révision');
    mark('fees conflict preserves local input and server payload',await dent.inputValue()==='17'&&canon((await readDraft()).payload)===canon({data:server})&&await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('fees latest revision restored',await dent.inputValue()==='18'&&await save.isDisabled());
    const quoteAfter=await call('/api/documents/drafts-v15/'+patient.id+'/devis');
    mark('fees never modifies quote draft',quoteBefore.status===200&&quoteAfter.status===200&&canon(quoteBefore.body)===canon(quoteAfter.body));
    const archive=await call('/api/documents/?patient_id='+patient.id);
    mark('fees no issued document or browser stored draft content',archive.status===200&&archive.body.total===0&&archive.body.documents.length===0&&await page.evaluate(()=>![...Object.values(localStorage),...Object.values(sessionStorage)].some(v=>v.includes('CI-SYNTHETIC FEE PLAN')||v.includes('CI-SYNTHETIC FEES ACT'))));
    stage='fees-incompatible-record';
    const incompatible=await call(endpoint,'PUT',{expected_revision:4,payload:{data:{...server,payment_status:'PARTIEL'}}});
    assert.equal(incompatible.status,200);
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Brouillon indisponible ou incompatible');
    mark('fees incompatible partial server record fails closed',await save.isDisabled()&&await resume.isDisabled()&&await page.getByPlaceholder('Rechercher un acte du catalogue...').count()===0);
    continue;
  }
  if(kind==='ordonnance'){
    stage='ordonnance-save';
    const studio=page.locator('[data-prescription-intelligence-studio="v1"]');
    const indication=studio.getByRole('textbox',{name:'Indication de cette ordonnance'});
    const name=studio.getByPlaceholder('NOM OU DCI DU MÉDICAMENT...');
    await name.fill('CI-SYNTHETIC MEDICATION');
    // Contextual choices are menus, not direct input fields.
    for(const [field,value] of [['Dose','CI-SYNTHETIC DOSE'],['Forme','CI-SYNTHETIC FORM']]){
      await studio.getByRole('button',{name:field,exact:true}).click();
      const menu=studio.getByRole('menu');
      await menu.getByRole('menuitem',{name:'Modifier manuellement…',exact:true}).click();
      await menu.getByRole('textbox',{name:'Valeur personnalisée'}).fill(value);
      await menu.getByRole('button',{name:'Appliquer',exact:true}).click();
    }
    await studio.getByRole('textbox',{name:'Posologie en texte libre'}).fill('CI-SYNTHETIC INSTRUCTIONS');
    await studio.getByRole('spinbutton',{name:'Quantité à délivrer'}).fill('2');
    await studio.getByRole('button',{name:'Non substituable',exact:true}).click();
    await studio.getByRole('button',{name:'Ajouter une ligne',exact:true}).click();
    await studio.getByRole('button',{name:'Type radio ou examen',exact:true}).last().click();
    const exam=studio.getByPlaceholder("DÉTAILS DE L'EXAMEN RADIOLOGIQUE...");
    await exam.fill('CI-SYNTHETIC EXAM');
    await indication.fill('CI-SYNTHETIC INDICATION');
    const legal=page.getByRole('switch',{name:'Mentions légales (Radioprotection)'});
    const legalInitial=await legal.getAttribute('aria-checked');await legal.click();
    const expectedLegal=legalInitial!=='true';
    const first=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();mark('prescription save HTTP200',(await first).status()===200);
    await getStatus('Brouillon enregistré');
    const row=await readDraft(), d=row.payload.data;
    const fields={schema:d.editor_schema==='ordonnance-v1',revision:row.revision===1,lines:d.drugs.length===2&&d.drugs[0].name==='CI-SYNTHETIC MEDICATION'&&d.drugs[0].dosage==='CI-SYNTHETIC DOSE'&&d.drugs[0].forme==='CI-SYNTHETIC FORM'&&d.drugs[0].posologie==='CI-SYNTHETIC INSTRUCTIONS'&&d.drugs[0].quantite===2&&d.drugs[0].quantiteExplicit===true&&d.drugs[0].non_substituable===true&&d.drugs[1].type==='EXAMEN'&&d.drugs[1].name==='CI-SYNTHETIC EXAM',indication:d.indication==='CI-SYNTHETIC INDICATION',legal:d.show_legal_annotations===expectedLegal,date:/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date)};
    mark('prescription editor fields exact',Object.values(fields).every(Boolean),fields);
    await page.reload();await panel.waitFor({timeout:60000});
    await getStatus('Un brouillon existe');mark('prescription restore required',await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('prescription restored exact editor',await name.inputValue()==='CI-SYNTHETIC MEDICATION'&&await exam.inputValue()==='CI-SYNTHETIC EXAM'&&await indication.inputValue()==='CI-SYNTHETIC INDICATION'&&await studio.getByRole('spinbutton',{name:'Quantité à délivrer'}).inputValue()==='2'&&await legal.getAttribute('aria-checked')===String(expectedLegal)&&await save.isDisabled());
    await indication.fill('CI-SYNTHETIC LOCAL RX');
    const concurrent=await call(endpoint,'PUT',{expected_revision:1,payload:{...row.payload,data:{...d,indication:'CI-SYNTHETIC SERVER RX'}}});assert.equal(concurrent.status,200);
    const conflict=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();mark('prescription stale save HTTP409',(await conflict).status()===409);
    await getStatus('Conflit de révision');
    mark('prescription conflict preserves input',await indication.inputValue()==='CI-SYNTHETIC LOCAL RX'&&(await readDraft()).revision===2&&await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('prescription latest revision restored',await indication.inputValue()==='CI-SYNTHETIC SERVER RX');
    stage='ordonnance-catalog-fixture';
    const meta=await call('/api/medications/metadata');
    mark('catalog synthetic-only scope',meta.status===200&&meta.body.total_record_count===1&&meta.body.sources.some(x=>x.id==='ci-synthetic-catalog'&&x.record_count===1&&!x.current_marketing_status_verified)&&meta.body.sources.every(x=>x.id==='ci-synthetic-catalog'||x.record_count===0));
    const lookup=await call('/api/medications/neo/search?q=CI-SYNTHETIC%20CATALOG');
    const p=lookup.body?.[0];
    mark('catalog real API synthetic presentation',lookup.status===200&&lookup.body.length===1&&p?.source?.id==='ci-synthetic-catalog'&&p.source.current_marketing_status_verified===false&&p.neo_source_state==='DOCUMENTARY_REFERENCE'&&p.may_claim_current_marketing_status===false);
    await studio.getByRole('button',{name:'Ajouter une ligne',exact:true}).click();
    const cards=studio.locator('[data-ordonnance-drug-card]');
    const catalogName=cards.last().getByPlaceholder('NOM OU DCI DU MÉDICAMENT...');
    await catalogName.fill('CI-SYNTHETIC CATALOG');
    const option=cards.last().locator('[data-presentation-id]').filter({hasText:p.nom});
    await option.waitFor({state:'visible',timeout:30000});
    const provenance=await option.locator('[data-catalog-provenance]').textContent();
    mark('catalog synthetic provenance visible',await option.getAttribute('data-presentation-id')===p.presentation_id&&await option.getAttribute('data-catalog-source-id')===p.source.id&&provenance.includes('CI SYNTHETIC ONLY')&&provenance.includes('non certifié'));
    await option.click();
    await saveConfirmed();
    const withCatalog=await readDraft();
    const expected={catalogPresentationId:p.presentation_id,catalogDci:p.dci,catalogSourceId:p.source.id,catalogSourceLabel:p.source.label,catalogSnapshotDate:p.source.snapshot_date,catalogMarketingStatusVerified:false};
    const exact=(line)=>!!line&&Object.entries(expected).every(([k,v])=>line[k]===v);
    mark('catalog metadata exact after UI selection',withCatalog.revision===3&&withCatalog.payload.data.drugs.length===3&&exact(withCatalog.payload.data.drugs[2]));
    await page.reload();await panel.waitFor({timeout:60000});await getStatus('Un brouillon existe');
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();await getStatus('Brouillon repris');
    mark('catalog restored presentation visible',await cards.count()===3&&await catalogName.inputValue()===p.nom&&await save.isDisabled());
    await indication.fill('CI-SYNTHETIC RX RESAVED');
    await saveConfirmed();
    const restoredCatalog=await readDraft();
    mark('catalog metadata exact after restore and resave',restoredCatalog.revision===4&&exact(restoredCatalog.payload.data.drugs[2]));
    await catalogName.fill('CI-SYNTHETIC CHANGED IDENTITY');
    await saveConfirmed();
    const invalidated=await readDraft();
    const changedLine=invalidated.payload.data.drugs[2];
    const identityProof={revision:invalidated.revision,expectedRevision:5,nameMatches:changedLine?.name==='CI-SYNTHETIC CHANGED IDENTITY',remainingProvenance:Object.keys(expected).filter(k=>Object.hasOwn(changedLine||{},k))};
    mark('catalog identity change clears all provenance',identityProof.revision===5&&identityProof.nameMatches&&identityProof.remainingProvenance.length===0,identityProof);
    const archive=await call('/api/documents/?patient_id='+patient.id);
    mark('prescription no issued document',archive.status===200&&archive.body.total===0&&Array.isArray(archive.body.documents)&&archive.body.documents.length===0);
    mark('prescription text absent from web storage',await page.evaluate(()=>![...Object.values(localStorage),...Object.values(sessionStorage)].some(v=>v.includes('CI-SYNTHETIC MEDICATION')||v.includes('CI-SYNTHETIC SERVER RX'))));
    continue;
  }
  if(kind==='certificat'){
    stage='certificat-save';
    const work=page.getByRole('button',{name:'Arrêt de travail',exact:true});
    const free=page.getByRole('button',{name:'Certificat médical',exact:true});
    const days=page.locator('#certificate-rest-days'), start=page.locator('#certificate-rest-start'), body=page.locator('#certificate-free-content');
    await work.click(); await days.fill('3');
    // A new certificate displays docDate as a fallback while explicit start_date is empty.
    // Use a value distinct from that fallback to ensure a real controlled input change.
    const fallback=await start.inputValue();
    const explicitStart=fallback==='2026-11-27'?'2026-11-26':'2026-11-27';
    await start.fill(explicitStart);
    await free.click(); await body.fill('CI-SYNTHETIC CERTIFICATE TEXT');
    // Retain both visible and hidden editor inputs, not an issued certificate.
    await work.click();
    mark('certificate explicit input changed from fallback',await work.getAttribute('aria-pressed')==='true'&&await days.inputValue()==='3'&&await start.inputValue()===explicitStart&&fallback!==explicitStart);
    const first=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();
    mark('certificate save HTTP 200',(await first).status()===200);
    await getStatus('Brouillon enregistré');
    const row=await readDraft();
    const d=row?.payload?.data;
    const fields={revision:row?.revision===1,schema:d?.editor_schema==='certificat-v1',kind:d?.certif_type==='Arrêt de travail',days:d?.days===3,start:d?.start_date===explicitStart,content:d?.custom_content==='CI-SYNTHETIC CERTIFICATE TEXT',docDate:typeof d?.doc_date==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date)};
    mark('certificate five fields exact',Object.values(fields).every(Boolean),fields);
    await page.reload();await panel.waitFor({timeout:60000});await closePreview();
    await getStatus('Un brouillon existe');
    mark('certificate restore required',await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();
    await getStatus('Brouillon repris');
    mark('certificate restored work stop fields',await work.getAttribute('aria-pressed')==='true'&&await days.inputValue()==='3'&&await start.inputValue()===explicitStart);
    await free.click();
    mark('certificate restored hidden free text',await body.inputValue()==='CI-SYNTHETIC CERTIFICATE TEXT');
    await body.fill('CI-SYNTHETIC LOCAL CERTIFICATE');
    const concurrent=await call(endpoint,'PUT',{expected_revision:1,payload:{...row.payload,data:{...row.payload.data,certif_type:'Certificat médical',custom_content:'CI-SYNTHETIC SERVER CERTIFICATE'}}});
    assert.equal(concurrent.status,200);
    const conflict=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
    await save.click();
    mark('certificate stale save HTTP409',(await conflict).status()===409);
    await getStatus('Conflit de révision');
    mark('certificate conflict preserves local text',await body.inputValue()==='CI-SYNTHETIC LOCAL CERTIFICATE'&&(await readDraft()).revision===2&&await save.isDisabled());
    await resume.click();await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();
    await getStatus('Brouillon repris');
    mark('certificate latest revision restored',await body.inputValue()==='CI-SYNTHETIC SERVER CERTIFICATE');
    const archive=await call('/api/documents/?patient_id='+patient.id);
    mark('certificate no issued document',archive.status===200&&archive.body.total===0&&Array.isArray(archive.body.documents)&&archive.body.documents.length===0);
    mark('certificate text absent from web storage',await page.evaluate(()=>![...Object.values(localStorage),...Object.values(sessionStorage)].some(v=>v.includes('CI-SYNTHETIC CERTIFICATE TEXT')||v.includes('CI-SYNTHETIC SERVER CERTIFICATE'))));
    continue;
  }
  const title=page.getByPlaceholder('Ex: ORDONNANCE, LETTRE...');
  const body=page.getByPlaceholder('Rédigez votre document ici... Utilisez la barre d\'outils pour mettre en forme le texte.');
  const target=page.getByPlaceholder('Ex: À qui de droit...');
  const location=page.getByPlaceholder('Ex: Rabat, le 12/05/2026');
  stage='libre-save';
  await panel.waitFor({state:'visible'});
  await getStatus('Aucun brouillon enregistré');
  await title.fill('CI-SYNTHETIC LIBRE');
  await body.fill('CI-SYNTHETIC content v1');
  await target.fill('CI-SYNTHETIC destinataire');
  await location.fill('CI-SYNTHETIC lieu');
  await page.locator('#hideHeader').check();
  await page.getByRole('button',{name:'A4',exact:true}).click();
  await page.getByRole('button',{name:'Centre',exact:true}).click();
  const put=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
  await save.click();
  mark('UI save actual HTTP 200',(await put).status()===200);
  await getStatus('Brouillon enregistré');
  let row=await readDraft();
  mark('server persisted eight editor fields',row.revision===1&&row.payload.data.editor_schema==='libre-v1'&&row.payload.data.title==='CI-SYNTHETIC LIBRE'&&row.payload.data.content==='CI-SYNTHETIC content v1'&&row.payload.data.custom_patient==='CI-SYNTHETIC destinataire'&&row.payload.data.custom_date==='CI-SYNTHETIC lieu'&&row.payload.data.hide_patient_header===true&&row.payload.data.page_size==='A4'&&row.payload.data.alignment==='center'&&/^\d{4}-\d{2}-\d{2}$/.test(row.payload.data.doc_date));
  stage='libre-reload';
  page.on('dialog',d=>d.accept());
  await page.reload();
  await panel.waitFor({timeout:60000});
  // Libre opens preview by default on mount. Close through real UI before actions.
  const preview=page.locator('[data-ordonnance-desktop-preview="inline"]');
  await preview.waitFor({state:'visible',timeout:30000});
  await preview.getByRole('button',{name:'Fermer',exact:true}).click();
  await preview.waitFor({state:'hidden'});
  await getStatus('Un brouillon existe');
  mark('existing draft cannot be overwritten without restore',await save.isDisabled());
  await title.fill('CI-SYNTHETIC LOCAL UNSAVED');
  await resume.click();
  await panel.getByRole('button',{name:'Annuler',exact:true}).click();
  mark('cancel preserves local editor',await title.inputValue()==='CI-SYNTHETIC LOCAL UNSAVED');
  await resume.click();
  await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();
  await getStatus('Brouillon repris');
  mark('restore exact text and options',await title.inputValue()==='CI-SYNTHETIC LIBRE'&&await body.inputValue()==='CI-SYNTHETIC content v1'&&await target.inputValue()==='CI-SYNTHETIC destinataire'&&await location.inputValue()==='CI-SYNTHETIC lieu'&&await page.locator('#hideHeader').isChecked()&&await save.isDisabled());
  stage='libre-conflict';
  await title.fill('CI-SYNTHETIC LOCAL CONFLICT');
  const competitor={...row.payload,data:{...row.payload.data,title:'CI-SYNTHETIC SERVER V2'}};
  const concurrent=await call(endpoint,'PUT',{expected_revision:1,payload:competitor});
  assert.equal(concurrent.status,200);
  const conflict=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='PUT');
  await save.click();
  mark('stale save HTTP409',(await conflict).status()===409);
  await getStatus('Conflit de révision');
  mark('conflict keeps unsaved text and server revision',await title.inputValue()==='CI-SYNTHETIC LOCAL CONFLICT'&&(await readDraft()).revision===2&&await save.isDisabled());
  await resume.click();
  await panel.getByRole('button',{name:'Confirmer la reprise',exact:true}).click();
  await getStatus('Brouillon repris');
  mark('restore latest server revision',await title.inputValue()==='CI-SYNTHETIC SERVER V2');
  await title.fill('CI-SYNTHETIC V3');
  await saveConfirmed();
  mark('new revision persisted',(await readDraft()).revision===3&&(await readDraft()).payload.data.title==='CI-SYNTHETIC V3');
  stage='libre-no-side-effects';
  mark('no draft content in web storage',await page.evaluate(()=>!Object.values(localStorage).some(v=>v.includes('CI-SYNTHETIC V3')||v.includes('CI-SYNTHETIC content v1'))&&!Object.values(sessionStorage).some(v=>v.includes('CI-SYNTHETIC V3')||v.includes('CI-SYNTHETIC content v1'))));
  // Real drafts only; no issuance request is made by this flow.
  const archive=await call('/api/documents/?patient_id='+patient.id);
  mark('no archived document for new synthetic patient',archive.status===200&&archive.body.total===0&&Array.isArray(archive.body.documents)&&archive.body.documents.length===0);
 }

 // D4-B validation first, followed by separately confirmed LAB issuance.
 assert.equal(rows.length,targeted?3:146,'B2 regression control count');
 stage='d4b-validation';
 const validationRows=[],proofs=[],issued=[],uxImageDiagnostics=[];
 const check=(label,pass,meta={})=>{const row={label,pass,...meta};validationRows.push(row);console.log('D4B_UI_CASE '+JSON.stringify(row));assert(pass,label);};
 const callValidation=async(path,method='GET',payload=null)=>page.evaluate(async({api,path,method,payload})=>{
   const r=await fetch(api+path,{method,credentials:'include',cache:'no-store',headers:payload===null?{}:{'Content-Type':'application/json'},body:payload===null?undefined:JSON.stringify(payload)});
   return {status:r.status,body:await r.json()};
 },{api,path,method,payload});
 const date='2026-11-26',item={id:1,description:'CI SYNTHETIC VALIDATION ACT',dent:'16',price:250};
 const fixtures={
   libre:{editor_schema:'libre-v1',title:'CI SYNTHETIC VALIDATION',content:'CI SYNTHETIC EXACT PDF',custom_patient:'',custom_date:'',doc_date:date,hide_patient_header:false,page_size:'A5',alignment:'justify'},
   certificat:{editor_schema:'certificat-v1',certif_type:'Arrêt de travail',days:3,start_date:'2026-11-27',custom_content:'',doc_date:date},
   ordonnance:{editor_schema:'ordonnance-v1',drugs:[{id:1,name:'CI SYNTHETIC EXAM',dosage:'',forme:'',posologie:'CI SYNTHETIC INSTRUCTION',type:'EXAMEN'}],indication:'',show_legal_annotations:true,doc_date:date},
   devis:{editor_schema:'devis-v1',items:[item],doc_date:date},
   honoraires:{editor_schema:'honoraires-v1',items:[item],doc_date:date,payment_status:'EN_ATTENTE',payment_mode:'',is_accounted:true,is_global_note:false,installments:[]}
 };
 try{
 for(const [kind,value] of Object.entries(fixtures).filter(([k])=>!(b02a||b02b1||b02b2||b03diag)||k==='libre')){
   stage='d4b-'+kind;
   const endpoint='/api/documents/drafts-v15/'+patient.id+'/'+kind,vpath='/api/documents/validation-v15/'+patient.id+'/'+kind;
   const row=await callValidation(endpoint);assert.equal(row.status,200);
   const seeded=await callValidation(endpoint,'PUT',{expected_revision:row.body.draft?.revision||0,payload:{data:value}});
   check(kind+' real saved fixture',seeded.status===200);
   await page.setViewportSize({width:1440,height:900});
   await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab='+kind);
   const panel=page.getByTestId(kind+'-draft-controls-v15'),validation=page.getByTestId(kind+'-validation-v15');
   await panel.waitFor({timeout:60000});
   if(kind==='certificat'||kind==='libre'){
     const legacy=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
   }
   const resume=panel.getByRole('button',{name:'Reprendre le brouillon',exact:true});
   await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind);
   check(kind+' validation absent before restore',await validation.count()===0);
   const restore=async()=>{
     stage='d4b-'+kind+'-restore-open';
     await resume.click();
     const restoreButton=panel.getByRole('button',{name:'Confirmer la reprise',exact:true});
     await restoreButton.waitFor({state:'visible'});
     const response=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint&&r.request().method()==='GET',{timeout:15000});
     stage='d4b-'+kind+'-restore-request';
     await restoreButton.click();
     const restored=await response;
     const returned=await restored.json();
     check(kind+' restore exact server response',restored.status()===200&&returned.draft?.revision===seeded.body.draft.revision&&returned.draft?.payload_sha256===seeded.body.draft.payload_sha256);
     stage='d4b-'+kind+'-restore-match';
     const readiness=()=>panel.evaluate(el=>({
       ready:el.getAttribute('data-validation-ready')==='true',
       exact:el.getAttribute('data-draft-match')==='true',
       hashReady:el.getAttribute('data-draft-hash-ready')==='true',
       revisionReady:el.getAttribute('data-draft-revision-ready')==='true',
       busy:el.getAttribute('data-draft-busy')==='true',
       problem:el.getAttribute('data-draft-problem')==='true',
       restoreOpen:el.getAttribute('data-draft-restore-open')==='true',
       differentFields:el.getAttribute('data-draft-different-fields')||''
     }));
     await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-controls-v15"]')?.getAttribute('data-draft-busy')==='false',kind,{timeout:15000});
     let diagnostic;
     try {
       await validation.waitFor({timeout:10000});
       diagnostic=await readiness();
     }catch{
       diagnostic=await readiness();
       fs.writeFileSync(path.join(evidence,'d4b-'+kind+'-restore-diagnostic.json'),JSON.stringify(diagnostic));
       await page.screenshot({path:path.join(evidence,'d4b-'+kind+'-restore-red.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
       check(kind+' restored exact revision ready for validation',false,diagnostic);
     }
     check(kind+' restored exact revision ready for validation',diagnostic.ready&&diagnostic.exact&&diagnostic.hashReady&&diagnostic.revisionReady&&!diagnostic.problem,diagnostic);
   };
   await restore();
   if(kind==='devis'||kind==='honoraires'){
     // Inspect actual DOM images and their network response. Never record tokens,
     // query strings, arbitrary URLs or patient-derived image text.
     const diagnostics=await page.evaluate(async()=>{
       const rows=[];
       for(const image of Array.from(document.images)){
         if(!image.complete){try{await Promise.race([image.decode(),new Promise(r=>setTimeout(r,1500))]);}catch{}}
         if(image.naturalWidth>0||!image.complete)continue;
         const source=image.currentSrc||image.getAttribute('src')||'';
         let origin='none',pathname=null,status=null,mime=null;
         try{
           const u=new URL(source,location.href);
           origin=u.origin===location.origin?'vite':u.origin==='http://127.0.0.1:8008'?'api':u.protocol==='data:'?'data':u.protocol==='blob:'?'blob':'external';
           if(['vite','api'].includes(origin)&&!u.search&&!u.hash&&/^\/[a-zA-Z0-9_./-]+\.(png|svg|jpg|jpeg|webp|gif)$/i.test(u.pathname)){
             pathname=u.pathname;
             try{const response=await fetch(u.href,{credentials:'include',cache:'no-store',redirect:'error'});status=response.status;mime=response.headers.get('content-type')?.split(';')[0]||null;}catch{}
           }
         }catch{}
         const r=image.getBoundingClientRect();
         rows.push({origin,pathname,status,mime,visible:r.width>0&&r.height>0,width:Math.round(r.width),height:Math.round(r.height)});
       }
       return rows;
     });
     uxImageDiagnostics.push({kind,diagnostics});
     fs.writeFileSync(path.join(evidence,'j6b-odontogram-image-diagnostics.json'),JSON.stringify(uxImageDiagnostics,null,2));
     console.log('J6B_IMAGE_DIAGNOSTIC '+JSON.stringify({kind,diagnostics}));
   }
   stage='d4b-'+kind+'-preview';
   const generate=validation.getByRole('button',{name:'Vérifier le PDF enregistré',exact:true});
   const confirmation=validation.getByRole('button',{name:'Confirmer la validation',exact:true});
   const review=validation.getByRole('checkbox',{name:'J’ai relu le PDF exact et je confirme son contenu pour ce patient.'});
   // First PNG reference retains the original revocation oracle; the reader
   // itself owns every page and never exposes a native PDF viewer.
   const iframe=validation.locator('[data-review-page="1"]');
   const rasterReader=validation.locator('[data-dc-preview-review]');
   const exactSource=async proof=>page.evaluate(async({api,url})=>{
     const r=await fetch(api+'/api/'+url,{credentials:'include',cache:'no-store'});
     if(r.status!==200)throw Error('Exact source unavailable');
     const b=await r.arrayBuffer();
     return Array.from(new Uint8Array(b));
   },{api,url:proof.pdf_url});
   const imageProof=async()=>rasterReader.evaluate(async el=>{
     const images=Array.from(el.querySelectorAll('img[data-review-page]'));
     const pages=[];
     for(const image of images){
       const url=image.getAttribute('src');
       if(!url?.startsWith('blob:'))throw Error('Unexpected image URL');
       const r=await fetch(url),b=await r.arrayBuffer();
       const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),x=>x.toString(16).padStart(2,'0')).join('');
       pages.push({hash,declared:image.getAttribute('data-page-sha256'),mime:r.headers.get('content-type'),ready:image.complete&&image.naturalWidth>0&&image.naturalHeight>0,page:Number(image.getAttribute('data-review-page'))});
     }
     return {sourceHash:el.getAttribute('data-pdf-source-sha256'),sourceSize:Number(el.getAttribute('data-pdf-source-size')),pages,native:el.querySelectorAll('iframe,object,embed,a[download]').length};
   });
   const generateProof=async()=>{
     stage='d4b-'+kind+'-author';
     const selector=page.locator('#document-studio-author');
     const actor=await page.evaluate(()=>Number(JSON.parse(localStorage.getItem('auth-storage')||'null')?.state?.user?.id));
     const directory=await callValidation('/api/patients/_clinic/practitioners');
     const assignment=await callValidation('/api/patients/'+patient.id+'/practitioner');
     const selfListed=directory.status===200&&Array.isArray(directory.body)&&directory.body.some(x=>Number(x.id)===actor);
     check(kind+' current practitioner authorized by real directory',Number.isSafeInteger(actor)&&actor>0&&selfListed&&assignment.status===200,{directoryStatus:directory.status,assignmentStatus:assignment.status,selfListed});
     await selector.waitFor({state:'visible'});
     await page.waitForFunction(id=>{const el=document.querySelector('#document-studio-author');return !!el&&!el.disabled&&Array.from(el.options).some(o=>Number(o.value)===id)},actor,{timeout:10000});
     // Select the authenticated practitioner through the real control, never by mutating state.
     await selector.selectOption(String(actor));
     const eligibility=await validation.evaluate(el=>({disabled:el.querySelector('button')?.disabled===true,status:el.querySelector('[role="status"]')?.textContent?.includes('réservée')?'denied':'other'}));
     check(kind+' explicit current author selected',Number(await selector.inputValue())===actor);
     await page.waitForFunction(k=>{const el=document.querySelector('[data-testid="'+k+'-validation-v15"] button');return !!el&&!el.disabled},kind,{timeout:10000}).catch(async()=>{
       const diagnostic=await validation.evaluate(el=>({disabled:el.querySelector('button')?.disabled===true,denied:el.textContent?.includes('réservée au praticien connecté')===true}));
       fs.writeFileSync(path.join(evidence,'d4b-'+kind+'-author-diagnostic.json'),JSON.stringify({selfListed,...diagnostic}));
       await page.screenshot({path:path.join(evidence,'d4b-'+kind+'-author-red.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
       check(kind+' author gate enabled',false,diagnostic);
     });
     check(kind+' author gate enabled',await generate.isEnabled(),eligibility);
     stage='d4b-'+kind+'-preview-click';
     await generate.click({trial:true,timeout:5000});
     const browserOnline=await page.evaluate(()=>navigator.onLine);
     const localHealth=await page.evaluate(async api=>{try{return (await fetch(api+'/health',{cache:'no-store',signal:AbortSignal.timeout(3000)})).status}catch{return 0}},api);
     check(kind+' local backend reachable independent of network indicator',localHealth===200,{browserOnline,localHealth});
     let sent=false,failed=false,anyStatus=null;
     const match=r=>new URL(r.url()).pathname===vpath+'/preview'&&r.method()==='POST';
     const onRequest=r=>{if(match(r))sent=true};
     const onFailed=r=>{if(match(r))failed=true};
     const onResponse=r=>{if(match(r.request()))anyStatus=r.status()};
     page.on('request',onRequest);page.on('requestfailed',onFailed);page.on('response',onResponse);
     const pending=page.waitForResponse(r=>match(r.request()),{timeout:35000});
     await generate.click({timeout:5000});
     stage='d4b-'+kind+'-preview-response';
     let res;
     try{res=await pending}catch{
       const diagnostic=await validation.evaluate(el=>({busy:el.getAttribute('data-validation-busy')==='true',eligible:el.getAttribute('data-validation-eligible')==='true',error:el.getAttribute('data-validation-error')==='true',online:navigator.onLine}));
       check(kind+' preview request completed',false,{sent,failed,anyStatus,browserOnline,localHealth,...diagnostic});
     }finally{page.off('request',onRequest);page.off('requestfailed',onFailed);page.off('response',onResponse);}
     check(kind+' actual preview request sent',sent);check(kind+' real preview response',res.status()===200);
     const proof=await res.json();
     const payload=res.request().postDataJSON();
     check(kind+' exact preview revision and draft hash',payload.expected_revision===proof.revision&&proof.revision===seeded.body.draft.revision&&proof.draft_sha256===seeded.body.draft.payload_sha256&&proof.issuance_authorized===false);
     stage='d4b-'+kind+'-pdf-bytes';
     try{await iframe.waitFor({timeout:20000});}catch{
       const diagnostic=await validation.evaluate(el=>({incoherent:el.textContent?.includes('Preuve serveur incohérente')===true,pdfUnavailable:el.textContent?.includes('PDF indisponible')===true,hashMismatch:el.textContent?.includes('Octets du PDF')===true,verifyFailed:el.textContent?.includes('Impossible de vérifier')===true}));
       fs.writeFileSync(path.join(evidence,'d4b-'+kind+'-pdf-diagnostic.json'),JSON.stringify(diagnostic));
       check(kind+' verified PDF visible',false,diagnostic);
     }
     const actual=await imageProof();
     const source=Buffer.from(await exactSource(proof));
     const sourceHash=(await import('node:crypto')).createHash('sha256').update(source).digest('hex');
     check(kind+' exact PDF bytes and read-only raster viewer',sourceHash===proof.preview_sha256&&source.length===proof.preview_size&&actual.sourceHash===sourceHash&&actual.sourceSize===source.length&&actual.pages.length>=1&&actual.pages.every((p,i)=>p.hash===p.declared&&p.mime==='image/png'&&p.ready&&p.page===i+1)&&actual.native===0);
     check(kind+' explicit review required',await confirmation.isDisabled());
     return proof;
   };
   let proof=await generateProof();
   if(!b01&&!b02b1&&!b02b2&&!b03diag&&kind==='libre'){
     if(b02a)proofs.push({kind,id:proof.proof_id,revision:proof.revision,hash:proof.preview_sha256,patientId:patient.id,stale:true,reason:'edit-revert'});
     // Editor change must destroy the old blob and never re-enable it on reverting.
     const input=page.locator('#document-studio-date');
     await input.fill('2026-11-28');
     await validation.waitFor({state:'detached'});
     check('libre edit destroys preview and confirmation',await iframe.count()===0);
     await input.fill(date);
     await validation.waitFor({timeout:10000});
     check('libre revert cannot revive old proof',await iframe.count()===0&&await confirmation.count()===0);
     proof=await generateProof();
   }
   if(b02a){
     const remember=(p,reason)=>proofs.push({kind,id:p.proof_id,revision:p.revision,hash:p.preview_sha256,patientId:patient.id,stale:true,reason});
     const awaitGone=async(label,url)=>{
       await iframe.waitFor({state:'detached',timeout:10000});
       const revoked=await page.evaluate(async u=>{try{await fetch(u);return false}catch{return true}},url);
       check(label,revoked&&await confirmation.count()===0);
     };
     const payload=p=>({proof_id:p.proof_id,expected_revision:p.revision,preview_sha256:p.preview_sha256,confirm:true});
     // Explicit author removal must destroy the old verified blob, even if the author is reselected.
     stage='b02a-author-invalidation';
     let oldUrl=await iframe.getAttribute('src');
     remember(proof,'author');
     const selector=page.locator('#document-studio-author');
     const selected=await selector.inputValue();
     await selector.selectOption('');
     await awaitGone('author deselection revokes exact PDF and confirmation',oldUrl);
     check('no preview without current author',await generate.isDisabled());
     await selector.selectOption(selected);
     check('author reselect cannot revive old proof',await iframe.count()===0&&await confirmation.count()===0);
     proof=await generateProof();
     // Closing the viewer discards the reviewed proof.
     stage='b02a-close';
     oldUrl=await iframe.getAttribute('src');remember(proof,'close');
     await validation.getByRole('button',{name:'Fermer le PDF',exact:true}).click();
     await awaitGone('close revokes blob and confirmation',oldUrl);
     check('closed review removes inline queue slot',await page.locator('[data-offline-queue-review-slot]').count()===0&&await page.locator('[data-offline-queue-inline]').count()===0);
     if(await page.locator('[data-offline-queue-viewer]').isVisible())check('closed review restores floating status',await page.locator('[data-offline-queue-viewer]').evaluate(el=>getComputedStyle(el).position==='fixed'));
     proof=await generateProof();
     // Clock advancement only in the browser: tests local expiry, not server time.
     stage='b02a-expiry';
     oldUrl=await iframe.getAttribute('src');remember(proof,'browser-expiry');
     await validation.getByRole('button',{name:'Agrandir le PDF',exact:true}).click();
     await page.waitForFunction(()=>document.fullscreenElement?.hasAttribute('data-pdf-review-reader'));
     const realNow=Date.now();
     await page.clock.setFixedTime(new Date((proof.expires_at+1)*1000));
     try{await awaitGone('browser deadline expires proof and revokes blob',oldUrl);
       await page.waitForFunction(()=>document.fullscreenElement===null);
       check('expiry exits full-screen reader',await page.locator('[data-pdf-review-reader]').count()===0);}
     finally{await page.clock.setFixedTime(new Date(realNow));}
     proof=await generateProof();
     // True same-document SPA type change, using the real discard confirmation.
     stage='b02a-type';
     oldUrl=await iframe.getAttribute('src');remember(proof,'type');
     const origin=await page.evaluate(()=>performance.timeOrigin);
     const tabs=page.locator('[data-tour="document-tabs"]');
     await tabs.locator('[data-tour="tab-devis"]').click();
     const discard=page.getByRole('dialog',{name:'Document en cours'});
     await discard.getByRole('button',{name:'Continuer',exact:true}).click();
     await tabs.locator('[data-tour="tab-devis"][aria-pressed="true"]').waitFor();
     await awaitGone('SPA type switch revokes Libre PDF',oldUrl);
     check('type change stays in same document runtime',await page.evaluate(()=>performance.timeOrigin)===origin);
     await tabs.locator('[data-tour="tab-libre"]').click();
     await panel.waitFor();
     await page.waitForFunction(()=>document.querySelector('[data-testid="libre-draft-status"]')?.textContent?.includes('Un brouillon existe'));
     check('type return requires explicit restore',await validation.count()===0);
     const legacy=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await restore();
     proof=await generateProof();
     // Patient navigation through real routes; no claim of SPA patient-path coverage here.
     stage='b02a-patient';
     const other=await callValidation('/api/patients/','POST',{nom:'CI-SYNTHETIC',prenom:'ValidationOther',date_naissance:'2001-04-06',sexe:'M',telephone:'0600000096'});
     check('separate synthetic patient created',other.status===200&&other.body.id!==patient.id);
     remember(proof,'patient');
     await page.goto(web+'/patients/'+other.body.id+'?tab=admin&documentTab=libre');
     await panel.waitFor();
     await page.waitForFunction(()=>document.querySelector('[data-testid="libre-draft-status"]')?.textContent?.includes('Aucun brouillon enregistré'));
     check('different patient cannot access previous validation panel',await validation.count()===0&&await iframe.count()===0);
     // Seed second patient so cross-patient proof reaches the actual authority lookup.
     const otherDraft=await callValidation('/api/documents/drafts-v15/'+other.body.id+'/libre','PUT',{expected_revision:0,payload:{data:value}});
     check('second patient independent saved revision',otherDraft.status===200);
     const cross=await callValidation('/api/documents/validation-v15/'+other.body.id+'/libre/confirm','POST',payload(proof));
     check('cross-patient proof rejected by server',cross.status===404);
     await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab=libre');
     await panel.waitFor();
     await page.waitForFunction(()=>document.querySelector('[data-testid="libre-draft-status"]')?.textContent?.includes('Un brouillon existe'));
     check('return to patient never revives previous proof',await validation.count()===0);
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await restore();
     proof=await generateProof();
     // Negative confirmation requests use the actual server and must not mutate proof.
     stage='b02a-negative-confirm';
     const noConsent=await callValidation(vpath+'/confirm','POST',{...payload(proof),confirm:false});
     check('server refuses absent explicit consent',noConsent.status===422);
     const wrongHash=await callValidation(vpath+'/confirm','POST',{...payload(proof),preview_sha256:'0'.repeat(64)});
     check('server refuses wrong PDF digest',wrongHash.status===409);
   }
   if(b02b1){
     const root=fs.realpathSync(process.env.DC_LAB_ROOT),runner=fs.realpathSync(process.env.RUNNER_TEMP);
     assert(root.startsWith(runner+path.sep));
     const signal=async(name,value)=>{
       const request=path.join(root,'b02b1-'+name+'-request'),ready=path.join(root,'b02b1-'+name+'-ready');
       assert(!fs.existsSync(request)&&!fs.existsSync(ready));
       fs.writeFileSync(request+'.tmp',value,{flag:'wx',mode:0o600});fs.renameSync(request+'.tmp',request);
       const deadline=Date.now()+90000;
       while(!fs.existsSync(ready)&&Date.now()<deadline)await sleep(200);
       assert.equal(fs.readFileSync(ready,'utf8'),'READY');
     };
     const remember=(p,reason)=>proofs.push({kind,id:p.proof_id,revision:p.revision,hash:p.preview_sha256,patientId:patient.id,stale:true,reason});
     const gone=async(label,url)=>{
       await iframe.waitFor({state:'detached',timeout:15000});
       check(label,await confirmation.count()===0&&await validation.getByText('Version validée par le serveur. Document non émis.').count()===0&&await page.evaluate(async u=>{try{await fetch(u);return false}catch{return true}},url));
     };
     stage='b02b1-server-expiry';
     let oldUrl=await iframe.getAttribute('src');
     remember(proof,'server-expiry');
     // Explicit isolated DB fixture: move only this unconfirmed proof's deadline into the past.
     // Real HTTP confirmation must reject it; browser still has the original expiry.
     await signal('expire',proof.proof_id);
     await review.check({timeout:15000});
     let pending=page.waitForResponse(r=>new URL(r.url()).pathname===vpath+'/confirm'&&r.request().method()==='POST',{timeout:20000});
     await confirmation.click();
     check('expired server proof rejected HTTP409',(await pending).status()===409);
     await gone('server expiry removes exact PDF and success',oldUrl);
     proof=await generateProof();
     stage='b02b1-backend-stop';
     oldUrl=await iframe.getAttribute('src');remember(proof,'backend-stop');
     await review.check({timeout:15000});
     await signal('stop','READY');
     const health=await page.evaluate(async api=>{try{return (await fetch(api+'/health',{cache:'no-store',signal:AbortSignal.timeout(3000)})).status}catch{return 0}},api);
     check('actual local backend unreachable after process stop',health===0);
     // The actual workstation gate revalidates every 5s and may unmount the
     // editor before a confirm request is sent. Both paths must fail closed.
     let sent=false,failed=false,responseStatus=null;
     const match=r=>new URL(r.url()).pathname===vpath+'/confirm'&&r.method()==='POST';
     const onRequest=r=>{if(match(r))sent=true};
     const onFailed=r=>{if(match(r))failed=true};
     const onResponse=r=>{if(match(r.request()))responseStatus=r.status()};
     const atRecovery=()=>{const u=new URL(page.url());return u.pathname==='/hub'&&u.searchParams.get('mode-check')==='failed'};
     page.on('request',onRequest);page.on('requestfailed',onFailed);page.on('response',onResponse);
     try{
       if(await confirmation.isVisible()){
         try{await confirmation.click({timeout:3000});}
         catch(e){if(!atRecovery()&&await confirmation.isVisible())throw e;}
       }
       await page.waitForFunction(k=>{
         const u=new URL(location.href);
         const p=document.querySelector('[data-testid="'+k+'-validation-v15"]');
         return (u.pathname==='/hub'&&u.searchParams.get('mode-check')==='failed')||
           (p?.getAttribute('data-validation-error')==='true'&&!p.querySelector('[data-dc-preview-review]'));
       },kind,{timeout:35000});
       const recovery=atRecovery();
       check('backend outage blocks confirm via actual gate or failed request',responseStatus===null&&(recovery||(sent&&failed)),{sent,failed,responseStatus,recovery});
       await gone('network failure removes proof without confirmation',oldUrl);
       // Require the workstation fail-closed recovery route, even if a failed
       // request already cleared the proof before the periodic authority check.
       await page.waitForURL(u=>u.pathname==='/hub'&&u.searchParams.get('mode-check')==='failed',{timeout:20000});
       check('workstation gate redirects to recovery hub without document',await validation.count()===0&&await panel.count()===0);
     }finally{page.off('request',onRequest);page.off('requestfailed',onFailed);page.off('response',onResponse);}
     stage='b02b1-backend-restart';
     await signal('restart','READY');
     const back=await page.evaluate(async api=>{try{return (await fetch(api+'/health',{cache:'no-store',signal:AbortSignal.timeout(3000)})).status}catch{return 0}},api);
     check('local backend reachable after actual restart',back===200);
     check('backend restart cannot revive previous PDF',await iframe.count()===0&&await confirmation.count()===0);
     const persisted=await callValidation(endpoint);
     check('restart preserves exact saved draft revision and hash',persisted.status===200&&persisted.body.draft.revision===seeded.body.draft.revision&&persisted.body.draft.payload_sha256===seeded.body.draft.payload_sha256);
     await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab='+kind);
     await panel.waitFor({timeout:60000});
     await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind);
     check('return after backend restart requires explicit restore',await validation.count()===0&&await iframe.count()===0);
     const legacy=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await restore();
     proof=await generateProof();
     check('fresh proof after backend restart',!proofs.some(p=>p.id===proof.proof_id));
   }
   if(b02b2){
     stage='b02b2-independent-session';
     // The Node bootstrap login and the real browser login are distinct real access sessions of the same dentist.
     const otherHeaders={...headers,Cookie:cookie.split(';')[0],'Content-Type':'application/json'};
     const otherIdentity=await fetch(api+'/api/auth/me',{headers:otherHeaders});
     const browserIdentity=await callValidation('/api/auth/me');
     check('independent authenticated session has exact same actor',otherIdentity.status===200&&browserIdentity.status===200&&(await otherIdentity.json()).id===browserIdentity.body.id);
     const body=p=>({proof_id:p.proof_id,expected_revision:p.revision,preview_sha256:p.preview_sha256,confirm:true});
     const cross=await fetch(api+vpath+'/confirm',{method:'POST',headers:otherHeaders,body:JSON.stringify(body(proof)),signal:AbortSignal.timeout(15000)});
     check('same actor different access session cannot confirm previous PDF',cross.status===409);
     // A real same-document patient switch must revoke the old PDF, without pretending
     // that a full page navigation exercises the SPA boundary.
     stage='b02b2-spa-patient';
     const other=await callValidation('/api/patients/','POST',{nom:'CI-SYNTHETIC',prenom:'ValidationSPA',date_naissance:'2001-04-06',sexe:'M',telephone:'0600000096'});
     check('SPA second synthetic patient created',other.status===200&&other.body.id!==patient.id);
     const otherEndpoint='/api/documents/drafts-v15/'+other.body.id+'/'+kind;
     const otherDraft=await callValidation(otherEndpoint,'PUT',{expected_revision:0,payload:{data:{...value,title:'CI SYNTHETIC OTHER PATIENT'}}});
     check('SPA second patient independent draft',otherDraft.status===200);
     const spaOrigin=await page.evaluate(()=>performance.timeOrigin);
     const spaUrl=await iframe.getAttribute('src');
     const spaProof=proof;
     proofs.push({kind,id:spaProof.proof_id,revision:spaProof.revision,hash:spaProof.preview_sha256,patientId:patient.id,stale:true,reason:'patient-spa'});
     const selectPatient=async(target)=>{
       await page.getByRole('button',{name:'Retourner à la liste des patients'}).click();
       await page.waitForFunction(()=>location.pathname==='/patients'||!![...document.querySelectorAll('[role="alertdialog"]')].find(e=>e.textContent.includes('Quitter sans sauvegarder')&&e.getClientRects().length),null,{timeout:15000});
       if(new URL(page.url()).pathname!=='/patients'){
         await page.getByRole('alertdialog',{name:'Brouillon non enregistré'}).getByRole('button',{name:'Quitter sans sauvegarder'}).click();
       }
       await page.waitForURL(web+'/patients',{timeout:15000});
       await page.getByPlaceholder('Rechercher par nom, prénom ou dossier...').fill(target.prenom);
       const entry=page.getByText(target.nom.toUpperCase()+' '+target.prenom,{exact:true}).filter({visible:true});
       await entry.first().waitFor({timeout:30000});
       assert.equal(await entry.count(),1);
       await entry.click({timeout:15000});
       await page.waitForURL(web+'/patients/'+target.id,{timeout:15000});
       await page.locator('[data-tour="patient-tabs"]').getByRole('button',{name:'Document',exact:true}).click({timeout:15000});
       await page.waitForURL(u=>u.pathname==='/patients/'+target.id&&u.searchParams.get('tab')==='admin',{timeout:15000});
       const tabs=page.locator('[data-tour="document-tabs"]');
       const tab=tabs.locator('[data-tour="tab-'+kind+'"]');
       await tab.waitFor({timeout:15000});
       if(await tab.getAttribute('aria-pressed')!=='true')await tab.click({timeout:15000});
       await panel.waitFor({timeout:30000});
       await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind,{timeout:15000});
     };
     await selectPatient(other.body);
     check('SPA patient switch preserves document runtime',await page.evaluate(()=>performance.timeOrigin)===spaOrigin);
     check('SPA patient switch revokes previous PDF and review',await validation.count()===0&&await iframe.count()===0&&await page.evaluate(async u=>{try{await fetch(u);return false}catch{return true}},spaUrl));
     const crossPatient=await callValidation('/api/documents/validation-v15/'+other.body.id+'/'+kind+'/confirm','POST',body(spaProof));
     check('SPA cross-patient confirmation denied',crossPatient.status===404);
     // Close the actual legacy overlay before leaving the second patient.
     const legacyOther=page.locator('[data-ordonnance-desktop-preview="inline"]');
     if(await legacyOther.isVisible())await legacyOther.getByRole('button',{name:'Fermer',exact:true}).click();
     await selectPatient(patient);
     check('SPA return requires fresh explicit restore',await page.evaluate(()=>performance.timeOrigin)===spaOrigin&&await validation.count()===0&&await iframe.count()===0);
     const legacyReturn=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacyReturn.waitFor({state:'visible',timeout:30000});
     await legacyReturn.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacyReturn.waitFor({state:'hidden'});
     const unchangedA=await callValidation(endpoint),unchangedB=await callValidation(otherEndpoint);
     check('SPA separate persisted revisions unchanged',unchangedA.body.draft?.payload_sha256===seeded.body.draft.payload_sha256&&unchangedA.body.draft?.revision===seeded.body.draft.revision&&unchangedB.body.draft?.payload_sha256===otherDraft.body.draft.payload_sha256&&unchangedB.body.draft?.revision===otherDraft.body.draft.revision);
     await restore();
     proof=await generateProof();
     check('SPA return creates a distinct proof',proof.proof_id!==spaProof.proof_id);
     // Separate real session: issue simultaneous confirmation and logout requests.
     // Either serialization is permitted, but no confirmation after acknowledged logout.
     stage='b02b2-concurrent-revocation';
     const rp=await fetch(api+vpath+'/preview',{method:'POST',headers:otherHeaders,body:JSON.stringify({expected_revision:proof.revision,author_practitioner_id:browserIdentity.body.id}),signal:AbortSignal.timeout(35000)});
     check('race independent real preview',rp.status===200);
     const raceProof=await rp.json();
     check('race proof distinct and bound to exact draft',raceProof.proof_id!==proof.proof_id&&raceProof.revision===proof.revision&&raceProof.draft_sha256===proof.draft_sha256&&raceProof.issuance_authorized===false);
     const raceConfirm=fetch(api+vpath+'/confirm',{method:'POST',headers:otherHeaders,body:JSON.stringify(body(raceProof)),signal:AbortSignal.timeout(20000)});
     const raceLogout=fetch(api+'/api/auth/logout',{method:'POST',headers:otherHeaders,body:JSON.stringify({refresh_token:auth.refresh_token}),signal:AbortSignal.timeout(20000)});
     const [rc,rl]=await Promise.all([raceConfirm,raceLogout]);
     check('concurrent logout acknowledged',rl.status===204);
     check('concurrent confirmation serializable outcome',[200,401].includes(rc.status),{confirmStatus:rc.status,logoutStatus:rl.status});
     if(rc.status===200){const result=await rc.json();check('race success exact proof and no issuance',result.proof_id===raceProof.proof_id&&result.confirmed_at>0&&result.issuance_authorized===false);}
     proofs.push({kind,id:raceProof.proof_id,revision:raceProof.revision,hash:raceProof.preview_sha256,patientId:patient.id,stale:rc.status!==200,reason:'race'});
     fs.writeFileSync(path.join(evidence,'j3-b02b2-race.json'),JSON.stringify({confirmStatus:rc.status,logoutStatus:rl.status,proofId:raceProof.proof_id}));
     const afterRace=await fetch(api+vpath+'/confirm',{method:'POST',headers:otherHeaders,body:JSON.stringify(body(raceProof)),signal:AbortSignal.timeout(15000)});
     check('confirmation after acknowledged concurrent logout denied',afterRace.status===401);
     const raceRefresh=await fetch(api+'/api/auth/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:auth.refresh_token}),signal:AbortSignal.timeout(15000)});
     check('concurrent logout refresh replay denied',raceRefresh.status===401);
     const oldProof=proof;
     proofs.push({kind,id:oldProof.proof_id,revision:oldProof.revision,hash:oldProof.preview_sha256,patientId:patient.id,stale:true,reason:'session'});
     const oldUrl=await iframe.getAttribute('src');
     stage='b02b2-logout';
     // Real auth service logout via real endpoint: preserve only synthetic in-memory credentials to test revocation.
     const revokedToken=await page.evaluate(()=>localStorage.getItem('token'));
     assert(typeof revokedToken==='string'&&revokedToken.length>0);
     const refreshCookie=(await context.cookies(api)).find(c=>c.name==='refresh_token'&&c.httpOnly);
     assert(refreshCookie?.value,'real browser refresh cookie must exist before logout');
     await page.getByTitle('Déconnexion',{exact:true}).click();
     const logout=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/logout'&&r.request().method()==='POST',{timeout:20000});
     await page.getByRole('button',{name:'Confirmer',exact:true}).click();
     check('real session logout acknowledged',(await logout).status()===204);
     await page.waitForURL(u=>u.pathname==='/login',{timeout:30000});
     const revoked=await fetch(api+vpath+'/confirm',{method:'POST',headers:{...otherHeaders,Authorization:'Bearer '+revokedToken},body:JSON.stringify(body(oldProof)),signal:AbortSignal.timeout(15000)});
     check('revoked access token cannot confirm proof',revoked.status===401);
     const refreshReplay=await fetch(api+'/api/auth/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:refreshCookie.value}),signal:AbortSignal.timeout(15000)});
     check('real browser logout refresh replay denied',refreshReplay.status===401);
     // Return to authentication through actual browser navigation, never inject a successful session.
     check('session exit removes review and previous PDF',await validation.count()===0&&await iframe.count()===0&&await page.evaluate(async u=>{try{await fetch(u);return false}catch{return true}},oldUrl));
     await page.locator('input[type=email]').fill('ci-owner@example.com');
     await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
     const logged=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:45000});
     await page.locator('button[type=submit]').first().click();
     check('real same actor login creates new session',(await logged).status()===200);
     await page.waitForFunction(t=>{const x=localStorage.getItem('token');return !!x&&x!==t},revokedToken,{timeout:45000});
     const replay=await callValidation(vpath+'/confirm','POST',body(oldProof));
     check('same actor relogin cannot confirm previous session proof',replay.status===409);
     await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab='+kind);
     await panel.waitFor({timeout:60000});
     await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind);
     check('new session requires explicit draft restore',await validation.count()===0);
     const legacy=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await restore();
     proof=await generateProof();
     check('new session creates distinct proof',proof.proof_id!==oldProof.proof_id);
   }
   if(visual){
     stage='b03-independent-pdf-'+kind;
     const exact=Buffer.from(await exactSource(proof));
     const renderer=execFileSync(process.env.DC_PYTHON,['-c','import sys,fitz,hashlib,json; b=sys.stdin.buffer.read(); d=fitz.open(stream=b,filetype="pdf"); assert 0<len(d)<=20; pages=[p.get_pixmap(matrix=fitz.Matrix(min(2.0,2048/max(p.rect.width,p.rect.height)),min(2.0,2048/max(p.rect.width,p.rect.height))),colorspace=fitz.csRGB,alpha=False).tobytes("png") for p in d]; open(sys.argv[1],"wb").write(pages[0]); print(json.dumps({"sha256":hashlib.sha256(b).hexdigest(),"pages":len(d),"textPresent":bool(d[0].get_text().strip()),"pageHashes":[hashlib.sha256(p).hexdigest() for p in pages]}))',path.join(evidence,'b03-independent-render-'+kind+'.png')],{input:exact,timeout:15000});
     const raster=JSON.parse(renderer.toString());
     const display=await imageProof();
     check('independent local PDF raster from exact bytes',raster.sha256===proof.preview_sha256&&raster.pages>0&&raster.textPresent&&JSON.stringify(raster.pageHashes)===JSON.stringify(display.pages.map(p=>p.hash)),raster);
     // Browser print guard is an in-app control, not an OS or screenshot guarantee.
     const blocked=await page.evaluate(()=>!window.dispatchEvent(new KeyboardEvent('keydown',{key:'p',ctrlKey:true,bubbles:true,cancelable:true})));
     check(kind+' preview keyboard print shortcut blocked',blocked);
     await page.emulateMedia({media:'print'});
     try{check(kind+' preview excluded from browser print media',await rasterReader.evaluate(el=>getComputedStyle(el).visibility==='hidden'));}
     finally{await page.emulateMedia({media:'screen'});}
     const otherSession=await fetch(api+vpath+'/review/'+proof.proof_id,{headers:{...headers,Cookie:cookie.split(';')[0]},signal:AbortSignal.timeout(15000)});
     check(kind+' review cannot be reused by another access session',[401,403,409].includes(otherSession.status),{status:otherSession.status});
     fs.writeFileSync(path.join(evidence,'b03-independent-render-'+kind+'.json'),JSON.stringify(raster));
   }
   for(const width of (visual?[1440,1280,768,430,390]:[])){
     await page.setViewportSize({width,height:900});
     await page.evaluate(()=>document.fonts.ready);
     const inlineQueue=validation.locator('[data-offline-queue-review-slot] [data-offline-queue-viewer]');
     if(await page.locator('[data-offline-queue-viewer]').isVisible()){
       await inlineQueue.waitFor({state:'visible'});
       const inlineState=()=>inlineQueue.evaluate(el=>({inFlow:!['fixed','absolute','sticky'].includes(getComputedStyle(el).position),within:!!el.closest('[data-offline-queue-review-slot]'),count:el.textContent?.match(/\d+ action(?:s)?/)?.[0]??null}));
       const initial=await inlineState();
       check(kind+' single inline queue in review '+width,initial.inFlow&&initial.within&&!!initial.count&&await page.locator('[data-offline-queue-viewer]').count()===1);
       const expand=inlineQueue.getByRole('button',{name:'Afficher le statut hors-ligne'});
       const collapse=inlineQueue.getByRole('button',{name:'Réduire le bandeau hors-ligne'});
       check(kind+' review queue compact by default '+width,await expand.isVisible());
       await expand.click();
       await collapse.waitFor({state:'visible',timeout:10000});
       const expanded=await inlineState();
       check(kind+' expanded queue in flow retains count '+width,expanded.inFlow&&expanded.count===initial.count&&await collapse.isVisible(),{initial,expanded});
       await confirmation.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
       check(kind+' expanded queue does not occlude confirmation '+width,await confirmation.evaluate(el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return !!hit&&(hit===el||el.contains(hit));}));
       await collapse.click();
       check(kind+' collapsed queue retains count '+width,await expand.isVisible()&&(await expand.textContent())?.includes(initial.count));
     }
     await validation.evaluate(el=>el.scrollIntoView({block:'start',inline:'nearest',behavior:'instant'}));
     await page.waitForTimeout(1000);
     await page.screenshot({path:path.join(evidence,'d4b-after-'+kind+'-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
     const box=await validation.evaluate(el=>{const r=el.getBoundingClientRect();return {width:r.width,left:r.left,right:r.right,scroll:el.scrollWidth,client:el.clientWidth}});
     check(kind+' validation panel bounded '+width,box.left>=0&&box.right<=width+1&&box.scroll<=box.client+1,{width,height:900});
     await confirmation.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
     const reachable=await confirmation.evaluate(el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return r.height>=44&&r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth&&!!hit&&(hit===el||el.contains(hit));});
     check(kind+' confirmation reachable '+width,reachable);
     await page.screenshot({path:path.join(evidence,'d4b-review-'+kind+'-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
     if(width===1440||width===390){
       await iframe.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
       await page.waitForTimeout(1000);
       execFileSync(process.env.DC_PYTHON,['-c','from PIL import ImageGrab; import sys; ImageGrab.grab().save(sys.argv[1])',path.join(evidence,'d4b-native-'+kind+'-'+width+'.png')],{timeout:10000});
     }
     if(width===390){
       const original=await iframe.getAttribute('src'),beforeBox=await rasterReader.boundingBox(),originalPages=await imageProof();
       const enlarge=validation.getByRole('button',{name:'Agrandir le PDF',exact:true});
       await enlarge.click();
       await page.waitForFunction(()=>document.fullscreenElement?.hasAttribute('data-pdf-review-reader'));
       const back=validation.getByRole('button',{name:'Revenir '+String.fromCharCode(224)+' la validation',exact:true});
       await back.waitFor({state:'visible'});
       const full=await rasterReader.boundingBox();
       check(kind+' expanded PDF larger and single same blob',full.width>beforeBox.width*1.25&&full.height>beforeBox.height&&await iframe.count()===1&&await iframe.getAttribute('src')===original,{beforeBox,full});
       check(kind+' expanded PDF confirmation disabled',await confirmation.isDisabled()&&!(await review.isChecked()));
       const exactFull=await imageProof();
       check(kind+' expanded reader exact source binding and same page hashes',exactFull.sourceHash===proof.preview_sha256&&exactFull.sourceSize===proof.preview_size&&JSON.stringify(exactFull)===JSON.stringify(originalPages));
       await page.waitForTimeout(800);
       execFileSync(process.env.DC_PYTHON,['-c','from PIL import ImageGrab; import sys; ImageGrab.grab().save(sys.argv[1])',path.join(evidence,'d4b-fullscreen-'+kind+'-390.png')],{timeout:10000});
       await back.click();
       await page.waitForFunction(()=>document.fullscreenElement===null);
       await enlarge.waitFor({state:'visible'});
       check(kind+' expanded reader returns same proof and focus',await iframe.getAttribute('src')===original&&await enlarge.evaluate(el=>document.activeElement===el)&&await confirmation.isDisabled());
     }
   }
   await page.setViewportSize({width:1440,height:900});
   if(visual){
     stage='d4b-'+kind+'-zoom';
     // Real Chrome browser zoom through its desktop accelerator, not CSS or deviceScaleFactor.
     await page.bringToFront();
     const baseline=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
     try{
       execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
       for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus'],{timeout:5000});
       await page.waitForFunction(b=>devicePixelRatio>=b.dpr*1.99&&devicePixelRatio<=b.dpr*2.01,baseline,{timeout:5000});
       const zoom=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
       check(kind+' real browser zoom 200 percent',Math.abs(zoom.dpr/baseline.dpr-2)<.02&&zoom.width<=baseline.width*.55,zoom);
       await confirmation.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
       const zoomHit=()=>confirmation.evaluate(el=>{
         const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
         return {reachable:r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&!!hit&&(hit===el||el.contains(hit)),
           rect:{left:r.left,top:r.top,right:r.right,bottom:r.bottom},viewport:{width:innerWidth,height:innerHeight},
           hitTag:hit?.tagName??null,hitPosition:hit?getComputedStyle(hit).position:null,
           hitFixedAncestor:!!hit&&(()=>{for(let x=hit;x;x=x.parentElement){if(['fixed','sticky'].includes(getComputedStyle(x).position))return true;}return false;})()};
       });
       if(kind==='devis'||kind==='honoraires'){
         const dock=page.locator('[data-lab-accounting-flow="true"]');
         check(kind+' accounting footer in normal scroll flow',await dock.count()===1&&await dock.evaluate(el=>{const pos=getComputedStyle(el).position;return pos!=='fixed'&&pos!=='absolute'&&pos!=='sticky'&&el.scrollWidth<=el.clientWidth+1;})&&await page.locator('[data-accounting-action-dock]').count()===0);
       }
       const first=await zoomHit();
       const offline=page.locator('[data-offline-queue-viewer]');
       if(await offline.isVisible())check(kind+' zoom queue is inline',await offline.evaluate(el=>!!el.closest('[data-offline-queue-review-slot]')&&!['fixed','absolute','sticky'].includes(getComputedStyle(el).position)));
       check(kind+' zoom confirmation reachable without reducing queue',first.reachable,first);
       if(await offline.isVisible()){
         const collapse=offline.getByRole('button',{name:'Réduire le bandeau hors-ligne'});
         const expand=offline.getByRole('button',{name:'Afficher le statut hors-ligne'});
         // Re-open an already collapsed status using the real user control; verify
         // status/count is retained across both transitions, then reduce for review.
         if(await expand.isVisible())await expand.click({timeout:10000});
         await collapse.waitFor({state:'visible',timeout:10000});
         const count=await offline.evaluate(el=>el.textContent?.match(/\d+ action(?:s)?/)?.[0]??null);
         check(kind+' offline expanded status and queue count available',!!count);
         await collapse.click({timeout:10000});
         await page.locator('[data-offline-queue-collapsed]').waitFor({state:'visible'});
         check(kind+' offline status remains available after user collapse',await expand.isVisible()&&(await expand.textContent())?.includes(count));
         await confirmation.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
       }
       let last=await zoomHit();
       // Try bounded ordinary user scrolling, never hide overlays or force a click.
       const offsets=[-70,140,-210,280,-350,420];
       for(const dy of offsets){
         if(last.reachable)break;
         await page.mouse.move(Math.max(8,Math.min(zoom.width-8,(last.rect.left+last.rect.right)/2)),Math.max(8,Math.min(last.viewport.height-8,(last.rect.top+last.rect.bottom)/2)));
         await page.mouse.wheel(0,dy);await page.waitForTimeout(200);
         last=await zoomHit();
       }
       fs.writeFileSync(path.join(evidence,'d4b-zoom200-'+kind+'-diagnostic.json'),JSON.stringify({first,last,routeCounts}));
       await page.screenshot({path:path.join(evidence,'d4b-zoom200-'+kind+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
       check(kind+' zoom confirmation reachable',last.reachable,last);
     }finally{
       execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
       await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,baseline,{timeout:5000});
     }
     stage='d4b-'+kind+'-keyboard';
     await review.focus();
     check(kind+' review checkbox keyboard focus and accessible name',await review.evaluate(el=>document.activeElement===el&&!!el.labels?.length&&Array.from(el.labels).some(l=>l.textContent.includes('J’ai relu le PDF exact'))));
     await page.keyboard.press('Space');
     check(kind+' keyboard review enables confirmation',await review.isChecked()&&await confirmation.isEnabled());
     await page.keyboard.press('Tab');
     check(kind+' keyboard reaches confirmation',await confirmation.evaluate(el=>document.activeElement===el));
     await page.keyboard.press('Shift+Tab');
     check(kind+' keyboard returns to review',await review.evaluate(el=>document.activeElement===el));
     await page.keyboard.press('Space');
     check(kind+' keyboard withdrawal disables confirmation',!await review.isChecked()&&await confirmation.isDisabled());
   }
   await review.check({timeout:15000});
   const pending=page.waitForResponse(r=>new URL(r.url()).pathname===vpath+'/confirm'&&r.request().method()==='POST',{timeout:20000});
   await confirmation.click();
   const res=await pending;const x=await res.json(),payload=res.request().postDataJSON();
   check(kind+' real explicit confirmation',res.status()===200&&payload.confirm===true&&payload.proof_id===proof.proof_id&&payload.expected_revision===proof.revision&&payload.preview_sha256===proof.preview_sha256&&x.issuance_authorized===false&&x.confirmed_at>0);
   await validation.getByText('Version validée par le serveur. Document non émis.',{exact:true}).waitFor();
   check(kind+' confirmed state prevents duplicate click',await confirmation.isDisabled());

   proofs.push({kind,id:proof.proof_id,revision:proof.revision,hash:proof.preview_sha256,patientId:patient.id});
   if(!b01){
     const replay=await callValidation(vpath+'/confirm','POST',payload);
     check(kind+' server replay refused',replay.status===409);
   }
   const archive=await callValidation('/api/documents/?patient_id='+patient.id);
   check(kind+' validation alone adds no archive',archive.status===200&&archive.body.total===issued.length&&archive.body.documents.length===issued.length);
   check(kind+' no validation proof persisted in browser storage',await page.evaluate(id=>![...Object.values(localStorage),...Object.values(sessionStorage)].some(v=>v.includes(id)),proof.proof_id));
   const archiveButton=page.getByRole('button',{name:'Enregistrer',exact:true}),printButton=page.getByRole('button',{name:kind==='libre'||kind==='certificat'?'Préparer impression':'Imprimer',exact:true});
   check(kind+' legacy issuance and printing disabled in LAB',await archiveButton.isDisabled()&&await printButton.isDisabled());
   stage='j6b-issue-'+kind;
   const issuePath='/api/documents/j4-lab/'+patient.id+'/'+kind+'/issue';
   const receiptPath='/api/documents/j4-lab/'+patient.id+'/'+kind+'/receipts';
   const originalPDF=Buffer.from(await exactSource(proof));
   const hash=(await import('node:crypto')).createHash('sha256').update(originalPDF).digest('hex');
   check(kind+' exact source before issue',hash===proof.preview_sha256&&originalPDF.length===proof.preview_size);
   const issuePanel=validation.locator('[data-issue-lab="true"]');
   const issueButton=issuePanel.getByRole('button',{name:'Émettre le document LAB',exact:true});
   await issuePanel.waitFor({state:'visible'});
   check(kind+' separate explicit issue gate',await issueButton.isDisabled());
   const corsHeaders={'Origin':web,'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type,idempotency-key'};
   const preflight=await fetch(api+issuePath,{method:'OPTIONS',headers:corsHeaders});
   const deniedPreflight=await fetch(api+issuePath,{method:'OPTIONS',headers:{...corsHeaders,Origin:'http://127.0.0.1:5199'}});
   const unrelatedPreflight=await fetch(api+'/api/documents/drafts-v15/'+patient.id+'/'+kind,{method:'OPTIONS',headers:corsHeaders});
   check(kind+' CORS confined to exact LAB issue',preflight.status===200&&preflight.headers.get('access-control-allow-origin')===web&&preflight.headers.get('access-control-allow-headers')?.toLowerCase().includes('idempotency-key')&&deniedPreflight.status===400&&unrelatedPreflight.status===400);
   const issueConsent=issuePanel.getByRole('checkbox',{name:'Je confirme l’émission synthétique de ce PDF exact.'});
   await issueConsent.focus();
   check(kind+' issue consent keyboard focus',await issueConsent.evaluate(el=>document.activeElement===el));
   await page.keyboard.press('Space');
   check(kind+' explicit issue enabled',await issueConsent.isChecked()&&await issueButton.isEnabled());
   await page.keyboard.press('Tab');
   check(kind+' issue CTA keyboard focus',await issueButton.evaluate(el=>document.activeElement===el));
   await page.setViewportSize({width:390,height:900});
   await issueButton.scrollIntoViewIfNeeded();
   check(kind+' issue narrow viewport reachable',await issueButton.evaluate(el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return r.height>=44&&r.left>=0&&r.right<=innerWidth&&!!hit&&(hit===el||el.contains(hit));}));
   await page.screenshot({path:path.join(evidence,'j6b-final-issue-'+kind+'-390.png'),animations:'disabled'});
   await page.setViewportSize({width:1440,height:900});
   await issueButton.scrollIntoViewIfNeeded();
   await page.screenshot({path:path.join(evidence,'j6b-final-issue-'+kind+'-1440.png'),animations:'disabled'});
   // Real desktop browser zoom, same accelerator already used for D4 review.
   await page.bringToFront();
   const issueZoomBase=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
   try{
     execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
     for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus'],{timeout:5000});
     await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,issueZoomBase,{timeout:5000});
     const hit=async locator=>{
       await locator.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
       return locator.evaluate(el=>{
         const r=el.getBoundingClientRect(),h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
         return {reachable:r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&!!h&&(h===el||el.contains(h)),
           width:innerWidth,dpr:devicePixelRatio,rect:{left:r.left,right:r.right,top:r.top,bottom:r.bottom}};
       });
     };
     // Consent and CTA remain operable using keyboard; no forced clicks.
     const consentHit=await hit(issueConsent);
     await issueConsent.focus();
     check(kind+' issue 200 percent consent reachable',consentHit.reachable&&await issueConsent.evaluate(el=>document.activeElement===el),consentHit);
     await page.keyboard.press('Space');
     check(kind+' issue 200 percent unchecked blocks CTA',!await issueConsent.isChecked()&&await issueButton.isDisabled());
     await page.keyboard.press('Space');
     await page.keyboard.press('Tab');
     const buttonHit=await hit(issueButton);
     check(kind+' issue 200 percent CTA reachable and focused',buttonHit.reachable&&await issueButton.evaluate(el=>document.activeElement===el)&&await issueButton.isEnabled(),buttonHit);
     await page.screenshot({path:path.join(evidence,'j6b-issue-zoom200-'+kind+'.png'),animations:'disabled'});
   }finally{
     execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
     await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,issueZoomBase,{timeout:5000});
   }
   // No mutation probes may reserve a version before the real explicit click.
   const issueGatePath=issuePath.replace(/\/issue$/,'/issue-state/'+proof.revision);
   const denial=await page.evaluate(async({api,issuePath,issueGatePath,proofId,revision})=>{
     const t=localStorage.getItem('token')||sessionStorage.getItem('token');
     const h={Authorization:'Bearer '+t,'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()};
     const r=await fetch(api+issuePath,{method:'POST',credentials:'include',headers:h,body:JSON.stringify({proof_id:proofId,revision,intent_id:crypto.randomUUID(),confirm:false})});
     const g=await fetch(api+issueGatePath,{credentials:'include',headers:{Authorization:'Bearer '+t},cache:'no-store'});
     return {status:r.status,gate:g.status,reserved:(await g.json()).reserved};
   },{api,issuePath,issueGatePath,proofId:proof.proof_id,revision:proof.revision});
   check(kind+' no consent denial leaves registry unreserved',denial.status===422&&denial.gate===200&&denial.reserved===false);
   // Libre: drop the real server response AFTER commit; no fabricated response.
   let result,body,key;
   const loss=kind==='libre';
   if(loss){
     let handled=0;
     const intercept=async route=>{
       if(route.request().method()!=='POST'){await route.fallback();return;}
       handled++;
       const response=await route.fetch({maxRetries:0});
       result=await response.json();body=route.request().postDataJSON();key=await route.request().headerValue('idempotency-key');
       check('libre server completed before response loss',response.status()===200&&result.outcome==='VERIFIED_COMPLETED_SNAPSHOT');
       await route.abort('failed');
     };
     await page.route(api+issuePath,intercept);
     try{
       await issueButton.click();
       await issuePanel.getByText('Émission non disponible ou déjà réservée. Contrôle manuel des références requis.',{exact:true}).waitFor({timeout:30000});
       await page.waitForTimeout(600);
       check('libre uncertain response no automatic retry',handled===1&&await issueButton.count()===0);
       await page.screenshot({path:path.join(evidence,'j6b-final-uncertain.png'),animations:'disabled'});
     }finally{await page.unroute(api+issuePath,intercept);}
   }else{
     const issueResponse=page.waitForResponse(r=>new URL(r.url()).pathname===issuePath&&r.request().method()==='POST',{timeout:30000});
     await issueButton.click();
     const issuedResponse=await issueResponse;
     result=await issuedResponse.json();body=issuedResponse.request().postDataJSON();key=await issuedResponse.request().headerValue('idempotency-key');
     check(kind+' real shell issue success',issuedResponse.status()===200&&result.outcome==='VERIFIED_COMPLETED_SNAPSHOT');
     await issuePanel.getByText('Archive LAB vérifiée par le serveur.',{exact:true}).waitFor();
   }
   check(kind+' actual issue exact proof and consent',body.proof_id===proof.proof_id&&body.revision===proof.revision&&body.confirm===true&&typeof key==='string'&&key.length>=16);
   check(kind+' no automatic reissue button',await issueButton.count()===0);
   const replay=await page.evaluate(async({api,issuePath,body,key})=>{
     const token=localStorage.getItem('token')||sessionStorage.getItem('token');
     const r=await fetch(api+issuePath,{method:'POST',credentials:'include',cache:'no-store',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Idempotency-Key':key},body:JSON.stringify(body)});
     return {status:r.status,result:await r.json()};
   },{api,issuePath,body,key});
   check(kind+' idempotent same intent and key',replay.status===200&&replay.result.receipt_id===result.receipt_id&&replay.result.outcome===result.outcome);
   const duplicate=await page.evaluate(async({api,issuePath,issueGatePath,body})=>{
     const token=localStorage.getItem('token')||sessionStorage.getItem('token');
     const h={Authorization:'Bearer '+token};
     const r=await fetch(api+issuePath,{method:'POST',credentials:'include',headers:{...h,'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({...body,intent_id:crypto.randomUUID()})});
     const g=await fetch(api+issueGatePath,{credentials:'include',headers:h,cache:'no-store'});
     return {status:r.status,gate:g.status,reserved:(await g.json()).reserved};
   },{api,issuePath,issueGatePath,body});
   check(kind+' second intent refused and registry remains reserved',duplicate.status===409&&duplicate.gate===200&&duplicate.reserved===true);
   const otherSession=await fetch(api+issuePath,{method:'POST',headers:{...headers,Cookie:cookie.split(';')[0],'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({...body,intent_id:crypto.randomUUID()})});
   check(kind+' other session cannot reissue previous confirmation',otherSession.status===409);
   const delivery=validation.locator('[data-delivery-lab="desktop"]');
   const listResponse=page.waitForResponse(r=>new URL(r.url()).pathname===receiptPath&&r.request().method()==='GET');
   await delivery.getByRole('button',{name:'Charger les versions archivées',exact:true}).click();
   const listed=await listResponse;const list=await listed.json();
   check(kind+' exact archived reference',listed.status()===200&&list.receipts.length===1&&list.receipts[0].receipt_id===result.receipt_id&&list.receipts[0].sha256===hash&&list.receipts[0].size===originalPDF.length);
   const dl=page.waitForEvent('download',{timeout:20000});
   await delivery.getByRole('button',{name:'Vérifier et télécharger',exact:true}).click();
   const download=await dl;
   const downloaded=fs.readFileSync(await download.path());
   check(kind+' actual browser download byte-for-byte',downloaded.equals(originalPDF));
   await download.delete();
   // Same real zoom for delivery, no second download and no mutation.
   await page.bringToFront();
   const deliveryZoomBase=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
   try{
     execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
     for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus'],{timeout:5000});
     await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,deliveryZoomBase,{timeout:5000});
     const downloadCTA=delivery.getByRole('button',{name:'Vérifier et télécharger',exact:true});
     await downloadCTA.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
     await downloadCTA.focus();
     check(kind+' delivery 200 percent CTA reachable and focused',await downloadCTA.evaluate(el=>{const r=el.getBoundingClientRect(),h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return document.activeElement===el&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&!!h&&(h===el||el.contains(h));}));
     await page.screenshot({path:path.join(evidence,'j6b-delivery-zoom200-'+kind+'.png'),animations:'disabled'});
   }finally{
     execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'],{timeout:5000});
     await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,deliveryZoomBase,{timeout:5000});
   }
   const after=await callValidation('/api/documents/?patient_id='+patient.id);
   check(kind+' exactly one additional archive',after.status===200&&after.body.total===issued.length+1&&after.body.documents.length===issued.length+1);
   issued.push({kind,receipt:result.receipt_id,proof:proof.proof_id,patientId:patient.id,revision:proof.revision,sha256:hash,size:originalPDF.length});
   fs.writeFileSync(path.join(evidence,'j6b-shell-issued.json'),JSON.stringify(issued,null,2));
   for(const width of [1440,1280,768,390]){
     await page.setViewportSize({width,height:900});
     await delivery.getByRole('button',{name:'Vérifier et télécharger',exact:true}).scrollIntoViewIfNeeded();
     await page.screenshot({path:path.join(evidence,'j6b-delivery-'+kind+'-'+width+'.png'),animations:'disabled',mask:[page.locator('input[type=password]')]});
   }
   await page.setViewportSize({width:1440,height:900});
   if(loss){
     // Real full navigation, restore draft, fresh validation, and registry gate.
     // No state or token injection. Extra confirmation is checked separately below.
     stage='j6b-reload-fence';
     await page.reload();
     await panel.waitFor({timeout:60000});
     const legacy=page.locator('[data-ordonnance-desktop-preview="inline"]');
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind);
     await restore();
     const fresh=await generateProof();
     await review.check();
     const freshConfirm=page.waitForResponse(r=>new URL(r.url()).pathname===vpath+'/confirm'&&r.request().method()==='POST');
     await confirmation.click();
     check('reload creates fresh real confirmation',(await freshConfirm).status()===200&&fresh.proof_id!==proof.proof_id);
     await issuePanel.getByText('Émission non disponible ou déjà réservée. Contrôle manuel des références requis.',{exact:true}).waitFor();
     check('durable registry blocks issue after full reload',await issueButton.count()===0);
     fs.writeFileSync(path.join(evidence,'j6b-reload-proof.json'),JSON.stringify({kind,id:fresh.proof_id,revision:fresh.revision,hash:fresh.preview_sha256,patientId:patient.id}));
     await page.screenshot({path:path.join(evidence,'j6b-final-reload-hold.png'),animations:'disabled'});
     stage='j6b-logout-login';
     const revokedToken=await page.evaluate(()=>localStorage.getItem('token'));
     assert(typeof revokedToken==='string'&&revokedToken.length>0);
     const revokedRefresh=(await context.cookies(api)).find(c=>c.name==='refresh_token'&&c.httpOnly);
     assert(revokedRefresh?.value);
     await page.getByTitle('Déconnexion',{exact:true}).click();
     const logoutEvent=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/logout'&&r.request().method()==='POST',{timeout:20000});
     await page.getByRole('button',{name:'Confirmer',exact:true}).click();
     check('issue shell real logout acknowledged',(await logoutEvent).status()===204);
     await page.waitForURL(u=>u.pathname==='/login',{timeout:30000});
     check('logout removes issue and delivery controls',await issuePanel.count()===0&&await delivery.count()===0);
     const revokedIssue=await fetch(api+issuePath,{method:'POST',headers:{Authorization:'Bearer '+revokedToken,Cookie:cookie.split(';')[0],'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({...body,intent_id:crypto.randomUUID()})});
     check('logout revoked access cannot issue',revokedIssue.status===401);
     const revokedRefreshResponse=await fetch(api+'/api/auth/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:revokedRefresh.value})});
     check('logout revoked refresh denied',revokedRefreshResponse.status===401);
     await page.locator('input[type=email]').fill('ci-owner@example.com');
     await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
     const logged=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:45000});
     await page.locator('button[type=submit]').first().click();
     check('issue shell actual same actor relogin',(await logged).status()===200);
     await page.waitForFunction(t=>{const x=localStorage.getItem('token');return !!x&&x!==t},revokedToken,{timeout:45000});
     const oldIssue=await page.evaluate(async({api,issuePath,body})=>{
       const token=localStorage.getItem('token');
       return (await fetch(api+issuePath,{method:'POST',credentials:'include',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({...body,intent_id:crypto.randomUUID()})})).status;
     },{api,issuePath,body});
     check('new login cannot issue old session proof',oldIssue===409);
     await page.goto(web+'/patients/'+patient.id+'?tab=admin&documentTab='+kind);
     await panel.waitFor({timeout:60000});
     await page.waitForFunction(k=>document.querySelector('[data-testid="'+k+'-draft-status"]')?.textContent?.includes('Un brouillon existe'),kind);
     check('new login requires explicit restore',await validation.count()===0);
     await legacy.waitFor({state:'visible',timeout:30000});
     await legacy.getByRole('button',{name:'Fermer',exact:true}).click();
     await legacy.waitFor({state:'hidden'});
     await restore();
     const reloginProof=await generateProof();
     await review.check();
     // Deliberately fail the actual registry transport for the freshly confirmed
     // proof. An unavailable registry is never interpreted as unreserved.
     const statePath=api+issueGatePath;
     let gateAborts=0;
     const dropGate=async route=>{gateAborts++;await route.abort('failed');};
     await page.route(statePath,dropGate);
     try{
       const confirmRelogin=page.waitForResponse(r=>new URL(r.url()).pathname===vpath+'/confirm'&&r.request().method()==='POST');
       await confirmation.click();
       check('new login validates fresh proof',(await confirmRelogin).status()===200&&reloginProof.proof_id!==fresh.proof_id);
       await issuePanel.getByText('Émission non disponible ou déjà réservée. Contrôle manuel des références requis.',{exact:true}).waitFor({timeout:20000});
       check('unavailable registry transport fails closed',gateAborts===1&&await issueButton.count()===0);
     }finally{await page.unroute(statePath,dropGate);}
     const restoredGate=await page.evaluate(async({api,issueGatePath})=>{
       const token=localStorage.getItem('token');
       const r=await fetch(api+issueGatePath,{credentials:'include',headers:{Authorization:'Bearer '+token},cache:'no-store'});
       return {status:r.status,reserved:(await r.json()).reserved};
     },{api,issueGatePath});
     check('new login registry remains durably reserved',restoredGate.status===200&&restoredGate.reserved===true&&await issueButton.count()===0);
     fs.writeFileSync(path.join(evidence,'j6b-relogin-proof.json'),JSON.stringify({kind,id:reloginProof.proof_id,revision:reloginProof.revision,hash:reloginProof.preview_sha256,patientId:patient.id}));
     await page.screenshot({path:path.join(evidence,'j6b-logout-login-hold.png'),animations:'disabled'});
   }

 }
 if(!b01&&!b02b1&&!b02b2&&!b03diag){
 // Cross-tab revision changes must fail server-side, even when no editor change is visible.
 stage='d4b-stale';
 const k=b02a?'libre':'honoraires',vp='/api/documents/validation-v15/'+patient.id+'/'+k,dp='/api/documents/drafts-v15/'+patient.id+'/'+k;
 const panel=page.getByTestId(k+'-validation-v15');
 const pending=page.waitForResponse(r=>new URL(r.url()).pathname===vp+'/preview'&&r.request().method()==='POST');
 await panel.getByRole('button',{name:'Vérifier le PDF enregistré',exact:true}).click();
 const staleResponse=await pending;assert.equal(staleResponse.status(),200);const stale=await staleResponse.json();
 await panel.locator('[data-dc-preview-review]').waitFor();
 const row=await callValidation(dp);assert.equal(row.status,200);
 const competing=await callValidation(dp,'PUT',{expected_revision:row.body.draft.revision,payload:{data:{...row.body.draft.payload.data,doc_date:'2026-11-29'}}});
 assert.equal(competing.status,200);
 await panel.getByRole('checkbox').check({timeout:15000});
 const refused=page.waitForResponse(r=>new URL(r.url()).pathname===vp+'/confirm'&&r.request().method()==='POST');
 await panel.getByRole('button',{name:'Confirmer la validation',exact:true}).click();
 check('concurrent server draft refuses stale UI confirmation',(await refused).status()===409);
 await panel.locator(':scope > p[role="alert"]').waitFor();
 check('stale confirmation removes exact PDF and cannot show success',await panel.locator('[data-dc-preview-review]').count()===0&&await panel.getByText('Version validée par le serveur. Document non émis.').count()===0);
 proofs.push({kind:k,id:stale.proof_id,revision:stale.revision,hash:stale.preview_sha256,patientId:patient.id,stale:true});
 }
 }finally{
   fs.writeFileSync(path.join(evidence,'j3-d4b-ui-results.json'),JSON.stringify(validationRows,null,2));
   fs.writeFileSync(path.join(evidence,'j3-d4b-proof-ids.json'),JSON.stringify(proofs,null,2));
 }
 const raceWon=b02b2&&proofs.some(p=>p.reason==='race'&&!p.stale);
 assert.equal(proofs.filter(p=>!p.stale).length,b02b2?(raceWon?2:1):(b02a||b02b1||b03diag)?1:5);
 assert.equal(proofs.filter(p=>p.stale).length,b02b2?(raceWon?2:3):b02b1?2:b02a?7:(b01||b03diag)?0:1);

 assert.equal(issued.length,5);
 await context.close();
 if(spaFailure){stage='devis-spa-gate';throw Error('J3_SPA_FAILED');}
}catch(error){
 const detail={stage,errorType:error?.name==='TimeoutError'?'TimeoutError':error?.name==='AssertionError'?'AssertionError':'Other',strictLocator:/strict mode violation/i.test(String(error?.message||''))};
 if(page&&!page.isClosed()){
   try{
     // Fixed synthetic LAB only. Never persist network headers, tokens, storage or raw exceptions.
     detail.ui=await page.evaluate(()=>{
       const target=document.querySelector('[data-tour="tab-devis"]'),r=target?.getBoundingClientRect();
       const hit=r&&r.width&&r.height?document.elementFromPoint(r.left+r.width/2,r.top+r.height/2):null;
       const status=document.querySelector('[data-testid="devis-draft-status"]');
       return {urlTab:new URL(location.href).searchParams.get('documentTab'),activeTab:document.querySelector('[data-tour="document-tabs"] button[aria-pressed="true"]')?.getAttribute('data-tour')??null,quotePanel:!!document.querySelector('[data-testid="devis-draft-controls-v15"]'),statusCode:!status?'absent':status.textContent?.includes('Un brouillon existe')?'exists':status.textContent?.includes('Aucun brouillon enregistré')?'empty':status.textContent?.includes('Vérification')?'loading':'other',targetHit:!!(hit&&target&&(target===hit||target.contains(hit))),dialog:!!document.querySelector('[role="dialog"]'),preview:!!document.querySelector('[aria-labelledby="document-studio-live-preview-title"]')};
     });
     if(stage.startsWith('devis-return')||stage.startsWith('fees-'))await page.screenshot({path:path.join(evidence,stage.startsWith('fees-')?'fees-failure.png':'devis-return-failure.png'),animations:'disabled',mask:[page.locator('input[type=password]')],timeout:5000});
   }catch{detail.diagnosticCaptureFailed=true;}
 }
 fs.writeFileSync(path.join(evidence,'j3-ui-diagnostic.json'),JSON.stringify(detail));
 console.log('J3_UI_AFTER_DIAGNOSTIC '+JSON.stringify(detail));
 throw Error('J3_UI_AFTER_FAILED_'+stage);
}finally{
 if(browser)await browser.close();
 fs.writeFileSync(path.join(evidence,'j3-b2-c-after-results.json'),JSON.stringify(rows,null,2));
}
assert.equal(rows.length,targeted?3:146);
