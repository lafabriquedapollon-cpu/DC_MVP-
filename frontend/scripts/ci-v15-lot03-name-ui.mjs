// Real Chromium/WebAuthn PRF and actual FastAPI through a loopback-only TLS proxy.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync} from 'node:child_process';
import path from 'node:path';
import https from 'node:https';
import http from 'node:http';
import {createRequire} from 'node:module';
import {setTimeout as sleep} from 'node:timers/promises';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_TEST_SCOPE==='ui-before'&&process.env.DC_UI_TARGET==='https'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
const lab=process.env.DC_LAB_ROOT,evidence=process.env.DC_EVIDENCE;
assert(lab&&evidence&&process.env.DC_TLS_SPKI&&process.env.DC_CHROME&&process.env.DC_SYNTH_PASSWORD);
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const origin='https://digitalcrown.local:8005',api='http://127.0.0.1:8008';
const rows=[];const uiResponses=[];let stage='startup',browser,desktop,d;
const mark=label=>{rows.push({label,pass:true});console.log('LOT03_NAME_UI_CASE '+JSON.stringify(rows.at(-1)))};
const allowedPaths=new Set(['/api/auth/login','/api/auth/me','/api/mobile/bridge-pairing','/api/mobile/claim-token','/api/mobile/passkey/status','/api/mobile/passkey/registration/options','/api/mobile/passkey/registration/verify','/api/mobile/passkey/authentication/options','/api/mobile/passkey/authentication/verify','/api/mobile/passkey/enable','/api/mobile/passkey/platform-devices','/api/mobile/passkey/platform-approval','/api/mobile/passkey/platform-approval/claim','/api/mobile/passkey/platform-eligibility','/api/mobile/superadmin/clients','/api/mobile/superadmin/trial-codes','/api/mobile/superadmin/marketplace/overview']);
const observed=[];
const proxy=https.createServer({key:fs.readFileSync(path.join(lab,'tls.key')),cert:fs.readFileSync(path.join(lab,'tls.crt'))},(incoming,out)=>{
  if(incoming.headers.host!=='digitalcrown.local:8005'||!incoming.url?.startsWith('/')||incoming.url.startsWith('//')){out.writeHead(400).end();return;}
  const pathname=new URL(incoming.url,origin).pathname;
  const backend=pathname.startsWith('/api/')||pathname==='/health'||pathname.startsWith('/media/');
  const upstream=http.request({hostname:'127.0.0.1',port:backend?8008:5173,path:incoming.url,method:incoming.method,headers:{...incoming.headers,'x-forwarded-proto':'https','x-forwarded-host':'digitalcrown.local:8005'}},res=>{
    if(allowedPaths.has(pathname)||/^\/api\/mobile\/superadmin\/(?:trial-codes\/\d+\/(?:revocation-request|revocation-status|revocation-cancel|revoke)|revocation-requests(?:\/[0-9a-f-]+\/approve)?)$/.test(pathname))observed.push({method:incoming.method,path:pathname,status:res.statusCode,cacheNoStore:String(res.headers['cache-control']||'').includes('no-store'),originPresent:typeof incoming.headers.origin==='string',originMatches:incoming.headers.origin===origin});
    out.writeHead(res.statusCode,res.headers);res.pipe(out);
  });
  upstream.on('error',()=>{if(!out.headersSent)out.writeHead(502);out.end();});
  incoming.on('aborted',()=>upstream.destroy());incoming.pipe(upstream);
});

const check=(label,pass,extra={})=>{rows.push({label,pass:Boolean(pass),...extra});console.log('LOT03_NAME_UI_CASE '+JSON.stringify(rows.at(-1)));return pass};
const httpCall=async(label,p,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(api+p,{method,headers,body,signal:AbortSignal.timeout(20000)});
 check(label,r.status===status,{status:r.status,expected:status});
 assert.equal(r.status,status,label);
 return r;
};

const shot=async(name)=>d.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled',mask:[d.locator('input,textarea'),d.locator('img[src^="data:image/png;base64,"]')]});
const verify=(label,ok)=>assert(check(label,ok),label);
const requestStatus=async(p)=>d.evaluate(async(p)=>{const r=await fetch(p,{credentials:'include',cache:'no-store'});return r.status},p);
const kiosk=()=>d.locator('[data-workstation-experience="station"][data-station-screen="home"]');
try {
 stage='fixture';
 // Separate authenticated owner post establishes enrollment requirement.
 const login=await httpCall('synthetic owner API login','/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-owner@example.com',password:process.env.DC_SYNTH_PASSWORD}),status:200});
 const token=(await login.json()).access_token;assert(token);
 const h={Authorization:'Bearer '+token};
 const state=await httpCall('register independent owner post','/api/workstation/state',{headers:h,status:200});
 const cookie=state.headers.getSetCookie().find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(cookie);
 const A={...h,Cookie:cookie.split(';')[0]};
 const make=async(name,phone,force=false,status=200)=>{const r=await httpCall('synthetic identity '+(force?'confirmed':status===409?'duplicate refused':'created'),'/api/patients/'+(force?'?force_create=true':''),{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:name,date_naissance:'2001-04-05',sexe:'F',telephone:phone}),status});return await r.json()};
 const unique=await make('Élodie','0600000001');
 const dup1=await make('Homonyme','0600000002');
 const denied=await make('Homonyme','0600000003',false,409);
 assert.equal(denied.detail.existing_patient.id,dup1.id);
 const dup2=await make('Homonyme','0600000003',true);
 assert(dup1.id!==dup2.id);
 stage='browser-login';
 let ready=false;
 for(let i=0;i<45;i++){try{if((await fetch('http://127.0.0.1:5173',{signal:AbortSignal.timeout(1500)})).ok){ready=true;break}}catch{}await sleep(1000)}assert(ready);
 await new Promise((resolve,reject)=>{proxy.once('error',reject);proxy.listen(8005,'127.0.0.1',resolve)});
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--no-proxy-server','--host-resolver-rules=MAP digitalcrown.local 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--ignore-certificate-errors-spki-list='+process.env.DC_TLS_SPKI]});
 desktop=await browser.newContext({viewport:{width:1280,height:900},serviceWorkers:'block'});
 await desktop.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
 d=await desktop.newPage();
 d.on('response',r=>{const u=new URL(r.url());if(u.origin===origin&&u.pathname.startsWith('/api/'))uiResponses.push({path:u.pathname,method:r.request().method(),status:r.status()})});
 await d.goto(origin+'/login');
 await d.locator('input[type=email]').fill('ci-owner@example.com');await d.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const lr=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:30000});
 await d.locator('button[type=submit]').first().click();verify('real HTTPS browser login',(await lr).status()===200);
 await d.goto(origin+'/hub?enroll=1');
 const en=d.locator('[data-workstation-enrollment]');await en.waitFor({timeout:45000});
 verify('unenrolled browser clinical access denied',await requestStatus('/api/clinics/me')===423);
 await en.getByText('Récupération propriétaire sans code',{exact:true}).click();
 await en.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
 const er=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST',{timeout:30000});
 await en.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();verify('owner browser enrollment',(await er).status()===200);
 await en.waitFor({state:'hidden',timeout:30000});
 verify('enrolled browser protected read',await requestStatus('/api/patients/')===200);
 stage='station-mode';
 await d.goto(origin+'/hub?select=1');
 const admin=d.locator('[data-workstation-admin]');await admin.waitFor({timeout:30000});
 await shot('before-hub-1280');
 const pin=String(100000+Math.floor(Math.random()*900000)),wrong=pin==='100000'?'100001':'100000';
 await admin.getByText(/^(Configurer|Changer) le PIN propriétaire$/).click();
 await admin.getByLabel('Mot de passe du compte',{exact:true}).fill(process.env.DC_SYNTH_PASSWORD);
 await admin.getByLabel('Nouveau PIN',{exact:true}).fill(pin);
 const pr=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/owner-pin'&&r.request().method()==='POST',{timeout:30000});
 await admin.getByRole('button',{name:'Enregistrer le PIN',exact:true}).click();verify('owner PIN set via UI',(await pr).status()===200);
 await admin.getByRole('button',{name:"Station d'accueil",exact:true}).click();
 await admin.getByLabel('PIN propriétaire',{exact:true}).fill(pin);
 const mr=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/mode'&&r.request().method()==='POST',{timeout:30000});
 await admin.getByRole('button',{name:'Appliquer ce mode',exact:true}).click();verify('station mode set via UI',(await mr).status()===200);
 await kiosk().waitFor({timeout:30000});verify('station home reached',new URL(d.url()).pathname==='/station');
 await shot('after-station-1280');

 stage='patient-setup';
 await httpCall('enable name DOB with owner PIN','/api/workstation/patient-session/config',{method:'PATCH',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({ownerPin:pin,fallbackMode:'name_dob'}),status:200});
 const sessionPath='/api/workstation/patient-session';
 const root=()=>d.locator('[data-station-patient-session]');
 const bridge=()=>d.locator('[data-station-arrival-bridge]');
 const confirmed=()=>d.locator('[data-station-arrival-confirmed]');
 // Record HTTP status and allowlisted error codes only: never QR, token, cookies, names or response bodies.
 const creationDiagnostics=[];
 const knownCodes=new Set(['STATION_IDENTITY_REQUIRED','STATION_HANDOFF_ORIGIN_NOT_CONFIGURED','STATION_HANDOFF_ORIGIN_INVALID','STATION_HANDOFF_ORIGIN_INSECURE','STATION_HANDOFF_ORIGIN_NOT_TRUSTED','STATION_SESSION_CONCURRENT_REPLACEMENT','WORKSTATION_STATION_LOCKED','WORKSTATION_IDENTITY_REQUIRED','WORKSTATION_ENROLLMENT_REQUIRED']);
 const safeCreateResult=async(r)=>{let code=null;if(r.status()!==201){const body=await r.json().catch(()=>null);code=knownCodes.has(body?.detail)?body.detail:'UNCLASSIFIED';}return {status:r.status(),code}};
 d.on('response',r=>{if(new URL(r.url()).pathname===sessionPath&&r.request().method()==='POST'){const entry={status:r.status(),code:null};creationDiagnostics.push(entry);void safeCreateResult(r).then(x=>{Object.assign(entry,x);console.log('LOT03_CREATE_DIAGNOSTIC '+JSON.stringify(x));fs.writeFileSync(path.join(evidence,'lot03-creation-diagnostic.json'),JSON.stringify(creationDiagnostics,null,2))}).catch(()=>{});}});
 const creationRequests=[];
 d.on('request',r=>{if(new URL(r.url()).pathname===sessionPath&&r.method()==='POST')creationRequests.push(1)});
 const waitSession=async()=>{
   const before=creationRequests.length;
   const created=d.waitForResponse(r=>new URL(r.url()).pathname===sessionPath&&r.request().method()==='POST',{timeout:30000});
   await kiosk().locator('[data-station-action="appointment"]').click();
   const r=await created;const meta=await safeCreateResult(r);
   check('first browser session creation HTTP',meta.status===201,{status:meta.status,expected:201,code:meta.code});
   if(meta.status!==201){await sleep(1800);const state=await d.evaluate(async()=>{const r=await fetch('/api/workstation/bootstrap',{credentials:'include',cache:'no-store'});const x=await r.json().catch(()=>({}));return {status:r.status,authenticated:x.authenticated===true,registered:!!x.workstationId,stationLocked:x.stationLocked===true}});console.log('LOT03_AUTHORITY_DIAGNOSTIC '+JSON.stringify(state));fs.writeFileSync(path.join(evidence,'lot03-authority-diagnostic.json'),JSON.stringify(state));}
   assert.equal(meta.status,201,'browser session creation');
   const data=await r.json();await root().locator('img').waitFor({timeout:30000});assert(data.sessionId&&data.handoffUrl===data.nfcPayload);
   // Ensure the rendered QR corresponds to a live server session, not a superseded generation.
   await sleep(1600);
   verify('exactly one create POST per kiosk opening under StrictMode',creationRequests.length-before===1);
   const pending=await d.evaluate(async p=>{const r=await fetch(p,{credentials:'include',cache:'no-store'});const x=await r.json();return {status:r.status,pending:x.status==='pending',hasIdentity:'displayName' in x}},sessionPath+'/'+data.sessionId);
   verify('displayed QR remains pending without prior identity',pending.status===200&&pending.pending&&!pending.hasIdentity);
   return data;
 };
 const enterName=async(first,last,dob,expected,lang='fr')=>{
   const labels={fr:['Prénom','Nom','Date de naissance','Confirmer mon identité'],en:['First name','Last name','Date of birth','Confirm my identity'],ar:['الاسم الشخصي','اسم العائلة','تاريخ الميلاد','تأكيد هويتي']}[lang];
   const form=root().locator('[data-station-fallback-form]');
   if(!(await form.isVisible()))await root().locator('[data-station-fallback-toggle]').click();
   await form.getByLabel(labels[0],{exact:true}).fill(first);
   await form.getByLabel(labels[1],{exact:true}).fill(last);
   await form.getByLabel(labels[2],{exact:true}).fill(dob);
   const result=d.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/fallback')&&r.request().method()==='POST',{timeout:30000});
   await form.getByRole('button',{name:labels[3],exact:true}).click();
   verify('name fallback HTTP '+lang+' '+expected,(await result).status()===expected);
 };
 const returnHome=async(s,prior)=>{const purged=d.waitForResponse(r=>new URL(r.url()).pathname===sessionPath+'/'+s.sessionId+'/purge'&&r.request().method()==='POST',{timeout:30000});await d.getByRole('button',{name:'Retour à l’accueil',exact:true}).click();await kiosk().waitFor({timeout:30000});verify('return home purges prior identity',(await purged).status()===204);verify('previous identity absent from home',!(await kiosk().innerText()).includes(prior));const r=await d.evaluate(async p=>{const x=await fetch(p,{credentials:'include',cache:'no-store'});return {code:x.status,data:await x.json()}},sessionPath+'/'+s.sessionId);verify('server confirms prior session expired',r.code===200&&r.data.status==='expired'&&!('displayName' in r.data))};
 stage='name fallback ambiguity';
 await d.setViewportSize({width:390,height:844});
 const first=await waitSession();assert.equal(first.fallbackMode,'name_dob');
 await enterName('Homonyme','CI-SYNTHETIC','2001-04-05',403);
 await root().locator('[role="alert"]').waitFor({timeout:10000});
 verify('ambiguous identity not disclosed',!(await root().innerText()).includes('Homonyme CI-SYNTHETIC')&&await bridge().count()===0);
 await shot('name-ambiguous-390');
 await enterName('  ELODIE  ','ci-synthetic','2001-04-05',200);
 await bridge().locator('[data-station-staff-notified]').waitFor({timeout:30000});
 verify('normalized unique patient shown',/Élodie/i.test(await bridge().innerText()));
 await shot('name-confirmed-390');await returnHome(first,'Élodie');
 stage='repeat opening';
 for(let i=0;i<3;i++){
   const sess=await waitSession();
   await returnHome(sess,'Élodie');
 }
 stage='disabled fallback';
 await httpCall('owner disables fallback','/api/workstation/patient-session/config',{method:'PATCH',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({ownerPin:pin,fallbackMode:'disabled'}),status:200});
 const disabled=await waitSession();assert.equal(disabled.fallbackMode,'disabled');
 verify('disabled fallback has no toggle or fields',await root().locator('[data-station-fallback-toggle]').count()===0&&await root().locator('[data-station-fallback-form]').count()===0);
 await shot('fallback-disabled-390');await returnHome(disabled,'Élodie');
 stage='db check';
 const db=execFileSync(process.env.DC_PYTHON,['-c',`import os,sys,json
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    r=db.query(models.WorkstationPatientSession).filter_by(id=p['s']).one()
    assert r.patient_id is None and r.patient_access_id is None and r.purged_at is not None
    assert db.query(models.AuditLog).filter_by(resource_id=p['s'],action='STATION_PATIENT_FALLBACK_IDENTIFIED').count()==1
    assert db.query(models.WorkstationPatientSession).filter(models.WorkstationPatientSession.patient_id.isnot(None)).count()==0
print('PASS')
`],{input:JSON.stringify({s:first.sessionId}),encoding:'utf8',timeout:30000});verify('independent SQLCipher name fallback purge audit',db.trim().split('\n').at(-1)==='PASS');
 stage='complete';
}catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});if(d){try{await shot('failure-ui')}catch{}}}
finally{if(desktop)await desktop.close().catch(()=>{});if(browser)await browser.close().catch(()=>{});await new Promise(resolve=>proxy.close(()=>resolve()));fs.writeFileSync(path.join(evidence,'lot03-name-ui-results.json'),JSON.stringify(rows,null,2))}
assert(stage==='complete'&&rows.every(x=>x.pass),'LOT03 name UI incomplete or failed');
