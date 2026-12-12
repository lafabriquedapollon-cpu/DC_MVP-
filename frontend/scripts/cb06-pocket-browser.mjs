// Actual paired Pocket route; no mocked API, token minting or storage credential injection.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import path from 'node:path';
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
const root=process.env.DC_LAB_ROOT, api=process.env.DC_API_ORIGIN, origin='http://127.0.0.1:5173';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='1'&&root&&api.startsWith('http://127.0.0.1:'));
const {token,themeOwnerToken,themeWorkstationCookie}=JSON.parse(fs.readFileSync(0,'utf8'));
assert(typeof themeOwnerToken==='string'&&themeOwnerToken.length>20);
assert(typeof themeWorkstationCookie==='string'&&themeWorkstationCookie.length>10);
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
const engine=process.env.DC_BROWSER_ENGINE;
assert(['chromium','webkit'].includes(engine));
const pw=req('playwright-core');
const evidence=path.join(root,'evidence');fs.mkdirSync(evidence,{recursive:true});
const rows=[],phaseFailures=[],contrastObservations=[];let browser,ctx,page,vite,tlsProxy;
const mark=(label,extra={})=>{rows.push({label,pass:true,...extra});console.log('CB06_UI_PASS '+label)};
const stop=async()=>{if(vite){const child=vite;vite=undefined;if(child.exitCode===null){child.kill('SIGTERM');await Promise.race([once(child,'exit'),delay(5000)]);if(child.exitCode===null)child.kill('SIGKILL');}}};
async function start(cwd){
  vite=spawn(process.execPath,[path.resolve('frontend/node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','5173','--strictPort'],{cwd,env:{...process.env,VITE_API_URL:api,VITE_ENABLE_HTTPS:'false'},stdio:'ignore'});
  for(let i=0;i<80;i++){if(vite.exitCode!==null)throw Error('Vite exited');try{if((await fetch(origin)).ok)return;}catch{}await delay(250);}
  throw Error('Vite timeout');
}
const shot=async(name)=>{await page.screenshot({path:path.join(evidence,name+'.png'),animations:'disabled'});mark('capture '+name)};
const shell=()=>page.locator('[data-mobile-assistant]');
const route=()=>page.goto(origin+'/mobile/dashboard?tab=bot',{waitUntil:'domcontentloaded'});
const visible=()=>shell().locator('[data-cb06-result]');
async function settled(){
  // Measure a settled layout, not a transient Framer Motion translation or stale
  // geometry during the browser's asynchronous viewport resize.
  await page.waitForFunction(()=> {
    const el=document.querySelector('[data-mobile-assistant]');
    const parent=el?.parentElement;
    if(!el||!parent)return false;
    const t=getComputedStyle(parent).transform;
    return Number(getComputedStyle(parent).opacity)>=0.99&&(t==='none'||(new DOMMatrixReadOnly(t).isIdentity));
  },{},{timeout:5000});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(null)))));
}
async function layout(label){
  await settled();
  const details=await shell().evaluate(el=>{
    const bounds=n=>{const r=n.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right};};
    const rect=bounds(el), width=document.documentElement.clientWidth;
    const buttons=[...el.querySelectorAll('button:not(:disabled)')].map((b,i)=>({index:i,...bounds(b),minHeight:getComputedStyle(b).minHeight,minWidth:getComputedStyle(b).minWidth}));
    const outside=[...el.querySelectorAll('*')].filter(n=>n instanceof HTMLElement && n.getBoundingClientRect().width>0 && n.getBoundingClientRect().right>width+2).slice(0,10).map(n=>({tag:n.tagName,...bounds(n)}));
    return {horizontal:el.scrollWidth<=el.clientWidth+2&&rect.right<=width+2&&rect.x>=-2,
      targets:buttons.every(b=>b.height>=44&&b.width>=44),width,innerWidth:window.innerWidth,
      rect,scrollWidth:el.scrollWidth,clientWidth:el.clientWidth,buttons,outside,
      parentTransform:getComputedStyle(el.parentElement).transform};
  });
  console.log('CB06_LAYOUT '+JSON.stringify({label,...details}));
  if(!details.horizontal||!details.targets){await shot('layout-failed-'+label.replaceAll(' ','-'));assert.fail(label+': '+JSON.stringify(details));}
  mark(label,details);
}
async function resultVisible(label){
  await settled();
  const rect=await visible().locator('h2').boundingBox();
  assert(rect&&rect.y>=0&&rect.y+rect.height<=await page.evaluate(()=>window.innerHeight)-90,label+' heading not in usable viewport');
  mark('result visible '+label,{headingTop:rect.y,headingBottom:rect.y+rect.height});
}

async function verifyContrast(label) {
  // Rendered CSS colors, including alpha/color-mix, normalized by a real canvas.
  // Only opaque text on resolved backgrounds; disabled UI excluded per WCAG.
  await settled();
  const measure=()=>shell().evaluate(root=>{
    const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
    const cx=canvas.getContext('2d',{willReadFrequently:true});
    if(!cx)throw Error('canvas unavailable');
    const rgba=value=>{
      cx.clearRect(0,0,1,1);cx.fillStyle='rgba(0,0,0,0)';cx.fillStyle=value;cx.fillRect(0,0,1,1);
      return [...cx.getImageData(0,0,1,1).data].map(v=>v/255);
    };
    const over=(f,b)=>{const a=f[3]+b[3]*(1-f[3]);return [0,1,2].map(i=>a?(f[i]*f[3]+b[i]*b[3]*(1-f[3]))/a:0).concat(a)};
    const lum=c=>c.slice(0,3).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
    const failures=[];let checked=0,lowest=Infinity;
    for(const el of root.querySelectorAll('*')){
      if(!(el instanceof HTMLElement)||el.closest(':disabled')||!el.getClientRects().length)continue;
      const ownText=[...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim());
      if(!ownText&&el.tagName!=='INPUT')continue;
      const style=getComputedStyle(el);
      const layers=[];let p=el;
      while(p){const s=getComputedStyle(p);layers.push(rgba(s.backgroundColor));if(layers.at(-1)[3]>=.999)break;p=p.parentElement;}
      const bg=layers.reverse().reduce((out,c)=>over(c,out),[1,1,1,1]);
      for(const [kind,color] of [['text',style.color],...(el.tagName==='INPUT'?[['placeholder',getComputedStyle(el,'::placeholder').color]]:[])]){
        const fg=over(rgba(color),bg),a=lum(fg),b=lum(bg),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
        checked++;lowest=Math.min(lowest,ratio);
        // Conservative small-text threshold for every text size.
        if(ratio<4.5)failures.push({tag:el.tagName,kind,ratio:Number(ratio.toFixed(3)),fg:color,bg:style.backgroundColor});
      }
    }
    return {checked,lowest:Number(lowest.toFixed(3)),failures};
  });
  // Always collect both samples, not a retry-until-pass. Global theme CSS
  // animates color/background for 400-500 ms; record transient failures too.
  const initial=await measure();
  const started=Date.now();
  if(initial.failures.length)await page.screenshot({path:path.join(evidence,'contrast-early-'+label+'.png'),animations:'allow'});
  await delay(Math.max(0,650-(Date.now()-started)));
  const details=await measure();
  contrastObservations.push({label,initial,settled:details});
  console.log('CB06_CONTRAST_SAMPLES '+JSON.stringify({label,initial,settled:details}));
  if(!details.checked||details.failures.length){
    await shot('contrast-failed-'+label);
    phaseFailures.push({phase:'steady-theme-contrast',label,details});
    return;
  }
  if(initial.failures.length)console.log('CB06_CONTRAST_TRANSIENT_REVIEW '+label);
  mark('contrast settled '+label,details);
}
async function qualifyThemes(){
  const presets=[['elite','#003380'],['emerald','#059669'],['rose','#db2777'],['prestige','#3b82f6'],['ocean','#0284c7'],['graphite','#475569'],['dark','#4f46e5'],['high-contrast','#000000']];
  const headers={Authorization:'Bearer '+themeOwnerToken,Cookie:'dc_workstation='+themeWorkstationCookie,'Content-Type':'application/json'};
  const saved=await fetch(api+'/api/clinics/me',{headers});
  assert.equal(saved.status,200);const initial=await saved.json();
  const update=async(theme,primary)=>{
    const r=await fetch(api+'/api/clinics/me',{method:'PUT',headers,body:JSON.stringify({selected_theme:theme,primary_color:primary})});
    assert.equal(r.status,200,'synthetic owner theme save');
    const data=await r.json();assert.equal(data.selected_theme,theme);assert.equal(data.primary_color.toLowerCase(),primary);
  };
  try{
    for(const [theme,primary] of presets){
      await update(theme,primary);
      const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/clinics/mobile-theme'&&r.status()===200,{timeout:30000});
      await route();const rr=await response;assert.deepEqual(Object.keys(await rr.json()),['payload']);
      await page.waitForFunction(({theme,primary})=>document.documentElement.dataset.theme===(theme==='elite'?'':theme)&&document.documentElement.style.getPropertyValue('--primary').toLowerCase()===primary,{theme,primary},{timeout:30000});
      await page.waitForFunction(()=>document.querySelector('[data-cb06-state="ready"]'),{},{timeout:30000});
      await shell().getByLabel('Votre demande').fill('agenda demain');
      await verifyContrast(theme);await layout('theme '+theme);await shot('theme-'+theme);
      await shell().getByLabel('Votre demande').fill('');
    }
  }finally{
    const restore=await fetch(api+'/api/clinics/me',{method:'PUT',headers,body:JSON.stringify({selected_theme:initial.selected_theme,primary_color:initial.primary_color})});
    assert.equal(restore.status,200,'restore isolated theme');
  }
  await route();await page.waitForFunction(()=>document.querySelector('[data-cb06-state="ready"]'),{},{timeout:30000});
}
async function qualifyReflowAndNav(){
  await page.setViewportSize({width:390,height:844});
  // 200% text resize (CSS root-size test, not native browser zoom).
  await page.evaluate(()=>document.documentElement.style.setProperty('font-size','200%','important'));
  try{
    await layout('text-200-percent');
    await shot('text-200-percent');
    const nav=page.locator('[data-mobile-bottom-nav]');
    // Inspect all five labels, including their wrapped line boxes, not just Plus.
    const labels=await nav.evaluate(root=>[...root.querySelectorAll('[data-mobile-nav-item]')].map(button=>{
      const label=button.lastElementChild,b=button.getBoundingClientRect(),r=document.createRange();
      r.selectNodeContents(label);const lines=[...r.getClientRects()].filter(x=>x.width>0&&x.height>0);
      const n=root.getBoundingClientRect();
      return {item:button.getAttribute('data-mobile-nav-item'),lines:lines.length,contained:lines.length>0&&lines.every(x=>x.left>=b.left+1&&x.right<=b.right-1&&x.top>=n.top&&x.bottom<=n.bottom)};
    }));
    assert.equal(labels.length,5);assert(labels.every(l=>l.contained),JSON.stringify(labels));mark('five navigation labels contained at text 200%',{labels});
    const more=nav.locator('[data-mobile-nav-item="more"]');
    await more.focus();await settled();
    const reachable=await more.evaluate(el=>{const r=el.getBoundingClientRect(),n=el.closest('nav').getBoundingClientRect();return r.x>=n.x-2&&r.right<=n.right+2&&r.width>=44&&r.height>=44});
    assert(reachable,'shared scroll navigation More reachable at text 200%');
    await more.click();const item=page.locator('[data-mobile-more-item="bot"]');await item.waitFor();
    assert.equal((await item.innerText()).trim(),'Assistant','CB06 menu label');
    await item.click();await shell().waitFor();mark('shared navigation Assistant reachable text 200%');
  }finally{await page.evaluate(()=>document.documentElement.style.removeProperty('font-size'));}
  // 200% page zoom equivalence: 640 CSS pixels -> 320 CSS pixels.
  await page.setViewportSize({width:320,height:844});await layout('zoom-reflow-equivalent-200-percent');await shot('zoom-reflow-equivalent-200-percent');
  await page.setViewportSize({width:390,height:844});
}

const stableOrigin='https://digitalcrown.local:8005';
async function closeTls(){
  if(!tlsProxy)return;
  const server=tlsProxy;tlsProxy=undefined;
  server.closeAllConnections();
  await new Promise(resolve=>server.close(resolve));
}
async function startTrustedTls(){
  assert(engine==='chromium'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='1');
  assert.equal(new URL(api).hostname,'127.0.0.1');
  const dir=path.join(root,'cb06-ephemeral-tls');fs.mkdirSync(dir,{mode:0o700});
  const openssl=args=>execFileSync('openssl',args,{cwd:dir,stdio:'ignore'});
  openssl(['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=CB06 ephemeral laboratory CA','-addext','basicConstraints=critical,CA:TRUE,pathlen:0','-addext','keyUsage=critical,keyCertSign,cRLSign','-keyout','ca.key','-out','ca.pem']);
  openssl(['req','-new','-newkey','rsa:2048','-nodes','-subj','/CN=digitalcrown.local','-keyout','leaf.key','-out','leaf.csr']);
  fs.writeFileSync(path.join(dir,'leaf.ext'),'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:digitalcrown.local\n');
  openssl(['x509','-req','-in','leaf.csr','-CA','ca.pem','-CAkey','ca.key','-CAcreateserial','-days','1','-extfile','leaf.ext','-out','leaf.pem']);
  openssl(['verify','-CAfile','ca.pem','-verify_hostname','digitalcrown.local','leaf.pem']);
  // Both known Chromium NSS locations are inside the disposable HOME. Never
  // import into the runner's system or real user's trust store.
  assert(path.resolve(process.env.HOME).startsWith(path.resolve(root)+path.sep));
  for(const db of [path.join(process.env.HOME,'.pki/nssdb'),path.join(process.env.HOME,'.local/share/pki/nssdb')]){
    fs.mkdirSync(db,{recursive:true,mode:0o700});
    const nss='sql:'+db;
    if(!fs.existsSync(path.join(db,'cert9.db')))execFileSync('certutil',['-N','-d',nss,'--empty-password'],{stdio:'ignore'});
    execFileSync('certutil',['-A','-d',nss,'-n','CB06 ephemeral laboratory CA','-t','C,,','-i',path.join(dir,'ca.pem')],{stdio:'ignore'});
  }
  // Test-only HTTPS termination on loopback. The frontend/API processes,
  // Origin, cookies, request bodies and Authorization are not mocked.
  tlsProxy=https.createServer({key:fs.readFileSync(path.join(dir,'leaf.key')),cert:fs.readFileSync(path.join(dir,'leaf.pem')),minVersion:'TLSv1.2'},(req,res)=>{
    if(req.headers.host!=='digitalcrown.local:8005'||!req.url?.startsWith('/')||req.url.startsWith('//')){res.writeHead(400);res.end();return;}
    const isApi=req.url.startsWith('/api/');
    const upstream=new URL(isApi?api:origin);
    const headers={...req.headers};
    // Vite's host restriction remains intact; no changes to product config.
    if(!isApi)headers.host=upstream.host;
    delete headers['proxy-authorization'];
    const forward=http.request({hostname:'127.0.0.1',port:Number(upstream.port),path:req.url,method:req.method,headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res);});
    forward.on('error',()=>{if(!res.headersSent)res.writeHead(502);res.end();});
    req.on('aborted',()=>forward.destroy());req.pipe(forward);
  });
  await new Promise((resolve,reject)=>{tlsProxy.once('error',reject);tlsProxy.listen(8005,'127.0.0.1',resolve);});
  // Independent native TLS handshake, verifying hostname and private CA.
  await new Promise((resolve,reject)=>{
    const req=https.get({hostname:'127.0.0.1',port:8005,servername:'digitalcrown.local',path:'/',headers:{Host:'digitalcrown.local:8005'},ca:fs.readFileSync(path.join(dir,'ca.pem')),rejectUnauthorized:true},r=>{
      if(!r.socket.authorized||r.statusCode!==200){r.resume();reject(Error('TLS trust/route failed'));return;}
      r.resume();r.on('end',resolve);
    });req.on('error',reject);
  });
  mark('native TLS chain and hostname verified');
}
async function qualifyBiometric(){
  await ctx.close();ctx=undefined;await browser.close();browser=undefined;
  await startTrustedTls();
  const owner=Number(process.env.DC_SYNTH_OWNER_ID);assert(Number.isSafeInteger(owner)&&owner>0);
  const issue=await fetch(api+'/api/mobile/bridge-pairing',{method:'POST',headers:{Authorization:'Bearer '+themeOwnerToken,Cookie:'dc_workstation='+themeWorkstationCookie,'Content-Type':'application/json'},body:JSON.stringify({target_user_id:owner,destination:'agenda'})});
  assert.equal(issue.status,200,'second isolated real pairing issue');
  const code=(await issue.json()).token_code;assert(typeof code==='string'&&code.length>0);
  browser=await pw.chromium.launch({headless:true,args:['--host-resolver-rules=MAP digitalcrown.local 127.0.0.1','--no-proxy-server']});
  ctx=await browser.newContext({viewport:{width:390,height:844},deviceScaleFactor:1,serviceWorkers:'block',ignoreHTTPSErrors:false});
  page=await ctx.newPage();
  const cdp=await ctx.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  const {authenticatorId}=await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',ctap2Version:'ctap2_1',transport:'internal',hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true,hasHmacSecret:true}});
  const tls=await page.goto(stableOrigin+'/mobile/onboarding');
  assert(tls?.ok());const details=await tls.securityDetails();
  assert(details&&/TLS/.test(details.protocol)&&await page.evaluate(()=>isSecureContext&&location.origin==='https://digitalcrown.local:8005'));
  mark('Chromium trusted stable HTTPS origin',{protocol:details.protocol});
  const paired=await page.evaluate(async token=>{
    const {generateClientKeyPair,deriveMasterKey}=await import('/src/services/zka/ecdhPairing.ts');
    const {MobileStorage}=await import('/src/services/zka/MobileStorage.ts');
    const {privateKey,publicKeyHex}=await generateClientKeyPair();
    const r=await fetch('/api/mobile/claim-token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,client_public_key_hex:publicKeyHex})});
    if(!r.ok)return false;const d=await r.json();
    const masterKey=await deriveMasterKey(privateKey,d.server_public_key_hex,d.encrypted_master_key_hex);
    await MobileStorage.saveCredentials({publicId:d.publicId,masterKey,access_token:d.access_token,refresh_token:d.refresh_token,device_id:d.device_id,api_base_url:location.origin});
    return MobileStorage.isPaired();
  },code);
  assert(paired);mark('second actual ECDH pairing on stable HTTPS');
  await page.goto(stableOrigin+'/mobile/dashboard?tab=securite');
  const security=page.locator('[data-m6i-biometric]');
  await security.waitFor({timeout:60000});
  const activate=security.locator('[data-m6i-activate]');
  await activate.waitFor({timeout:30000});
  await page.waitForFunction(()=>{const b=document.querySelector('[data-m6i-activate]');return b&&!b.disabled;},{},{timeout:30000});
  assert(await page.evaluate(()=>PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()),'native virtual platform UV unavailable');
  const enabled=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/passkey/enable'&&r.request().method()==='POST',{timeout:90000});
  await activate.click();
  const en=await enabled;assert.equal(en.status(),200);
  await security.getByText('Activé',{exact:true}).waitFor({timeout:15000});
  const vault=()=>page.evaluate(async()=>{
    const {MobileStorage}=await import('/src/services/zka/MobileStorage.ts');
    const {getMobilePasskeyStatus}=await import('/src/services/zka/mobilePasskey.ts');
    const [status,env,creds]=await Promise.all([getMobilePasskeyStatus(),MobileStorage.getBiometricVaultEnvelope(),MobileStorage.getCredentials()]);
    return {state:status.state,serverGate:status.server_gate,hasEnvelope:!!env,unlocked:await MobileStorage.isBiometricVaultUnlocked(),keyPresent:!!creds?.masterKey,uvPresent:!!MobileStorage.getBiometricAccessToken()};
  });
  assert.deepEqual(await vault(),{state:'enabled',serverGate:true,hasEnvelope:true,unlocked:true,keyPresent:true,uvPresent:true});
  mark('real WebAuthn registration authentication PRF vault and server enable');await shot('biometric-enabled');
  // Navigate inside the mounted gate, not a full reload that discards the UV key.
  await page.locator('[data-mobile-nav-item="more"]').click();
  await page.locator('[data-mobile-more-item="bot"]').click();
  const ready=()=>page.waitForFunction(()=>document.querySelector('[data-cb06-state="ready"]'),{},{timeout:60000});
  await ready();
  let previews=0;page.on('request',r=>{if(new URL(r.url()).pathname==='/api/mobile/bot/workflows/preview')previews++;});
  const requestAgenda=async()=>{
    const result=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/bot/workflows/preview');
    await shell().getByRole('button',{name:'Agenda du jour',exact:true}).click();
    const r=await result;assert.equal(r.status(),200);assert.deepEqual(Object.keys(await r.json()),['payload']);
    await visible().getByText('Résumé de l’agenda').waitFor();assert.match(await visible().innerText(),/4 rendez-vous/);
  };
  await requestAgenda();mark('biometric UV protected encrypted agenda');await shot('biometric-result-before-lock');
  // Reload the actual protected route: the memory key and UV token must disappear.
  await page.goto(stableOrigin+'/mobile/dashboard?tab=bot');
  const unlock=page.getByRole('button',{name:'Déverrouiller',exact:true});
  await unlock.waitFor({timeout:60000});assert.equal(await shell().count(),0);assert.equal(await visible().count(),0);
  assert.deepEqual(await vault(),{state:'enabled',serverGate:true,hasEnvelope:true,unlocked:false,keyPresent:false,uvPresent:false});
  mark('native reload locks vault and removes CB06 result');await shot('biometric-locked');
  // The same durable device token really reaches the protected API. No token
  // is forged, no event dispatched, and no body or secret is logged.
  const denied=await page.evaluate(async()=>{
    const {mobileApiFetch}=await import('/src/services/zka/mobileApi.ts');
    const r=await mobileApiFetch('/bot/workflows/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({utterance:"agenda aujourd'hui"})});
    const d=await r.json();return {status:r.status,code:d.detail?.code,hasPayload:'payload' in d};
  });
  assert.deepEqual(denied,{status:423,code:'MOBILE_BIOMETRIC_LOCKED',hasPayload:false});
  assert.equal(await shell().count(),0);mark('real durable request refused explicit biometric 423 without payload');
  // Positive recovery FIRST, before changing the virtual UV setting. This
  // distinguishes reload/credential recovery from a failure after denied UV.
  async function proveUnlock(label,expectedPreviews){
    let verificationStatus=null,assertions=0,optionsShape=null;
    const observeAssertion=()=>{assertions++;};
    const observeResponse=async r=>{
      const p=new URL(r.url()).pathname;
      if(p==='/api/mobile/passkey/authentication/verify')verificationStatus=r.status();
      if(p==='/api/mobile/passkey/authentication/options'){
        const body=await r.json().catch(()=>null);
        optionsShape={status:r.status(),rpMatches:body?.rpId==='digitalcrown.local',uvRequired:body?.userVerification==='required',allowCount:body?.allowCredentials?.length??0};
      }
    };
    cdp.on('WebAuthn.credentialAsserted',observeAssertion);
    page.on('response',observeResponse);
    try{
      await unlock.click();
      await page.waitForFunction(()=>document.querySelector('[data-cb06-state="ready"]')||document.querySelector('[role="alert"]'),{},{timeout:85000});
      if(await page.getByRole('alert').count()){
        const alert=(await page.getByRole('alert').first().innerText()).slice(0,300);
        console.log('CB06_UV_DIAGNOSTIC '+JSON.stringify({label,alert,verificationStatus,assertions,optionsShape,platformUV:await page.evaluate(()=>PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable())}));
        await shot('biometric-'+label+'-refused');assert.fail(label+' native UV did not unlock');
      }
      await ready();assert.equal(verificationStatus,200,'real server verification');
      assert.deepEqual(await vault(),{state:'enabled',serverGate:true,hasEnvelope:true,unlocked:true,keyPresent:true,uvPresent:true});
      assert.equal(await visible().count(),0);await delay(750);assert.equal(previews,expectedPreviews);
      mark(label+' real UV PRF unlock without stale result or replay',{assertions,optionsShape});
      await shot('biometric-'+label+'-no-replay');
    }finally{page.off('response',observeResponse);cdp.off('WebAuthn.credentialAsserted',observeAssertion);}
  }
  const firstBefore=previews;
  await proveUnlock('normal-reload',firstBefore);
  await requestAgenda();assert.equal(previews,firstBefore+1);
  mark('manual new encrypted agenda after normal biometric unlock');
  // A user who does not complete the prompt is different from a CTAP2
  // authenticator whose internal UV retry budget has been exhausted.
  // Prove recoverable absence of presence first, without changing UV policy.
  await page.reload({waitUntil:'domcontentloaded'});
  await unlock.waitFor({timeout:60000});
  assert.equal(await shell().count(),0);assert.equal(await visible().count(),0);
  assert.equal((await vault()).unlocked,false);
  const cancelBefore=previews;
  await cdp.send('WebAuthn.setAutomaticPresenceSimulation',{authenticatorId,enabled:false});
  try{
    await unlock.click();
    await page.getByRole('alert').waitFor({timeout:85000});
    assert.equal(await shell().count(),0);
    assert.equal((await vault()).unlocked,false);assert.equal((await vault()).uvPresent,false);
    assert.equal(previews,cancelBefore);
    mark('native presence timeout remains locked without replay');
    await shot('biometric-presence-timeout');
  }finally{
    await cdp.send('WebAuthn.setAutomaticPresenceSimulation',{authenticatorId,enabled:true});
  }
  await page.reload({waitUntil:'domcontentloaded'});
  await unlock.waitFor({timeout:60000});
  assert.equal(await shell().count(),0);assert.equal(await visible().count(),0);
  await proveUnlock('after-presence-timeout',cancelBefore);
  await requestAgenda();assert.equal(previews,cancelBefore+1);
  mark('manual new encrypted agenda after presence timeout recovery');
  // Terminal negative scenario: virtual CTAP2 can consume the internal UV
  // retry budget on repeated failed verification within one ceremony.
  // Do not require a locked-out authenticator to grant access. Recovery
  // here is revocation, not clearing credentials or changing server policy.
  await page.reload({waitUntil:'domcontentloaded'});
  await unlock.waitFor({timeout:60000});
  assert.equal(await shell().count(),0);assert.equal(await visible().count(),0);
  const negativeBefore=previews;
  await cdp.send('WebAuthn.setUserVerified',{authenticatorId,isUserVerified:false});
  await unlock.click();
  await page.getByRole('alert').waitFor({timeout:85000});
  assert.equal(await shell().count(),0);
  assert.equal((await vault()).unlocked,false);assert.equal((await vault()).uvPresent,false);
  assert.equal(previews,negativeBefore);mark('virtual authenticator UV denied remains locked');
  await shot('biometric-uv-refused');
  const deniedAfterFailure=await page.evaluate(async()=>{
    const {mobileApiFetch}=await import('/src/services/zka/mobileApi.ts');
    const r=await mobileApiFetch('/bot/workflows/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({utterance:"agenda aujourd'hui"})});
    const d=await r.json();return {status:r.status,code:d.detail?.code,hasPayload:'payload' in d};
  });
  assert.deepEqual(deniedAfterFailure,{status:423,code:'MOBILE_BIOMETRIC_LOCKED',hasPayload:false});
  mark('locked device remains denied by real server after failed UV');
  // A locked Pocket cannot self-revoke without UV: the canonical mobile
  // identity decoder gates that route too. Confirm that refusal rather
  // than weakening the guard, then use the real Desktop administrator path.
  const selfRevoke=await page.evaluate(async()=>{
    const {mobileApiFetch}=await import('/src/services/zka/mobileApi.ts');
    const r=await mobileApiFetch('/revoke-device',{method:'POST'});
    const body=await r.json();return {status:r.status,code:body.detail?.code,revoked:body.revoked===true};
  });
  assert.deepEqual(selfRevoke,{status:423,code:'MOBILE_BIOMETRIC_LOCKED',revoked:false});
  mark('locked Pocket self revocation requires UV');
  const deviceId=await page.evaluate(async()=>{
    const {MobileStorage}=await import('/src/services/zka/MobileStorage.ts');
    return (await MobileStorage.getCredentials())?.device_id;
  });
  assert(typeof deviceId==='string'&&deviceId.length>0);
  // Existing synthetic Desktop session only; never expose it to the browser.
  const adminHeaders={Authorization:'Bearer '+themeOwnerToken,Cookie:'dc_workstation='+themeWorkstationCookie};
  const listDevices=async()=>{
    const r=await fetch(api+'/api/admin/mobile-devices',{headers:adminHeaders});
    assert.equal(r.status,200,'real Desktop admin device list');
    const body=await r.json();assert(Array.isArray(body.devices));return body.devices;
  };
  const beforeDevices=await listDevices();
  const target=beforeDevices.filter(d=>d.device_id===deviceId);
  assert.equal(target.length,1);assert.equal(target[0].revoked,false);
  const revoke=await fetch(api+'/api/admin/mobile-devices/'+encodeURIComponent(deviceId)+'/revoke',{method:'POST',headers:adminHeaders});
  assert.equal(revoke.status,200,'real Desktop individual revocation');
  assert.equal((await revoke.json()).revoked,true);
  const afterDevices=await listDevices();
  assert.equal(afterDevices.find(d=>d.device_id===deviceId)?.revoked,true);
  const otherStates=items=>items.filter(d=>d.device_id!==deviceId).map(d=>[d.device_id,d.revoked]).sort((a,b)=>a[0].localeCompare(b[0]));
  assert.deepEqual(otherStates(afterDevices),otherStates(beforeDevices),'other devices not changed');
  mark('Desktop administrator revokes only the locked synthetic Pocket');
  const revoked=await page.evaluate(async()=>{
    const {mobileApiFetch}=await import('/src/services/zka/mobileApi.ts');
    const r=await mobileApiFetch('/bot/workflows/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({utterance:"agenda aujourd'hui"})});
    const d=await r.json();return {status:r.status,hasPayload:'payload' in d};
  });
  assert.equal(revoked.status,401);assert.equal(revoked.hasPayload,false);
  assert.equal(await shell().count(),0);assert.equal(await visible().count(),0);
  mark('revoked biometric locked device refused without result');
}

try {
  const before=path.join(root,'before');fs.mkdirSync(before);
  execFileSync('bash',['-c','git archive "$1" frontend | tar -x -C "$2"','_', '27211019f60419817d02432702cacff05ca0e99d',before]);
  fs.symlinkSync(path.resolve('frontend/node_modules'),path.join(before,'frontend/node_modules'),'dir');
  await start(path.join(before,'frontend'));
  browser=await pw[engine].launch({headless:true});
  ctx=await browser.newContext({viewport:{width:390,height:844},deviceScaleFactor:1,serviceWorkers:'block'});
  page=await ctx.newPage();
  await page.goto(origin+'/mobile/onboarding');
  const paired=await page.evaluate(async ({token,api})=>{
    const {generateClientKeyPair,deriveMasterKey}=await import('/src/services/zka/ecdhPairing.ts');
    const {MobileStorage}=await import('/src/services/zka/MobileStorage.ts');
    const {privateKey,publicKeyHex}=await generateClientKeyPair();
    const r=await fetch(api+'/api/mobile/claim-token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,client_public_key_hex:publicKeyHex})});
    if(!r.ok)return false;const data=await r.json();
    const masterKey=await deriveMasterKey(privateKey,data.server_public_key_hex,data.encrypted_master_key_hex);
    await MobileStorage.saveCredentials({publicId:data.publicId,masterKey,access_token:data.access_token,refresh_token:data.refresh_token,device_id:data.device_id,api_base_url:api});
    return MobileStorage.isPaired();
  },{token,api});
  assert(paired);mark('actual ECDH paired device');
  await route();await shell().getByText('En cours de construction').waitFor({timeout:60000});
  for(const width of [320,390,430,768]){await page.setViewportSize({width,height:844});await settled();await shot('before-'+width);}
  await page.goto('about:blank');await stop();await start(path.resolve('frontend'));
  await page.setViewportSize({width:390,height:844});await route();await page.bringToFront();
  const agenda=shell().getByRole('button',{name:'Agenda du jour',exact:true});
  await agenda.waitFor({timeout:60000});
  const diagnostic=()=>page.evaluate(()=>({online:navigator.onLine,visibility:document.visibilityState,rights:document.querySelector('[data-pocket-read-status]')?.getAttribute('data-pocket-read-status'),state:document.querySelector('[data-mobile-assistant]')?.getAttribute('data-cb06-state'),block:document.querySelector('[data-mobile-assistant]')?.getAttribute('data-cb06-block-reason')}));
  console.log('CB06_READY_DIAGNOSTIC '+JSON.stringify(await diagnostic()));
  try { await page.waitForFunction(()=>[...document.querySelectorAll('[data-mobile-assistant] button')].some(b=>b.textContent.includes('Agenda du jour')&&!b.disabled),{},{timeout:60000}); } catch(e) { console.log('CB06_BLOCK_DIAGNOSTIC '+JSON.stringify(await diagnostic())); await shot('after-blocked-390'); throw e; }
  assert.equal((await diagnostic()).online,true,'native browser must be online in isolated LAN');
  mark('real Pocket Assistant ready');
  await qualifyThemes();
  await qualifyReflowAndNav();
  for(const width of [320,390,430,768]){
    await page.setViewportSize({width,height:844});await layout('layout idle '+width);await shot('after-'+width);
  }
  await page.setViewportSize({width:390,height:844});
  let requests=0;page.on('request',r=>{if(new URL(r.url()).pathname==='/api/mobile/bot/workflows/preview')requests++});
  const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/bot/workflows/preview');
  await agenda.click();const res=await response;assert.equal(res.status(),200);assert.deepEqual(Object.keys(await res.json()),['payload']);
  await visible().getByText('Résumé de l’agenda').waitFor();assert.match(await visible().innerText(),/4 rendez-vous/);mark('encrypted agenda real result');
  assert(await visible().evaluate(el=>el===document.activeElement),'fresh result focus');mark('agenda result receives focus');
  for(const width of [320,390,430,768]){await page.setViewportSize({width,height:844});await layout('layout result '+width);await visible().evaluate(el=>el.scrollIntoView({block:'start',behavior:'auto'}));await resultVisible('agenda '+width);await shot('result-'+width);}
  await page.setViewportSize({width:390,height:844});
  const cta=shell().getByRole('button',{name:'Consulter',exact:true});
  await cta.evaluate(el=>el.scrollIntoView({block:'center',behavior:'auto'}));await settled();
  const unobscured=await cta.evaluate(el=>{const r=el.getBoundingClientRect(),n=document.querySelector('[data-mobile-bottom-nav]').getBoundingClientRect();const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return {visible:r.top>=0&&r.bottom<=n.top&&!!hit&&el.contains(hit),bottom:r.bottom,navTop:n.top};});
  assert(unobscured.visible,JSON.stringify(unobscured));mark('result CTA reachable above fixed navigation 390',unobscured);await shot('result-cta-390');
  await shell().getByRole('button',{name:'Effacer le résultat'}).click();assert.equal(await visible().count(),0);mark('manual clear');
  const input=shell().getByLabel('Votre demande');
  await shell().getByRole('button',{name:'Rechercher un dossier'}).click();assert.equal(await input.inputValue(),'dossier ');
  assert(await input.evaluate(el=>el===document.activeElement));mark('guided patient focus');
  await input.fill('patient '+process.env.DC_SYNTH_PATIENT_ID);await shell().getByRole('button',{name:'Consulter',exact:true}).click();
  await visible().getByText('Dossier identifié').waitFor();assert.match(await visible().innerText(),/CB04-A/);mark('actual scoped patient identity');
  assert(await visible().evaluate(el=>el===document.activeElement),'patient result focus');await resultVisible('patient 390');
  await shot('patient-390');
  await ctx.setOffline(true);
  await shell().getByText(/Hors ligne/).waitFor({timeout:15000});assert.equal(await visible().count(),0);
  assert(await input.isDisabled());const beforeRequests=requests;await ctx.setOffline(false);
  await page.waitForFunction(()=>[...document.querySelectorAll('[data-mobile-assistant] button')].some(b=>b.textContent.includes('Agenda du jour')&&!b.disabled),{},{timeout:30000});
  assert.equal(requests,beforeRequests);mark('offline clears and no automatic replay');
  await agenda.click();await visible().getByText('Résumé de l’agenda').waitFor();
  await page.evaluate(async()=>{const {mobileApiFetch}=await import('/src/services/zka/mobileApi.ts');const r=await mobileApiFetch('/revoke-device',{method:'POST'});if(!r.ok)throw Error('revoke');});
  await shell().getByRole('button',{name:'Effacer le résultat'}).click();
  await agenda.click();await page.waitForFunction(()=>!document.querySelector('[data-cb06-result]')&&(document.querySelector('[data-cb06-state="blocked"]')||location.pathname!='/mobile/dashboard'),{},{timeout:30000});
  mark('revoked device blocked without result');
  // A recorded contrast failure cannot prevent collection of the independent
  // biometric evidence, nor can a passing biometric phase erase that failure.
  if(engine==='chromium'){
    try{await qualifyBiometric();}catch(error){
      phaseFailures.push({phase:'biometric',message:String(error?.message||error).slice(0,500)});
      console.log('CB06_BIOMETRIC_PHASE_FAILED '+JSON.stringify(phaseFailures.at(-1)));
    }
  }
  assert.equal(phaseFailures.length,0,JSON.stringify(phaseFailures));
} finally {
  if(ctx)await ctx.close();if(browser)await browser.close();await closeTls();await stop();
  fs.writeFileSync(path.join(evidence,'browser-report.json'),JSON.stringify({head:execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),engine,checks:rows,phaseFailures,contrastObservations},null,2));
}
