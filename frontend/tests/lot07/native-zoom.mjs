import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync,mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const {chromium}=createRequire(process.env.DC_BROWSER_TOOLS+'/package.json')('playwright-core');
const out=process.env.DC_EVIDENCE;
assert.ok(process.env.GITHUB_ACTIONS==='true'&&out&&process.env.DISPLAY,'isolated CI Xvfb required');
mkdirSync(out,{recursive:true});
const lab=mkdtempSync(join(tmpdir(),'lot07-native-zoom-'));
const ext=join(lab,'zoom-probe');
mkdirSync(ext);
writeFileSync(join(ext,'manifest.json'),JSON.stringify({
 manifest_version:3,name:'LOT07 local tab zoom probe',version:'1.0',
 permissions:['tabs'],host_permissions:['http://127.0.0.1/*'],
 background:{service_worker:'worker.js'}
}));
writeFileSync(join(ext,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
const base='http://127.0.0.1:5198/';
const server=spawn(process.execPath,['node_modules/vite/bin/vite.js','--config','tests/lot07/visual.config.ts','--host','127.0.0.1','--port','5198','--strictPort'],{stdio:'inherit'});
const report={head:process.env.GITHUB_SHA,method:'native chromium.tabs.setZoom/getZoom; Xvfb; real product CSS and R3 component; synthetic header and slots',rows:[],blockedHosts:[],errors:[],passed:[],captureRetries:[]};
let ctx;
try{
 let ready=false;
 for(let i=0;i<80;i++){try{if((await fetch(base+'visual.html')).ok){ready=true;break;}}catch{}await new Promise(r=>setTimeout(r,250));}
 assert.ok(ready,'Vite lab unavailable');
 ctx=await chromium.launchPersistentContext(join(lab,'profile'),{
  executablePath:chromium.executablePath(),headless:false,viewport:null,
  args:['--no-sandbox','--disable-extensions-except='+ext,'--load-extension='+ext,
   '--window-size=1900,1000','--window-position=0,0','--disable-background-networking','--disable-sync',
   '--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
   '--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>;127.0.0.1:5198']
 });
 const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
 const page=ctx.pages()[0]||await ctx.newPage();
 await ctx.route('**/*',r=>{
  const u=new URL(r.request().url());
  if(u.origin===new URL(base).origin&&['GET','HEAD'].includes(r.request().method()))return r.continue();
  report.blockedHosts.push(u.hostname);return r.abort();
 });
 page.on('pageerror',e=>report.errors.push(e.name));
 const zoom=async factor=>worker.evaluate(async ({url,factor})=>{
  const tab=(await chrome.tabs.query({})).find(t=>t.url===url);
  if(!tab||tab.id===undefined)throw Error('Target tab missing');
  if(factor!==null)await chrome.tabs.setZoom(tab.id,factor);
  return chrome.tabs.getZoom(tab.id);
 },{url:page.url(),factor});
 const measure=()=>page.evaluate(()=>{
  const targets=['synthetic-identity','synthetic-alert','synthetic-command'].map(id=>{
   const e=document.querySelector('[data-testid="'+id+'"]');
   if(!e)throw Error('Missing '+id);
   const r=e.getBoundingClientRect(),s=getComputedStyle(e);
   return {id,text:e.textContent,visible:r.width>0&&r.height>0&&s.visibility==='visible',
    clipped:e.scrollWidth>e.clientWidth+1||e.scrollHeight>e.clientHeight+1,
    within:r.left>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1};
  });
  return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,
   slots:document.querySelectorAll('[data-v15-071-viewslot]').length,targets};
 });
 const shot=async name=>{
  const file=name+'.png',target=join(out,file);
  // The compositor can be temporarily unavailable on a newly foregrounded Xvfb tab.
  // Retry ONLY the observed transport error, with a strict bound; never waive evidence.
  const expectedZoom=await zoom(null);
  const expected=await measure();
  for(let attempt=1;attempt<=3;attempt++){
   await page.bringToFront();
   await page.evaluate(async()=>{
    await document.fonts.ready;
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
   });
   try{
    await page.screenshot({path:target,scale:'device'});
    break;
   }catch(error){
    if(attempt===3||!String(error).includes('Page.captureScreenshot): Unable to capture screenshot'))throw error;
    report.captureRetries.push({file,attempt,reason:'compositor capture unavailable'});
    console.log('J4_NATIVE_CAPTURE_RETRY '+file+' '+attempt);
    await page.waitForTimeout(250);
   }
  }
  assert.equal(await zoom(null),expectedZoom);
  assert.deepEqual(await measure(),expected,'viewport changed during capture');
  const bytes=readFileSync(target);
  assert.ok(bytes.length>1000&&bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])),'invalid PNG');
  return {file,sha256:createHash('sha256').update(bytes).digest('hex')};
 };
 const checkTargets=m=>{
  assert.ok(m.scrollWidth<=m.clientWidth+1,'horizontal overflow');
  assert.ok(m.targets.every(t=>t.visible&&!t.clipped&&t.within),'target clipped, invisible or outside viewport');
 };
 for(const theme of ['elite','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
  await page.goto(base+'visual.html?theme='+theme);
  await page.bringToFront();
  await page.getByTestId('synthetic-identity').waitFor();
  assert.equal(await zoom(1),1);
  await page.locator('[data-v15-071-viewslot]').first().waitFor();
  const before=await measure();
  assert.equal(await zoom(null),1);
  assert.ok(before.width>=1524,'desktop baseline too narrow');
  assert.equal(before.slots,3);checkTargets(before);
  const beforeShot=await shot('j4-native-'+theme+'-100');
  report.rows.push({theme,zoom:1,...before,...beforeShot});
  assert.equal(await zoom(2),2);
  await page.waitForFunction(w=>innerWidth/w>=0.47&&innerWidth/w<=0.53,before.width);
  await page.getByTestId('r3-three-denied').waitFor();
  const after=await measure();
  assert.equal(await zoom(null),2);
  assert.ok(after.dpr/before.dpr>=1.95&&after.dpr/before.dpr<=2.05,'DPR did not double');
  assert.equal(after.slots,0);checkTargets(after);
  assert.deepEqual(after.targets.map(t=>t.text),before.targets.map(t=>t.text));
  await page.keyboard.press('Tab');
  assert.ok(await page.getByTestId('synthetic-command').evaluate(e=>document.activeElement===e),'keyboard command unreachable');
  const afterShot=await shot('j4-native-'+theme+'-200');
  report.rows.push({theme,zoom:2,...after,...afterShot,keyboardCommand:true});
  assert.equal(await zoom(1),1);
  await page.locator('[data-v15-071-viewslot]').first().waitFor();
  const restored=await measure();
  assert.equal(restored.slots,3);assert.ok(Math.abs(restored.width-before.width)<=2);
  assert.equal(await zoom(null),1);checkTargets(restored);
  report.passed.push(theme);
  console.log('J4_NATIVE_ZOOM_PASS '+theme+' '+before.width+' -> '+after.width+' DPR '+before.dpr+' -> '+after.dpr);
 }
 assert.equal(report.errors.length,0);
 assert.equal(report.passed.length,8);
 console.log('J4_NATIVE_ZOOM 8/8 themes; native readback and reversible fallback');
}finally{
 try{if(ctx)await ctx.close();}finally{
  server.kill();rmSync(lab,{recursive:true,force:true});
  report.blockedHosts=[...new Set(report.blockedHosts)];
  writeFileSync(join(out,'j4-native-zoom.json'),JSON.stringify(report,null,2));
 }
}
