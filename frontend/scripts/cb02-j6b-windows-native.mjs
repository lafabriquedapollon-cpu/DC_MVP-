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
const report={schema:'CB02_J6B_WINDOWS_NATIVE_R5',head:process.env.CB02_HEAD,
  scope:'real React component; real Windows Chromium native tab zoom; actual NVDA speech log; synthetic intercepted API only',
  cases:[],screenshots:[],requests:[],speech:[],pageErrors:[],diagnostics:[]};
const mark=name=>{report.cases.push(name);console.log('CB02_NATIVE_PASS '+name)};
const ps=script=>execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{encoding:'utf8',timeout:20000,windowsHide:true});
const send=keys=>{
  assert(['{TAB}','+{TAB}','{ENTER}'].includes(keys));
  const activated=ps("$ErrorActionPreference='Stop'; Add-Type -TypeDefinition @'\n"+
    "using System; using System.Runtime.InteropServices; using System.Text;\n"+
    "public static class CB02FocusProbe { [DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow(); [DllImport(\"user32.dll\")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p); [DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h,StringBuilder b,int n); }\n'@\n"+
    "function IsLabForeground { $h=[CB02FocusProbe]::GetForegroundWindow(); [uint32]$id=0; [CB02FocusProbe]::GetWindowThreadProcessId($h,[ref]$id)|Out-Null; $t=New-Object System.Text.StringBuilder 512; [CB02FocusProbe]::GetWindowText($h,$t,512)|Out-Null; $p=Get-Process -Id $id -ErrorAction SilentlyContinue; return [bool]($p.ProcessName -eq 'chrome' -and $t.ToString().Contains('CB02 Native Windows LAB')) }; "+
    "$w=New-Object -ComObject WScript.Shell; $before=IsLabForeground; if(-not $w.AppActivate('CB02 Native Windows LAB')){throw 'Chrome window not active'}; Start-Sleep -Milliseconds 250; $pre=IsLabForeground; if(-not $pre){throw 'LAB not foreground before key'}; $w.SendKeys('"+keys+"'); $after=IsLabForeground; @{before=$before;pre=$pre;after=$after;sent=$true}|ConvertTo-Json -Compress");
  const native=JSON.parse(activated.trim());
  report.diagnostics.push({stage,key:keys,native});
  console.log('CB02_FOCUS_NATIVE='+JSON.stringify({stage,key:keys,native}));
  assert.equal(native.sent,true);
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
  // Observe focus only; never change focus or consume keyboard events here.
  await page.evaluate(()=>{
    const trace=[];
    const identify=e=>{
      if(e===document.body)return 'body';
      if(e?.matches?.('input,textarea') && e.getAttribute('aria-label')==='Votre demande en français')return 'input';
      if(e?.matches?.('button') && e.textContent?.trim()==='Comprendre la demande')return 'button';
      return e?.tagName?.toLowerCase()||'none';
    };
    window.__cb02FocusTrace=trace;
    window.__cb02FocusSnapshot=()=>({active:identify(document.activeElement),documentHasFocus:document.hasFocus(),visibility:document.visibilityState,events:trace.slice(-40)});
    for(const type of ['focusin','focusout','keydown','keyup']){
      document.addEventListener(type,e=>{
        if(type.startsWith('key')&&!['Tab','Enter'].includes(e.key))return;
        trace.push({type,target:identify(e.target),key:type.startsWith('key')?e.key:null,shift:!!e.shiftKey,trusted:e.isTrusted,time:Math.round(performance.now())});
        if(trace.length>80)trace.shift();
      },true);
    }
    for(const type of ['focus','blur'])window.addEventListener(type,()=>{trace.push({type,target:'window',time:Math.round(performance.now())});if(trace.length>80)trace.shift();});
  });
  const focusSnapshot=async label=>{
    const dom=await page.evaluate(()=>window.__cb02FocusSnapshot());
    const diag={stage,label,dom,inputFocused:await input.evaluate(e=>document.activeElement===e),buttonFocused:await button.evaluate(e=>document.activeElement===e)};
    report.diagnostics.push(diag);
    console.log('CB02_FOCUS_DOM='+JSON.stringify(diag));
  };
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
  // Capture the visible foreground Chrome window through Win32/GDI, not CDP.
  // Fail closed if the window is not fully on a single monitor or not Chrome LAB.
  // No whole-desktop artifact is ever saved.
  const nativeShot=async(name,expectedZoom,control)=>{
    assert.equal(await zoom(null),expectedZoom);
    if(control)await control.scrollIntoViewIfNeeded();
    await page.bringToFront();
    await sleep(350);
    const filename=name+'.png';
    const target=path.join(evidence,filename);
    const out=ps("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Drawing; Add-Type -AssemblyName System.Windows.Forms; Add-Type -TypeDefinition @'\n"+
      "using System; using System.Runtime.InteropServices; using System.Text;\n"+
      "public static class CB02Capture {\n"+
      "[StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left,Top,Right,Bottom; }\n"+
      "[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow();\n"+
      "[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h,out RECT r);\n"+
      "[DllImport(\"user32.dll\")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);\n"+
      "[DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h,StringBuilder b,int n);\n"+
      "[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();\n"+
      "}\n'@\n"+
      "[CB02Capture]::SetProcessDPIAware() | Out-Null; "+
      "$h=[CB02Capture]::GetForegroundWindow(); $title=New-Object System.Text.StringBuilder 512; [CB02Capture]::GetWindowText($h,$title,512)|Out-Null; "+
      "[uint32]$procId=0; [CB02Capture]::GetWindowThreadProcessId($h,[ref]$procId)|Out-Null; $p=Get-Process -Id $procId; "+
      "if($p.ProcessName -ne 'chrome' -or -not $title.ToString().Contains('CB02 Native Windows LAB')){throw 'Foreground is not the synthetic Chrome LAB'}; "+
      "$r=New-Object CB02Capture+RECT; if(-not [CB02Capture]::GetWindowRect($h,[ref]$r)){throw 'No window rect'}; "+
      "$w=$r.Right-$r.Left; $ht=$r.Bottom-$r.Top; $bounds=[System.Drawing.Rectangle]::new($r.Left,$r.Top,$w,$ht); "+
      "$screen=[System.Windows.Forms.Screen]::FromHandle($h).Bounds; $visible=[System.Drawing.Rectangle]::Intersect($bounds,$screen); "+
      "if($w -lt 400 -or $ht -lt 300 -or $w -gt 4000 -or $ht -gt 4000 -or $visible.Width -lt ($w-16) -or $visible.Height -lt ($ht-16)){throw ('Window not sufficiently visible: window='+$w+'x'+$ht+' visible='+$visible.Width+'x'+$visible.Height+' monitor='+$screen.Width+'x'+$screen.Height)}; "+
      "$bmp=New-Object System.Drawing.Bitmap($visible.Width,$visible.Height); $g=[System.Drawing.Graphics]::FromImage($bmp); "+
      "try { $g.CopyFromScreen($visible.Location,[System.Drawing.Point]::Empty,$visible.Size); $bmp.Save('"+target.replaceAll("'","''")+"',[System.Drawing.Imaging.ImageFormat]::Png) } finally { $g.Dispose(); $bmp.Dispose() }; "+
      "@{width=$visible.Width;height=$visible.Height;process='chrome';method='GDI.CopyFromScreen foreground window';titleVerified=$true}|ConvertTo-Json -Compress");
    const meta=JSON.parse(out.trim());
    assert.equal(meta.titleVerified,true);
    assert.equal(await zoom(null),expectedZoom);
    report.screenshots.push({file:filename,sha256:createHash('sha256').update(fs.readFileSync(target)).digest('hex'),native:true,zoom:expectedZoom,...meta});
  };
  // Fit the actual OS window BEFORE the 100% baseline, not between zooms.
  // CDP window bounds are only placement; actual pixels are still Win32/GDI.
  stage='fit_native_window';
  const placement=await ctx.newCDPSession(page);
  const {windowId}=await placement.send('Browser.getWindowForTarget');
  await placement.send('Browser.setWindowBounds',{windowId,bounds:{windowState:'maximized'}});
  await page.bringToFront();
  await sleep(700);
  report.windowPlacement=await placement.send('Browser.getWindowBounds',{windowId});
  assert.equal(report.windowPlacement.bounds.windowState,'maximized');
  await placement.detach();
  stage='native_zoom';
  assert.equal(await zoom(1),1);
  await sleep(500);
  report.before=await measure();
  await shot('native-100-before');
  await nativeShot('window-100-before',1,input);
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
  await focusSnapshot('calibration_before_shift_tab');
  let calibrationCheckpoint=readLog().length;
  send('+{TAB}');
  await sleep(500);
  await focusSnapshot('calibration_after_shift_tab');
  speechDiagnostic(calibrationCheckpoint,'calibration_focus_probe');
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
  await nativeShot('window-200-before',2,input);
  await nativeShot('window-200-button',2,button);
  mark('native_chrome_getzoom_2_and_reflow');
  stage='nvda';
  assert(fs.existsSync(logPath),'NVDA log unavailable');
  assert(ps("if(-not (Get-Process -Name nvda -ErrorAction SilentlyContinue)){throw 'NVDA absent'}; 'NVDA_RUNNING'").includes('NVDA_RUNNING'));
  await page.bringToFront();
  await button.focus();
  await sleep(1000);
  await focusSnapshot('200_before_shift_tab');
  let checkpoint=readLog().length;
  send('+{TAB}');
  await sleep(500);
  await focusSnapshot('200_after_shift_tab');
  assert(await input.evaluate(e=>document.activeElement===e));
  await announced(checkpoint,'Votre demande en français','native_200_input');
  assert.equal(await zoom(null),2);
  checkpoint=readLog().length;
  send('{TAB}');
  await sleep(500);
  await focusSnapshot('200_after_tab');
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
  await nativeShot('window-200-after-result',2,result);
  assert.equal(report.screenshots.filter(s=>s.native).length,4);
  mark('four_independent_native_window_captures');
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
