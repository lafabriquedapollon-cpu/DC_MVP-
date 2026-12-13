// DEC-E8-WEBKIT environment preflight. Actual built PWA, no backend,
// account, pairing, database, clinical records or credential material.
// This is a tooling feasibility result, not FUE-G or E milestone credit.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
assert(process.env.GITHUB_ACTIONS==='true'&&process.platform==='darwin');
const evidence=process.env.DC_EVIDENCE;
const head=process.env.GITHUB_SHA;
assert(/^[0-9a-f]{40}$/.test(head));
fs.mkdirSync(evidence,{recursive:true});
const req=createRequire(path.join(process.env.DC_E8_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.64.1');
const {webkit}=req('playwright-core');
const frontend=path.resolve('frontend');
const manifest=JSON.parse(fs.readFileSync(path.join(frontend,'dist-rehearsal/build-manifest.json'),'utf8'));
assert.equal(manifest.mode,'rehearsal');assert.equal(manifest.commit,head);
assert(fs.existsSync(path.join(frontend,'dist-rehearsal/pwa-sw.js')));
const origin='http://127.0.0.1:8005';
const report={head,scope:'MACOS_WEBKIT_TOOLING_PREFLIGHT_ONLY_NO_BACKEND',platform:process.platform,arch:process.arch,playwright:'1.64.1',checks:[],events:[],externalRequests:0,externalOrigins:[],workerObservations:[],pageErrorTypes:[]};
const save=()=>fs.writeFileSync(path.join(evidence,'macos-webkit-preflight.json'),JSON.stringify(report,null,2));
const pass=label=>{report.checks.push({label,pass:true});save();console.log('E8_MAC_PREFLIGHT_PASS '+label);};
const server=spawn(process.execPath,['node_modules/vite/bin/vite.js','preview','--outDir','dist-rehearsal','--host','127.0.0.1','--port','8005','--strictPort'],{cwd:frontend,stdio:'ignore'});
let browser,context,page,phase='static-server';
try{
  for(let i=0;i<120;i++){
    if(server.exitCode!==null)throw Error('Static server stopped');
    const ok=await fetch(origin+'/build-manifest.json',{cache:'no-store',signal:AbortSignal.timeout(1000)}).then(r=>r.ok).catch(()=>false);
    if(ok)break;
    if(i===119)throw Error('Static server unavailable');
    await new Promise(r=>setTimeout(r,250));
  }
  pass('exact-HEAD real rehearsal bundle served on loopback');
  phase='launch';
  browser=await webkit.launch({headless:true});
  report.browserVersion=browser.version();
  context=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:false,serviceWorkers:'allow',ignoreHTTPSErrors:false});
  // Observe and refuse external page requests. No credentials or patient
  // data exist in this preflight. This is not OS-level egress isolation.
  await context.route(/^https?:\/\/(?!127\.0\.0\.1:8005(?:\/|$))/i,async route=>{report.externalRequests++;report.externalOrigins.push({source:'route',origin:new URL(route.request().url()).origin});await route.abort();});
  context.on('request',r=>{const u=new URL(r.url());if((u.protocol==='http:'||u.protocol==='https:')&&u.origin!==origin){report.externalRequests++;report.externalOrigins.push({source:'request',origin:u.origin});}});
  await context.addInitScript(()=>{
    window.__dcE8Events=[];
    for(const type of ['online','offline'])window.addEventListener(type,()=>window.__dcE8Events.push({type,online:navigator.onLine}));
  });
  await context.setOffline(false);
  page=await context.newPage();
  page.on('pageerror',e=>{report.pageErrorTypes.push(e.name||'Error');});
  phase='onboarding';
  const response=await page.goto(origin+'/mobile/onboarding',{waitUntil:'domcontentloaded',timeout:45000});
  assert.equal(response?.status(),200);
  await page.getByLabel("Code d'appairage à 6 chiffres").waitFor({timeout:45000});
  const initial=await page.evaluate(()=>({secure:isSecureContext,online:navigator.onLine,ios:/iphone|ipad|ipod/i.test(navigator.userAgent)}));
  report.initial=initial;save();
  assert(initial.secure&&!initial.ios);
  pass('actual unauthenticated Pocket onboarding rendered in secure loopback context');
  phase='worker';
  // Observe the native controller and registration without an async polling predicate.
  // No registration, navigation or worker lifecycle is forced by the harness.
  const deadline=Date.now()+60000;
  let workerReady=false;
  while(Date.now()<deadline){
    const state=await page.evaluate(async()=>{
      const sw=navigator.serviceWorker;
      if(!sw)return {available:false,controlled:false,active:false};
      const state={available:true,controlled:!!sw.controller,controllerPath:sw.controller?new URL(sw.controller.scriptURL).pathname:null,active:false};
      try{const reg=await sw.getRegistration();state.active=!!reg?.active;state.installing=reg?.installing?.state??null;state.waiting=reg?.waiting?.state??null;state.activeState=reg?.active?.state??null;}
      catch(e){state.registrationError=e?.name||'Error';}
      return state;
    });
    if(JSON.stringify(state)!==JSON.stringify(report.workerObservations.at(-1))){report.workerObservations.push(state);save();}
    if(state.controlled&&state.active){workerReady=true;break;}
    await new Promise(r=>setTimeout(r,250));
  }
  assert.equal(workerReady,true,'native active service worker and controlling document required');
  assert.equal(await page.evaluate(()=>new URL(navigator.serviceWorker.controller.scriptURL).pathname),'/pwa-sw.js');
  pass('actual generated service worker controls document');
  const verifyFonts=async()=>await page.evaluate(async()=>{
    const samples=[['Inter','École'],['Outfit','École'],['Playfair Display','École'],['JetBrains Mono','École'],['Lora','École'],['Amiri','العربية']];
    const loaded=[];
    for(const [family,sample] of samples){try{const faces=await document.fonts.load('400 16px "'+family+'"',sample);loaded.push({family,loaded:faces.length>0&&faces.every(face=>face.status==='loaded'),faceCount:faces.length});}catch(e){loaded.push({family,loaded:false,errorType:e?.name||'Error'});}}
    return loaded;
  });
  phase='font-assets';
  const assetsDir=path.join(frontend,'dist-rehearsal/assets');
  const fontAssets=fs.readdirSync(assetsDir).filter(name=>/\.(woff2?|ttf|otf)$/.test(name));
  const swText=fs.readFileSync(path.join(frontend,'dist-rehearsal/pwa-sw.js'),'utf8');
  report.fontAssetCount=fontAssets.length;
  report.fontAssetsMissingFromPrecache=fontAssets.filter(name=>!swText.includes('assets/'+name));save();
  assert(fontAssets.length>0,'local font assets must exist in built bundle');
  assert.equal(report.fontAssetsMissingFromPrecache.length,0,'all emitted font assets must be precached');
  phase='baseline';
  assert.equal(initial.online,true,'native online baseline unavailable');
  assert.equal(await page.evaluate(async()=>{try{return (await fetch('/build-manifest.json?preflight=online',{cache:'no-store'})).ok;}catch{return false;}}),true);
  report.fontsOnline=await verifyFonts();save();assert(report.fontsOnline.every(f=>f.loaded),'all six local fonts must load online');
  pass('native online baseline and real static HTTP response');
  phase='offline';
  await context.setOffline(true);
  await page.waitForFunction(()=>navigator.onLine===false&&window.__dcE8Events.some(e=>e.type==='offline'&&!e.online),undefined,{timeout:15000});
  report.events.push(...await page.evaluate(()=>window.__dcE8Events.slice()));save();
  const denied=await page.evaluate(async()=>{try{return !(await fetch('/build-manifest.json?preflight=offline',{cache:'no-store',signal:AbortSignal.timeout(5000)})).ok;}catch{return true;}});
  assert.equal(denied,true);
  pass('native offline event and real network fetch denied');
  phase='cold-reload';
  const cold=await page.reload({waitUntil:'domcontentloaded',timeout:45000});
  assert.equal(cold?.status(),200);
  await page.getByLabel("Code d'appairage à 6 chiffres").waitFor({timeout:45000});
  assert(await page.evaluate(()=>!!navigator.serviceWorker.controller));
  assert.equal(await page.locator('[data-dc-mobile-shell][data-pocket-read-status],[data-patient-avatar],[data-mobile-patient-cockpit]').count(),0);
  report.fontsOffline=await verifyFonts();save();assert(report.fontsOffline.every(f=>f.loaded),'all six local fonts must load after cold offline reload');
  pass('real generated SW serves cold onboarding offline');
  phase='reconnect';
  await context.setOffline(false);
  await page.waitForFunction(()=>navigator.onLine===true&&window.__dcE8Events.some(e=>e.type==='online'&&e.online),undefined,{timeout:15000});
  report.events.push(...await page.evaluate(()=>window.__dcE8Events.slice()));save();
  assert.equal(await page.evaluate(async()=>{try{return (await fetch('/build-manifest.json?preflight=reconnect',{cache:'no-store'})).ok;}catch{return false;}}),true);
  pass('native online event after reload and real HTTP restored');
  phase='cache-scope';
  const safe=await page.evaluate(async()=>{for(const key of await caches.keys()){const c=await caches.open(key);for(const r of await c.keys()){const u=new URL(r.url);if(u.origin!==location.origin||u.pathname.startsWith('/api/')||u.pathname.startsWith('/media/'))return false;}}return true;});
  assert.equal(safe,true);assert.equal(report.externalRequests,0);
  pass('no external page requests observed and static-only cache inventory');
  report.result='PASS_TOOLING_ONLY';save();
  assert.equal(report.checks.length,8);
  console.log('E8_MAC_PREFLIGHT_8_OF_8_PASS_NO_FUE_CREDIT');
}catch(error){
  report.result='BLOCKED';report.phase=phase;report.errorType=error?.name||'Error';
  // No full URL, stack, request bodies or credentials in evidence.
  const message=String(error?.message||'');
  report.errorCategory=message.includes('Execution context was destroyed')?'CONTEXT_DESTROYED':message.includes('native active service worker')?'WORKER_NOT_READY':message.includes('SecurityError')?'SECURITY_ERROR':message.includes('Target page')?'TARGET_CLOSED':message.includes('Timeout')?'TIMEOUT':'OTHER';
  if(page)try{report.final=await page.evaluate(()=>({online:navigator.onLine,controlled:!!navigator.serviceWorker?.controller,events:window.__dcE8Events||[]}));}catch{}
  save();console.error('E8_MAC_PREFLIGHT_BLOCKED '+JSON.stringify({phase,errorType:report.errorType,checks:report.checks.length}));process.exitCode=1;
}finally{
  if(context)await context.close().catch(()=>{});
  if(browser)await browser.close().catch(()=>{});
  if(server.exitCode===null){const stopped=once(server,'exit');server.kill('SIGTERM');await stopped;}
  save();
}
