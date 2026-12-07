import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { setTimeout as sleep } from 'node:timers/promises';
import { createHash } from 'node:crypto';

assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.platform,'win32');
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(require('playwright-core/package.json').version,'1.61.0');
const {chromium}=require('playwright-core');
const lab=process.env.DC_LAB_ROOT, evidence=process.env.DC_EVIDENCE;
const web='http://127.0.0.1:5173', api='http://127.0.0.1:8005';
const url=web+'/cb02-native-zoom-lab.html';
const report={schema:'CB02_J6B_WINDOWS_NATIVE_R3',head:process.env.CB02_HEAD,
  scope:'real React component; real Windows Chromium native tab zoom; actual NVDA speech log; synthetic intercepted API only',
  cases:[],screenshots:[],requests:[],speech:[],pageErrors:[],diagnostics:[]};
const mark=name=>{report.cases.push(name);console.log('CB02_NATIVE_PASS '+name)};
const ps=script=>execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{encoding:'utf8',timeout:20000,windowsHide:true});
const send=keys=>{
  assert(['{TAB}','+{TAB}','{ENTER}'].includes(keys));
  const activated=ps("$w=New-Object -ComObject WScript.Shell; if(-not $w.AppActivate('CB02 Native Windows LAB')){throw 'Chrome window not active'}; Start-Sleep -Milliseconds 250; $w.SendKeys('"+keys+"'); 'KEY_SENT'");
  assert(activated.includes('KEY_SENT'));
};
const logPath=process.env.CB02_NVDA_LOG;
const readLog=()=>fs.existsSync(logPath)?fs.readFileSync(logPath,'utf8'):'';
const targets=['Votre demande en français','Comprendre la demande'];
const speechLines=(text)=>text.split(/\r?\n/).filter(l=>/\bSpeaking\s*[:\[]/i.test(l));
function speechDiagnostic(checkpoint,label){
  const all=readLog();
  const fresh=all.slice(checkpoint);
  const lines=speechLines(fresh);
  // Only counts and known fixture labels; never publish raw desktop speech.
  const diag={label,logChars:all.length,checkpoint,freshChars:fresh.length,
    totalSpeechEvents:speechLines(all).length,freshSpeechEvents:lines.length,
    matchingLabels:targets.map(t=>({label:t,count:lines.filter(l=>l.normalize('NFC').includes(t)).length})),
    focusEventMentions:(fresh.match(/gainFocus|event_gainFocus|focusEntered/gi)||[]).length,
    errorMentions:(fresh.match(/ERROR|Traceback|CRITICAL/gi)||[]).length,
    speechModeMentions:(fresh.match(/speech mode|SpeechMode/gi)||[]).length};
  report.diagnostics.push(diag);
  console.log('CB02_NATIVE_NVDA_DIAG='+JSON.stringify(diag));
}
async function announced(checkpoint,name,phase){
  for(let i=0;i<75;i++){
    const all=readLog();
    assert(all.length>=checkpoint,'NVDA log reset during observation');
    const matching=speechLines(all.slice(checkpoint)).filter(l=>l.normalize('NFC').includes(name));
    if(matching.length){
      report.speech.push({control:name,phase,source:'NVDA speech log',matchingLineCount:matching.length,phrase:name});
      return;
    }
    await sleep(200);
  }
  speechDiagnostic(checkpoint,phase+'_'+name);
  throw new Error('No fresh NVDA speech event for '+name);
}
async function ready(){
  for(let i=0;i<60;i++){
    try{if((await fetch(url,{signal:AbortSignal.timeout(1000)})).ok)return;}catch{}
    await sleep(500);
  }
  throw new Error('Vite not ready');
}
let ctx,stage='boot';
try{
  await ready();
  const ext=path.join(lab,'zoom-probe');
  fs.mkdirSync(ext);
  fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify({manifest_version:3,name:'CB02 local zoom probe',version:'1.0',permissions:['tabs'],host_permissions:['http://127.0.0.1/*'],background:{service_worker:'worker.js'}}));
  fs.writeFileSync(path.join(ext,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
  ctx=await chromium.launchPersistentContext(path.join(lab,'chrome-profile'),{
    headless:false,viewport:null,
    args:['--disable-extensions-except='+ext,'--load-extension='+ext,
      '--window-size=1280,900','--force-renderer-accessibility','--disable-background-networking','--disable-sync',
      '--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
      // Use Chromium's native proxy arguments, not the Playwright proxy wrapper.
      // Subtract implicit loopback exemptions; allow only the Vite lab origin.
      // The synthetic API is fulfilled by context.route, never sent to a server.
      '--proxy-server=http://127.0.0.1:1',
      '--proxy-bypass-list=<-loopback>;127.0.0.1:5173']
  });
  const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
  const page=ctx.pages()[0]||await ctx.newPage();
  await ctx.route('**/*',r=>{
    const u=new URL(r.request().url());
    if(u.origin===web&&['GET','HEAD'].includes(r.request().method()))return r.continue();
    if(u.origin===api&&u.pathname==='/api/bot/guided/preview'&&r.request().method()==='POST'){
      const body=r.request().postDataJSON();
      report.requests.push({method:'POST',path:u.pathname,syntheticStub:true});
      assert.deepEqual(body,{utterance:'Mon agenda demain'});
      return r.fulfill({json:{status:'requires_server_authorization',intent:'AGENDA_READ',
        fields:{date:{value:'2026-12-08',source:'deterministic_relative_or_explicit',rule:'CABINET_DAY'}},
        message:'Syntaxe comprise ; contrôles serveur obligatoires.',proposal:null,executable:false}});
    }
    report.requests.push({method:r.request().method(),path:u.pathname,blocked:true});
    return r.abort();
  });
  page.on('pageerror',e=>report.pageErrors.push(e.name));
  await page.goto(url);
  await page.bringToFront();
  const input=page.getByRole('textbox',{name:'Votre demande en français'});
  const button=page.getByRole('button',{name:'Comprendre la demande',exact:true});
  await input.waitFor();
  await input.fill('Mon agenda demain');
  assert(await button.isEnabled());
  const zoom=async factor=>worker.evaluate(async ({url,factor})=>{
    const tab=(await chrome.tabs.query({})).find(t=>t.url===url);
    if(!tab||tab.id===undefined)throw Error('Target tab missing');
    if(factor!==null)await chrome.tabs.setZoom(tab.id,factor);
    return chrome.tabs.getZoom(tab.id);
  },{url,factor});
  const measure=()=>page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,
    scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth}));
  const shot=async name=>{
    const filename=name+'.png';
    const target=path.join(evidence,filename);
    await page.screenshot({path:target,fullPage:true,scale:'device'});
    report.screenshots.push({file:filename,sha256:createHash('sha256').update(fs.readFileSync(target)).digest('hex')});
  };
  stage='native_zoom';
  assert.equal(await zoom(1),1);
  await sleep(500);
  report.before=await measure();
  await shot('native-100-before');
  stage='nvda_calibration_100';
  assert(fs.existsSync(logPath),'NVDA log unavailable');
  assert(ps("if(-not (Get-Process -Name nvda -ErrorAction SilentlyContinue)){throw 'NVDA absent'}; 'NVDA_RUNNING'").includes('NVDA_RUNNING'));
  // CDP AX tree is diagnostic only; it does not substitute for NVDA speech.
  const cdp=await ctx.newCDPSession(page);
  const ax=await cdp.send('Accessibility.getFullAXTree');
  const axNames=ax.nodes.filter(n=>!n.ignored).map(n=>n.name?.value);
  assert(targets.every(t=>axNames.includes(t)),'Required controls absent in browser accessibility tree');
  report.browserAX={requiredControlsPresent:true};
  await cdp.detach();
  // Re-establish actual native focus at 100% and require one fresh control
  // announcement before testing 200%. This separates capture setup from zoom.
  await page.bringToFront();
  await button.focus();
  await sleep(1000);
  let calibrationCheckpoint=readLog().length;
  send('+{TAB}');
  await sleep(500);
  assert(await input.evaluate(e=>document.activeElement===e));
  await announced(calibrationCheckpoint,targets[0],'calibration_100');
  assert.equal(await zoom(null),1);
  mark('nvda_fresh_calibration_100');
  stage='native_zoom';
  assert.equal(await zoom(2),2);
  await sleep(700);
  report.after=await measure();
  assert.equal(await zoom(null),2);
  assert(report.before.width/report.after.width>=1.85&&report.before.width/report.after.width<=2.15);
  assert(report.after.scrollWidth<=report.after.clientWidth+1);
  await shot('native-200-before');
  mark('native_chrome_getzoom_2_and_reflow');
  stage='nvda';
  assert(fs.existsSync(logPath),'NVDA log unavailable');
  assert(ps("if(-not (Get-Process -Name nvda -ErrorAction SilentlyContinue)){throw 'NVDA absent'}; 'NVDA_RUNNING'").includes('NVDA_RUNNING'));
  await page.bringToFront();
  await button.focus();
  await sleep(1000);
  let checkpoint=readLog().length;
  send('+{TAB}');
  await sleep(500);
  assert(await input.evaluate(e=>document.activeElement===e));
  await announced(checkpoint,'Votre demande en français','native_200_input');
  assert.equal(await zoom(null),2);
  checkpoint=readLog().length;
  send('{TAB}');
  await sleep(500);
  assert(await button.evaluate(e=>document.activeElement===e));
  await announced(checkpoint,'Comprendre la demande','native_200_button');
  assert.equal(await zoom(null),2);
  assert.equal(await input.inputValue(),'Mon agenda demain');
  assert(await button.isEnabled());
  mark('native_tab_shift_tab_and_nvda_two_announcements_at_200');
  stage='preview';
  send('{ENTER}');
  const result=page.getByRole('status');
  await result.waitFor({timeout:10000});
  assert((await result.innerText()).includes('Prévisualisation sans écriture'));
  assert.equal(await input.inputValue(),'Mon agenda demain');
  assert.equal(await zoom(null),2);
  assert.equal(report.requests.filter(r=>r.syntheticStub).length,1);
  assert.equal(report.requests.filter(r=>!r.blocked&&r.method==='POST').length,1);
  const sw=await page.evaluate(async()=>({controlled:!!navigator.serviceWorker.controller,registrations:(await navigator.serviceWorker.getRegistrations()).length}));
  assert.deepEqual(sw,{controlled:false,registrations:0});
  report.pwa=sw;
  assert.deepEqual(report.pageErrors,[]);
  await shot('native-200-after');
  mark('synthetic_nonexecuting_preview_no_reload_or_pwa');
  report.status='PASS';
}catch(e){
  report.status='FAIL';report.failure={stage,type:e.name,message:String(e.message).slice(0,250)};
  console.error('CB02_NATIVE_FAIL '+stage+' '+e.name+' '+String(e.message).slice(0,250));process.exitCode=1;
}finally{
  await ctx?.close();
  fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2));
  console.log('CB02_NATIVE_CASES='+report.cases.length);
}
