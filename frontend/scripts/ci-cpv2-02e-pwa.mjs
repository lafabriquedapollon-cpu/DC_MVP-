// Existing production-equivalent rehearsal bundle, real API and real SW.
// No route mocking, no injected credentials, no external network.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import https from 'node:https';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
const lab=process.env.DC_LAB_ROOT,evidence=process.env.DC_EVIDENCE;
assert.equal(process.env.DATABASE_URL,'sqlite:///'+path.join(lab,'fresh-rehearsal.db'));
const origin='https://digitalcrown.local:8005',api='http://127.0.0.1:8008';
// Official upstream fix microsoft/playwright#42894 is an ancestor of v1.64.1.
// Keep the historical regression tooling pinned separately; do not change acceptance criteria.
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'pwa','package.json'));
assert.equal(req('playwright-core/package.json').version,'1.64.1');
console.log('CPV2_E_PWA_PLAYWRIGHT_VERSION=1.64.1');
const {chromium,webkit}=req('playwright-core');
const manifest=JSON.parse(fs.readFileSync('frontend/dist-rehearsal/build-manifest.json','utf8'));
assert.equal(manifest.mode,'rehearsal');
assert.equal(manifest.commit,fs.readFileSync(path.join(evidence,'head.txt'),'utf8').trim());
assert(fs.existsSync('frontend/dist-rehearsal/pwa-sw.js'));
const sessions=path.join(lab,'photo-restart-sessions.json');
const focused=process.env.DC_E_PWA_FOCUSED==='true';
async function prepareFocusedFixture(){
  assert(process.env.DC_SYNTH_PASSWORD);
  const login=await fetch(api+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-other@example.com',password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(20000)});
  assert.equal(login.status,200);
  const token=(await login.json()).access_token;
  assert(typeof token==='string');
  const headers={Authorization:'Bearer '+token};
  const registered=await fetch(api+'/api/workstation/state',{headers,signal:AbortSignal.timeout(20000)});
  assert.equal(registered.status,200);
  const cookie=registered.headers.getSetCookie().find(v=>v.startsWith('dc_workstation=')&&/httponly/i.test(v));
  assert(cookie);
  headers.Cookie=cookie.split(';')[0];
  const post=async(endpoint,body)=>{
    const response=await fetch(api+endpoint,{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(20000)});
    assert.equal(response.status,200,endpoint);return response.json();
  };
  const patient=await post('/api/patients/',{nom:'CI-SYNTHETIC',prenom:'FixtureC',date_naissance:'2000-01-01',sexe:'M'});
  const today=new Date();today.setHours(0,0,0,0);
  const monday=new Date(today);monday.setDate(today.getDate()+((8-today.getDay())%7||7));
  const dateKey=[monday.getFullYear(),String(monday.getMonth()+1).padStart(2,'0'),String(monday.getDate()).padStart(2,'0')].join('-');
  const appt=await post('/api/appointments/',{patient_id:patient.id,patient_name:patient.prenom+' '+patient.nom,praticien_id:patient.employer_id,datetime_start:dateKey+'T10:00:00',duration_minutes:30,motif:'CI-SYNTHETIC-PWA',status:'PRÉVU',scheduling_type:'EXACT_TIME'});
  assert.equal(appt.patient_id,patient.id);assert.equal(appt.praticien_id,patient.employer_id);
  console.log('CPV2_E_PWA_FOCUSED_FIXTURE_REAL_API_PASS');
  return headers;
}
const owner=focused?await prepareFocusedFixture():(()=>{
  assert.equal(fs.statSync(sessions).mode&0o077,0);
  return JSON.parse(fs.readFileSync(sessions,'utf8')).C;
})();
const fixture=JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
  'import json',
  'from backend import database,models',
  'with database.SessionLocal() as db:',
  ' p=db.query(models.Patient).filter_by(nom="CI-SYNTHETIC",prenom="Fixturec").one()',
  ' a=db.query(models.Appointment).filter_by(patient_id=p.id,employer_id=p.employer_id).order_by(models.Appointment.id).first()',
  ' assert a is not None',
  ' print(json.dumps({"tenant":p.employer_id,"patient":p.id,"date":a.datetime_start.date().isoformat()}))'
].join('\n')],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
const oracle=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
  'import json,hashlib',
  'from sqlalchemy import select',
  'from backend import database,models',
  'from backend.models_media_core import ClinicalAsset',
  'assert database.engine.dialect.driver=="pysqlcipher"',
  'with database.SessionLocal() as db:',
  ' out={}',
  ' for model in (models.Patient,models.Appointment,ClinicalAsset):',
  '  t=model.__table__',
  '  rows=[dict(r) for r in db.execute(select(t).order_by(*t.primary_key.columns)).mappings()]',
  '  out[t.name]=hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()',
  ' print(json.dumps(out,sort_keys=True))'
].join('\n')],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
const upstreamCalls=[];
// Actual isolated loopback connections represent two distinct clients. Never forge forwarding headers or change the API rate-limit policy.
let clientAddress='127.0.0.2';
const proxy=https.createServer({key:fs.readFileSync(path.join(lab,'pwa-tls.key')),cert:fs.readFileSync(path.join(lab,'pwa-tls.crt'))},(incoming,out)=>{
  if(incoming.headers.host!=='digitalcrown.local:8005'||!incoming.url?.startsWith('/')||incoming.url.startsWith('//')){out.writeHead(400).end();return;}
  const pathname=new URL(incoming.url,origin).pathname;
  const backend=pathname.startsWith('/api/')||pathname==='/health'||pathname.startsWith('/media/');
  if(backend)upstreamCalls.push({method:incoming.method,path:pathname});
  const upstream=http.request({hostname:'127.0.0.1',port:backend?8008:5173,localAddress:backend?clientAddress:'127.0.0.1',agent:false,path:incoming.url,method:incoming.method,headers:{...incoming.headers,'x-forwarded-proto':'https','x-forwarded-host':'digitalcrown.local:8005'}},res=>{
    out.writeHead(res.statusCode,res.headers);res.pipe(out);
  });
  upstream.on('error',()=>{if(!out.headersSent)out.writeHead(502);out.end();});
  incoming.on('aborted',()=>upstream.destroy());incoming.pipe(upstream);
});
const call=async(p,{headers={},body,method='GET',expected=200}={})=>{
  const r=await fetch(api+p,{method,headers:body?{...headers,'Content-Type':'application/json'}:headers,body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(20000)});
  assert.equal(r.status,expected,'real API '+method+' '+p);
  return r;
};
const resultPath=name=>path.join(evidence,'cpv2-02e-pwa-'+name+'.json');
const noPrivateCache=async page=>{
  const report=await page.evaluate(async()=>{
    const names=await caches.keys();
    const entries=(await Promise.all(names.map(async n=>(await (await caches.open(n)).keys()).map(r=>new URL(r.url).pathname)))).flat();
    return {count:entries.length,hasShell:entries.some(p=>p==='/index.html'||p==='/'),privateCount:entries.filter(p=>/^\/(?:api|media)(?:\/|$)/.test(p)).length};
  });
  assert(report.count>0&&report.hasShell&&report.privateCount===0,'static precache only');
};
const offlineApiDenied=async(page,token)=>{
  const result=await page.evaluate(async token=>{
    const response=await fetch('/api/mobile/capabilities',{headers:{Authorization:'Bearer '+token},cache:'no-store',signal:AbortSignal.timeout(8000)}).catch(()=>null);
    return response?{ok:response.ok,received:await response.text().then(t=>t.length>0)}:{ok:false,received:false};
  },token);
  assert.equal(result.ok,false,'offline API returned success');
  assert.equal(result.received,false,'offline API returned cached content');
};
const shot=async(page,name)=>page.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled',mask:[page.locator('input,textarea')]});
await new Promise((resolve,reject)=>{proxy.once('error',reject);proxy.listen(8005,'127.0.0.1',resolve)});
try {
  const failures=[];
  for(const name of ['webkit','chromium']){
    clientAddress=name==='chromium'?'127.0.0.2':'127.0.0.3';
    const rows=[];let phase='launch',browser,context,claim,page;
    const diagnosticState={};
    const mark=label=>{rows.push({label,pass:true});fs.writeFileSync(resultPath(name),JSON.stringify(rows));console.log('CPV2_E_PWA_PASS '+name+' '+label);};
    const before=oracle();
    try {
      browser=name==='chromium'?await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--no-proxy-server','--host-resolver-rules=MAP digitalcrown.local 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']}):await webkit.launch({headless:true});
      // WebKit Linux is a touch-sized browser test, not an installed iOS Home Screen PWA.
      context=await browser.newContext({viewport:{width:390,height:844},isMobile:name==='chromium',hasTouch:true,deviceScaleFactor:1,ignoreHTTPSErrors:false,serviceWorkers:'allow'});
      await context.setOffline(false);
      page=await context.newPage();
      const shell=page.locator('[data-dc-mobile-shell]');
      const rights=state=>page.waitForFunction(s=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')===s,state,{timeout:45000});
      phase='bridge-issue';
      const issued=await (await call('/api/mobile/bridge-pairing',{method:'POST',headers:owner,body:{target_user_id:fixture.tenant,destination:'agenda'}})).json();
      assert.equal(issued.contains_patient_data,false);
      phase='trusted-onboarding-navigation';
      const landing=await page.goto(origin+'/mobile/onboarding',{waitUntil:'domcontentloaded'});
      diagnosticState.navigationStatus=landing?.status()??null;
      assert.equal(diagnosticState.navigationStatus,200);
      phase='secure-context';
      diagnosticState.secure=await page.evaluate(()=>({secure:window.isSecureContext,serviceWorker:!!navigator.serviceWorker,subtle:!!crypto.subtle}));
      assert.deepEqual(diagnosticState.secure,{secure:true,serviceWorker:true,subtle:true});
      phase='onboarding-form';
      diagnosticState.runtime=await page.evaluate(()=>({ios:/iphone|ipad|ipod/i.test(navigator.userAgent),standalone:matchMedia('(display-mode: standalone)').matches||navigator.standalone===true,online:navigator.onLine}));
      assert.equal(diagnosticState.runtime.ios,false,'Linux browser must not impersonate iOS installation');
      const code=page.getByLabel("Code d'appairage à 6 chiffres");
      const submit=page.getByRole('button',{name:"Valider le code d'appairage"});
      await code.waitFor({state:'visible',timeout:45000});
      phase='onboarding-native-input';
      await code.pressSequentially(issued.token_code,{delay:80,timeout:30000});
      diagnosticState.inputLength=(await code.inputValue()).length;
      diagnosticState.submitEnabled=await submit.isEnabled();
      assert.equal(diagnosticState.inputLength,6);
      await page.waitForFunction(()=>{const b=document.querySelector('button[aria-label="Valider le code d\'appairage"]');return b instanceof HTMLButtonElement&&!b.disabled;},{},{timeout:10000});
      const claimed=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:45000});
      phase='onboarding-native-submit';
      if(name==='webkit'){
        // Real keyboard activation, not dispatchEvent or a scripted API claim.
        await submit.focus();
        assert(await submit.evaluate(el=>document.activeElement===el));
        await submit.press('Space',{timeout:15000});
      }else await submit.tap({timeout:30000});
      phase='claim-response';
      const response=await claimed;diagnosticState.claimStatus=response.status();diagnosticState.retryAfter=Number(response.headers()['retry-after']||0);assert.equal(response.status(),200);
      phase='claim-tenant';
      claim=await response.json();assert.equal(claim.tenant_id,fixture.tenant);
      phase='authorized-shell';
      await shell.waitFor({timeout:45000});await rights('ready');
      mark('real browser ECDH pairing and authorized shell on built app');
      phase='worker-control';
      await page.waitForFunction(async()=>!!(await navigator.serviceWorker.getRegistration())?.active&&!!navigator.serviceWorker.controller,{},{timeout:60000});
      assert(await page.evaluate(()=>new URL(navigator.serviceWorker.controller.scriptURL).pathname==='/pwa-sw.js'));
      await noPrivateCache(page);
      mark('actual generated service worker controls page; static precache only');
      phase='live-agenda';
      const openAgenda=async()=>{
        await rights('ready');
        await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
        await page.locator('[data-dc-pocket-agenda]').waitFor({timeout:30000});
      };
      const choose=page.getByLabel('Choisir la date du planning');
      const refresh=page.getByRole('button',{name:'Synchroniser les données mobiles',exact:true});
      const snapshot=()=>page.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===fixture.date&&r.status()===200;},{timeout:45000});
      await openAgenda();
      if(await choose.inputValue()!==fixture.date){
        const pending=snapshot();await choose.fill(fixture.date);await pending;
      }
      const latest=snapshot();await refresh.click({timeout:30000});await latest;await rights('ready');
      const card=page.locator('[data-dc-pocket-agenda]').getByRole('button',{name:/Ouvrir le dossier de .*Fixturec/i});
      await card.waitFor({timeout:45000});
      await noPrivateCache(page);mark('live authorized agenda renders synthetic patient without caching API');
      await shot(page,'cpv2-r8-'+name+'-online');
      const requestsFrom=upstreamCalls.length;
      phase='offline';
      // Observe native events only. Never override navigator.onLine or dispatch events.
      const baseline=await page.evaluate(()=>{
        const events=[];
        const observe=e=>events.push({type:e.type,online:navigator.onLine});
        window.addEventListener('online',observe);
        window.addEventListener('offline',observe);
        window.__dcE8NetworkEvents=events;
        return navigator.onLine;
      });
      diagnosticState.onlineBeforeCut=baseline;
      await context.setOffline(true);
      await page.waitForFunction(()=>navigator.onLine===false,{},{timeout:15000});
      if(name==='webkit'&&!baseline){
        // A browser already reporting offline cannot prove an online->offline event.
        // Diagnose the actual user-driven refresh separately, without awarding the
        // automatic offline assertion on that path.
        diagnosticState.eventsBeforeManual=await page.evaluate(()=>window.__dcE8NetworkEvents.slice());
        diagnosticState.rightsBeforeManual=await shell.getAttribute('data-pocket-read-status');
        await refresh.click({timeout:30000});
        await rights('unavailable');
        diagnosticState.manualOfflineRevalidation=true;
      }else await rights('unavailable');
      await card.waitFor({state:'hidden',timeout:15000});
      assert.equal(await page.locator('[data-mobile-patient-cockpit],[data-patient-avatar]').count(),0);
      assert(await shell.locator('[data-mobile-nav-item="patients"]').isDisabled());
      await refresh.click({timeout:30000});
      await page.getByText(/Hors réseau — données du .* mises en cache à/i).waitFor({timeout:45000});
      if(name==='webkit'&&!baseline){
        rows.push({label:'automatic offline identity lock not proven: initial browser state already offline',pass:false});
        fs.writeFileSync(resultPath(name),JSON.stringify(rows));
        console.log('CPV2_E_PWA_LIMIT webkit automatic offline transition unproven; manual refresh withheld identity and displayed stale warning');
      }else mark('offline stale warning shown while patient identities and navigation are withheld');
      await offlineApiDenied(page,claim.access_token);await noPrivateCache(page);
      mark('offline API cannot return cached response; no API or media cache');
      diagnosticState.offlineEvents=await page.evaluate(()=>window.__dcE8NetworkEvents.slice());
      await shot(page,'cpv2-r8-'+name+'-offline');
      phase='offline-reload';
      const reloaded=await page.reload({waitUntil:'domcontentloaded',timeout:45000});
      diagnosticState.reloadStatus=reloaded?.status()??null;
      const dashboard=page.locator('[data-dc-mobile-shell][data-pocket-read-status]');
      const protectedGate=page.getByRole('heading',{name:'Accès mobile protégé',exact:true});
      const lockedGate=page.getByRole('heading',{name:'Déverrouiller Digital Crown',exact:true});
      await dashboard.or(protectedGate).or(lockedGate).first().waitFor({timeout:30000});
      diagnosticState.coldGate=await dashboard.isVisible()?'dashboard':await protectedGate.isVisible()?'protected':'biometric-locked';
      assert(await page.evaluate(()=>!!navigator.serviceWorker.controller));
      assert.equal(await page.locator('[data-mobile-patient-cockpit],[data-patient-avatar],[data-pocket-appointment-name]').count(),0);
      if(diagnosticState.coldGate==='dashboard'){
        await rights('unavailable');
        assert(await shell.locator('[data-mobile-nav-item="patients"]').isDisabled());
      }else{
        assert.equal(await page.locator('[data-mobile-nav-item]').count(),0);
      }
      // Fail-closed cold start is allowed; no offline authorization bypass.
      mark('offline reload boots controlled static shell or explicit protected gate; no clinical identity');
      await shot(page,'cpv2-r84-'+name+'-cold');
      phase='reconnect';
      const reinspection=diagnosticState.coldGate==='protected'?page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/passkey/status'&&r.status()===200,{timeout:45000}):null;
      // Attach rejection handler now; a preceding online timeout must not abort the other engine.
      if(reinspection)void reinspection.catch(()=>{});
      await context.setOffline(false);
      await page.waitForFunction(()=>navigator.onLine===true,{},{timeout:15000});
      if(reinspection)await reinspection;
      await rights('ready');await openAgenda();
      if(await choose.inputValue()!==fixture.date){
        const pending=snapshot();await choose.fill(fixture.date);await pending;
      }
      const current=snapshot();await refresh.click({timeout:30000});await current;await rights('ready');
      await card.waitFor({timeout:45000});
      await page.getByText(/Hors réseau — données du .* mises en cache à/i).waitFor({state:'hidden',timeout:20000});
      mark('reconnect reauthorizes and obtains authoritative live agenda');
      phase='offline-revoke';
      await context.setOffline(true);await rights('unavailable');
      const revoke=await call('/api/mobile/revoke-device',{method:'POST',headers:{Authorization:'Bearer '+claim.access_token}});
      assert.equal((await revoke.json()).revoked,true);
      await call('/api/mobile/capabilities',{headers:{Authorization:'Bearer '+claim.access_token},expected:401});
      mark('real paired device revoked while browser offline');
      phase='revoked-reconnect';
      await context.setOffline(false);
      await page.waitForURL(u=>u.pathname==='/mobile/onboarding',{timeout:60000});
      await page.getByLabel("Code d'appairage à 6 chiffres").waitFor({timeout:45000});
      // Onboarding has the same generic shell marker; the authenticated shell
      // is distinguished by its read-rights state.
      assert.equal(await page.locator('[data-dc-mobile-shell][data-pocket-read-status],[data-mobile-patient-cockpit],[data-patient-avatar]').count(),0);
      await noPrivateCache(page);
      const clean=await page.evaluate(async()=>{
        const keys=await new Promise((resolve,reject)=>{const r=indexedDB.open('digital-crown-zka');r.onerror=()=>reject(Error('open'));r.onsuccess=()=>{const d=r.result;if(!d.objectStoreNames.contains('secure_keys')){d.close();resolve([]);return;}const q=d.transaction('secure_keys','readonly').objectStore('secure_keys').getAllKeys();q.onerror=()=>{d.close();reject(Error('keys'));};q.onsuccess=()=>{d.close();resolve(q.result);};};});
        return !keys.some(k=>/^zka_(credentials|last_snapshot|bridge_context|action_queue(?:_v2)?|biometric_vault_v1|platform_approval_v1)$/.test(String(k)))&&!localStorage.getItem('token')&&!localStorage.getItem('refresh_token');
      });
      assert.equal(clean,true);
      mark('revoked reconnect purges local session and returns to onboarding even with SW');
      phase='db-oracle';
      assert(upstreamCalls.slice(requestsFrom).filter(x=>!['GET','HEAD','OPTIONS'].includes(x.method)&&x.path!=='/api/mobile/refresh-token').length===0);
      assert.deepEqual(oracle(),before);
      mark('no unexpected writes and independent SQLCipher clinical hashes unchanged');
      await shot(page,'cpv2-r8-'+name+'-revoked');
      assert.equal(rows.length,10);
      assert(rows.every(row=>row.pass===true),'automatic network transition unproven');
    }catch(error){
      const frame=String(error?.stack||'').split('\n').map(l=>l.match(/ci-cpv2-02e-pwa\.mjs:(\d+):(\d+)/)).find(Boolean);
      if(page){
        try{
          diagnosticState.ui=await page.evaluate(()=>({
            online:navigator.onLine,
            controlled:!!navigator.serviceWorker?.controller,
            dashboard:!!document.querySelector('[data-dc-mobile-shell][data-pocket-read-status]'),
            protectedGate:[...document.querySelectorAll('h1')].some(h=>h.textContent.trim()==='Accès mobile protégé'),
            biometricLocked:[...document.querySelectorAll('h1')].some(h=>h.textContent.trim()==='Déverrouiller Digital Crown'),
            formLength:document.querySelector('input[aria-label]')?.value?.length??null,
            buttons:[...document.querySelectorAll('button')].filter(b=>b.getAttribute('aria-label')==="Valider le code d'appairage").map(b=>({disabled:b.disabled,width:Math.round(b.getBoundingClientRect().width),height:Math.round(b.getBoundingClientRect().height)}))
          }));
          await shot(page,'cpv2-r84-'+name+'-failure');
        }catch{}
      }
      const diagnostic={engine:name,phase,type:error?.name||'Error',passed:rows.length,sourceLine:frame?Number(frame[1]):null,...diagnosticState};
      fs.writeFileSync(path.join(evidence,'cpv2-02e-pwa-'+name+'-diagnostic.json'),JSON.stringify(diagnostic));
      console.log('CPV2_E_PWA_DIAGNOSTIC '+JSON.stringify(diagnostic));
      failures.push(name+' '+phase);
    }finally{
      if(context)await context.setOffline(false).catch(()=>{});
      if(browser)await browser.close();
    }
  }
  assert.equal(failures.length,0,'PWA qualification failed: '+failures.join(', '));
}finally{
  proxy.closeAllConnections();
  await new Promise(resolve=>proxy.close(()=>resolve()));
}
