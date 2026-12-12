// Actual paired Pocket route; no mocked API, token minting or storage credential injection.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
const root=process.env.DC_LAB_ROOT, api=process.env.DC_API_ORIGIN, origin='http://127.0.0.1:5173';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='1'&&root&&api.startsWith('http://127.0.0.1:'));
const {token}=JSON.parse(fs.readFileSync(0,'utf8'));
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
const engine=process.env.DC_BROWSER_ENGINE;
assert(['chromium','webkit'].includes(engine));
const pw=req('playwright-core');
const evidence=path.join(root,'evidence');fs.mkdirSync(evidence,{recursive:true});
const rows=[];let browser,ctx,page,vite;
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
} finally {
  if(ctx)await ctx.close();if(browser)await browser.close();await stop();
  fs.writeFileSync(path.join(evidence,'browser-report.json'),JSON.stringify({head:execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),engine,checks:rows},null,2));
}
