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
const report={head,scope:'MACOS_WEBKIT_TOOLING_PREFLIGHT_ONLY_NO_BACKEND',platform:process.platform,arch:process.arch,playwright:'1.64.1',checks:[],events:[],externalRequests:0};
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
  await context.route(/^https?:\/\/(?!127\.0\.0\.1:8005(?:\/|$))/i,async route=>{report.externalRequests++;await route.abort();});
  context.on('request',r=>{const u=new URL(r.url());if((u.protocol==='http:'||u.protocol==='https:')&&u.origin!==origin)report.externalRequests++;});
  await context.addInitScript(()=>{
    window.__dcE8Events=[];
    for(const type of ['online','offline'])window.addEventListener(type,()=>window.__dcE8Events.push({type,online:navigator.onLine}));
  });
  await context.setOffline(false);
  page=await context.newPage();
  phase='onboarding';
  const response=await page.goto(origin+'/mobile/onboarding',{waitUntil:'domcontentloaded',timeout:45000});
  assert.equal(response?.status(),200);
  await page.getByLabel("Code d'appairage à 6 chiffres").waitFor({timeout:45000});
  const initial=await page.evaluate(()=>({secure:isSecureContext,online:navigator.onLine,ios:/iphone|ipad|ipod/i.test(navigator.userAgent)}));
  report.initial=initial;save();
  assert(initial.secure&&!initial.ios);
  pass('actual unauthenticated Pocket onboarding rendered in secure loopback context');
  phase='worker';
  await page.waitForFunction(async()=>!!navigator.serviceWorker.controller&&!!(await navigator.serviceWorker.getRegistration())?.active,undefined,{timeout:60000});
  assert.equal(await page.evaluate(()=>new URL(navigator.serviceWorker.controller.scriptURL).pathname),'/pwa-sw.js');
  pass('actual generated service worker controls document');
  phase='baseline';
  assert.equal(initial.online,true,'native online baseline unavailable');
  assert.equal(await page.evaluate(async()=>{try{return (await fetch('/build-manifest.json?preflight=online',{cache:'no-store'})).ok;}catch{return false;}}),true);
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
  if(page)try{report.final=await page.evaluate(()=>({online:navigator.onLine,controlled:!!navigator.serviceWorker?.controller,events:window.__dcE8Events||[]}));}catch{}
  save();console.error('E8_MAC_PREFLIGHT_BLOCKED '+JSON.stringify({phase,errorType:report.errorType,checks:report.checks.length}));process.exitCode=1;
}finally{
  if(context)await context.close().catch(()=>{});
  if(browser)await browser.close().catch(()=>{});
  if(server.exitCode===null){const stopped=once(server,'exit');server.kill('SIGTERM');await stopped;}
  save();
}
