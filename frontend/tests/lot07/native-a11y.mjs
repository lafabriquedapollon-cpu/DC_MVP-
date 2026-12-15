import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {setTimeout as sleep} from 'node:timers/promises';

assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.platform,'win32');
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(require('playwright-core/package.json').version,'1.61.0');
const {chromium}=require('playwright-core');
const root=process.env.DC_LAB_ROOT, evidence=process.env.DC_EVIDENCE;
const origin='http://127.0.0.1:5198'; let url=origin+'/native-a11y.html?theme=elite';
const report={scope:'LOT07 R3 and R5 real UI components; synthetic R3 context and R5 GET fixtures; native Windows keyboard, NVDA and browser zoom; DB and real HTTP qualified separately',head:process.env.GITHUB_SHA,cases:[],screenshots:[],failures:[],speech:[],diagnostics:[]};
const ext=path.join(root,'zoom-probe');
fs.mkdirSync(ext);
fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify({manifest_version:3,name:'CB03 local zoom probe',version:'1.0',permissions:['tabs'],host_permissions:['http://127.0.0.1/*'],background:{service_worker:'worker.js'}}));
fs.writeFileSync(path.join(ext,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
let ctx;
try {
  let ready=false;
  for(let i=0;i<60;i++){try{if((await fetch(url,{signal:AbortSignal.timeout(1000)})).ok){ready=true;break;}}catch{} await sleep(500);}
  assert(ready,'Vite not ready');
  ctx=await chromium.launchPersistentContext(path.join(root,'chrome-profile'),{
    headless:false,viewport:null,args:['--disable-extensions-except='+ext,'--load-extension='+ext,
    '--window-size=1280,900','--force-renderer-accessibility','--disable-background-networking','--disable-sync','--disable-quic',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>;127.0.0.1:5198']});
  const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
  const page=ctx.pages()[0]||await ctx.newPage();
  await page.addInitScript(()=>{
    // Diagnostic only: never synthesize events, change focus or record typed text.
    const trace=[]; let sequence=0;
    Object.defineProperty(window,'__cb03NativeTrace',{value:trace});
    const target=e=>({tag:e?.tagName||'',id:e?.id||'',type:e?.getAttribute?.('type')||'',
      marker:e?.getAttribute?.('data-cb03-focus')||'',
      checked:e?.type==='checkbox'?e.checked:undefined});
    for(const name of ['keydown','keyup','focusin','change'])document.addEventListener(name,e=>{
      if((name==='keydown'||name==='keyup')&&!['Tab','Enter',' ','Shift','ArrowRight','ArrowLeft','Home','End'].includes(e.key))return;
      trace.push({sequence:++sequence,event:name,key:e.key,shift:e.shiftKey,trusted:e.isTrusted,target:target(e.target),active:target(document.activeElement)});
      if(trace.length>100)trace.shift();
    },true);
  });
  const cdp=await ctx.newCDPSession(page);
  const {windowId}=await cdp.send('Browser.getWindowForTarget');
  await cdp.send('Browser.setWindowBounds',{windowId,bounds:{windowState:'maximized'}});
  await cdp.detach();
  const zoom=async factor=>worker.evaluate(async ({url,factor})=>{
    const tab=(await chrome.tabs.query({})).find(t=>t.url===url);
    if(!tab||tab.id===undefined)throw Error('LAB tab missing');
    if(factor!==null)await chrome.tabs.setZoom(tab.id,factor);
    return chrome.tabs.getZoom(tab.id);
  },{url,factor});
  const measure=()=>page.evaluate(()=>({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth}));
  const focus=()=>page.evaluate(()=>({tag:document.activeElement?.tagName, text:(document.activeElement?.getAttribute('aria-label')||document.activeElement?.textContent||'').trim().slice(0,120),id:document.activeElement?.id||'',target:document.activeElement?.getAttribute('data-cb03-focus')||'',type:document.activeElement?.getAttribute('type')||'',checked:document.activeElement?.type==='checkbox'?document.activeElement.checked:undefined}));
  const shot=async name=>{const file=name+'.png',target=path.join(evidence,file);await page.screenshot({path:target,fullPage:true,scale:'device'});report.screenshots.push({file,sha256:createHash('sha256').update(fs.readFileSync(target)).digest('hex')});};
  const ps=script=>execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{encoding:'utf8',timeout:20000,windowsHide:true});
  let stage='setup';
  // Bounded startup diagnostics, no request payload, cookies, or arbitrary console text.
  let startupEvents=[];
  const recordStartup=(event,data)=>{
    startupEvents.push({stage,event,...data});
    if(startupEvents.length>40)startupEvents.shift();
  };
  const localPath=raw=>{
    try{const u=new URL(raw);return u.origin===origin?u.pathname:'non-lab-origin';}
    catch{return 'unparseable';}
  };
  page.on('pageerror',e=>recordStartup('pageerror',{kind:e.name||'Error',message:String(e.message).slice(0,160)}));
  page.on('requestfailed',req=>{
    const p=localPath(req.url());
    if(!p.startsWith('/api/'))recordStartup('requestfailed',{path:p,resource:req.resourceType(),reason:req.failure()?.errorText});
  });
  page.on('response',res=>{
    const p=localPath(res.url());
    if(res.status()>=400&&!p.startsWith('/api/'))recordStartup('static-response',{path:p,status:res.status()});
  });
  // Native Windows INPUT records with a checked return count. Never reactivate
  // the window between keystrokes: that can desynchronize NVDA virtual focus.
  const nativeSource = `using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
public static class CB03NativeInput {
 [StructLayout(LayoutKind.Sequential)] public struct KEYBDINPUT {
   public ushort wVk,wScan; public uint dwFlags,time; public UIntPtr dwExtraInfo;
 }
 [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT {
   public int dx,dy; public uint mouseData,dwFlags,time; public UIntPtr dwExtraInfo;
 }
 [StructLayout(LayoutKind.Sequential)] public struct HARDWAREINPUT {
   public uint uMsg; public ushort wParamL,wParamH;
 }
 [StructLayout(LayoutKind.Explicit)] public struct UNION {
   [FieldOffset(0)] public KEYBDINPUT ki;
   [FieldOffset(0)] public MOUSEINPUT mi;
   [FieldOffset(0)] public HARDWAREINPUT hi;
 }
 [StructLayout(LayoutKind.Sequential)] public struct INPUT {
   public uint type; public UNION u;
 }
 [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint n,INPUT[] inputs,int size);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h,StringBuilder b,int n);
 [DllImport("user32.dll")] static extern short GetAsyncKeyState(int v);
 static void Edge(ushort vk,bool up) {
   INPUT i=new INPUT(); i.type=1; i.u.ki.wVk=vk; i.u.ki.dwFlags=(up?2u:0u)|((vk==0x25||vk==0x27||vk==0x23||vk==0x24||vk==0x2D)?1u:0u);
   if(SendInput(1,new INPUT[]{i},Marshal.SizeOf(typeof(INPUT)))!=1)
     throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error(),"SendInput");
 }
 public static void Tap(ushort vk,bool shift,bool nvdaModifier) {
   if((GetAsyncKeyState(0x10)&0x8000)!=0||(GetAsyncKeyState(0x11)&0x8000)!=0||(GetAsyncKeyState(0x12)&0x8000)!=0)
     throw new InvalidOperationException("Unexpected held modifier");
   if(shift)Edge(0x10,false);
   if(nvdaModifier)Edge(0x2D,false);
   try {Edge(vk,false);Thread.Sleep(90);Edge(vk,true);}
   finally {if(nvdaModifier)Edge(0x2D,true);if(shift)Edge(0x10,true);}
 }
}`;
  const keyTrace = async()=>page.evaluate(()=>window.__cb03NativeTrace?.slice(-24)||[]);
  async function send(keys) {
    const codes={'{TAB}':9,'+{TAB}':9,'{ENTER}':13,' ':32,'{RIGHT}':39,'{LEFT}':37,'{HOME}':36,'{END}':35,'{NVDA+SPACE}':32};
    assert(Object.hasOwn(codes,keys),'Unknown native key');
    const beforeFocus=await focus();
    const beforeTrace=await keyTrace();
    const raw=ps("$ErrorActionPreference='Stop'; Add-Type -TypeDefinition @'\n"+nativeSource+"\n'@\n"+
      "function IsLabForeground { $h=[CB03NativeInput]::GetForegroundWindow(); [uint32]$id=0; [CB03NativeInput]::GetWindowThreadProcessId($h,[ref]$id)|Out-Null; $t=New-Object System.Text.StringBuilder 512; [CB03NativeInput]::GetWindowText($h,$t,512)|Out-Null; $p=Get-Process -Id $id -ErrorAction SilentlyContinue; return [bool]($p.ProcessName -eq 'chrome' -and $t.ToString().Contains('LOT07 J1 Windows LAB')) }; "+
      "if(-not (IsLabForeground)){throw 'LAB not foreground before SendInput'}; "+
      "[CB03NativeInput]::Tap("+codes[keys]+","+(keys==='+{TAB}'?'$true':'$false')+","+(keys==='{NVDA+SPACE}'?'$true':'$false')+"); "+
      "if(-not (IsLabForeground)){throw 'LAB lost foreground after SendInput'}; @{pre=$true;after=$true;sent=$true;transport='Win32 SendInput'}|ConvertTo-Json -Compress");
    const native=JSON.parse(raw.trim());
    await sleep(450);
    const diag={stage,key:keys,native,beforeFocus,afterFocus:await focus(),beforeTrace,afterTrace:await keyTrace()};
    report.diagnostics.push(diag);
    console.log('LOT07_NVDA_FOCUS_NATIVE='+JSON.stringify(diag));
    assert.equal(native.sent,true);
    return diag;
  }

  const logPath=process.env.CB02_NVDA_LOG;
  assert(logPath&&fs.existsSync(logPath),'NVDA log unavailable');
  assert(ps("if(-not (Get-Process -Name nvda -ErrorAction SilentlyContinue)){throw 'NVDA absent'}; 'NVDA_RUNNING'").includes('NVDA_RUNNING'));
  const readLog=()=>fs.readFileSync(logPath,'utf8');
  const normalized=s=>s.normalize('NFC').replace(/[’‘]/g,"'").toLowerCase();
  async function announced(checkpoint,phrase,label,collection=report.speech){
    for(let i=0;i<75;i++){
      const all=readLog();assert(all.length>=checkpoint,'NVDA log reset');
      const lines=all.slice(checkpoint).split(/\r?\n/).filter(l=>/\bSpeaking\s*[:\[]/i.test(l));
      const n=lines.filter(l=>normalized(l).includes(normalized(phrase))).length;
      if(n){collection.push({label,phrase,matchingLineCount:n,source:'NVDA speech log'});console.log('LOT07_NVDA_NVDA_PASS '+label);return;}
      await sleep(200);
    }
    report.diagnostics.push({label,freshChars:readLog().length-checkpoint});
    throw Error('Missing fresh NVDA speech: '+label);
  }
  // First test corrected native extended-key transport with the default NVDA mode.
  // Only if the trusted DOM key is absent and state is unchanged, use the documented
  // user keyboard command to enter focus mode and require a fresh NVDA mode announcement.
  // Mode announcements are separate evidence, never counted toward the 24 target labels.
  report.modeSpeech=[];
  report.keyDelivery=[];
  async function focusedKey(keys,domKey,loc,snapshot,label){
    assert(await active(loc),'Unexpected focus before '+label);
    const before=await snapshot();
    const delivered=d=>d.afterTrace.some(e=>e.sequence>(d.beforeTrace.at(-1)?.sequence||0)&&e.event==='keydown'&&e.key===domKey&&e.trusted===true);
    let d=await send(keys);
    let method='extended-key/default-mode';
    if(!delivered(d)){
      assert.deepEqual(await snapshot(),before,'Unobserved key changed state: '+label);
      assert(await active(loc),'Focus changed before mode switch: '+label);
      const checkpoint=readLog().length;
      await send('{NVDA+SPACE}');
      await announced(checkpoint,'focus mode',label+' NVDA mode',report.modeSpeech);
      assert(await active(loc),'Focus changed during NVDA mode switch: '+label);
      d=await send(keys);
      method='extended-key/confirmed-focus-mode';
    }
    assert(delivered(d),'No fresh trusted '+domKey+' on '+label);
    assert(await active(loc),'Focus lost after '+label);
    report.keyDelivery.push({label,method,key:domKey,trusted:true});
    console.log('LOT07_NVDA_KEY_DELIVERY '+JSON.stringify(report.keyDelivery.at(-1)));
  }
  const nativeShot=async(name,expectedZoom,control)=>{
    assert.equal(await zoom(null),expectedZoom);
    if(control)await control.scrollIntoViewIfNeeded();
    // Capture only; do not reactivate the window and disturb NVDA focus.
    await sleep(350);
    const filename=name+'.png';
    const target=path.join(evidence,filename);
    const out=ps("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Drawing; Add-Type -AssemblyName System.Windows.Forms; Add-Type -TypeDefinition @'\n"+
      "using System; using System.Runtime.InteropServices; using System.Text;\n"+
      "public static class CB03Capture {\n"+
      "[StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left,Top,Right,Bottom; }\n"+
      "[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow();\n"+
      "[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h,out RECT r);\n"+
      "[DllImport(\"user32.dll\")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);\n"+
      "[DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h,StringBuilder b,int n);\n"+
      "[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();\n"+
      "}\n'@\n"+
      "[CB03Capture]::SetProcessDPIAware() | Out-Null; "+
      "$h=[CB03Capture]::GetForegroundWindow(); $title=New-Object System.Text.StringBuilder 512; [CB03Capture]::GetWindowText($h,$title,512)|Out-Null; "+
      "[uint32]$procId=0; [CB03Capture]::GetWindowThreadProcessId($h,[ref]$procId)|Out-Null; $p=Get-Process -Id $procId; "+
      "if($p.ProcessName -ne 'chrome' -or -not $title.ToString().Contains('LOT07 J1 Windows LAB')){throw 'Foreground is not the synthetic Chrome LAB'}; "+
      "$r=New-Object CB03Capture+RECT; if(-not [CB03Capture]::GetWindowRect($h,[ref]$r)){throw 'No window rect'}; "+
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



  const scope={tenantId:'1001',userId:'1002',workstationId:'synthetic-station',patientId:1,
    authenticated:true,workstationVerified:true,cssViewportWidth:1920,allowedModules:['dossier','agenda']};
  await ctx.addInitScript(scope=>{
    if(new URLSearchParams(location.search).has('d3native')){window.__R14_SCOPE=scope;window.__R14_D3=true;}
    document.addEventListener('DOMContentLoaded',()=>{document.title='LOT07 J1 Windows LAB';},{once:true});
  },scope);
  const denied=[],errors=[],writes=[],reads=[];
  report.network={denied,errors,writes,reads};
  page.on('pageerror',e=>errors.push(e.name));
  await ctx.routeWebSocket('**/*',ws=>ws.close());
  await ctx.route('**/*',r=>{
    const u=new URL(r.request().url()),method=r.request().method();
    if(u.origin!==origin){denied.push(u.origin);return r.abort();}
    if(!['GET','HEAD'].includes(method)){writes.push({method,path:u.pathname});return r.abort();}
    if(!u.pathname.startsWith('/api/'))return r.continue();
    const q=new URL(page.url()).searchParams;
    if(!q.has('d3native')||method!=='GET'){denied.push(u.pathname);return r.abort();}
    if(u.pathname==='/api/workstation/bootstrap'){
      reads.push(u.pathname);
      return r.fulfill({json:{authenticated:true,enrollmentRequired:false,stationLocked:false,defaultExperience:'cabinet',workstationId:scope.workstationId}});
    }
    if(u.pathname==='/api/workstation/r5-preferences'&&u.searchParams.get('contractVersion')==='2'){
      reads.push(u.pathname);
      return r.fulfill({json:{revision:2,canRollback:true,record:{version:2,tenantId:scope.tenantId,userId:scope.userId,workstationId:scope.workstationId,signature:'core',layout:null,appearance:{theme:q.get('d3native'),density:'comfortable'}}}});
    }
    denied.push(u.pathname);return r.abort();
  });
  const check=(label,value)=>{assert.ok(value,label);report.cases.at(-1).checks.push(label);console.log('LOT07_NVDA_CHECK '+label);};
  const active=loc=>loc.evaluate(el=>el===document.activeElement);
  async function reach(loc,label,reverseFrom=null){
    for(let i=0;i<24;i++){
      if(await active(loc))return;
      // After the native 200% reflow the removed separator can leave the
      // sequential focus start after the command. From the next known
      // control, navigate backwards once instead of tabbing into chrome.
      if(reverseFrom&&await active(reverseFrom)){
        const d=await send('+{TAB}');
        assert(d.afterTrace.some(e=>e.sequence>(d.beforeTrace.at(-1)?.sequence||0)&&e.event==='keydown'&&e.key==='Tab'&&e.shift===true&&e.trusted===true),'Missing fresh trusted Shift+Tab: '+label);
        assert(await active(loc),'Native reverse navigation did not reach '+label);
        console.log('LOT07_NVDA_REVERSE_TAB_PASS '+label);
        return;
      }
      await send('{TAB}');
    }
    throw Error('Native keyboard target unreachable: '+label);
  }
  async function reachSpeech(loc,label,phrase,reverseFrom=null){
    const checkpoint=readLog().length;
    await reach(loc,label,reverseFrom);
    await announced(checkpoint,phrase,label);
    check(label+' active',await active(loc));
  }
  const dims=()=>page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth}));
  const noOverflow=async()=>{const m=await dims();return m.scroll<=m.client+1;};
  const panes=()=>page.locator('[data-testid^="r3-three-pane-"]').evaluateAll(es=>es.map(e=>Math.round(e.getBoundingClientRect().width)));
  const focusVisible=loc=>loc.evaluate(el=>{
    const r=el.getBoundingClientRect(),s=getComputedStyle(el);
    return el===document.activeElement&&r.width>0&&r.height>0&&r.left>=-1&&r.right<=innerWidth+1&&
      r.top>=-1&&r.bottom<=innerHeight+1&&s.visibility==='visible';
  });
  async function open(target){
    url=target;
    await page.goto(url);await page.bringToFront();
    await page.waitForFunction(()=>document.title==='LOT07 J1 Windows LAB');
    assert.equal(await zoom(1),1);
    await page.waitForFunction(()=>document.hasFocus());
    await page.evaluate(()=>document.fonts.ready.then(()=>undefined));
  }
  for(const theme of ['elite','dark']){
    stage='R3-'+theme;
    const entry={stage,checks:[],status:'FAIL'};report.cases.push(entry);
    await open(origin+'/native-a11y.html?theme='+theme);
    const baseline=await dims();entry.baseline=baseline;
    check('native desktop baseline >=1524 '+theme,baseline.width>=1524);
    await page.getByTestId('r3-three-workspace').waitFor();
    check('three genuine slots '+theme,(await panes()).length===3);
    check('no overflow 100 '+theme,await noOverflow());
    const s0=page.getByTestId('r3-three-separator-0'),s1=page.getByTestId('r3-three-separator-1');
    await reachSpeech(s0,'R3 separator 1 '+theme,'Séparateur 1');
    const before=await panes();await focusedKey('{RIGHT}','ArrowRight',s0,panes,'R3 first separator '+theme);
    await page.waitForFunction(w=>Math.round(document.querySelector('[data-testid="r3-three-pane-0"]').getBoundingClientRect().width)===w,before[0]+12);
    const after=await panes();check('native arrow adjacent only '+theme,after[0]===before[0]+12&&after[1]===before[1]-12&&after[2]===before[2]);
    check('separator focus retained '+theme,await focusVisible(s0));
    await reachSpeech(s1,'R3 separator 2 '+theme,'Séparateur 2');
    const old=await panes();await focusedKey('{LEFT}','ArrowLeft',s1,panes,'R3 second separator '+theme);
    await page.waitForFunction(w=>Math.round(document.querySelector('[data-testid="r3-three-pane-1"]').getBoundingClientRect().width)===w,old[1]-12);
    const moved=await panes();check('second native arrow adjacent only '+theme,moved[0]===old[0]&&moved[1]===old[1]-12&&moved[2]===old[2]+12);
    await nativeShot('r3-'+theme+'-100',1,s1);
    // Genuine native zoom, no CSS zoom or emulated viewport.
    assert.equal(await zoom(2),2);
    await page.waitForFunction(w=>innerWidth/w>=.47&&innerWidth/w<=.53,baseline.width);
    await page.getByTestId('r3-three-denied').waitFor();
    const half=await dims();entry.zoom200=half;
    check('DPR doubled '+theme,half.dpr/baseline.dpr>=1.95&&half.dpr/baseline.dpr<=2.05);
    check('safe narrow fallback '+theme,(await panes()).length===0&&await noOverflow());
    await reachSpeech(page.getByTestId('synthetic-command'),'R3 command 200 '+theme,'Commande de test',page.getByTestId('synthetic-revoke'));
    check('identity visible 200 '+theme,await page.getByTestId('synthetic-identity').isVisible());
    await nativeShot('r3-'+theme+'-200',2,page.getByTestId('synthetic-command'));
    assert.equal(await zoom(1),1);await page.getByTestId('r3-three-workspace').waitFor();
    check('three slots restored without old focus '+theme,(await panes()).length===3&&!(await active(s0))&&!(await active(s1)));
    const revoke=page.getByTestId('synthetic-revoke');
    await reachSpeech(revoke,'R3 revoke '+theme,'Révoquer contexte');
    await send('{ENTER}');await page.getByTestId('r3-three-denied').waitFor();
    check('native revoke unmounts all patient slots '+theme,(await panes()).length===0);
    await nativeShot('r3-'+theme+'-revoked',1,revoke);
    entry.status='PASS';
  }
  for(const theme of ['elite','dark']){
    for(const factor of [1,2]){
      stage='R5-'+theme+'-'+factor;const entry={stage,checks:[],status:'FAIL'};report.cases.push(entry);
      const readStart=reads.length;
      await open(origin+'/j4c-restart.html?d3native='+theme+'&density=comfortable');
      await page.getByTestId('r5-signature-prefs').waitFor();
      await page.waitForFunction(t=>document.documentElement.dataset.theme===(t==='elite'?'':t),theme);
      const baseline=await dims();entry.baseline=baseline;
      if(factor===2){assert.equal(await zoom(2),2);await page.waitForFunction(w=>innerWidth/w>=.47&&innerWidth/w<=.53,baseline.width);}
      entry.current=await dims();check('native zoom readback '+stage,await zoom(null)===factor);
      check('R5 initial reflow '+stage,await noOverflow());
      check('R5 independent GET fixtures '+stage,reads.slice(readStart).includes('/api/workstation/bootstrap')&&reads.slice(readStart).includes('/api/workstation/r5-preferences'));
      const th=page.getByLabel('Thème R5'),density=page.getByLabel('Densité R5');
      await reachSpeech(th,'theme selector '+stage,'Thème R5');
      await reachSpeech(density,'density selector '+stage,'Densité R5');
      check('density focus visible '+stage,await focusVisible(density));
      await focusedKey('{END}','End',density,()=>density.inputValue(),'R5 density '+stage);await page.waitForFunction(()=>document.querySelector('[aria-label="Densité R5"]').value==='compact');
      check('native density choice '+stage,await density.inputValue()==='compact');
      await page.waitForFunction(()=>document.querySelector('[data-testid="r5-appearance-status"]')?.textContent==='Sélection non enregistrée.');
      const preview=page.getByRole('button',{name:'Aperçu',exact:true});
      await reachSpeech(preview,'preview '+stage,'Aperçu');await send('{ENTER}');
      await page.waitForFunction(()=>document.documentElement.dataset.r5Density==='compact');
      check('preview only and reflow '+stage,await noOverflow()&&writes.length===0);
      await nativeShot('r5-'+theme+'-'+factor+'-preview',factor,preview);
      const cancel=page.getByRole('button',{name:'Annuler',exact:true});
      await reachSpeech(cancel,'cancel '+stage,'Annuler');await send('{ENTER}');
      await page.waitForFunction(()=>document.documentElement.dataset.r5Density==='comfortable');
      check('cancel restores confirmed appearance '+stage,await density.inputValue()==='comfortable');
      const logout=page.getByTestId('d3-logout');await reach(logout,'logout '+stage);await send('{ENTER}');
      await page.getByTestId('r5-signature-locked').waitFor();
      check('context loss removes preferences '+stage,await page.getByTestId('r5-signature-prefs').count()===0&&await density.count()===0);
      await nativeShot('r5-'+theme+'-'+factor+'-locked',factor,logout);
      entry.status='PASS';
    }
  }
  assert.equal(denied.length,0,'Unexpected network request');assert.equal(errors.length,0,'Page errors');
  assert.equal(writes.length,0,'Unexpected mutation');assert.equal(report.speech.length,24,'Missing speech proof');
  assert.equal(report.screenshots.length,14,'Missing native capture proof');
  assert(report.screenshots.every(s=>s.native===true&&s.titleVerified===true&&/^[a-f0-9]{64}$/.test(s.sha256)),'Invalid native capture proof');
  assert.equal(new Set(report.screenshots.map(s=>s.file)).size,14,'Duplicate capture filenames');
}catch(e){report.failures.push({type:e.name,message:String(e.message).slice(0,500)});console.error('LOT07_NVDA_FAILURE '+String(e.message));}
finally{
  try{await ctx?.close();}finally{
    report.status=report.cases.length===6&&report.cases.every(c=>c.status==='PASS')&&report.speech.length===24&&report.failures.length===0?'PASS':'FAIL';
    fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2));
    console.log('LOT07_NVDA_RESULT '+report.status+' '+report.cases.filter(c=>c.status==='PASS').length+'/6 speech='+report.speech.length+'/24');
    if(report.status!=='PASS')process.exitCode=1;
  }
}
