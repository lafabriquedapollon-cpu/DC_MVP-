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
const mark=label=>{rows.push({label,pass:true});console.log('LOT03_UI_CASE '+JSON.stringify(rows.at(-1)))};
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

const check=(label,pass,extra={})=>{rows.push({label,pass:Boolean(pass),...extra});console.log('LOT03_UI_CASE '+JSON.stringify(rows.at(-1)));return pass};
const httpCall=async(label,p,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(api+p,{method,headers,body,signal:AbortSignal.timeout(20000)});
 check(label,r.status===status,{status:r.status,expected:status});
 assert.equal(r.status,status,label);
 return r;
};

const shot=async(name)=>d.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled',mask:[d.locator('input,textarea')]});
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
 stage='route-boundary';
 for(const route of ['/hub?select=1','/patients/'+patient,'/control-center']){
   await d.goto(origin+route);await kiosk().waitFor({timeout:30000});
   verify('locked route redirected '+route.split('?')[0].replace(/\d+$/,'fixture'),new URL(d.url()).pathname==='/station');
 }
 verify('locked browser API read denied',await requestStatus('/api/patients/')===423);
 await shot('locked-redirect-1280');
 stage='kiosk-language';
 for(const width of [390,430,768,1280]){
   await d.setViewportSize({width,height:900});
   for(const [lang,label,dir] of [['fr','Français','ltr'],['ar','العربية','rtl'],['en','English','ltr']]){
     await kiosk().getByRole('button',{name:label,exact:true}).click();
     const ok=await kiosk().evaluate((el,{lang,dir})=>el.lang===lang&&el.dir===dir&&el.querySelectorAll('[data-station-action]').length===3&&document.documentElement.scrollWidth<=innerWidth+1,{lang,dir});
     verify('home language/layout '+lang+' '+width,ok);
     verify('language button pressed '+lang+' '+width,await kiosk().getByRole('button',{name:label,exact:true}).getAttribute('aria-pressed')==='true');
     await shot('home-'+lang+'-'+width);
     const normal=await kiosk().locator('h1').evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
     await d.evaluate(()=>{const root=document.documentElement;root.style.fontSize=(2*parseFloat(getComputedStyle(root).fontSize))+'px'});
     const scaleOK=await kiosk().evaluate((el,normal)=>{
       const heading=el.querySelector('h1');
       const actions=[...el.querySelectorAll('[data-station-action]')];
       return parseFloat(getComputedStyle(heading).fontSize)>=normal*1.99
         && document.documentElement.scrollWidth<=innerWidth+1
         && [heading,...actions].every(node=>{const r=node.getBoundingClientRect();return r.width>0&&r.left>=-1&&r.right<=innerWidth+1&&node.scrollWidth<=node.clientWidth+1})
         && actions.length===3;
     },normal);
     verify('Station text 200 percent '+lang+' '+width,scaleOK);
     await shot('home-text200-'+lang+'-'+width);
     await d.evaluate(()=>document.documentElement.style.removeProperty('font-size'));
   }
 }
 await kiosk().getByRole('button',{name:'Français',exact:true}).click();
 await d.setViewportSize({width:1280,height:900});
 stage='keyboard navigation';
 await kiosk().getByRole('button',{name:'Digital Crown',exact:true}).focus();
 for(const name of ['Français','العربية','English']){
   await d.keyboard.press('Tab');
   verify('keyboard language focus '+name,await kiosk().getByRole('button',{name,exact:true}).evaluate(el=>document.activeElement===el&&el.matches(':focus-visible')));
 }
 for(const action of ['appointment','documents','help']){
   await d.keyboard.press('Tab');
   verify('keyboard action focus '+action,await kiosk().locator('[data-station-action="'+action+'"]').evaluate(el=>document.activeElement===el&&el.matches(':focus-visible')));
 }
 await shot('station-keyboard-focus-1280');
 stage='escape-ui';
 await d.keyboard.press('Control+Alt+h');
 const gate=d.locator('[data-station-admin]');await gate.waitFor({timeout:10000});
 await gate.getByLabel('PIN propriétaire').fill(wrong);
 const bad=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/station/escape'&&r.request().method()==='POST',{timeout:30000});
 await gate.getByRole('button',{name:'Autoriser l’accès au Hub'}).click();verify('wrong PIN UI refused',(await bad).status()===403);
 await gate.getByRole('status').waitFor({timeout:10000});verify('wrong PIN keeps locked',await requestStatus('/api/patients/')===423);
 await shot('escape-denied-1280');
 await gate.getByLabel('PIN propriétaire').fill(pin);
 const good=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/station/escape'&&r.request().method()==='POST',{timeout:30000});
 await gate.getByRole('button',{name:'Autoriser l’accès au Hub'}).click();const response=await good;verify('correct PIN UI accepted',response.status()===200);const escape=await response.json();assert(escape.expiresInSeconds===300);
 await d.waitForURL(u=>u.pathname==='/hub',{timeout:30000});
 verify('authorized browser protected read',await requestStatus('/api/patients/')===200);
 const start=performance.now();
 const hub=d.locator('[data-v15-hub][data-hub-server-state="ready"]');
 await hub.waitFor({timeout:30000});
 verify('authorized Hub real server ready and three experience cards',await hub.locator('[data-hub-experience]').count()===3&&await hub.locator('[data-hub-offline]').count()===0);
 await shot('escape-authorized-1280');
 await sleep(15000);
 verify('Hub remains stable after escape without premature redirect',new URL(d.url()).pathname==='/hub'&&await hub.isVisible()&&await requestStatus('/api/patients/')===200);
 await shot('escape-hub-stable-1280');
 stage='real-ui-expiry';
 await kiosk().waitFor({timeout:330000});
 verify('expiry returns browser to station',new URL(d.url()).pathname==='/station'&&Date.now()/1000>=escape.expiresAt&&performance.now()-start>=280000);
 verify('expired browser protected read denied',await requestStatus('/api/patients/')===423);
 await shot('expiry-station-1280');
 await httpCall('independent owner unaffected','/api/patients/',{headers:A,status:200});
 stage='complete';
} catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});if(d){try{await shot('failure-ui')}catch{}}}
finally{
 if(desktop)await desktop.close().catch(()=>{});
 if(browser)await browser.close().catch(()=>{});
 await new Promise(resolve=>proxy.close(()=>resolve()));
 fs.writeFileSync(path.join(evidence,'lot03-station-ui-results.json'),JSON.stringify(rows,null,2));
}
assert(stage==='complete'&&rows.every(x=>x.pass),'LOT03 UI incomplete or failed');
