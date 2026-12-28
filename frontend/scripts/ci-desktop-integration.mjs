// CI-only real Chromium + local API; no auth storage injection or request mocks.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import { certifyCompanionVault } from './ci-r02-vault.mjs';
import {setTimeout as sleep} from 'node:timers/promises';
const base = 'http://127.0.0.1:8008';
const packaged = process.env.DC_PACKAGED_DESKTOP === 'true';
const web = packaged ? base : 'http://127.0.0.1:5173';
const evidence = process.env.DC_EVIDENCE;
const password = process.env.DC_SYNTH_PASSWORD;
assert(process.env.GITHUB_ACTIONS === 'true' && password && evidence);
const wait = async (label, fn, ms=60000) => {
  const end=Date.now()+ms;
  while(Date.now()<end) {
    try { const value=await fn(); if(value) return value; } catch {}
    await sleep(500);
  }
  throw new Error(label+' timeout');
};
const restart=process.argv.includes('--verify-restart');
let ws;
if(packaged){
  const session=globalThis.__dcDesktopCDP;
  assert(session && typeof session.send==='function','PACKAGED_PIPE_SESSION_REQUIRED');
  // Adapt the already qualified CDP driver to a private Playwright pipe.
  const listeners=new Set();
  const events=['Network.requestWillBeSent','Network.loadingFailed','Network.responseReceived'];
  for(const method of events)session.on(method,params=>{
    for(const listener of listeners)listener({data:JSON.stringify({method,params})});
  });
  ws={
    addEventListener(type,listener){if(type==='message')listeners.add(listener)},
    send(raw){
      const {id,method,params}=JSON.parse(raw);
      session.send(method,params).then(result=>{
        for(const listener of listeners)listener({data:JSON.stringify({id,result})});
      },()=>{
        for(const listener of listeners)listener({data:JSON.stringify({id,error:{code:-1}})});
      });
    },
    close(){listeners.clear()}
  };
  console.log('R02_DESKTOP_CDP_PIPE_ATTACH_PASS');
}else{
  const target=await wait('CDP',async()=>{
    const list=await (await fetch('http://127.0.0.1:9222/json/list')).json();
    return list.find(t=>t.type==='page' && t.url.startsWith(web));
  });
  ws=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});
}
let seq=0;
const pending=new Map(), requests=new Map(), responses=[];
ws.addEventListener('message',e=>{
  const m=JSON.parse(e.data);
  if(m.id && pending.has(m.id)){
    const p=pending.get(m.id);pending.delete(m.id);
    if(m.error)p.reject(new Error('CDP '+m.error.code));else p.resolve(m.result);
  }
  if(m.method==='Network.requestWillBeSent') requests.set(m.params.requestId,m.params.request.method);
  if(m.method==='Network.loadingFailed'){
    const failure=m.params;
    if(failure.corsErrorStatus) console.log('BROWSER_CORS_FAILURE',failure.corsErrorStatus.corsError);
  }
  if(m.method==='Network.responseReceived'){
    const r=m.params.response;
    if(r.url.startsWith(base+'/api/')) responses.push({path:new URL(r.url).pathname,status:r.status,method:requests.get(m.params.requestId),fromServiceWorker:r.fromServiceWorker===true});
  }
});
const call=(method,params={})=>new Promise((resolve,reject)=>{
  const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));
});
const evalPage=async expression=>{
  const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
  if(r.exceptionDetails) throw new Error('Page evaluation failed: '+(r.exceptionDetails.exception?.className||'unknown'));
  return r.result.value;
};
// Only on the compiled R0.2 rehearsal, never on the historical dev-server run.
const pwaRehearsal=process.env.DC_BUILT_REHEARSAL==='true';
const pwaState=()=>evalPage(`(async()=>{
  const registrations=await navigator.serviceWorker.getRegistrations();
  const registration=await navigator.serviceWorker.getRegistration();
  const names=await caches.keys();
  let entries=0, apiEntries=0, foreignEntries=0;
  for(const name of names){
    for(const request of await (await caches.open(name)).keys()){
      const url=new URL(request.url);
      entries++;
      if(url.pathname==='/api'||url.pathname.startsWith('/api/'))apiEntries++;
      if(url.origin!==location.origin)foreignEntries++;
    }
  }
  return {secure:isSecureContext,active:registration?.active?.state==='activated',
    script:registration?.active?.scriptURL,scope:registration?.scope,
    controller:navigator.serviceWorker.controller?.scriptURL,entries,apiEntries,foreignEntries,
    legacy:names.includes('dc-mobile-v10')||registrations.some(r=>[r.active,r.waiting,r.installing].some(w=>w&&new URL(w.scriptURL).pathname==='/sw.js'))};
})()`);
const assertPwa=async({controlled=false}={})=>{
  if(!pwaRehearsal)return;
  const state=await wait('actual PWA registration and precache',async()=>{
    const s=await pwaState();
    return s.secure&&s.active&&s.entries>0&&(!controlled||s.controller===web+'/pwa-sw.js')?s:false;
  });
  assert.equal(state.script,web+'/pwa-sw.js');
  assert.equal(state.scope,web+'/');
  assert.equal(state.apiEntries,0);
  assert.equal(state.foreignEntries,0);
  assert.equal(state.legacy,false);
  console.log('PWA_BROWSER_ACTIVE_STATIC_ONLY_PASS',JSON.stringify({controlled,entries:state.entries,apiEntries:state.apiEntries,foreignEntries:state.foreignEntries}));
};
const capture=async name=>{
  const r=await call('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(evidence+'/'+name+'.png',Buffer.from(r.data,'base64'));
};
const visible=q=>evalPage('(()=>{const e=document.querySelector('+JSON.stringify(q)+');return !!e && !!e.getClientRects().length})()');
const setField=async(q,v)=>{
  const ok=await evalPage('(()=>{const e=document.querySelector('+JSON.stringify(q)+');if(!e)return false;const p=e.tagName==="SELECT"?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,"value").set.call(e,'+JSON.stringify(v)+');e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}));return e.value==='+JSON.stringify(v)+'})()');
  assert(ok,'Field not set: '+q);
};
const clickSubmit=()=>evalPage('(()=>{const b=document.querySelector("form button[type=submit]");if(!b||b.disabled)return false;b.click();return true})()');
const pagePath=()=>evalPage('location.pathname');
const api=async(path,options={})=>{
  const r=await fetch(base+path,options);return {status:r.status,body:await r.json().catch(()=>null),cookies:r.headers.getSetCookie()};
};
const login=async email=>{
  const r=await api('/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password})});
  assert.equal(r.status,200);assert(r.body?.access_token&&r.body?.refresh_token);return r.body;
};
const bearer=t=>({Authorization:'Bearer '+t});
const workstationCookie=async()=>{
  const result=await call('Network.getCookies',{urls:[base]});
  const cookie=result.cookies.find(c=>c.name==='dc_workstation');
  assert(Boolean(cookie?.httpOnly && cookie.value),'Server workstation cookie missing');
  return 'dc_workstation='+cookie.value;
};
const withWorkstation=(token,cookie)=>({...bearer(token),Cookie:cookie});
const denied=async(path,headers,status,detail,label)=>{
  const r=await api(path,{headers});
  assert.equal(r.status,status,label);
  if(detail) assert.equal(r.body?.detail,detail,label+' reason');
};
const verifyIdentity=()=>evalPage('Boolean(document.body && document.body.innerText.toUpperCase().includes("CI-SYNTHETIC") && document.body.innerText.toUpperCase().includes("FIXTURE"))');
try {
  await call('Network.enable');await call('Page.enable');
  if(packaged&&!restart){
    const nav=await call('Page.navigate',{url:web+'/login'});
    if(nav.errorText)throw Error('CDP_NAVIGATION_FAILED');
    await wait('packaged origin',async()=>await evalPage('location.origin')===web,15000)
      .catch(()=>{throw Error('CDP_WRONG_ORIGIN')});
    console.log('R02_DESKTOP_CDP_NAVIGATION_PASS');
  }
  if(restart){
    const id=Number(fs.readFileSync(process.env.DC_LAB_ROOT+'/synthetic-patient-id','utf8'));
    assert(Number.isSafeInteger(id)&&id>0);
    const cookie=await workstationCookie();
    const owner=await login('ci-owner@example.com');
    const noStation=await api('/api/patients/'+id,{headers:bearer(owner.access_token)});
    assert.equal(noStation.status,423,'Restart still requires workstation identity');
    assert.equal(noStation.body?.detail,'WORKSTATION_IDENTITY_REQUIRED');
    const result=await api('/api/patients/'+id,{headers:withWorkstation(owner.access_token,cookie)});
    assert.equal(result.status,200,'Restart authenticated patient read');
    assert.equal(result.body.nom,'CI-SYNTHETIC');
    assert.equal(result.body.prenom,'Fixture');
    console.log('BACKEND_RESTART_API_READ_PASS');
    // WorkstationModeGate deliberately redirects to the data-free Hub when
    // backend authority is temporarily unavailable. Reloading the current
    // location can therefore reload /hub instead of the intended dossier.
    const before = await pagePath();
    console.log('RESTART_BROWSER_ROUTE', /^\/(hub|dashboard|cabinet|login|patients\/\d+)$/.test(before) ? before : 'other');
    if(before==='/hub'){
      await wait('cabinet recovery entry',()=>visible('[data-hub-experience="cabinet"]'));
      await capture('05-recovery-hub');
      assert(await evalPage('(()=>{const b=document.querySelector(\'[data-hub-experience="cabinet"]\');if(!b||b.disabled)return false;b.click();return true})()'));
      await wait('recovered dashboard',async()=>await pagePath()==='/dashboard');
    }
    // Explicitly reopen the known synthetic record via ordinary routing.
    // Do not alter storage, session cookies, mode, or any authorization gate.
    await call('Page.navigate',{url:web+'/patients/'+id});
    await wait('restart patient route',async()=>await pagePath()==='/patients/'+id);
    await wait('restart patient GET',()=>responses.some(r=>r.path==='/api/patients/'+id&&r.method==='GET'&&r.status===200));
    await wait('restart patient identity',verifyIdentity);
    await capture('06-patient-restarted');
    console.log('BACKEND_RESTART_PATIENT_READ_PASS');
    await assertPwa({controlled:true});
    if(pwaRehearsal) await certifyCompanionVault(call,evalPage,wait);
  } else {
  await wait('login form',()=>visible('input[type=email]'));
  await assertPwa();
  await capture('01-login');
  assert.equal((await api('/api/patients/')).status,401);
  await setField('input[type=email]','ci-owner@example.com');
  await setField('input[type=password]',password);
  assert(await clickSubmit());
  await wait('real login API',()=>responses.some(r=>r.path==='/api/auth/login'&&r.method==='POST'&&r.status===200));
  await wait('dashboard',async()=>await pagePath()==='/dashboard');
  console.log('BROWSER_DASHBOARD_ROUTE_REACHED');
  await wait('authenticated profile GET',()=>responses.some(r=>r.path==='/api/auth/me'&&r.method==='GET'&&r.status===200));
  const me=await evalPage('fetch('+JSON.stringify(base+'/api/auth/me')+',{credentials:"include"}).then(async r=>({status:r.status,email:(await r.json()).email}))');
  assert.equal(me.status,200);assert.equal(me.email,'ci-owner@example.com');
  await capture('02-dashboard');
  console.log('BROWSER_LOGIN_SESSION_PASS');
  if(pwaRehearsal){
    await wait('CrownBot launcher',()=>visible('button[aria-label="Ouvrir CrownBot"]'));
    assert(await evalPage('(()=>{const b=document.querySelector(\'button[aria-label="Ouvrir CrownBot"]\');if(!b)return false;b.click();return true})()'));
    await wait('CrownBot chat tab',()=>visible('#cb01-tab-chat'));
    assert(await evalPage('(()=>{const b=document.querySelector("#cb01-tab-chat");if(!b)return false;b.click();return true})()'));
    await wait('default-off chat',()=>evalPage('Boolean(document.querySelector("#cb01-panel-chat")?.innerText.includes("Cette fonction n’est pas accessible depuis cet écran."))'));
    assert(await evalPage('!document.querySelector("#cb01-panel-chat textarea, #cb01-panel-chat input")'));
    await capture('02b-crownbot-default-off');
    assert(await evalPage('(()=>{const b=document.querySelector(\'button[aria-label="Fermer Crown Bot"]\');if(!b)return false;b.click();return true})()'));
    console.log('CROWNBOT_DEFAULT_OFF_REAL_UI_PASS');
  }
  await call('Page.navigate',{url:web+'/patients/new'});
  await wait('patient form',()=>visible('input[name=nom]'));
  await setField('input[name=nom]','CI-SYNTHETIC');
  await setField('input[name=prenom]','Fixture');
  await setField('input[name=date_naissance]','2000-01-01');
  await setField('select[name=sexe]','F');
  await capture('03-patient-form');
  assert(await clickSubmit());
  await wait('patient POST',()=>responses.some(r=>r.path==='/api/patients/'&&r.method==='POST'&&r.status>=200&&r.status<300));
  const path=await wait('patient detail',async()=>{const p=await pagePath();return /^\/patients\/\d+$/.test(p)?p:false;});
  const id=Number(path.split('/').pop());
  assert(Number.isSafeInteger(id)&&id>0);
  await wait('patient detail API',()=>responses.some(r=>r.path==='/api/patients/'+id&&r.method==='GET'&&r.status===200));
  await wait('rendered patient identity',verifyIdentity);
  await capture('04-patient-detail');
  const result=await evalPage('fetch('+JSON.stringify(base+'/api/patients/'+id)+',{credentials:"include"}).then(async r=>({status:r.status,data:await r.json()}))');
  assert.equal(result.status,200);assert.equal(result.data.nom,'CI-SYNTHETIC');assert.equal(result.data.prenom,'Fixture');
  fs.writeFileSync(process.env.DC_LAB_ROOT+'/synthetic-patient-id',String(id));
  console.log('BROWSER_PATIENT_CREATE_READ_PASS');
  if(pwaRehearsal){
    await assertPwa({controlled:true});
    const patientResponses=responses.filter(r=>r.path==='/api/patients/'+id&&r.method==='GET'&&r.status===200);
    assert(patientResponses.length>0,'No real patient API response');
    assert(patientResponses.every(r=>!r.fromServiceWorker),'Patient API response intercepted by service worker');
    console.log('PWA_REAL_PATIENT_API_BYPASS_PASS');
  }
  // Additional read-only navigation on the already authenticated SYNTHETIC cabinet fixture.
  // Existing authorization, admission, authentication, workstation, and cross-tenant checks remain unchanged.
  let navStart=responses.length;
  await call('Page.navigate',{url:web+'/agenda'});
  await wait('agenda route',async()=>await pagePath()==='/agenda');
  await wait('agenda settings real API',()=>responses.slice(navStart).some(r=>r.path==='/api/agenda/settings'&&r.method==='GET'&&r.status===200));
  console.log('CABINET_QA_AGENDA_READ_ONLY_PASS');
  navStart=responses.length;
  await call('Page.navigate',{url:web+'/patients/'+id+'/archives'});
  await wait('archives route',async()=>await pagePath()==='/patients/'+id+'/archives');
  await wait('archives real API',()=>responses.slice(navStart).some(r=>r.path==='/api/patients/'+id+'/documents'&&r.method==='GET'&&r.status===200));
  await wait('empty synthetic archives',()=>evalPage('Boolean(document.body?.innerText.includes("Aucune archive médicale"))'));
  console.log('CABINET_QA_EMPTY_ARCHIVES_READ_ONLY_PASS');
  await call('Page.navigate',{url:web+'/dashboard'});
  await wait('dashboard route return',async()=>await pagePath()==='/dashboard');
  await wait('dashboard real stats UI',()=>visible('[data-tour="dashboard-stats"]'));
  console.log('CABINET_QA_DASHBOARD_RETURN_PASS');
  await call('Page.navigate',{url:web+'/patients/'+id});
  await wait('return synthetic patient detail',async()=>await pagePath()==='/patients/'+id&&await verifyIdentity());
  const ownerCookie=await workstationCookie();
  const other=await login('ci-other@example.com');
  // A different tenant receives its own first workstation through the real API.
  const otherState=await api('/api/workstation/state',{headers:bearer(other.access_token)});
  assert.equal(otherState.status,200,'Other tenant workstation registration');
  const otherCookie=otherState.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c))?.split(';')[0];
  assert(Boolean(otherCookie),'Other server workstation cookie missing');
  assert(otherCookie!==ownerCookie,'Tenant workstation identities must differ');
  const otherHeaders=withWorkstation(other.access_token,otherCookie);
  await denied('/api/patients/'+id,withWorkstation(other.access_token,ownerCookie),423,'WORKSTATION_IDENTITY_REQUIRED','Cross-tenant workstation');
  await denied('/api/patients/'+id,otherHeaders,403,'Accès refusé','Cross-tenant patient');
  const otherList=await api('/api/patients/',{headers:otherHeaders});
  assert.equal(otherList.status,200,'Other tenant list');assert(Array.isArray(otherList.body)&&otherList.body.length===0,'Other tenant list leaked data');
  const restricted=await login('ci-restricted@example.com');
  await denied('/api/patients/'+id,bearer(restricted.access_token),423,'WORKSTATION_IDENTITY_REQUIRED','Unidentified workstation');
  // Same tenant, existing legitimate workstation identity; independently test RBAC.
  const restrictedHeaders=withWorkstation(restricted.access_token,ownerCookie);
  const state=await api('/api/workstation/bootstrap',{headers:restrictedHeaders});
  assert.equal(state.status,200);assert(state.body.authenticated===true && state.body.enrollmentRequired===false && Boolean(state.body.workstationId),'Restricted user valid workstation');
  await denied('/api/patients/'+id,restrictedHeaders,403,null,'Restricted patient detail');
  await denied('/api/patients/',restrictedHeaders,403,null,'Restricted patient list');
  // APP-FIRST-01: exercise B06 on the same real backend/browser-created patient,
  // existing IAM, real workstation cookies and SQLCipher, no identity overrides.
  const b06Path='/api/imaging/acquisition/denial';
  const b06Challenge=b06Path+'/challenge?patient_id='+id;
  const b06Owner=await login('ci-owner@example.com');
  const b06OwnerHeaders=withWorkstation(b06Owner.access_token,ownerCookie);
  await denied(b06Challenge,{},401,null,'B06 unauthenticated');
  await denied(b06Challenge,bearer(b06Owner.access_token),423,'WORKSTATION_IDENTITY_REQUIRED','B06 missing station');
  await denied(b06Challenge,withWorkstation(other.access_token,ownerCookie),423,'WORKSTATION_IDENTITY_REQUIRED','B06 cross-tenant station');
  // An enrolled Hub is not yet an explicitly authorized Cabinet workstation.
  assert.equal(otherState.body.defaultExperience,null,'B06 other workstation initially Hub');
  await denied(b06Challenge,otherHeaders,423,'B06_CABINET_WORKSTATION_REQUIRED','B06 Hub must be refused');
  const configureCabinet=async(headers)=>{
    const pin=String(crypto.getRandomValues(new Uint32Array(1))[0]%900000+100000);
    const post=async(path,data)=>api('/api/workstation/'+path,{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(data)});
    assert.equal((await post('owner-pin',{accountPassword:password,newPin:pin})).status,200,'B06 synthetic owner PIN setup');
    const mode=await post('mode',{mode:'cabinet',ownerPin:pin});
    assert.equal(mode.status,200,'B06 Cabinet mode setup');
    assert.equal(mode.body.defaultExperience,'cabinet','B06 explicit Cabinet mode');
    const confirmed=await api('/api/workstation/bootstrap',{headers});
    assert.equal(confirmed.status,200,'B06 Cabinet mode readback');
    assert.equal(confirmed.body.defaultExperience,'cabinet','B06 persisted Cabinet mode');
    assert.equal(confirmed.body.enrollmentRequired,false,'B06 valid enrolled Cabinet');
  };
  await configureCabinet(b06OwnerHeaders);
  await configureCabinet(otherHeaders);
  console.log('B06_EXPLICIT_CABINET_MODE_PASS tenants=2 hub_denied=true');
  await denied(b06Challenge,otherHeaders,403,'Accès refusé','B06 cross-tenant patient');
  await denied(b06Challenge,restrictedHeaders,403,'B06_PERMISSION_REQUIRED','B06 restricted staff');
  const b06Unavailable=await api(b06Challenge,{headers:b06OwnerHeaders});
  assert.equal(b06Unavailable.status,503,'B06 no native authority must fail closed');
  assert.deepEqual(b06Unavailable.body,{status:'B06_AUTHORITY_UNAVAILABLE',server_confirmed:false,clinical_enabled:false});
  const b06Post=async(headers,data)=>api(b06Path,{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(data)});
  const b06Denied=await b06Post(b06OwnerHeaders,{patient_id:id,credential:{}});
  assert.equal(b06Denied.status,503,'B06 cannot issue without native binding');
  assert.deepEqual(b06Denied.body,b06Unavailable.body);
  assert.equal((await b06Post(b06OwnerHeaders,{patient_id:id,credential:{},tenant:999})).status,422,'B06 caller identity forbidden');
  assert.equal((await b06Post(otherHeaders,{patient_id:id,credential:{}})).status,403,'B06 write cross-tenant');
  console.log('B06_PRODUCT_IAM_PASS cases=10 authority=UNAVAILABLE clinical=false');
  console.log('API_WORKSTATION_DENIAL_PASS');
  console.log('API_TENANT_AND_PERMISSION_DENIAL_PASS');
  const rotated=await api('/api/auth/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:other.refresh_token})});
  assert.equal(rotated.status,200);assert(rotated.body.access_token);
  const replay=await api('/api/auth/refresh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:other.refresh_token})});
  assert.equal(replay.status,401);
  const logout=await api('/api/auth/logout',{method:'POST',headers:{...bearer(rotated.body.access_token),'Content-Type':'application/json'},body:JSON.stringify({refresh_token:rotated.body.refresh_token})});
  assert.equal(logout.status,204);
  assert.equal((await api('/api/auth/me',{headers:bearer(rotated.body.access_token)})).status,401);
  await denied(b06Challenge,withWorkstation(rotated.body.access_token,otherCookie),401,null,'B06 revoked access');
  console.log('B06_PRODUCT_REVOKED_SESSION_PASS');
  console.log('API_REFRESH_REPLAY_LOGOUT_PASS');
  }
} catch(error) {
  await capture('failure').catch(()=>{});
  console.log('API_STATUS_EVIDENCE',JSON.stringify(responses.slice(-35)));
  // Do not emit CDP expressions, credentials, cookies or response bodies.
  console.log('INTEGRATION_ERROR',String(error.message).slice(0,220));
  process.exitCode=1;
} finally { ws.close(); }
