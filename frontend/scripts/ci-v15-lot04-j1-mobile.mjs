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
const mark=label=>{rows.push({label,pass:true});console.log('LOT03_PATIENT_UI_CASE '+JSON.stringify(rows.at(-1)))};
const allowedPaths=new Set(['/api/auth/login','/api/auth/me','/api/mobile/bridge-pairing','/api/mobile/claim-token','/api/mobile/passkey/status','/api/mobile/passkey/registration/options','/api/mobile/passkey/registration/verify','/api/mobile/passkey/authentication/options','/api/mobile/passkey/authentication/verify','/api/mobile/passkey/enable','/api/mobile/passkey/platform-devices','/api/mobile/passkey/platform-approval','/api/mobile/passkey/platform-approval/claim','/api/mobile/passkey/platform-eligibility','/api/mobile/superadmin/clients','/api/mobile/superadmin/trial-codes','/api/mobile/superadmin/marketplace/overview']);
const observed=[];
let delayedIdentity=null;
const proxy=https.createServer({key:fs.readFileSync(path.join(lab,'tls.key')),cert:fs.readFileSync(path.join(lab,'tls.crt'))},(incoming,out)=>{
  if(incoming.headers.host!=='digitalcrown.local:8005'||!incoming.url?.startsWith('/')||incoming.url.startsWith('//')){out.writeHead(400).end();return;}
  const pathname=new URL(incoming.url,origin).pathname;
  const backend=pathname.startsWith('/api/')||pathname==='/health'||pathname.startsWith('/media/');
  const upstream=http.request({hostname:'127.0.0.1',port:backend?8008:5173,path:incoming.url,method:incoming.method,headers:{...incoming.headers,'x-forwarded-proto':'https','x-forwarded-host':'digitalcrown.local:8005'}},res=>{
    if(allowedPaths.has(pathname)||/^\/api\/mobile\/superadmin\/(?:trial-codes\/\d+\/(?:revocation-request|revocation-status|revocation-cancel|revoke)|revocation-requests(?:\/[0-9a-f-]+\/approve)?)$/.test(pathname))observed.push({method:incoming.method,path:pathname,status:res.statusCode,cacheNoStore:String(res.headers['cache-control']||'').includes('no-store'),originPresent:typeof incoming.headers.origin==='string',originMatches:incoming.headers.origin===origin});
    // Delay the actual upstream response on the existing pinned TLS browser path.
    const delay=delayedIdentity;
    if(delay&&incoming.method==='GET'&&pathname===delay.pathname&&!delay.started){
      delay.started=true;
      const chunks=[];
      res.on('data',chunk=>chunks.push(chunk));
      res.on('end',()=>{
        const body=Buffer.concat(chunks);
        delay.status=res.statusCode;
        try{
          const payload=JSON.parse(body.toString('utf8'));
          delay.captured=res.statusCode===200&&payload.status==='identified'&&payload.sessionId===delay.sessionId&&payload.displayName.includes('Many');
        }catch{delay.captured=false}
        void delay.release.then(()=>{
          if(out.destroyed){delay.settle(false);return}
          out.once('finish',()=>delay.settle(true));
          out.once('close',()=>delay.settle(out.writableFinished));
          out.writeHead(res.statusCode,res.headers);out.end(body);
        });
      });
      res.on('error',()=>{delay.settle(false);out.destroy()});
      return;
    }
    out.writeHead(res.statusCode,res.headers);res.pipe(out);
  });
  upstream.on('error',()=>{if(!out.headersSent)out.writeHead(502);out.end();});
  incoming.on('aborted',()=>upstream.destroy());incoming.pipe(upstream);
});

const check=(label,pass,extra={})=>{rows.push({label,pass:Boolean(pass),...extra});console.log('LOT03_PATIENT_UI_CASE '+JSON.stringify(rows.at(-1)));return pass};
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
 const p=await httpCall('create synthetic protected patient','/api/patients/',{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:'StationLock',date_naissance:'2000-01-01',sexe:'M'}),status:200});
 const patient=(await p.json()).id;assert(Number.isInteger(patient));
 const make=async(name,phone)=>{const r=await httpCall('synthetic patient '+name,'/api/patients/',{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:name,date_naissance:'2001-04-05',sexe:'M',telephone:phone}),status:200});return await r.json()};
 const zero=await make('Zero','0600000001'),one=await make('One','0600000002'),many=await make('Many','0600000003');
 const ids=JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',`import os,json,sys
from datetime import datetime
from backend import database,models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
assert database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin);out={}
with database.SessionLocal() as db:
    for key,which,hour in [('one','one',9),('many1','many',10),('many2','many',11)]:
        patient=db.query(models.Patient).filter_by(id=p[which]).one()
        assert patient.nom=='CI-SYNTHETIC'
        ap=models.Appointment(patient_id=patient.id,employer_id=patient.employer_id,praticien_id=patient.employer_id,datetime_start=datetime.now().replace(hour=hour,minute=0,second=0,microsecond=0),duration_minutes=30,motif='CI-SYNTHETIC',status=models.AppointmentStatus.PREVU)
        db.add(ap);db.flush();out[key]=ap.id
    db.commit()
print(json.dumps(out))
`],{input:JSON.stringify({one:one.id,many:many.id}),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
 const invite=await httpCall('issue local Companion invitation','/api/patient-companion/admin/patients/'+many.id+'/local-invitation',{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({relationship_type:'SELF'}),status:201});
 const pair=await httpCall('real Companion local pairing','/api/patient-companion/pair',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({manual_code:(await invite.json()).manual_code}),status:201});
 const companion=await pair.json();assert(companion.access_token&&companion.context.access_id);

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
 stage='pocket-document-cockpit';
 let pocketContext;
 try {
   const bl=await httpCall('Premium synthetic owner login','/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-other@example.com',password:process.env.DC_SYNTH_PASSWORD}),status:200});
   const bt=(await bl.json()).access_token;
   const bs=await httpCall('Premium owner workstation state','/api/workstation/state',{headers:{Authorization:'Bearer '+bt},status:200});
   const bc=bs.headers.getSetCookie().find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(bc);
   const B={Authorization:'Bearer '+bt,Cookie:bc.split(';')[0],'Content-Type':'application/json'};
   const bp=await httpCall('Premium synthetic document patient','/api/patients/',{method:'POST',headers:B,body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:'DocPocket',date_naissance:'2001-04-05',sexe:'M'}),status:200});
   const patientB=await bp.json();
   const generated=await fetch(api+'/api/documents/generate?archive=true&preview=false',{method:'POST',headers:B,body:JSON.stringify({type:'libre',patient_id:patientB.id,data:{title:'CI-SYNTHETIC',content:'CI-SYNTHETIC'},is_accounted:false}),signal:AbortSignal.timeout(30000)});
   const gen=await generated.json().catch(()=>null);
   const genMeta={label:'Pocket fixture archive generation',status:generated.status,hasPDF:typeof gen?.pdf_url==='string'};
   fs.writeFileSync(path.join(evidence,'lot04-pocket-fixture-observation.json'),JSON.stringify(genMeta));
   const bpair=await httpCall('Pocket real browser invitation','/api/mobile/bridge-pairing',{method:'POST',headers:B,body:JSON.stringify({target_user_id:patientB.employer_id,destination:'agenda'}),status:200});
   const issued=await bpair.json();assert(issued.contains_patient_data===false);
   pocketContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1,serviceWorkers:'block',userAgent:'Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'});
   await pocketContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
   const pocket=await pocketContext.newPage();
   const responses=[];
   pocket.on('response',r=>{const u=new URL(r.url());if(u.origin===origin&&u.pathname==='/api/mobile/snapshot')responses.push(r.status())});
   await pocket.goto(origin+'/mobile/onboarding');
   const code=pocket.getByLabel("Code d'appairage à 6 chiffres");await code.waitFor({timeout:30000});await code.fill(issued.token_code);
   const claimed=pocket.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:30000});
   await pocket.getByRole('button',{name:"Valider le code d'appairage"}).click();verify('Pocket real browser ECDH claim',(await claimed).status()===200);
   const shell=pocket.locator('[data-dc-mobile-shell]');await shell.waitFor({timeout:45000});
   await pocket.bringToFront();
   const end=Date.now()+20000;while(!responses.includes(200)){assert(Date.now()<end);await sleep(100)}
   await pocket.waitForFunction(()=>{const s=document.querySelector('[data-dc-mobile-shell]'),b=document.querySelector('[data-mobile-nav-item="patients"]');return s?.getAttribute('data-pocket-read-status')==='ready'&&b&&!b.disabled&&document.hasFocus()},{},{timeout:20000});
   await sleep(1000);await shell.locator('[data-mobile-nav-item="patients"]').tap({timeout:30000});
   const search=pocket.locator('[data-mobile-patient-search]');await search.waitFor({timeout:30000});await search.getByPlaceholder('Nom, téléphone ou n° dossier').fill('DocPocket');
   const result=search.getByRole('button').filter({hasText:/DocPocket/i}).first();await result.waitFor({timeout:30000});await result.click();
   const cockpit=pocket.locator('[data-mobile-patient-cockpit]');await cockpit.getByRole('heading',{name:/DocPocket/i}).waitFor({timeout:30000});
   const last=cockpit.getByRole('button',{name:/Dernier document/i});await last.waitFor({timeout:10000});
   const meta={label:'Pocket actual document cockpit entry',lastDocumentEnabled:await last.isEnabled(),createDocumentButtonCount:await cockpit.getByRole('button',{name:/Créer un document|Nouveau document/i}).count()};
   fs.writeFileSync(path.join(evidence,'lot04-pocket-ui-observation.json'),JSON.stringify(meta));
   verify('Pocket authorized document cockpit visible',await last.isVisible());
   await pocket.screenshot({path:path.join(evidence,'before-pocket-document-cockpit-390.png'),animations:'disabled',mask:[pocket.locator('input,textarea'),pocket.locator('img[src^="data:image/png;base64,"]')]});
 } catch(e) {check('Pocket mobile baseline incomplete',false,{errorType:e?.name||'Error'});}
 finally {if(pocketContext)await pocketContext.close().catch(()=>{});}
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
 await httpCall('enable phone DOB with owner PIN','/api/workstation/patient-session/config',{method:'PATCH',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({ownerPin:pin,fallbackMode:'phone_dob'}),status:200});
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
 const waitSession=async(action='appointment')=>{
   const before=creationRequests.length;
   const created=d.waitForResponse(r=>new URL(r.url()).pathname===sessionPath&&r.request().method()==='POST',{timeout:30000});
   await kiosk().locator('[data-station-action="'+action+'"]').click();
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
 const fallback=async(phone,label,target=bridge())=>{await root().locator('[data-station-fallback-toggle]').click();const form=root().locator('[data-station-fallback-form]');await form.getByLabel('Téléphone',{exact:true}).fill(phone);await form.getByLabel('Date de naissance',{exact:true}).fill('2001-04-05');const result=d.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/fallback')&&r.request().method()==='POST',{timeout:30000});await form.getByRole('button',{name:'Confirmer mon identité'}).click();verify(label,(await result).status()===200);await target.waitFor({timeout:30000})};
 const returnHome=async(s,prior)=>{const purged=d.waitForResponse(r=>new URL(r.url()).pathname===sessionPath+'/'+s.sessionId+'/purge'&&r.request().method()==='POST',{timeout:30000});await d.getByRole('button',{name:'Retour à l’accueil',exact:true}).click();await kiosk().waitFor({timeout:30000});verify('return home purges prior identity',(await purged).status()===204);verify('previous identity absent from home',!(await kiosk().innerText()).includes(prior));const r=await d.evaluate(async p=>{const x=await fetch(p,{credentials:'include',cache:'no-store'});return {code:x.status,data:await x.json()}},sessionPath+'/'+s.sessionId);verify('server confirms prior session expired',r.code===200&&r.data.status==='expired'&&!('displayName' in r.data))};
 stage='zero appointment';
 await d.setViewportSize({width:390,height:844});
 const z=await waitSession();await shot('zero-qr-390');
 await fallback('0600000001','zero patient fallback accepted');
 await bridge().locator('[data-station-staff-notified]').waitFor({timeout:30000});
 verify('zero appointments displays staff notification',await bridge().locator('[data-station-no-appointment]').isVisible());await shot('zero-assistance-390');
 await returnHome(z,'Zero');
 stage='single appointment';
 await d.setViewportSize({width:430,height:900});
 const o=await waitSession();await fallback('0600000002','single patient fallback accepted');
 const ob=bridge().locator('[data-station-appointment-id]');await ob.first().waitFor({timeout:30000});
 verify('single appointment selected by default',await ob.count()===1&&await ob.first().getAttribute('aria-pressed')==='true'&&await ob.first().getAttribute('data-station-appointment-id')===String(ids.one));await shot('single-ready-430');
 await bridge().getByRole('button',{name:'Confirmer mon arrivée'}).click();await confirmed().waitFor({timeout:30000});await shot('single-confirmed-430');verify('single confirmation shown',await confirmed().getByRole('heading',{name:'Arrivée confirmée'}).isVisible());await returnHome(o,'One');
 stage='companion-document-browser';
 let phoneContext;
 try {
   const inv=await httpCall('Companion phone document invitation','/api/patient-companion/admin/patients/'+one.id+'/local-invitation',{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({relationship_type:'SELF'}),status:201});
   const invitation=await inv.json();assert(invitation.manual_code);
   phoneContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1,serviceWorkers:'block',acceptDownloads:true});
   await phoneContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
   const phone=await phoneContext.newPage();await phone.goto(origin+'/companion');
   const input=phone.getByLabel('Code manuel');await input.waitFor({timeout:30000});await input.fill(invitation.manual_code);
   const paired=phone.waitForResponse(r=>new URL(r.url()).pathname==='/api/patient-companion/pair'&&r.request().method()==='POST',{timeout:30000});
   await phone.locator('[data-pc00-pair-manual]').click();
   const pairingReply=await paired;
   const pairingBody=await pairingReply.json().catch(()=>({}));
   const allowlistedReasons=new Map([['Protection OS des clés distantes indisponible sur ce cabinet.','OS_KEY_PROTECTION_UNAVAILABLE'],['Invitation invalide ou expirée.','INVALID_INVITATION'],['Configuration relay Patient Companion incomplète.','RELAY_CONFIGURATION_INCOMPLETE'],['Invitation déjà traitée.','INVITATION_CONSUMED']]);
   const pairingDiagnostic={status:pairingReply.status(),reason:pairingReply.status()===201?'PAIRED':allowlistedReasons.get(pairingBody.detail)||'UNCLASSIFIED',remoteKeysRequested:!!pairingReply.request().postDataJSON()?.remote_keys};
   fs.writeFileSync(path.join(evidence,'lot04-companion-pairing-diagnostic.json'),JSON.stringify(pairingDiagnostic));
   console.log('LOT04_COMPANION_PAIRING_DIAGNOSTIC '+JSON.stringify(pairingDiagnostic));
   verify('Companion real browser pairing',pairingReply.status()===201);
   // Allow encrypted local vault to finish saving before opening the actual Station handoff.
   await phone.locator('[data-pc00-pair-manual]').waitFor({state:'hidden',timeout:30000});await sleep(1500);
   const docSession=await waitSession('documents');
   const claim=phone.waitForResponse(r=>new URL(r.url()).pathname===sessionPath+'/claim'&&r.request().method()==='POST',{timeout:30000});
   await phone.goto(docSession.handoffUrl);verify('Companion real browser Station claim',(await claim).status()===200);
   const panel=phone.locator('[data-pc-station-documents]');await panel.waitFor({timeout:30000});
   const download=panel.locator('[data-pc-presence-receipt-download="'+ids.one+'"]');await download.waitFor({timeout:30000});
   await phone.screenshot({path:path.join(evidence,'before-companion-documents-390.png'),animations:'disabled',mask:[phone.locator('input,textarea'),phone.locator('img[src^="data:image/png;base64,"]')]});
   const reply=phone.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/documents/presence-receipt/'+ids.one),{timeout:30000});
   await download.click();const response=await reply;const bytes=await response.body();
   verify('Companion actual browser PDF retrieval',response.status()===200&&bytes.subarray(0,5).toString()==='%PDF-'&&String(response.headers()['cache-control']).includes('no-store'));
   await returnHome(docSession,'One');
 } catch(e){check('Companion browser document baseline incomplete',false,{errorType:e?.name||'Error'});}
 finally {if(phoneContext)await phoneContext.close().catch(()=>{});}
 stage='multiple appointment genuine companion';
 await d.setViewportSize({width:768,height:900});
 const m=await waitSession();const raw=new URL(m.handoffUrl).searchParams.get('stationSession');assert(raw);
 await httpCall('genuine companion claim of browser session',sessionPath+'/claim',{method:'POST',headers:{Authorization:'Bearer '+companion.access_token,'Content-Type':'application/json'},body:JSON.stringify({token:raw,accessId:companion.context.access_id}),status:200});
 await bridge().waitFor({timeout:30000});const mb=bridge().locator('[data-station-appointment-id]');await mb.first().waitFor({timeout:30000});
 verify('multiple choices exactly scoped',await mb.count()===2&&await mb.nth(0).getAttribute('data-station-appointment-id')===String(ids.many1)&&await mb.nth(1).getAttribute('data-station-appointment-id')===String(ids.many2));
 const confirm=bridge().getByRole('button',{name:'Confirmer mon arrivée'});
 verify('no implicit selection for multiple',await confirm.isDisabled());await shot('multiple-unselected-768');
 await mb.nth(1).click();verify('explicit second appointment selected',await mb.nth(1).getAttribute('aria-pressed')==='true'&&!(await confirm.isDisabled()));await confirm.click();await confirmed().waitFor({timeout:30000});await shot('multiple-confirmed-768');await returnHome(m,'Many');
 stage='offline identity and arrival recovery';
 await d.setViewportSize({width:390,height:844});
 const interrupted=await waitSession();
 await fallback('0600000003','offline fixture identity established');
 const interruptedChoices=bridge().locator('[data-station-appointment-id]');
 await interruptedChoices.first().waitFor({timeout:30000});
 const unarrived=bridge().locator('[data-station-appointment-id="'+ids.many1+'"]');
 await unarrived.click();
 verify('offline test targets remaining scheduled appointment',await unarrived.getAttribute('aria-pressed')==='true');
 await shot('station-before-offline-390');
 // First deny the arrival transport without changing navigator.onLine.
 const failedArrival='**/api/workstation/patient-session/*/appointments/*/arrive';
 await d.route(failedArrival,route=>route.abort('internetdisconnected'));
 await bridge().getByRole('button',{name:'Confirmer mon arrivée'}).click();
 await bridge().getByRole('alert').getByText('Arrivée non confirmée. Prévenez l’équipe d’accueil.',{exact:true}).waitFor({timeout:30000});
 verify('failed arrival transport never produces false confirmation',await confirmed().count()===0);
 await d.unroute(failedArrival);
 // Real Chromium offline event must erase private state without a return-home click.
 await desktop.setOffline(true);
 await root().getByRole('alert').getByText('Connexion à la session interrompue.',{exact:true}).waitFor({timeout:10000});
 verify('offline immediately removes identity and appointment actions',await bridge().count()===0&&await confirmed().count()===0&&await d.locator('[data-station-appointment-id]').count()===0&&await root().locator('img,input').count()===0&&!(await d.locator('[data-workstation-experience="station"]').innerText()).includes('Many'));
 await shot('station-offline-arrival-390');
 await desktop.setOffline(false);
 await sleep(2000);
 verify('reconnection alone cannot restore old identity',await root().getByRole('alert').isVisible()&&await bridge().count()===0&&await confirmed().count()===0);
 await desktop.setOffline(true);
 await d.getByRole('button',{name:'Retour à l’accueil',exact:true}).click();
 await kiosk().waitFor({timeout:30000});
 verify('offline return home removes previous identity and appointment UI',!(await kiosk().innerText()).includes('Many')&&await bridge().count()===0&&await confirmed().count()===0);
 await shot('station-offline-home-390');
 await desktop.setOffline(false);
 const replacement=await waitSession();
 verify('reconnected Station creates distinct session',replacement.sessionId!==interrupted.sessionId);
 const old=await d.evaluate(async p=>{const r=await fetch(p,{credentials:'include',cache:'no-store'});return {code:r.status,data:await r.json()}},sessionPath+'/'+interrupted.sessionId);
 verify('previous offline identity cannot return after new session',old.code===200&&old.data.status==='expired'&&!('displayName' in old.data));
 await fallback('0600000001','new patient identity after network recovery');
 await bridge().locator('[data-station-staff-notified]').waitFor({timeout:30000});
 verify('recovery displays new patient only',(await bridge().innerText()).includes('Zero')&&!(await bridge().innerText()).includes('Many'));
 await shot('station-reconnected-new-identity-390');
 await returnHome(replacement,'Zero');
 stage='silent server loss';
 const silent=await waitSession();
 await fallback('0600000003','silent outage fixture identity established');
 await bridge().locator('[data-station-appointment-id]').first().waitFor({timeout:30000});
 const silentPath=sessionPath+'/'+silent.sessionId;
 let release,settleDelivery;
 const heldUntil=new Promise(resolve=>{release=resolve});
 const delivery=new Promise(resolve=>{settleDelivery=resolve});
 const delay={pathname:silentPath,sessionId:silent.sessionId,started:false,captured:false,status:null,release:heldUntil,settle:settleDelivery};
 delayedIdentity=delay;
 try{
   await root().getByRole('alert').getByText('Connexion à la session interrompue.',{exact:true}).waitFor({timeout:10000});
   verify('silent status outage detected while browser stays online',delay.captured&&await d.evaluate(()=>navigator.onLine));
   verify('silent status timeout clears identity and actions',await bridge().count()===0&&await confirmed().count()===0&&!(await d.locator('[data-workstation-experience="station"]').innerText()).includes('Many'));
   await shot('station-silent-timeout-390');
   const browserReply=d.waitForResponse(r=>new URL(r.url()).pathname===silentPath&&r.request().method()==='GET',{timeout:8000});
   release();
   const delivered=await Promise.race([delivery,sleep(4000).then(()=>false)]);
   const reply=await browserReply;
   const stale=await reply.json();
   verify('genuine identified response captured before discard and delivered after deadline',delay.captured&&delivered&&reply.status()===200&&stale.status==='identified'&&stale.sessionId===silent.sessionId&&stale.displayName.includes('Many'));
   await sleep(2000);
   verify('late identified response cannot restore discarded identity',await root().getByRole('alert').isVisible()&&await bridge().count()===0&&await confirmed().count()===0&&!(await d.locator('[data-workstation-experience="station"]').innerText()).includes('Many'));
 }finally{
   release();delayedIdentity=null;
   console.log('LOT03_DELAY_DIAGNOSTIC '+JSON.stringify({started:delay.started,captured:delay.captured,status:delay.status}));
 }
 await d.getByRole('button',{name:'Retour à l’accueil',exact:true}).click();
 await kiosk().waitFor({timeout:30000});
 stage='document identity offline';
 const doc=await waitSession('documents');
 const docPanel=d.locator('[data-station-documents-identity-confirmed]');
 await fallback('0600000001','document identity established',docPanel);
 verify('document patient identity visible before outage',(await docPanel.innerText()).includes('Zero'));
 await shot('station-doc-before-offline-390');
 await desktop.setOffline(true);
 await root().getByRole('alert').getByText('Connexion à la session interrompue.',{exact:true}).waitFor({timeout:10000});
 verify('document identity and options cleared on offline',await docPanel.count()===0&&await root().locator('img,input').count()===0&&!(await d.locator('[data-workstation-experience="station"]').innerText()).includes('Zero'));
 await shot('station-doc-offline-390');
 await desktop.setOffline(false);
 await sleep(1800);
 verify('document identity does not return on reconnect',await docPanel.count()===0&&await root().getByRole('alert').isVisible());
 await d.getByRole('button',{name:'Retour à l’accueil',exact:true}).click();await kiosk().waitFor({timeout:30000});
 stage='idle return';
 await d.setViewportSize({width:1280,height:900});const idle=await waitSession();await fallback('0600000001','idle identity confirmed');await bridge().locator('[data-station-staff-notified]').waitFor({timeout:30000});
 const start=performance.now();await kiosk().waitFor({timeout:75000});verify('real idle timeout returns home',performance.now()-start>=45000&&!(await kiosk().innerText()).includes('Zero'));await shot('idle-home-1280');
 const expired=await d.evaluate(async p=>{const r=await fetch(p,{credentials:'include',cache:'no-store'});return await r.json()},sessionPath+'/'+idle.sessionId);verify('idle identity server purge',expired.status==='expired'&&!('displayName' in expired));
 stage='db check';
 const db=execFileSync(process.env.DC_PYTHON,['-c',`import os,sys,json
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    for key,state in [('one','EN_SALLE_ATTENTE'),('many1','PREVU'),('many2','EN_SALLE_ATTENTE')]:
        r=db.query(models.Appointment).filter_by(id=p[key]).one()
        assert r.status==getattr(models.AppointmentStatus,state) and r.ticket_number is None
    assert db.query(models.WorkstationPatientSession).filter(models.WorkstationPatientSession.patient_id.isnot(None)).count()==0
print('PASS')
`],{input:JSON.stringify(ids),encoding:'utf8',timeout:30000});verify('independent SQLCipher selected arrivals and scrubbed identities',db.trim().split('\n').at(-1)==='PASS');
 stage='complete';
}catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});if(d){try{await shot('failure-ui')}catch{}}}
finally{if(desktop)await desktop.close().catch(()=>{});if(browser)await browser.close().catch(()=>{});await new Promise(resolve=>proxy.close(()=>resolve()));fs.writeFileSync(path.join(evidence,'lot04-j1-mobile-results.json'),JSON.stringify(rows,null,2))}
assert(stage==='complete'&&rows.every(x=>x.pass),'LOT03 patient UI incomplete or failed');
