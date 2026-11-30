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
const mark=label=>{rows.push({label,pass:true});console.log('LOT03_WALL_UI_CASE '+JSON.stringify(rows.at(-1)))};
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

const check=(label,pass,extra={})=>{rows.push({label,pass:Boolean(pass),...extra});console.log('LOT03_WALL_UI_CASE '+JSON.stringify(rows.at(-1)));return pass};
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
 const p=await httpCall('synthetic wall patient','/api/patients/',{method:'POST',headers:{...A,'Content-Type':'application/json'},body:JSON.stringify({nom:'CI-SYNTHETIC',prenom:'PrivateSentinel',date_naissance:'2001-04-05',sexe:'F',telephone:'0600000001'}),status:200});const patient=await p.json();
 const ids=JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',`import os,json,sys
from datetime import datetime
from backend import database,models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin);out=[]
with database.SessionLocal() as db:
    cfg=db.query(models.CabinetConfig).filter_by(owner_id=p['owner']).one()
    assert models.CabinetConfig.__table__.c.wall_display_identity_mode.default.arg=='number_only'
    cfg.wall_display_identity_mode='full_name'
    for i in range(10):
        ap=models.Appointment(patient_id=p['patient'],employer_id=p['owner'],praticien_id=p['owner'],datetime_start=datetime.now().replace(hour=9,minute=0,second=0,microsecond=0),duration_minutes=30,motif='PRIVATE-MOTIF',notes='PRIVATE-NOTES',status=models.AppointmentStatus.EN_SALLE_ATTENTE,ticket_number=101+i)
        db.add(ap);db.flush();out.append(ap.id)
    db.commit()
print(json.dumps(out))
`],{input:JSON.stringify({owner:patient.employer_id,patient:patient.id}),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
 const staff=async(email)=>{const r=await httpCall('synthetic staff login','/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD}),status:200});return {Authorization:'Bearer '+(await r.json()).access_token,Cookie:A.Cookie}};
 const deniedStaff=await staff('ci-restricted@example.com'),allowedStaff=await staff('ci-stock-reader@example.com');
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

 stage='wall display';
 await d.goto(origin+'/station/wall');const wall=()=>d.locator('[data-workstation-experience="station-wall"]');
 await d.locator('[data-wall-state="waiting"]').waitFor({timeout:30000});
 const snapshot=await d.evaluate(async()=>{const r=await fetch('/api/workstation/wall-display',{credentials:'include',cache:'no-store'});return {status:r.status,body:await r.json()}});
 verify('legacy full_name setting cannot disclose identity in public API',snapshot.status===200&&snapshot.body.identityMode==='number_only'&&snapshot.body.entries.length===8&&snapshot.body.entries.every(e=>e.identityLabel===null));
 const privateFree=async()=>!/(PrivateSentinel|CI-SYNTHETIC|PRIVATE-MOTIF|PRIVATE-NOTES|0600000001)/i.test(await wall().innerText());
 for(const [width,height] of [[390,844],[430,900],[768,900],[1280,900]]){
   await d.setViewportSize({width,height});
   verify('number-only waiting layout '+width,await wall().locator('text=N° de file').count()===8&&await privateFree()&&await d.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await shot('wall-waiting-'+width);
 }
 verify('sound defaults off',await wall().getByRole('button',{name:'Activer le son'}).getAttribute('aria-pressed')==='false');
 stage='wall keyboard and text scale';
 await d.keyboard.press('Tab');
 verify('Wall sound button reachable with keyboard and visible focus',await wall().getByRole('button',{name:'Activer le son'}).evaluate(el=>document.activeElement===el&&el.matches(':focus-visible')));
 for(const [width,height] of [[390,844],[1280,900]]){
   await d.setViewportSize({width,height});
   const normal=await wall().locator('h1').evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
   await d.evaluate(()=>{const root=document.documentElement;root.style.fontSize=(2*parseFloat(getComputedStyle(root).fontSize))+'px'});
   const doubled=await wall().locator('h1').evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
   verify('Wall text scaling 200 percent '+width,doubled>=normal*1.99&&await d.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)&&await wall().getByRole('button',{name:'Activer le son'}).isVisible()&&await wall().locator('text=N° de file').count()===8);
   await shot('wall-text-200-'+width);
   await d.evaluate(()=>{document.documentElement.style.removeProperty('font-size')});
 }
 stage='wall call';
 const endpoint='/api/workstation/wall-display/appointments/'+ids[0]+'/call';
 await httpCall('staff without agenda permission denied',endpoint,{method:'POST',headers:{...deniedStaff,'Content-Type':'application/json'},body:JSON.stringify({}),status:403});
 verify('denied staff causes no displayed call',await wall().getAttribute('data-wall-state')==='waiting');
 const called=await httpCall('staff with agenda permission can call',endpoint,{method:'POST',headers:{...allowedStaff,'Content-Type':'application/json'},body:JSON.stringify({}),status:200});
 const callBody=await called.json();verify('call response never discloses identity under full_name legacy setting',callBody.ticketNumber===101&&callBody.identityLabel===null);
 await d.locator('[data-wall-state="calling"]').waitFor({timeout:10000});
 verify('call accessible and no identity leakage',await wall().locator('[aria-live="assertive"]').count()===1&&await wall().getByText('N° 101',{exact:true}).isVisible()&&await privateFree());
 await shot('wall-call-1280');await d.setViewportSize({width:390,height:844});await shot('wall-call-390');
 await d.locator('[data-wall-state="waiting"]').waitFor({timeout:28000});
 verify('call disappears at real deadline',await wall().getByText('N° 101',{exact:true}).count()===0&&await privateFree());
 await shot('wall-expired-390');
 stage='wall network interruption';
 const second=await httpCall('staff triggers second call for outage test','/api/workstation/wall-display/appointments/'+ids[1]+'/call',{method:'POST',headers:{...allowedStaff,'Content-Type':'application/json'},body:JSON.stringify({}),status:200});
 const secondBody=await second.json();assert.equal(secondBody.ticketNumber,102);assert.equal(secondBody.identityLabel,null);
 await d.locator('[data-wall-state="calling"]').waitFor({timeout:10000});
 verify('second call active before actual network interruption',await wall().getByText('N° 102',{exact:true}).isVisible());
 await shot('wall-before-offline-390');
 await desktop.setOffline(true);
 await d.locator('[data-wall-state="unavailable"]').waitFor({timeout:15000});
 verify('offline Wall shows unavailable, not stale call or waiting tickets',await wall().getByRole('status').getByText('Affichage momentanément indisponible').isVisible()&&await wall().locator('[aria-live="assertive"]').count()===0&&await wall().locator('text=N° de file').count()===0&&await privateFree());
 await shot('wall-offline-390');
 const expiry=Date.parse(secondBody.expiresAt);assert(Number.isFinite(expiry));
 await sleep(Math.max(0,expiry-Date.now())+1000);
 verify('expired call remains absent while disconnected',await wall().getAttribute('data-wall-state')==='unavailable'&&await wall().getByText('N° 102',{exact:true}).count()===0);
 await desktop.setOffline(false);
 await d.locator('[data-wall-state="waiting"]').waitFor({timeout:20000});
 verify('network recovery restores fresh waiting state without expired call',await wall().getByText('N° 102',{exact:true}).count()===0&&await wall().locator('text=N° de file').count()===8&&await privateFree());
 await shot('wall-reconnected-390');
 stage='wall persisted audit';
 const db=execFileSync(process.env.DC_PYTHON,['-c',`import os,json,sys
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    events=db.query(models.AuditLog).filter_by(action='STATION_WALL_PATIENT_CALLED').all()
    assert len(events)==2 and {e.resource_id for e in events}=={str(p['id']),str(p['second'])}
    for event in events:
        user=db.query(models.User).filter_by(id=event.user_id).one()
        assert user.email=='ci-stock-reader@example.com'
print('PASS')
`],{input:JSON.stringify({id:ids[0],second:ids[1]}),encoding:'utf8',timeout:30000});verify('SQLCipher exactly two permitted staff call audits, no replay',db.trim().split('\n').at(-1)==='PASS');
 stage='complete';
}catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});if(d){try{await shot('failure-ui')}catch{}}}
finally{if(desktop)await desktop.close().catch(()=>{});if(browser)await browser.close().catch(()=>{});await new Promise(resolve=>proxy.close(()=>resolve()));fs.writeFileSync(path.join(evidence,'lot03-wall-ui-results.json'),JSON.stringify(rows,null,2))}
assert(stage==='complete'&&rows.every(x=>x.pass),'LOT03 Wall UI incomplete or failed');
