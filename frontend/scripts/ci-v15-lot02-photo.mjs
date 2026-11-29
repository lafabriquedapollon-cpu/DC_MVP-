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
const mark=label=>{rows.push({label,pass:true});console.log('LOT02_PHOTO_CASE '+JSON.stringify(rows.at(-1)))};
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

const check=(label,pass,extra={})=>{rows.push({label,pass:Boolean(pass),...extra});console.log('LOT02_PHOTO_CASE '+JSON.stringify(rows.at(-1)));return pass};
const httpCall=async(label,p,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(api+p,{method,headers,body,signal:AbortSignal.timeout(20000)});
 check(label,r.status===status,{status:r.status,expected:status});
 assert.equal(r.status,status,label);
 return r;
};
const jsonBody=x=>JSON.stringify(x);
const jsonHeaders=h=>({...h,'Content-Type':'application/json'});
const login=async(email,register=true)=>{
 const r=await httpCall('synthetic login '+email.split('@')[0],'/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD}),status:200});
 const b=await r.json();assert(b.access_token);
 const h={Authorization:'Bearer '+b.access_token};
 if(!register)return h;
 const s=await httpCall('workstation registration '+email.split('@')[0],'/api/workstation/state',{headers:h,status:200});
 const c=s.headers.getSetCookie().find(x=>x.startsWith('dc_workstation=')&&/httponly/i.test(x));assert(c);
 return {...h,Cookie:c.split(';')[0]};
};
const create=async(h,name)=>{
 const r=await httpCall('create '+name,'/api/patients/',{method:'POST',headers:jsonHeaders(h),body:jsonBody({nom:'CI-SYNTHETIC',prenom:name,date_naissance:'2000-01-01',sexe:'M'}),status:200});
 const x=await r.json();assert(Number.isInteger(x.id));return x;
};
const photo=x=>'/api/patients/'+x.id+'/photo';
const fixture=name=>fs.readFileSync(path.join(lab,name+'.png'));
const upload=async(label,h,x,buf,status,mime='image/png')=>{
 const f=new FormData();f.append('file',new Blob([buf],{type:mime}),'synthetic.png');
 return httpCall(label,photo(x),{method:'POST',headers:h,body:f,status});
};
const read=async(label,h,x,status)=>{
 const r=await httpCall(label,photo(x),{headers:h,status});
 if(status!==200)return null;
 assert.equal(r.headers.get('content-type'),'image/jpeg');
 assert((r.headers.get('cache-control')||'').includes('no-store'));
 assert.equal(r.headers.get('x-content-type-options'),'nosniff');
 const bytes=Buffer.from(await r.arrayBuffer());assert(bytes[0]===255&&bytes[1]===216);
 return bytes;
};
const shot=async(page,name)=>{await page.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled',mask:[page.locator('input,textarea')]})};
const pixel=async(locator)=>locator.evaluate(async el=>{
 const img=el.tagName==='IMG'?el:el.querySelector('img');
 if(!img)return null;
 if(!img.complete||!img.naturalWidth)return null;
 const c=document.createElement('canvas');c.width=1;c.height=1;const ctx=c.getContext('2d');ctx.drawImage(img,0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3)
});
const expectColor=async(label,loc,color)=>{
 let p=null;
 for(let i=0;i<30;i++){p=await pixel(loc).catch(()=>null);if(p&&p[color]>180&&p.every((v,j)=>j===color||v<75)){check(label,true);return true}await sleep(250)}
 check(label,false,{observed:p,expectedChannel:color});return false;
};
const expectInitials=async(label,loc)=>{
 let ok=false;for(let i=0;i<30;i++){ok=await loc.locator('img').count()===0&&await loc.isVisible();if(ok)break;await sleep(250)}
 check(label,ok);
};
try {
 stage='api-baseline';
 const A=await login('ci-owner@example.com'), C=await login('ci-other@example.com'), R={...await login('ci-restricted@example.com',false),Cookie:A.Cookie};
 const a=await create(A,'FixtureA'),b=await create(A,'FixtureB'),c=await create(C,'FixtureC');
 assert.equal(a.employer_id,b.employer_id);assert.notEqual(a.employer_id,c.employer_id);mark('three distinct patient identities across two cabinets');
 await read('empty profile returns 404',A,a,404);
 await upload('B add green photo',A,b,fixture('green'),200);
 await upload('C add blue photo',C,c,fixture('blue'),200);
 const old=await read('B initial JPEG',A,b,200),other=await read('C initial JPEG',C,c,200);
 assert(!old.equals(other));mark('independent media bytes B and C');
 await upload('B replace with red photo',A,b,fixture('red'),200);
 const latest=await read('B replacement JPEG',A,b,200);assert(!latest.equals(old));mark('replacement changes delivered bytes');
 await upload('invalid image denied',A,b,Buffer.from('not-an-image'),422);
 await upload('oversize denied',A,b,Buffer.alloc(12*1024*1024+1),413);
 assert((await read('B unchanged after invalid uploads',A,b,200)).equals(latest));mark('invalid uploads preserve active photo');
 await read('anonymous read denied',{},b,401);
 await read('restricted role read denied',R,b,403);
 await upload('restricted role upload denied',R,b,fixture('blue'),403);
 await httpCall('restricted role delete denied',photo(b),{method:'DELETE',headers:R,status:403});
 await read('cross tenant read denied',A,c,403);
 await upload('cross tenant upload denied',A,c,fixture('red'),403);
 await httpCall('cross tenant delete denied',photo(c),{method:'DELETE',headers:A,status:403});
 assert((await read('C unchanged after denied mutations',C,c,200)).equals(other));mark('cross tenant photo unchanged');
 await httpCall('B remove active photo',photo(b),{method:'DELETE',headers:A,status:204});
 await read('B removed photo unavailable',A,b,404);
 await httpCall('B repeated removal',photo(b),{method:'DELETE',headers:A,status:204});
 stage='photo-format-normalization';
 const file=name=>fs.readFileSync(path.join(lab,name));
 const inspect=bytes=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',`import sys,json,io
from PIL import Image
with Image.open(io.BytesIO(sys.stdin.buffer.read())) as im:
 im.load()
 print(json.dumps({"format":im.format,"mode":im.mode,"size":im.size,"exif":len(im.getexif()),"top":im.getpixel((im.width//2,im.height//4)),"bottom":im.getpixel((im.width//2,im.height*3//4))}))
`],{input:bytes,timeout:10000,encoding:'utf8'}));
 await upload('JPEG EXIF source accepted',A,b,file('oriented.jpg'),200,'image/jpeg');
 const oriented=inspect(await read('oriented normalized JPEG retrieved',A,b,200));
 check('EXIF rotation and removal',oriented.format==='JPEG'&&oriented.mode==='RGB'&&oriented.size.join(',')==='48,96'&&oriented.exif===0&&oriented.top[0]>180&&oriented.top[2]<75&&oriented.bottom[2]>180&&oriented.bottom[0]<75);
 await upload('WebP source accepted',A,b,file('transparent.webp'),200,'image/webp');
 const webp=await read('WebP normalized JPEG retrieved',A,b,200);
 const transparent=inspect(webp);
 check('WebP transparency flattened white',transparent.format==='JPEG'&&transparent.mode==='RGB'&&transparent.size.join(',')==='64,64'&&transparent.exif===0&&transparent.top.every(x=>x>=245)&&transparent.bottom.every(x=>x>=245));
 await upload('GIF source rejected',A,b,file('unsupported.gif'),422,'image/gif');
 await upload('empty image rejected',A,b,Buffer.alloc(0),422);
 await upload('resolution above 50MP rejected',A,b,file('oversize-pixels.png'),413);
 assert((await read('valid B unchanged after format and resolution rejection',A,b,200)).equals(webp));mark('format rejection preserves prior photo bytes');
 await upload('B restore green for independent patient',A,b,fixture('green'),200);
 const bFinal=await read('B restored JPEG',A,b,200);assert(bFinal.equals(old));mark('restored B matches original content');
 stage='browser-start';
 let ready=false;
 for(let i=0;i<45;i++){try{if((await fetch('http://127.0.0.1:5173',{signal:AbortSignal.timeout(1500)})).ok){ready=true;break}}catch{}await sleep(1000)}assert(ready);
 await new Promise((resolve,reject)=>{proxy.once('error',reject);proxy.listen(8005,'127.0.0.1',resolve)});
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--no-proxy-server','--host-resolver-rules=MAP digitalcrown.local 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--ignore-certificate-errors-spki-list='+process.env.DC_TLS_SPKI]});
 desktop=await browser.newContext({viewport:{width:1280,height:900},serviceWorkers:'block'});
 await desktop.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
 d=await desktop.newPage();
 d.on('response',r=>{const u=new URL(r.url());if(u.origin===origin&&u.pathname.startsWith('/api/'))uiResponses.push({path:u.pathname,method:r.request().method(),status:r.status()});});
 await d.goto(origin+'/login');
 await d.locator('input[type=email]').fill('ci-owner@example.com');await d.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const loginResponse=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:30000});await d.locator('button[type=submit]').first().click();assert.equal((await loginResponse).status(),200);
 mark('actual owner Desktop HTTPS login');
 stage='workstation-enrollment';
 await d.goto(origin+'/hub?enroll=1');
 const enroll=d.locator('[data-workstation-enrollment]');await enroll.waitFor({timeout:45000});
 const authority=()=>d.evaluate(async()=>{const b=await fetch('/api/workstation/bootstrap',{credentials:'include',cache:'no-store'});const x=await b.json();const c=await fetch('/api/clinics/me',{credentials:'include',cache:'no-store'});return {bootstrap:b.status,authenticated:x.authenticated===true,required:x.enrollmentRequired===true,registered:!!x.workstationId,clinic:c.status,locked:x.stationLocked===true};});
 const pre=await authority();assert.equal(pre.bootstrap,200);assert(pre.authenticated&&pre.required&&!pre.registered);assert.equal(pre.clinic,423);mark('unregistered browser clinic denied 423');
 await enroll.getByText('Récupération propriétaire sans code',{exact:true}).click();
 await enroll.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
 const enrollmentResponse=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST',{timeout:30000});
 await enroll.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();
 assert.equal((await enrollmentResponse).status(),200);await enroll.waitFor({state:'hidden',timeout:30000});mark('canonical owner browser enrollment 200');
 const cookie=(await desktop.cookies(origin)).find(c=>c.name==='dc_workstation');assert(cookie&&cookie.httpOnly&&cookie.value);mark('server-issued HttpOnly workstation cookie');
 const post=await authority();assert.equal(post.bootstrap,200);assert(post.authenticated&&!post.required&&post.registered&&!post.locked);assert.equal(post.clinic,200);mark('registered browser clinical authority 200');
 stage='photo-concurrency';
 // Reuse the two already required real authentications, on distinct enrolled posts.
 // Browser requests use its own HttpOnly cookies through the genuine HTTPS origin.
 const firstState=await (await httpCall('first authenticated workstation state','/api/workstation/state',{headers:A,status:200})).json();
 const browserState=await d.evaluate(async()=>{const r=await fetch('/api/workstation/state',{credentials:'include',cache:'no-store'});const x=await r.json();return {status:r.status,id:x.workstationId,locked:x.stationLocked};});
 check('distinct enrolled workstations both authorized and unlocked',firstState.workstationId&&browserState.status===200&&browserState.id&&firstState.workstationId!==browserState.id&&!firstState.stationLocked&&!browserState.locked);
 assert(rows.every(x=>x.pass),'concurrency authorization failed');
 const browserPhoto=async(x,method,buf)=>{
  const r=await d.evaluate(async({id,method,bytes})=>{
   const opts={method,credentials:'include',cache:'no-store'};
   if(method==='POST'){const body=new FormData();body.append('file',new Blob([new Uint8Array(bytes)],{type:'image/png'}),'synthetic.png');opts.body=body;}
   const r=await fetch('/api/patients/'+id+'/photo',opts);
   return {status:r.status,bytes:method==='GET'?Array.from(new Uint8Array(await r.arrayBuffer())):[]};
  },{id:x.id,method,bytes:buf?Array.from(buf):[]});
  return {status:r.status,bytes:Buffer.from(r.bytes)};
 };
 const readConcurrent=async(h,x)=>{const r=await fetch(api+photo(x),{headers:h,signal:AbortSignal.timeout(20000)});return {status:r.status,bytes:Buffer.from(await r.arrayBuffer())}};
 const postConcurrent=async(h,x,buf)=>{const f=new FormData();f.append('file',new Blob([buf],{type:'image/png'}),'synthetic.png');const r=await fetch(api+photo(x),{method:'POST',headers:h,body:f,signal:AbortSignal.timeout(20000)});return r.status};
 const delConcurrent=async(h,x)=>{const r=await fetch(api+photo(x),{method:'DELETE',headers:h,signal:AbortSignal.timeout(20000)});return r.status};
 try{
  const pair=await Promise.all([postConcurrent(A,b,fixture('red')),browserPhoto(b,'POST',fixture('green')).then(x=>x.status)]);
  check('concurrent same-patient replacements both accepted',pair.every(x=>x===200),{statuses:pair});
  const both=await Promise.all([readConcurrent(A,b),browserPhoto(b,'GET')]);
  check('independent sessions agree on one complete committed JPEG',both.every(x=>x.status===200&&(x.bytes.equals(old)||x.bytes.equals(latest)))&&both[0].bytes.equals(both[1].bytes));
  const race=await Promise.all([delConcurrent(A,b),browserPhoto(b,'POST',fixture('red')).then(x=>x.status)]);
  check('concurrent delete and replace complete',race[0]===204&&race[1]===200,{statuses:race});
  const final=await Promise.all([readConcurrent(A,b),browserPhoto(b,'GET')]);
  check('delete/replace converges to absent or exact complete JPEG',final[0].status===final[1].status&&(final[0].status===404||(final[0].status===200&&final.every(x=>x.bytes.equals(latest)))));
  const iso=await Promise.all([postConcurrent(A,b,fixture('red')),postConcurrent(C,c,fixture('blue')),postConcurrent(A,c,fixture('green'))]);
  check('parallel cross-cabinet writes remain isolated',iso[0]===200&&iso[1]===200&&iso[2]===403,{statuses:iso});
  check('parallel cabinet B exact bytes',(await read('B after parallel writes',A,b,200)).equals(latest));
  check('parallel cabinet C exact bytes',(await read('C after parallel writes',C,c,200)).equals(other));
  await upload('invalid concurrent candidate baseline',A,b,fixture('red'),200);
  const invalid=await Promise.all([postConcurrent(A,b,Buffer.from('not-an-image')),browserPhoto(b,'GET')]);
  check('invalid replacement cannot expose partial bytes to second session',invalid[0]===422&&invalid[1].status===200&&invalid[1].bytes.equals(latest));
  const preserved=await browserPhoto(b,'GET');
  check('invalid concurrent replacement preserves committed bytes',preserved.status===200&&preserved.bytes.equals(latest));
 }finally{
  await upload('restore B green after concurrency campaign',A,b,fixture('green'),200);
  assert((await read('restored B exact bytes after concurrency',A,b,200)).equals(old));
  assert((await read('C unchanged after concurrency campaign',C,c,200)).equals(other));
 }
 assert(rows.every(x=>x.pass),'concurrency assertions failed');
 const edit=origin+'/patients/'+a.id+'/edit',detail=origin+'/patients/'+a.id;
 stage='editor-navigation';await d.goto(edit);stage='editor-mounted';const editor=d.locator('[data-patient-photo-editor]');await editor.waitFor({timeout:30000});await expectInitials('A editor initial fallback',editor);await shot(d,'before-editor');
 stage='photo-editor-keyboard';
 const importButton=editor.getByRole('button',{name:'Importer',exact:true});
 const cameraButton=editor.getByRole('button',{name:'Prendre une photo',exact:true});
 await importButton.focus();
 check('photo import keyboard focus',await importButton.evaluate(el=>document.activeElement===el));
 check('editor import and camera target height at least 44px',await importButton.evaluate(el=>el.getBoundingClientRect().height>=44)&&await cameraButton.evaluate(el=>el.getBoundingClientRect().height>=44));
 await editor.getByLabel('Importer une photo du patient').setInputFiles(path.join(lab,'red.png'));
 const cropDialog=d.getByRole('dialog',{name:'Recadrer la photo'});
 await cropDialog.waitFor({timeout:15000});
 await d.waitForFunction(()=>document.activeElement===document.querySelector('[role="dialog"][aria-label="Recadrer la photo"]'),{},{timeout:5000});
 check('crop dialog receives keyboard focus',await cropDialog.evaluate(el=>document.activeElement===el&&el.getAttribute('aria-modal')==='true'));
 const closeButton=cropDialog.getByRole('button',{name:'Annuler le recadrage'});
 const saveButton=cropDialog.getByRole('button',{name:'Enregistrer la photo'});
 const zoomControl=cropDialog.getByRole('slider',{name:'Zoom de la photo'});
 check('all three crop sliders accessible by name',await zoomControl.count()===1&&await cropDialog.getByRole('slider',{name:'Position horizontale'}).count()===1&&await cropDialog.getByRole('slider',{name:'Position verticale'}).count()===1);
 await closeButton.focus();await d.keyboard.press('Shift+Tab');
 check('crop keyboard wraps backwards',await saveButton.evaluate(el=>document.activeElement===el));
 await d.keyboard.press('Tab');
 check('crop keyboard wraps forwards',await closeButton.evaluate(el=>document.activeElement===el));
 await zoomControl.focus();const zoomBefore=Number(await zoomControl.inputValue());await d.keyboard.press('ArrowRight');
 check('crop zoom operable with keyboard',Number(await zoomControl.inputValue())>zoomBefore);
 await d.keyboard.press('Escape');await cropDialog.waitFor({state:'hidden'});
 await d.waitForFunction(()=>document.activeElement?.textContent?.trim()==='Importer',{},{timeout:5000});
 check('Escape closes crop and restores import focus',await importButton.evaluate(el=>document.activeElement===el));
 await read('cancelled keyboard crop leaves A absent',A,a,404);
 await expectInitials('cancelled crop preserves editor fallback',editor);
 await shot(d,'keyboard-crop-cancel');
 const putUI=async(name)=>{
  await editor.getByLabel('Importer une photo du patient').setInputFiles(path.join(lab,name+'.png'));
  const dialog=d.getByRole('dialog',{name:'Recadrer la photo'});await dialog.waitFor({timeout:15000});
  const response=d.waitForResponse(r=>new URL(r.url()).pathname===photo(a)&&r.request().method()==='POST',{timeout:30000});
  await dialog.getByRole('button',{name:'Enregistrer la photo'}).click();
  assert.equal((await response).status(),200);await dialog.waitFor({state:'hidden'});mark('UI import and crop saved '+name);
 };
 stage='ui-add';await putUI('red');await expectColor('A editor add red',editor,0);await shot(d,'after-add');
 stage='ui-replace';await putUI('blue');await expectColor('A editor replacement updates without reload',editor,2);await shot(d,'after-replace-no-reload');
 const apiBlue=await read('A replacement persisted API',A,a,200);assert(!apiBlue.equals(latest));mark('A replacement bytes distinct from B');
 stage='dossier-list';
 await d.goto(detail);const dossier=d.locator('[data-patient-avatar][data-patient-id="'+a.id+'"]').first();await dossier.waitFor({timeout:30000});await expectColor('A dossier shows blue replacement',dossier,2);await shot(d,'dossier');
 await d.goto(origin+'/patients');const aList=d.locator('[data-patient-avatar][data-patient-id="'+a.id+'"]:visible').first(),bList=d.locator('[data-patient-avatar][data-patient-id="'+b.id+'"]:visible').first();
 await aList.waitFor({timeout:30000});await expectColor('A list shows blue',aList,2);await expectColor('B list remains green',bList,1);await shot(d,'list');
 stage='agenda-fixtures';
 const today=new Date();today.setHours(0,0,0,0);
 const dayOffset=(8-today.getDay())%7||7;
 const monday=new Date(today);monday.setDate(today.getDate()+dayOffset);
 const dateKey=[monday.getFullYear(),String(monday.getMonth()+1).padStart(2,'0'),String(monday.getDate()).padStart(2,'0')].join('-');
 for(const [patient,time] of [[a,'10:00:00'],[b,'10:30:00']]){
  const r=await httpCall('agenda synthetic appointment '+patient.id,'/api/appointments/',{method:'POST',headers:jsonHeaders(A),body:jsonBody({patient_id:patient.id,patient_name:patient.prenom+' '+patient.nom,datetime_start:dateKey+'T'+time,duration_minutes:30,motif:'CI-SYNTHETIC',status:'PRÉVU',scheduling_type:'EXACT_TIME'}),status:200});const x=await r.json();assert.equal(x.patient_id,patient.id);
 }
 const agendaCheck=async(removed)=>{
  const phase=removed?'after-delete':'after-replace';
  stage='agenda-'+phase;
  await d.goto(origin+'/agenda');
  await d.getByRole('button',{name:'Jour',exact:true}).click({timeout:30000});
  const heading=d.getByRole('heading',{name:'Agenda',exact:true});
  const next=heading.locator('..').locator('button').last();
  for(let i=0;i<dayOffset;i++)await next.click();
  for(const [button,view] of [['Jour','day'],['Semaine','week'],['Mois','month']]){
   await d.getByRole('button',{name:button,exact:true}).click();
   const root=d.getByTestId('agenda-'+view+'-view');
   const aa=root.locator('[data-patient-avatar][data-patient-id="'+a.id+'"]:visible').first(),bb=root.locator('[data-patient-avatar][data-patient-id="'+b.id+'"]:visible').first();
   await aa.waitFor({timeout:30000});await bb.waitFor({timeout:30000});
   if(removed)await expectInitials('agenda '+view+' A fallback after deletion',aa);else await expectColor('agenda '+view+' A blue replacement',aa,2);
   await expectColor('agenda '+view+' B green independent '+phase,bb,1);await shot(d,'agenda-'+view+'-'+phase);
  }
 };
 await agendaCheck(false);
 // Negative multi-practitioner contract on the unchanged default GOLD LAB fixture.
 stage='agenda-multi-gold-denied';
 const multiPath='/api/appointments/multi-practitioner';
 const multiDenied=await httpCall('GOLD owner multi-practitioner API denied',multiPath,{headers:A,status:403});
 const multiError=await multiDenied.json();
 assert.equal(multiError.detail,'Vue multi-praticien disponible à partir de PREMIUM');
 mark('GOLD multi-practitioner refusal is plan-specific');
 const multiResponse=d.waitForResponse(r=>new URL(r.url()).pathname===multiPath&&r.request().method()==='GET',{timeout:30000});
 await d.getByRole('button',{name:'Multi',exact:true}).click();
 assert.equal((await multiResponse).status(),403);
 await d.getByRole('heading',{name:'Vue multi-praticien',exact:true}).waitFor({timeout:30000});
 assert.equal(await d.getByTestId('multi-practitioner-scroll').count(),0);
 assert.equal(await d.locator('[data-patient-avatar][data-patient-id="'+a.id+'"]:visible').count(),0);
 assert.equal(await d.locator('[data-patient-avatar][data-patient-id="'+b.id+'"]:visible').count(),0);
 mark('GOLD multi-practitioner UI refusal without patient avatars');
 await shot(d,'agenda-multi-gold-denied');
 stage='ui-delete';await d.goto(edit);await editor.waitFor({timeout:30000});await expectColor('A reopened editor shows persisted blue',editor,2);
 const del=d.waitForResponse(r=>new URL(r.url()).pathname===photo(a)&&r.request().method()==='DELETE',{timeout:30000});await editor.getByRole('button',{name:'Supprimer'}).click();assert.equal((await del).status(),204);await expectInitials('A editor fallback after deletion',editor);await read('A deleted API 404',A,a,404);
 await d.goto(detail);await dossier.waitFor({timeout:30000});await expectInitials('A dossier fallback after deletion',dossier);
 await d.goto(origin+'/patients');await aList.waitFor({timeout:30000});await expectInitials('A list fallback after deletion',aList);await expectColor('B list unchanged after A removal',bList,1);await shot(d,'after-delete-list');
 assert((await read('B unchanged after A removal',A,b,200)).equals(bFinal));mark('B independent after A UI deletion');
 await agendaCheck(true);
 // Positive multi-practitioner fixture lives in the second synthetic cabinet.
 stage='agenda-multi-premium-api';
 const dayQuery='?start_date='+dateKey+'T00:00:00&end_date='+dateKey+'T23:59:59';
 const multiGet=async(label)=>await (await httpCall(label,multiPath+dayQuery,{headers:C,status:200})).json();
 const lanes=await multiGet('PREMIUM owner multi-practitioner API allowed');
 assert.equal(lanes.plan,'PREMIUM');assert.equal(lanes.dentists.length,2);
 const second=lanes.dentists.find(x=>x.dentist_id!==c.employer_id);
 assert(second&&lanes.dentists.some(x=>x.dentist_id===c.employer_id));
 assert.equal(second.dentist_name,'CI Synthetic Second Dentist');mark('PREMIUM contains two distinct assignable practitioners');
 const extraPatient=await (await httpCall('create independent multi-practitioner patient','/api/patients/',{method:'POST',headers:jsonHeaders(C),body:jsonBody({nom:'CI-SYNTHETIC-MULTI',prenom:'FixtureD',date_naissance:'2000-01-01',sexe:'M'}),status:200})).json();
 assert.equal(extraPatient.employer_id,c.employer_id);assert.notEqual(extraPatient.id,c.id);
 await upload('multi-practitioner neighbor green',C,extraPatient,fixture('green'),200);
 const neighbor=await read('multi-practitioner neighbor baseline',C,extraPatient,200);
 for(const [patient,practitioner,time] of [[c,c.employer_id,'10:00:00'],[extraPatient,second.dentist_id,'10:30:00']]){
  const x=await (await httpCall('explicit multi-practitioner appointment '+patient.id,'/api/appointments/',{method:'POST',headers:jsonHeaders(C),body:jsonBody({patient_id:patient.id,patient_name:patient.prenom+' '+patient.nom,praticien_id:practitioner,datetime_start:dateKey+'T'+time,duration_minutes:30,motif:'CI-SYNTHETIC-MULTI',status:'PRÉVU',scheduling_type:'EXACT_TIME'}),status:200})).json();
  assert.equal(x.patient_id,patient.id);assert.equal(x.praticien_id,practitioner);mark('explicit appointment practitioner '+patient.id);
 }
 const verifyLanes=async(label)=>{
  const x=await multiGet(label);
  assert.equal(x.plan,'PREMIUM');assert.equal(x.dentists.length,2);
  const bindings=x.dentists.flatMap(lane=>lane.appointments.map(appt=>[lane.dentist_id,appt.praticien_id,appt.patient_id]));
  assert.deepEqual(bindings.sort((x,y)=>x[2]-y[2]),[[c.employer_id,c.employer_id,c.id],[second.dentist_id,second.dentist_id,extraPatient.id]].sort((x,y)=>x[2]-y[2]));
  assert.equal(x.legacy_unassigned.length,0);mark(label+' exact lane bindings');
 };
 await verifyLanes('PREMIUM initial lane mapping');
 await read('GOLD tenant cannot read PREMIUM neighbor',A,extraPatient,403);
 stage='agenda-multi-premium-ui';
 const premiumContext=await browser.newContext({viewport:{width:1280,height:900},serviceWorkers:'block'});
 let multiPage;
 try{
  await premiumContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  multiPage=await premiumContext.newPage();
  await multiPage.goto(origin+'/login');
  await multiPage.locator('input[type=email]').fill('ci-other@example.com');
  await multiPage.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
  const loginMulti=multiPage.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST',{timeout:30000});
  await multiPage.locator('button[type=submit]').first().click();assert.equal((await loginMulti).status(),200);
  await multiPage.goto(origin+'/hub?enroll=1');
  const en=multiPage.locator('[data-workstation-enrollment]');await en.waitFor({timeout:45000});
  await en.getByText('Récupération propriétaire sans code',{exact:true}).click();
  await en.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
  const er=multiPage.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST',{timeout:30000});
  await en.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();assert.equal((await er).status(),200);
  await en.waitFor({state:'hidden',timeout:30000});mark('PREMIUM owner browser login and enrollment');
  await multiPage.goto(origin+'/agenda');
  await multiPage.getByRole('button',{name:'Jour',exact:true}).click({timeout:30000});
  const mh=multiPage.getByRole('heading',{name:'Agenda',exact:true});
  for(let i=0;i<dayOffset;i++)await mh.locator('..').locator('button').last().click();
  const mr=multiPage.waitForResponse(r=>new URL(r.url()).pathname===multiPath&&r.request().method()==='GET',{timeout:30000});
  await multiPage.getByRole('button',{name:'Multi',exact:true}).click();assert.equal((await mr).status(),200);
  const root=multiPage.getByTestId('multi-practitioner-scroll');await root.waitFor({timeout:30000});
  await root.getByText('CI Synthetic Other',{exact:true}).waitFor({timeout:30000});
  await root.getByText('CI Synthetic Second Dentist',{exact:true}).waitFor({timeout:30000});
  const cc=root.locator('[data-patient-avatar][data-patient-id="'+c.id+'"]:visible').first();
  const dd=root.locator('[data-patient-avatar][data-patient-id="'+extraPatient.id+'"]:visible').first();
  await cc.waitFor({timeout:30000});await dd.waitFor({timeout:30000});
  await expectColor('PREMIUM multi lane C blue baseline',cc,2);await expectColor('PREMIUM multi lane D green baseline',dd,1);await shot(multiPage,'agenda-multi-premium-before');
  // Keep the actual agenda mounted while a second tab performs a real editor mutation.
  const editorTab=await premiumContext.newPage();
  await editorTab.goto(origin+'/patients/'+c.id+'/edit');
  const ce=editorTab.locator('[data-patient-photo-editor]');await ce.waitFor({timeout:30000});
  await ce.getByLabel('Importer une photo du patient').setInputFiles(path.join(lab,'red.png'));
  const crop=editorTab.getByRole('dialog',{name:'Recadrer la photo'});await crop.waitFor({timeout:15000});
  const changed=editorTab.waitForResponse(r=>new URL(r.url()).pathname===photo(c)&&r.request().method()==='POST',{timeout:30000});
  await crop.getByRole('button',{name:'Enregistrer la photo'}).click();assert.equal((await changed).status(),200);await crop.waitFor({state:'hidden'});
  await expectColor('PREMIUM editor C red replacement',ce,0);
  await expectColor('PREMIUM mounted multi lane C red without reload',cc,0);await expectColor('PREMIUM mounted multi lane D unchanged after replacement',dd,1);await shot(multiPage,'agenda-multi-premium-replace');
  const removed=editorTab.waitForResponse(r=>new URL(r.url()).pathname===photo(c)&&r.request().method()==='DELETE',{timeout:30000});
  await ce.getByRole('button',{name:'Supprimer'}).click();assert.equal((await removed).status(),204);
  await read('PREMIUM C removed API',C,c,404);
  await expectInitials('PREMIUM mounted multi lane C fallback without reload',cc);
  await expectColor('PREMIUM mounted multi lane D unchanged after removal',dd,1);await shot(multiPage,'agenda-multi-premium-delete');
  await verifyLanes('PREMIUM post-mutation lane mapping');
  assert((await read('PREMIUM D bytes after C mutations',C,extraPatient,200)).equals(neighbor));mark('PREMIUM neighbor bytes unchanged');
  await editorTab.close();
 }catch(e){if(multiPage)await shot(multiPage,'agenda-multi-premium-failure').catch(()=>{});throw e}
 finally{
  await premiumContext.close();
  await upload('restore C original blue for existing restart oracle',C,c,fixture('blue'),200);
  assert((await read('C restored exact original JPEG',C,c,200)).equals(other));mark('C original bytes restored');
 }
 stage='pocket-photo-api';
 // Actual pairing via canonical authorized bridge and ECDH claim. Never log credentials.
 const paired=async(label,owner,target)=>{
  const bridge=await (await httpCall(label+' issue bridge','/api/mobile/bridge-pairing',{method:'POST',headers:jsonHeaders(owner),body:jsonBody({target_user_id:target,destination:'agenda'}),status:200})).json();
  assert.equal(bridge.target_user_id,target);assert.equal(bridge.contains_patient_data,false);
  assert.equal(typeof bridge.token_code,'string');assert.equal(bridge.token_code.length,6);
  const pub=execFileSync(process.env.DC_PYTHON,['-c','from cryptography.hazmat.primitives.asymmetric import ec\nfrom cryptography.hazmat.primitives import serialization\nprint(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex())'],{encoding:'utf8',timeout:10000}).trim();
  const claim=await (await httpCall(label+' claim real ECDH','/api/mobile/claim-token',{method:'POST',headers:{'Content-Type':'application/json'},body:jsonBody({token:bridge.token_code,client_public_key_hex:pub}),status:200})).json();
  assert.equal(claim.user_id,target);assert(claim.access_token&&claim.device_id&&claim.server_public_key_hex&&claim.encrypted_master_key_hex);
  mark(label+' canonical paired identity');
  return {Authorization:'Bearer '+claim.access_token};
 };
 const mobilePhoto=async(label,h,patient,status)=>{
  const r=await httpCall(label,'/api/mobile/patients/'+patient.id+'/photo',{headers:h,status});
  if(status!==200)return null;
  assert.equal(r.headers.get('content-type'),'image/jpeg');assert((r.headers.get('cache-control')||'').includes('no-store'));assert.equal(r.headers.get('x-content-type-options'),'nosniff');
  return Buffer.from(await r.arrayBuffer());
 };
 const mobileC=await paired('Pocket PREMIUM owner',C,c.employer_id);
 const options=await (await httpCall('Pocket GOLD bridge options','/api/mobile/bridge-options',{headers:A,status:200})).json();
 assert(!options.targets.some(x=>x.name==='CI Synthetic Restricted'));mark('Pocket excludes staff without agenda permission');
 const premiumOptions=await (await httpCall('Pocket PREMIUM bridge options','/api/mobile/bridge-options',{headers:C,status:200})).json();
 const restricted=premiumOptions.targets.find(x=>x.role==='SECRETAIRE'&&x.name==='CI Synthetic Pocket Agenda Only');
 assert(restricted&&restricted.destinations.some(x=>x.id==='agenda'));mark('Pocket agenda-only staff eligible for pairing');
 const mobileR=await paired('Pocket restricted staff',C,restricted.id);
 try{
  assert((await mobilePhoto('Pocket authorized C JPEG',mobileC,c,200)).equals(other));mark('Pocket C exact canonical JPEG bytes');
  await mobilePhoto('Pocket cross-cabinet B denied',mobileC,b,403);
  await mobilePhoto('Pocket restricted own-cabinet C denied',mobileR,c,403);
  const beforeD=await read('Pocket neighbor D desktop baseline',C,extraPatient,200);
  assert((await mobilePhoto('Pocket neighbor D baseline',mobileC,extraPatient,200)).equals(beforeD));
  await upload('Pocket C desktop replacement',C,c,fixture('red'),200);
  const changed=await read('Pocket C desktop replacement bytes',C,c,200);
  assert(!changed.equals(other));assert((await mobilePhoto('Pocket C replacement reads current bytes',mobileC,c,200)).equals(changed));mark('Pocket replacement exact bytes');
  await httpCall('Pocket C desktop deletion',photo(c),{method:'DELETE',headers:C,status:204});
  await mobilePhoto('Pocket C deleted returns 404',mobileC,c,404);
  assert((await mobilePhoto('Pocket D unchanged after C removal',mobileC,extraPatient,200)).equals(beforeD));mark('Pocket neighbor byte isolation');
 }finally{
  await upload('restore C after Pocket campaign',C,c,fixture('blue'),200);
  assert((await read('C restored after Pocket exact bytes',C,c,200)).equals(other));
  await httpCall('Pocket authorized device revoke','/api/mobile/revoke-device',{method:'POST',headers:mobileC,status:200});
  await httpCall('Pocket restricted device revoke','/api/mobile/revoke-device',{method:'POST',headers:mobileR,status:200});
 }
 await mobilePhoto('Pocket revoked authorized device denied',mobileC,c,401);
 await mobilePhoto('Pocket revoked restricted device denied',mobileR,c,401);
 stage='pocket-photo-ui-baseline';
 // Real Pocket browser enrollment, no fabricated credentials or bypass of route guards.
 const pocketContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1,serviceWorkers:'block',userAgent:'Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'});
 let pocket;const pocketResponses=[];
 try{
  await pocketContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  pocket=await pocketContext.newPage();
  pocket.on('response',r=>{const u=new URL(r.url());if(u.origin===origin&&/^\/api\/mobile\/(?:claim-token|bridge-destination|resource-bridge\/resolve|passkey\/status|capabilities|snapshot|patient-cockpit\/search|patient-cockpit\/\d+(?:\/resources)?|refresh-token)$/.test(u.pathname))pocketResponses.push({path:u.pathname,status:r.status(),method:r.request().method()});});
  const issued=await (await httpCall('Pocket UI bridge issued','/api/mobile/bridge-pairing',{method:'POST',headers:jsonHeaders(C),body:jsonBody({target_user_id:c.employer_id,destination:'agenda'}),status:200})).json();
  assert.equal(issued.contains_patient_data,false);
  await pocket.goto(origin+'/mobile/onboarding');
  const code=pocket.getByLabel("Code d'appairage à 6 chiffres");
  await code.waitFor({timeout:30000});await code.fill(issued.token_code);
  const claimed=pocket.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:30000});
  await pocket.getByRole('button',{name:"Valider le code d'appairage"}).click();assert.equal((await claimed).status(),200);
  mark('Pocket real browser ECDH claim');
  stage='pocket-ui-shell';
  const shell=pocket.locator('[data-dc-mobile-shell]');await shell.waitFor({timeout:45000});mark('Pocket shell mounted after actual pairing');
  stage='pocket-ui-rights';
  await pocket.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready',{},{timeout:20000});mark('Pocket encrypted rights resolved');
  const nav=shell.locator('[data-mobile-nav-item="patients"]');
  stage='pocket-ui-patients-nav';
  // Exercise actual touch input on the emulated mobile device; observe selection, not just click completion.
  await pocket.evaluate(()=>{
   const trace=[];window.__lot02NavTrace=trace;
   for(const type of ['pointerdown','pointerup','click','focusin']){
    document.addEventListener(type,event=>{
     const item=event.target instanceof Element?event.target.closest('[data-mobile-nav-item]'):null;
     if(item)trace.push({type,tab:item.getAttribute('data-mobile-nav-item'),disabled:item instanceof HTMLButtonElement?item.disabled:null,current:item.getAttribute('aria-current'),rights:document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')??null});
    },true);
   }
  });
  // Initial snapshot and focus may trigger another fail-closed capability refresh.
  // Wait for actual foreground + snapshot and continuously enabled navigation before touching.
  await pocket.bringToFront();
  const readinessDeadline=Date.now()+20000;
  while(!pocketResponses.some(r=>r.path==='/api/mobile/snapshot'&&r.status===200)){
   assert(Date.now()<readinessDeadline,'Pocket initial snapshot did not resolve');
   await sleep(100);
  }
  await pocket.evaluate(()=>{window.__lot02ReadySince=0;});
  await pocket.waitForFunction(()=>{
   const shell=document.querySelector('[data-dc-mobile-shell]');
   const button=document.querySelector('[data-mobile-nav-item="patients"]');
   const ready=document.visibilityState==='visible'&&document.hasFocus()&&shell?.getAttribute('data-pocket-read-status')==='ready'&&button instanceof HTMLButtonElement&&!button.disabled;
   if(!ready){window.__lot02ReadySince=0;return false;}
   const now=performance.now();if(!window.__lot02ReadySince)window.__lot02ReadySince=now;
   return now-window.__lot02ReadySince>=750;
  },{},{timeout:20000,polling:'raf'});
  mark('Pocket foreground snapshot and rights stable before touch');
  await nav.tap({timeout:30000});
  await pocket.waitForFunction(()=>document.querySelector('[data-mobile-nav-item="patients"]')?.getAttribute('aria-current')==='page',{},{timeout:10000});
  mark('Pocket patients navigation selected by real touch');
  stage='pocket-ui-search-mounted';
  const search=pocket.locator('[data-mobile-patient-search]');await search.waitFor({timeout:30000});mark('Pocket search mounted');
  stage='pocket-ui-search-results';
  await search.getByPlaceholder('Nom, téléphone ou n° dossier').fill('Fixturec');
  const result=search.getByRole('button').filter({hasText:/Fixturec/i}).first();
  await result.waitFor({timeout:30000});
  mark('Pocket authorized patient result visible');
  const listAvatar=result.locator('[data-patient-avatar][data-patient-id="'+c.id+'"]');
  await expectColor('Pocket search C blue',listAvatar,2);await shot(pocket,'pocket-photo-after-search');
  stage='pocket-ui-cockpit';
  await result.click();
  const cockpit=pocket.locator('[data-mobile-patient-cockpit]');
  await cockpit.getByRole('heading',{name:/Fixturec/i}).waitFor({timeout:30000});
  mark('Pocket real authorized cockpit visible');
  const avatar=cockpit.locator('[data-patient-avatar][data-patient-id="'+c.id+'"]');
  check('Pocket authorized cockpit renders patient photo avatar',await avatar.count()===1);
  await expectColor('Pocket authorized cockpit C blue',avatar,2);await shot(pocket,'pocket-photo-after-cockpit');
  stage='pocket-ui-photo-mutations';
  const reopen=async()=>{
   await cockpit.getByRole('button',{name:'Tous les patients'}).click();
   await search.getByPlaceholder('Nom, téléphone ou n° dossier').fill('Fixturec');
   await result.waitFor({timeout:30000});
   await result.click();
   await cockpit.getByRole('heading',{name:/Fixturec/i}).waitFor({timeout:30000});
  };
  try {
   await upload('Pocket UI C replacement through desktop API',C,c,fixture('red'),200);
   await reopen();await expectColor('Pocket cockpit C replacement red on reopen',avatar,0);await shot(pocket,'pocket-photo-after-replace');
   await httpCall('Pocket UI C removal through desktop API',photo(c),{method:'DELETE',headers:C,status:204});
   await reopen();await expectInitials('Pocket cockpit C initials after removal on reopen',avatar);await shot(pocket,'pocket-photo-after-delete');
  } finally {
   await upload('restore C after Pocket UI campaign',C,c,fixture('blue'),200);
   assert((await read('C restored after Pocket UI exact bytes',C,c,200)).equals(other));
  }
  stage='pocket-agenda-baseline';
  await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
  const agenda=pocket.locator('[data-dc-pocket-agenda]');await agenda.waitFor({timeout:30000});
  const snapshotResponse=pocket.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===dateKey&&r.status()===200},{timeout:30000});
  await pocket.getByLabel('Choisir la date du planning').fill(dateKey);
  await snapshotResponse;
  const cardC=agenda.getByRole('button',{name:/Ouvrir le dossier de .*Fixturec/i});
  const cardD=agenda.getByRole('button',{name:/Ouvrir le dossier de .*FixtureD/i});
  await cardC.waitFor({timeout:30000});await cardD.waitFor({timeout:30000});
  mark('Pocket authorized agenda has both synthetic appointment identities');

  for(const [card,patient,channel] of [[cardC,c,2],[cardD,extraPatient,1]]){
   const av=card.locator('[data-patient-avatar][data-patient-id="'+patient.id+'"]');
   check('Pocket agenda avatar for '+patient.id,await av.count()===1);
   if(await av.count()===1)await expectColor('Pocket agenda correct photo '+patient.id,av,channel);
  }
  const checkAppointmentTarget=async(label,card,patient,minHeight)=>{
   const target=await card.evaluate((el,id)=>{
    const av=el.querySelector('[data-patient-avatar][data-patient-id="'+id+'"]');
    const rect=el.getBoundingClientRect(), ar=av?.getBoundingClientRect();
    return {label:el.getAttribute('aria-label')||'',text:el.innerText, height:rect.height,width:rect.width,
      contained:!!ar&&ar.left>=rect.left-1&&ar.right<=rect.right+1&&ar.top>=rect.top-1&&ar.bottom<=rect.bottom+1,
      nameReadable:[...el.querySelectorAll('[data-pocket-appointment-name]')].length===1&&[...el.querySelectorAll('[data-pocket-appointment-name]')].every(n=>n.textContent.trim().length>0&&n.scrollWidth<=n.clientWidth+1&&n.scrollHeight<=n.clientHeight+1&&getComputedStyle(n).whiteSpace==='normal'&&getComputedStyle(n).textOverflow!=='ellipsis'),
      avatarLabel:av?.getAttribute('aria-label')||'',imageDecorative:av?.querySelector('img')?.getAttribute('alt')===''&&av?.querySelector('img')?.getAttribute('aria-hidden')==='true'};
   },patient.id);
   check(label,target.height>=minHeight&&target.width>=44&&target.contained&&target.nameReadable&&target.imageDecorative&&target.avatarLabel.startsWith('Photo de ')&&target.label.toLowerCase().includes(patient.id===c.id?'fixturec':'fixtured'));
  };
  // Use case-insensitive name matching because API normalization varies between fixtures.
  await checkAppointmentTarget('Pocket Agenda C accessible name and target geometry',cardC,c,44);
  await checkAppointmentTarget('Pocket Agenda D accessible name and target geometry',cardD,extraPatient,44);
  await shot(pocket,'pocket-agenda-after');
  stage='pocket-today-agenda-baseline';
  await shell.locator('[data-mobile-nav-item="today"]').click({timeout:30000});
  const todayView=pocket.locator('[data-dc-pocket-today]');await todayView.waitFor({timeout:30000});
  const todayC=todayView.getByRole('button',{name:/^Ouvrir .*Fixturec/i});
  const todayD=todayView.getByRole('button',{name:/^Ouvrir .*FixtureD/i});
  await todayC.waitFor({timeout:30000});await todayD.waitFor({timeout:30000});
  mark('Pocket authorized Today compact agenda has both patient identities');

  for(const [card,patient,channel] of [[todayC,c,2],[todayD,extraPatient,1]]){
   const av=card.locator('[data-patient-avatar][data-patient-id="'+patient.id+'"]');
   check('Pocket Today compact agenda avatar for '+patient.id,await av.count()===1);
   if(await av.count()===1)await expectColor('Pocket Today correct photo '+patient.id,av,channel);
  }
  await shot(pocket,'pocket-today-agenda-after');
  await todayD.scrollIntoViewIfNeeded();
  await shot(pocket,'pocket-today-agenda-after-scrolled');
  await checkAppointmentTarget('Pocket Today C accessible name and target geometry',todayC,c,44);
  await checkAppointmentTarget('Pocket Today D accessible name and target geometry',todayD,extraPatient,44);
  const verifyScaledIdentity=async(label,locators,shotName)=>{
   const elements=[];
   try {
    for(const locator of locators){
     await locator.waitFor({state:'visible',timeout:15000});
     const handle=await locator.elementHandle();
     assert(handle);
     const previous=await handle.evaluate(el=>({style:el.getAttribute('style'),font:parseFloat(getComputedStyle(el).fontSize)}));
     elements.push({handle,previous});
     await handle.evaluate((el,font)=>{el.style.fontSize=(font*2)+'px';el.style.lineHeight='1.25';},previous.font);
    }
    for(const {handle,previous} of elements){
     const ok=await handle.evaluate((el,font)=>{
      const box=el.getBoundingClientRect(),parent=el.parentElement.getBoundingClientRect();
      return Math.abs(parseFloat(getComputedStyle(el).fontSize)-font*2)<0.1
       && el.textContent.trim().length>0&&el.scrollWidth<=el.clientWidth+1&&el.scrollHeight<=el.clientHeight+1
       && box.left>=parent.left-1&&box.right<=parent.right+1&&box.bottom<=parent.bottom+1;
     },previous.font);
     check(label+' full identity at 200% text',ok);
    }
    check(label+' 200% identity text no document horizontal overflow',await pocket.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
    await locators[locators.length-1].scrollIntoViewIfNeeded();
    await shot(pocket,shotName);
   } finally {
    for(const {handle,previous} of elements){
     await handle.evaluate((el,style)=>{if(style===null)el.removeAttribute('style');else el.setAttribute('style',style);},previous.style);
     await handle.dispose();
    }
   }
  };
  stage='pocket-responsive-320';
  await pocket.setViewportSize({width:320,height:844});
  await pocket.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready'&&!!document.querySelector('[data-dc-pocket-compact-agenda]'),{},{timeout:20000});
  await todayD.scrollIntoViewIfNeeded();
  await expectColor('Pocket 320 Today C exact photo',todayC.locator('[data-patient-avatar]'),2);
  await expectColor('Pocket 320 Today D exact photo',todayD.locator('[data-patient-avatar]'),1);
  await checkAppointmentTarget('Pocket 320 Today C accessible target',todayC,c,44);
  await checkAppointmentTarget('Pocket 320 Today D accessible target',todayD,extraPatient,44);
  check('Pocket 320 document no horizontal overflow',await pocket.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
  const nextIdentity=pocket.locator('[data-pocket-next-patient-name]');
  await nextIdentity.waitFor({timeout:15000});
  check('Pocket 320 first patient full identity visible',await nextIdentity.evaluate(el=>el.textContent.toLowerCase().includes('fixturec')&&el.scrollWidth<=el.clientWidth+1&&el.scrollHeight<=el.clientHeight+1&&getComputedStyle(el).whiteSpace==='normal'&&getComputedStyle(el).textOverflow!=='ellipsis'));
  await shot(pocket,'pocket-today-agenda-320');
  await verifyScaledIdentity('Pocket Today 320',[nextIdentity,todayC.locator('[data-pocket-appointment-name]'),todayD.locator('[data-pocket-appointment-name]')],'pocket-today-320-identity-text200');
  await pocket.setViewportSize({width:390,height:844});
  stage='pocket-responsive-agenda-320';
  await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
  await agenda.waitFor({timeout:30000});
  await pocket.setViewportSize({width:320,height:844});
  await expectColor('Pocket 320 Agenda C exact photo',cardC.locator('[data-patient-avatar]'),2);
  await expectColor('Pocket 320 Agenda D exact photo',cardD.locator('[data-patient-avatar]'),1);
  await checkAppointmentTarget('Pocket 320 Agenda C full identity and target',cardC,c,44);
  await checkAppointmentTarget('Pocket 320 Agenda D full identity and target',cardD,extraPatient,44);
  check('Pocket 320 Agenda document no horizontal overflow',await pocket.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
  await shot(pocket,'pocket-agenda-320');
  await verifyScaledIdentity('Pocket Agenda 320',[cardC.locator('[data-pocket-appointment-name]'),cardD.locator('[data-pocket-appointment-name]')],'pocket-agenda-320-identity-text200');
  await pocket.setViewportSize({width:390,height:844});
 }catch(error){
  if(pocket){try{
   const state=await pocket.evaluate(()=>{const shell=document.querySelector('[data-dc-mobile-shell]'),nav=document.querySelector('[data-mobile-nav-item="patients"]');const box=nav?.getBoundingClientRect();const hit=box&&document.elementFromPoint(box.x+box.width/2,box.y+box.height/2);return {shell:!!shell,rights:shell?.getAttribute('data-pocket-read-status')??null,nav:!!nav,navDisabled:nav instanceof HTMLButtonElement?nav.disabled:null,navHit:!!(hit&&nav?.contains(hit)),navCurrent:nav?.getAttribute('aria-current')??null,search:!!document.querySelector('[data-mobile-patient-search]'),cockpit:!!document.querySelector('[data-mobile-patient-cockpit]'),online:navigator.onLine};});
   const pathname=new URL(pocket.url()).pathname;
   const navTrace=await pocket.evaluate(()=>Array.isArray(window.__lot02NavTrace)?window.__lot02NavTrace.slice(-20):[]);
   const diagnostic={stage,path:pathname==='/mobile/dashboard'||pathname==='/mobile/onboarding'?pathname:'other',state,navTrace,responses:pocketResponses.slice(-50)};
   fs.writeFileSync(path.join(evidence,'lot02-pocket-ui-diagnostic.json'),JSON.stringify(diagnostic,null,2));console.log('LOT02_POCKET_UI_DIAGNOSTIC '+JSON.stringify(diagnostic));
   if(state.shell&&pathname==='/mobile/dashboard')await shot(pocket,'pocket-ui-failure');
  }catch{}}
  throw error;
 }finally{await pocketContext.close()}
 stage='pocket-ui-negative-rbac';
 const deniedContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1,serviceWorkers:'block',userAgent:'Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'});
 let deniedPage;
 try {
  await deniedContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  deniedPage=await deniedContext.newPage();
  const sensitiveRequests=[];
  deniedPage.on('request',r=>{const u=new URL(r.url());if(u.origin===origin&&/^\/api\/mobile\/(?:patients\/\d+\/photo|patient-cockpit(?:\/|$))/.test(u.pathname))sensitiveRequests.push(u.pathname);});
  const issued=await (await httpCall('Pocket UI restricted bridge issued','/api/mobile/bridge-pairing',{method:'POST',headers:jsonHeaders(C),body:jsonBody({target_user_id:restricted.id,destination:'agenda'}),status:200})).json();
  assert.equal(issued.contains_patient_data,false);
  await deniedPage.goto(origin+'/mobile/onboarding');
  const code=deniedPage.getByLabel("Code d'appairage à 6 chiffres");
  await code.waitFor({timeout:30000});await code.fill(issued.token_code);
  const claim=deniedPage.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:30000});
  await deniedPage.getByRole('button',{name:"Valider le code d'appairage"}).click();assert.equal((await claim).status(),200);
  mark('Pocket restricted real browser ECDH claim');
  const shell=deniedPage.locator('[data-dc-mobile-shell]');await shell.waitFor({timeout:45000});
  await deniedPage.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready',{},{timeout:20000});
  const nav=shell.locator('[data-mobile-nav-item="patients"]');
  assert(await nav.isDisabled());mark('Pocket restricted patient navigation disabled');
  await deniedPage.goto(origin+'/mobile/dashboard?tab=patients');
  await shell.waitFor({timeout:45000});
  await deniedPage.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready',{},{timeout:20000});
  assert(await nav.isDisabled());
  assert.equal(await deniedPage.locator('[data-mobile-patient-search],[data-mobile-patient-cockpit],[data-patient-avatar]').count(),0);
  assert.equal(sensitiveRequests.length,0);
  mark('Pocket restricted direct patients route denies UI and photo requests');
  await shot(deniedPage,'pocket-restricted-patients');
  stage='pocket-restricted-agenda';
  await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
  const restrictedAgenda=deniedPage.locator('[data-dc-pocket-agenda]');await restrictedAgenda.waitFor({timeout:30000});
  const snapshotResponse=deniedPage.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===dateKey&&r.status()===200},{timeout:30000});
  await deniedPage.getByLabel('Choisir la date du planning').fill(dateKey);await snapshotResponse;
  await restrictedAgenda.getByText(/2 rendez-vous/).waitFor({timeout:30000});
  assert.equal(await restrictedAgenda.locator('[data-patient-avatar]').count(),0);
  assert.equal(sensitiveRequests.length,0);mark('Pocket restricted agenda has appointments without photo requests');
  // Capture the actual restricted agenda, not the transient fail-closed loading screen.
  await deniedPage.bringToFront();
  await deniedPage.evaluate(()=>{window.__lot02RestrictedReadySince=0;});
  await deniedPage.waitForFunction(()=>{
   const shell=document.querySelector('[data-dc-mobile-shell]');
   const agenda=document.querySelector('[data-dc-pocket-agenda]');
   const ready=document.visibilityState==='visible'&&document.hasFocus()&&shell?.getAttribute('data-pocket-read-status')==='ready'&&!!agenda&&agenda.textContent.includes('2 rendez-vous')&&!agenda.querySelector('[data-patient-avatar]');
   if(!ready){window.__lot02RestrictedReadySince=0;return false;}
   const now=performance.now();if(!window.__lot02RestrictedReadySince)window.__lot02RestrictedReadySince=now;
   return now-window.__lot02RestrictedReadySince>=750;
  },{},{timeout:20000,polling:'raf'});
  assert.equal(sensitiveRequests.length,0);
  mark('Pocket restricted Agenda settled with two appointments and no sensitive requests');
  await shot(deniedPage,'pocket-restricted-agenda');
  stage='pocket-restricted-today';
  await shell.locator('[data-mobile-nav-item="today"]').click({timeout:30000});
  const restrictedToday=deniedPage.locator('[data-dc-pocket-compact-agenda]');
  await restrictedToday.getByText('2 RDV',{exact:true}).waitFor({timeout:30000});
  assert.equal(await restrictedToday.locator('[data-patient-avatar]').count(),0);
  assert.equal(sensitiveRequests.length,0);mark('Pocket restricted Today compact agenda has appointments without photo requests');
  await shot(deniedPage,'pocket-restricted-today');
 }finally{await deniedContext.close()}
 stage='occupied-wall-fixture';
 execFileSync(process.env.DC_PYTHON,[path.join(lab,'wall-fixture.py')],{stdio:['ignore','pipe','pipe'],timeout:30000});
 mark('synthetic occupied waiting board arranged');
 await d.goto(origin+'/dashboard');
 const staffAvatar=d.locator('[data-patient-avatar][data-patient-id="'+b.id+'"]:visible').first();
 await staffAvatar.waitFor({timeout:30000});await expectColor('authorized dashboard waiting room B green',staffAvatar,1);await shot(d,'staff-waiting-room');
 stage='station-owner-mode';
 await d.goto(origin+'/hub');
 const admin=d.locator('[data-workstation-admin]');await admin.waitFor({timeout:30000});
 const pin=String(100000+Math.floor(Math.random()*900000));
 await admin.getByText(/^(Configurer|Changer) le PIN propriétaire$/).click();
 await admin.getByLabel('Mot de passe du compte',{exact:true}).fill(process.env.DC_SYNTH_PASSWORD);
 await admin.getByLabel('Nouveau PIN',{exact:true}).fill(pin);
 const pinResponse=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/owner-pin'&&r.request().method()==='POST',{timeout:30000});
 await admin.getByRole('button',{name:'Enregistrer le PIN',exact:true}).click();assert.equal((await pinResponse).status(),200);mark('owner PIN configured through real UI');
 await admin.getByRole('button',{name:"Station d'accueil",exact:true}).click();
 await admin.getByLabel('PIN propriétaire',{exact:true}).fill(pin);
 const modeResponse=d.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/mode'&&r.request().method()==='POST',{timeout:30000});
 await admin.getByRole('button',{name:'Appliquer ce mode',exact:true}).click();assert.equal((await modeResponse).status(),200);
 const kiosk=d.locator('[data-workstation-experience="station"][data-station-screen="home"]');await kiosk.waitFor({timeout:30000});mark('actual station mode entered');
 const publicStart=uiResponses.length;
 const noPhoto=async(label,root)=>{await root.waitFor({timeout:30000});check(label,await root.locator('[data-patient-avatar],img[src*="/patients/"],img[src^="blob:"]').count()===0)};
 await noPhoto('station home contains no patient photo',kiosk);await shot(d,'station-home');
 await kiosk.locator('[data-station-action="appointment"]').click();await noPhoto('station appointment identity contains no patient photo',d.locator('[data-station-patient-session]'));await shot(d,'station-identity');
 await d.goto(origin+'/station/wall');const wall=d.locator('[data-workstation-experience="station-wall"][data-wall-state="waiting"],[data-workstation-experience="station-wall"][data-wall-state="calling"]');await wall.waitFor({timeout:30000});
 await wall.getByText('731',{exact:true}).waitFor({timeout:30000});mark('occupied public wall renders synthetic ticket 731');
 await noPhoto('station wall contains no patient photo',wall);await shot(d,'station-wall');
 const wallResult=await d.evaluate(async()=>{const r=await fetch('/api/workstation/wall-display',{credentials:'include',cache:'no-store'});const x=await r.json();return {status:r.status,entries:Array.isArray(x.entries),noPhoto:!/"(?:photo_url|photoUrl|patient_id|patientId|imageUrl)"\s*:/i.test(JSON.stringify(x))}});
 assert.equal(wallResult.status,200);check('wall snapshot omits patient identifiers and photo fields',wallResult.entries&&wallResult.noPhoto);
 check('public kiosk/wall issue no patient photo API requests',!uiResponses.slice(publicStart).some(r=>/^\/api\/patients\/\d+\/photo$/.test(r.path)));
 const locked=await d.evaluate(async(id)=>{const r=await fetch('/api/patients/'+id+'/photo',{credentials:'include',cache:'no-store'});return {status:r.status,image:(r.headers.get('content-type')||'').startsWith('image/')}},b.id);
 check('locked station cannot read existing B photo',[401,403,423].includes(locked.status)&&!locked.image,{status:locked.status});
 await d.goto(origin+'/patients/'+b.id);await kiosk.waitFor({timeout:30000});check('station redirects protected patient dossier',new URL(d.url()).pathname==='/station');
 stage='aggregate-photo-assertions';
 assert(rows.every(row=>row.pass));
 fs.writeFileSync(path.join(lab,'photo-restart-sessions.json'),JSON.stringify({A,C}),{mode:0o600,flag:'wx'});
} catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});
 if(d){try{const u=new URL(d.url()); const state=await d.evaluate(()=>({main:!!document.querySelector('main'),editor:!!document.querySelector('[data-patient-photo-editor]'),login:!!document.querySelector('input[type=password]'),heading:[...document.querySelectorAll('h1,h2')].slice(0,5).map(x=>x.innerText.slice(0,100))}));fs.writeFileSync(path.join(evidence,'lot02-ui-diagnostic.json'),JSON.stringify({stage,path:u.pathname,state,responses:uiResponses.slice(-100)},null,2));await shot(d,'failure-ui');}catch{}}
}
finally {
 if(desktop)await desktop.close().catch(()=>{});
 if(browser)await browser.close().catch(()=>{});
 await new Promise(resolve=>proxy.close(()=>resolve()));
 fs.writeFileSync(path.join(evidence,'lot02-photo-results.json'),JSON.stringify(rows,null,2));
}
assert(rows.length>=35&&rows.every(x=>x.pass),'LOT02 baseline assertions failed or incomplete');
