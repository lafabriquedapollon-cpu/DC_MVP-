import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {setTimeout as sleep} from 'node:timers/promises';

assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.platform,'win32');
assert.equal(process.env.DC_CB04_NATIVE_LAB,'1');
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(require('playwright-core/package.json').version,'1.61.0');
const {chromium}=require('playwright-core');
const root=process.env.DC_LAB_ROOT, evidence=process.env.DC_EVIDENCE;
assert(root&&evidence&&path.resolve(root).startsWith(path.resolve(process.env.RUNNER_TEMP)+path.sep));
const origin='http://127.0.0.1:5173'; let url=origin+'/cb04-j3-mainlayout-lab.html?theme=light';
const report={scope:'J4 ON real MainLayout/CrownBotChat/CB04, Windows native browser zoom, intercepted API; actual NVDA speech and Win32 keys; no real DB',head:process.env.GITHUB_SHA,cases:[],screenshots:[],failures:[],speech:[],diagnostics:[],verdict:'RED'};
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
    headless:false,viewport:null,serviceWorkers:'allow',args:['--disable-extensions-except='+ext,'--load-extension='+ext,
    '--window-size=1280,900','--force-renderer-accessibility','--disable-background-networking','--disable-sync','--disable-quic',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>;127.0.0.1:5173']});
  const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
  const page=ctx.pages()[0]||await ctx.newPage();
  await page.addInitScript(()=>{
    // Diagnostic only: never synthesize events, change focus or record typed text.
    const trace=[];let sequence=0;
    Object.defineProperty(window,'__cb03NativeTrace',{value:trace});
    const target=e=>({tag:e?.tagName||'',id:e?.id||'',type:e?.getAttribute?.('type')||'',
      marker:e?.getAttribute?.('data-cb03-focus')||'',
      checked:e?.type==='checkbox'?e.checked:undefined});
    for(const name of ['keydown','keyup','focusin','change'])document.addEventListener(name,e=>{
      if((name==='keydown'||name==='keyup')&&!['Tab','Enter',' ','Shift','End','Home'].includes(e.key))return;
      trace.push({sequence:++sequence,event:name,key:e.key,shift:e.shiftKey,trusted:e.isTrusted,target:target(e.target),active:target(document.activeElement),inResults:e.target===document.querySelector('[aria-label="Résultats du briefing"]')});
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
   INPUT i=new INPUT(); i.type=1; i.u.ki.wVk=vk; i.u.ki.dwFlags=(up?2u:0u)|((vk==0x2D||vk==0x23||vk==0x24)?1u:0u);
   if(SendInput(1,new INPUT[]{i},Marshal.SizeOf(typeof(INPUT)))!=1)
     throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error(),"SendInput");
 }
 public static void Tap(ushort vk,bool shift,bool nvda) {
   if((GetAsyncKeyState(0x10)&0x8000)!=0||(GetAsyncKeyState(0x11)&0x8000)!=0||(GetAsyncKeyState(0x12)&0x8000)!=0||(GetAsyncKeyState(0x2D)&0x8000)!=0)
     throw new InvalidOperationException("Unexpected held modifier");
   if(shift&&nvda)throw new InvalidOperationException("Unexpected modifier combination");
   ushort modifier=shift?(ushort)0x10:nvda?(ushort)0x2D:(ushort)0;
   if(modifier!=0){Edge(modifier,false);Thread.Sleep(60);}
   try {Edge(vk,false);try{Thread.Sleep(90);}finally{Edge(vk,true);}}
   finally {if(modifier!=0)Edge(modifier,true);}
 }
}`;
  const keyTrace = async()=>page.evaluate(()=>window.__cb03NativeTrace?.slice(-24)||[]);
  async function send(keys) {
    const codes={'{TAB}':9,'+{TAB}':9,'{ENTER}':13,' ':32,'{END}':35,'{NVDA+F2}':113};
    assert(Object.hasOwn(codes,keys),'Unknown native key');
    const beforeFocus=await focus();
    const beforeTrace=await keyTrace();
    const raw=ps("$ErrorActionPreference='Stop'; Add-Type -TypeDefinition @'\n"+nativeSource+"\n'@\n"+
      "function IsLabForeground { $h=[CB03NativeInput]::GetForegroundWindow(); [uint32]$id=0; [CB03NativeInput]::GetWindowThreadProcessId($h,[ref]$id)|Out-Null; $t=New-Object System.Text.StringBuilder 512; [CB03NativeInput]::GetWindowText($h,$t,512)|Out-Null; $p=Get-Process -Id $id -ErrorAction SilentlyContinue; return [bool]($p.ProcessName -eq 'chrome' -and $t.ToString().Contains('CB04 J3 MainLayout LAB')) }; "+
      "if(-not (IsLabForeground)){throw 'LAB not foreground before SendInput'}; "+
      "[CB03NativeInput]::Tap("+codes[keys]+","+(keys==='+{TAB}'?'$true':'$false')+","+(keys==='{NVDA+F2}'?'$true':'$false')+"); "+
      "if(-not (IsLabForeground)){throw 'LAB lost foreground after SendInput'}; @{pre=$true;after=$true;sent=$true;transport='Win32 SendInput'}|ConvertTo-Json -Compress");
    const native=JSON.parse(raw.trim());
    await sleep(450);
    const diag={stage,key:keys,native,beforeFocus,afterFocus:await focus(),beforeTrace,afterTrace:await keyTrace()};
    report.diagnostics.push(diag);
    console.log('CB04_J3_NATIVE_FOCUS_NATIVE='+JSON.stringify(diag));
    assert.equal(native.sent,true);
    return diag;
  }

  const logPath=process.env.CB02_NVDA_LOG;
  assert(logPath&&fs.existsSync(logPath),'NVDA log unavailable');
  assert(ps("if(-not (Get-Process -Name nvda -ErrorAction SilentlyContinue)){throw 'NVDA absent'}; 'NVDA_RUNNING'").includes('NVDA_RUNNING'));
  const readLog=()=>fs.readFileSync(logPath,'utf8');
  const normalized=s=>s.normalize('NFC').replace(/[’‘]/g,"'").toLowerCase();
  async function announced(checkpoint,phrase,label){
    for(let i=0;i<75;i++){
      const all=readLog();assert(all.length>=checkpoint,'NVDA log reset');
      const lines=all.slice(checkpoint).split(/\r?\n/).filter(l=>/\bSpeaking\s*[:\[]/i.test(l));
      const n=lines.filter(l=>normalized(l).includes(normalized(phrase))).length;
      if(n){report.speech.push({label,phrase,matchingLineCount:n,source:'NVDA speech log'});console.log('CB04_J3_NATIVE_NVDA_PASS '+label);return;}
      await sleep(200);
    }
    report.diagnostics.push({label,freshChars:readLog().length-checkpoint});
    throw Error('Missing fresh NVDA speech: '+label);
  }
  const nativeShot=async(name,expectedZoom,control)=>{
    assert.equal(await zoom(null),expectedZoom);
    if(control)assert(await control.isVisible(),'capture target missing');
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
      "if($p.ProcessName -ne 'chrome' -or -not $title.ToString().Contains('CB04 J3 MainLayout LAB')){throw 'Foreground is not the synthetic Chrome LAB'}; "+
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


  const fixtures={
    '/api/intelligence/briefing-cb04':{source:'appointments',total_appointments:3,status_counts:{'PRÉVU':2,EN_S_ATTENTE:1}},
    '/api/intelligence/briefing-cb04-debts':{source:'active_acts_visible_payments',eligible_patients:2,patients_with_debt:1,patients_without_billing_basis:1,total_known_due:700},
    '/api/intelligence/briefing-cb04-lab':{source:'lab_jobs',total_open_jobs:5,status_counts:{PRESCRIPTION:1,SENT:1,IN_PROGRESS:1,TRY_IN:1,READY:1},unassigned_open_jobs:1,remake_open_jobs:2},
  };
  let calls=[],scenario='ok';
  await ctx.routeWebSocket('**/*',ws=>ws.close());
  await ctx.route('**/*',async route=>{
    const req=route.request(),u=new URL(req.url()),method=req.method();
    if(u.origin!==origin)return route.abort();
    if(!u.pathname.startsWith('/api/'))return ['GET','HEAD'].includes(method)?route.continue():route.abort();
    if(Object.hasOwn(fixtures,u.pathname)){
      calls.push({method,path:u.pathname,query:u.search});
      if(method!=='GET'||u.search)return route.fulfill({status:405,json:{}});
      await sleep(2400); // synthetic response latency to observe real live announcement
      if(scenario==='denied'&&u.pathname.endsWith('-debts'))return route.fulfill({status:403,json:{detail:'SYNTHETIC_PRIVATE'}});
      return route.fulfill({json:{...fixtures[u.pathname],date:'2026-12-09',as_of:'2026-12-09T12:00:00+01:00'}});
    }
    if(u.pathname==='/api/bot/sessions'&&method==='GET')return route.fulfill({json:[]});
    if(u.pathname==='/api/bot/guided/practitioners'&&method==='GET')return route.fulfill({json:[{id:9,name:'Praticien synthétique',role:'DENTISTE'}]});
    return route.fulfill({status:503,json:{detail:'isolated browser lab: unrelated request blocked'}});
  });
  const active=l=>l.evaluate(e=>document.activeElement===e);
  const visible=async l=>l.waitFor({state:'visible',timeout:25000});
  async function reach(l,label,reverse=false){
    await visible(l);
    for(let i=0;i<24;i++){
      if(await active(l))return;
      await send(reverse?'+{TAB}':'{TAB}');
    }
    throw Error('Native keyboard target unreachable: '+label);
  }
  const hit=l=>l.evaluate(e=>{
    const r=e.getBoundingClientRect(),h=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
    return r.width>0&&r.height>0&&r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&!!h&&(h===e||e.contains(h));
  });
  const briefing=page.getByRole('region',{name:'Briefing du jour',exact:true});
  const results=briefing.getByRole('region',{name:'Résultats du briefing',exact:true});
  const load=briefing.getByRole('button',{name:'Charger le briefing',exact:true});
  const refresh=briefing.getByRole('button',{name:'Actualiser',exact:true});
  const close=briefing.getByRole('button',{name:'Fermer le briefing',exact:true});
  const tail=briefing.getByText('Les échéances laboratoire ne sont pas évaluées.',{exact:true});
  const geometry=()=>tail.evaluate(e=>{
    const p=e.closest('[aria-busy]'),r=e.getBoundingClientRect(),b=p.getBoundingClientRect();
    const h=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
    return {focus:document.activeElement===p,scrollTop:p.scrollTop,maxScroll:p.scrollHeight-p.clientHeight,
      regionHeight:p.clientHeight,top:r.top,bottom:r.bottom,regionTop:b.top,regionBottom:b.bottom,
      visible:r.top>=Math.max(0,b.top)-1&&r.bottom<=Math.min(innerHeight,b.bottom)+1,
      hit:!!h&&(h===e||e.contains(h))};
  });
  const exactGets=n=>calls.length===n&&calls.every(c=>c.method==='GET'&&!c.query)&&Object.keys(fixtures).every(k=>calls.filter(c=>c.path===k).length===n/3);
  // Fresh document and profile storage per case; no replay after business request.
  for(const factor of [1,2])for(const theme of ['light','dark']){
    stage=factor+'-'+theme;
    const item={zoom:factor,theme,checks:[],status:'FAIL'};
    report.cases.push(item);
    const check=(label,ok)=>{item.checks.push({label,pass:!!ok});if(!ok)report.failures.push({stage,label});assert(ok,stage+' '+label);};
    calls=[];scenario='ok';startupEvents=[];
    try{
      await page.goto('about:blank',{waitUntil:'load'});
      const reset=await ctx.newCDPSession(page);
      try{await reset.send('Storage.clearDataForOrigin',{origin,storageTypes:'all'});}finally{await reset.detach();}
      url=origin+'/cb04-j3-mainlayout-lab.html?theme='+theme+'&case='+stage;
      assert((await page.goto(url,{waitUntil:'load',timeout:45000}))?.ok());
      await page.bringToFront();
      await visible(page.locator('[data-cb04-lab-workspace]'));
      await zoom(1);await sleep(350);
      const reference=await measure();
      check('native_zoom',await zoom(factor)===factor);
      await sleep(500);
      item.viewport=await measure();item.reference=reference;
      check('zoom_reflow',factor===1||item.viewport.width<reference.width*0.65);
      check('theme',await page.locator('html').getAttribute('data-theme')===theme);
      const launcher=page.getByRole('button',{name:'Ouvrir CrownBot',exact:true});
      await visible(launcher);
      // Setup opens existing shell; all briefing actions below use Win32 input.
      await launcher.click();
      await visible(briefing);
      const focusAtOpen=await focus();
      item.focusAtOpen=focusAtOpen;
      check('focus_enters_crown_bot',focusAtOpen.id==='cb01-tab-chat'||focusAtOpen.text==='Réduire le panneau Crown Bot');
      check('no_implicit_get',calls.length===0);
      let checkpoint=readLog().length;
      await reach(load,'load');
      check('load_focus_visible',await active(load)&&await hit(load));
      await announced(checkpoint,'Charger le briefing',stage+'-load-focus');
      await nativeShot(stage+'-before-load',factor);
      checkpoint=readLog().length;
      await send('{ENTER}');
      await announced(checkpoint,'Chargement du briefing',stage+'-loading');
      await visible(briefing.getByText('Rendez-vous (tous statuts)',{exact:true}));
      await announced(checkpoint,'Briefing chargé',stage+'-loaded');
      check('exact_three_gets',exactGets(3));
      check('three_sources',await briefing.locator('[data-cb04-source-grid] time').count()===3);
      check('guided_hidden',await page.getByRole('region',{name:'Conversation Crown Bot — actions guidées CB-03'}).count()===0);
      check('no_horizontal_overflow',await briefing.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
      await nativeShot(stage+'-loaded',factor);
      checkpoint=readLog().length;
      await reach(results,'results');
      check('results_focus_visible',await active(results)&&await hit(results));
      await announced(checkpoint,'Résultats du briefing',stage+'-results-focus');
      item.scrollBefore=await geometry();
      // Same native viewport as R4.1: require a meaningful 32 CSS px gain.
      const referenceHeight=factor===1?84:108;
      item.heightGain=item.scrollBefore.regionHeight-referenceHeight;
      check('reading_height_gain_32px',item.heightGain>=32);
      check('briefing_compact_header_active',await page.locator('[data-cb04-compact-header]').count()===1);
      check('briefing_actions_44px',await briefing.getByRole('button').evaluateAll(es=>es.every(e=>{const r=e.getBoundingClientRect();return r.width>=44&&r.height>=44})));
      // NVDA browse mode consumes End. Use its documented one-shot pass-through
      // (Insert+F2), not sleep mode, disabling NVDA, a DOM scroll or a repeated End.
      // https://download.nvaccess.org/releases/2026.3beta2/documentation/keyCommands.html
      await send('{NVDA+F2}');
      const end=await send('{END}');
      const lastSequence=end.beforeTrace.at(-1)?.sequence??0;
      const received=end.afterTrace.some(e=>e.sequence>lastSequence&&e.event==='keydown'&&e.key==='End'&&e.trusted&&e.inResults);
      item.endDelivered=received;
      check('trusted_end_delivered_to_results',received);
      const deadline=Date.now()+2500;
      let g=await geometry();
      while(Date.now()<deadline&&!(g.focus&&g.visible&&g.hit&&Math.abs(g.scrollTop-g.maxScroll)<=1)){await sleep(50);g=await geometry();}
      item.scrollAfter=g;
      console.log('CB04_NATIVE_SCROLL '+stage+' '+JSON.stringify({before:item.scrollBefore,after:g,endDelivered:item.endDelivered}));
      check('last_row_reachable',g.focus&&g.visible&&g.hit&&Math.abs(g.scrollTop-g.maxScroll)<=1);
      await nativeShot(stage+'-end',factor);
      scenario='denied';
      checkpoint=readLog().length;
      await reach(refresh,'refresh',true);
      check('refresh_focus_visible',await active(refresh)&&await hit(refresh));
      await send('{ENTER}');
      await visible(briefing.getByText('Accès non autorisé.',{exact:true}));
      await announced(checkpoint,'Accès non autorisé',stage+'-denied');
      check('denial_isolated',await briefing.getByText('Solde connu',{exact:true}).count()===0&&await briefing.getByText('Rendez-vous (tous statuts)',{exact:true}).count()===1);
      check('no_private_detail',!(await briefing.innerText()).includes('SYNTHETIC_PRIVATE'));
      check('exact_six_gets',exactGets(6));
      await nativeShot(stage+'-denied',factor);
      const notices=briefing.getByRole('region',{name:'Notifications du briefing',exact:true});
      const opt=notices.getByRole('checkbox',{name:'Notifications de cette consultation'});
      const groups=notices.getByRole('group');
      const waiting=notices.getByRole('group',{name:'Rendez-vous en salle d’attente',exact:true});
      const debts=notices.getByRole('group',{name:'Patients avec impayé',exact:true});
      const lab=notices.getByRole('group',{name:'Travaux sans laboratoire affecté',exact:true});
      check('j4_default_off',!(await opt.isChecked())&&await groups.count()===0);
      checkpoint=readLog().length;
      await reach(opt,'notifications opt-in');
      check('j4_opt_focus_visible',await active(opt)&&await hit(opt));
      await announced(checkpoint,'Notifications de cette consultation',stage+'-j4-opt-focus');
      await send(' ');
      check('j4_opt_explicit',await opt.isChecked()&&await groups.count()===0&&exactGets(6));
      scenario='ok';
      await reach(refresh,'j4 refresh',true);await send('{ENTER}');
      await visible(waiting);
      check('j4_three_notices',await groups.count()===3&&exactGets(9)&&await notices.locator('time').count()===3);
      check('j4_buttons_44',await notices.getByRole('button').evaluateAll(es=>es.every(e=>{const r=e.getBoundingClientRect();return r.width>=44&&r.height>=44})));
      item.compactCards=await groups.evaluateAll(es=>es.map(e=>{const copy=e.querySelector('[data-cb04-notice-copy]'),actions=e.querySelector('[data-cb04-notice-actions]');if(!copy||!actions)throw Error('Missing notification layout');const r=e.getBoundingClientRect(),c=copy.getBoundingClientRect(),a=actions.getBoundingClientRect(),s=getComputedStyle(e),available=e.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight);return {name:e.getAttribute('aria-label'),width:r.width,height:r.height,available,copyHeight:c.height,actionHeight:a.height,inline:a.left>=c.right-1&&a.top<c.bottom&&a.bottom>c.top,overlap:Math.min(c.right,a.right)-Math.max(c.left,a.left)>1&&Math.min(c.bottom,a.bottom)-Math.max(c.top,a.top)>1,overflow:e.scrollWidth>e.clientWidth+1||copy.scrollWidth>copy.clientWidth+1||actions.scrollWidth>actions.clientWidth+1};}));
      item.j4Geometry=await notices.evaluate(e=>{const p=e.closest('[aria-busy]');return {height:e.getBoundingClientRect().height,readingHeight:p.clientHeight,scrollMax:p.scrollHeight-p.clientHeight};});
      check('j4_compact_no_overlap',item.compactCards.every(c=>!c.overlap&&!c.overflow));
      check('j4_compact_inline_when_space',item.compactCards.every(c=>c.available<352||c.inline));
      item.briefingHeader=await briefing.locator('[data-cb04-briefing-header]').evaluate(e=>{const r=e.getBoundingClientRect(),copy=e.firstElementChild.getBoundingClientRect(),buttons=[...e.querySelectorAll('button')].map(b=>{const v=b.getBoundingClientRect();return {label:b.getAttribute('aria-label')||b.textContent,width:v.width,height:v.height,top:v.top,bottom:v.bottom,left:v.left,right:v.right};});return {height:r.height,inline:buttons.every(b=>b.left>=copy.right-1&&b.top<copy.bottom&&b.bottom>copy.top),noOverflow:e.scrollWidth<=e.clientWidth+1,targets:buttons.every(b=>b.width>=44&&b.height>=44),buttons};});
      check('j4_header_targets_and_no_overflow',item.briefingHeader.noOverflow&&item.briefingHeader.targets);
      console.log('CB04_NATIVE_J4_HEADER '+stage+' '+JSON.stringify(item.briefingHeader));
      if(factor===2){
        check('j4_zoom_200_inline_cards',item.compactCards.length===3&&item.compactCards.every(c=>c.inline));
        check('j4_zoom_200_r5_no_scroll_regression',item.j4Geometry.scrollMax<=622&&item.j4Geometry.readingHeight>=180);
      }
      console.log('CB04_NATIVE_J4_COMPACT '+stage+' '+JSON.stringify({cards:item.compactCards,geometry:item.j4Geometry}));
      const seen=waiting.getByRole('button',{name:'Marquer vu : Rendez-vous en salle d’attente',exact:true});
      const hide=debts.getByRole('button',{name:'Masquer : Patients avec impayé',exact:true});
      const last=lab.getByRole('button',{name:'Masquer : Travaux sans laboratoire affecté',exact:true});
      checkpoint=readLog().length;
      await reach(seen,'j4 seen');
      check('j4_seen_focus_visible',await active(seen)&&await hit(seen));
      await announced(checkpoint,'Marquer vu',stage+'-j4-seen-focus');
      await nativeShot(stage+'-j4-first',factor,seen);
      await send('{ENTER}');
      check('j4_seen_marked',await seen.getAttribute('aria-pressed')==='true');
      await reach(last,'j4 last');
      check('j4_last_focus_visible',await active(last)&&await hit(last));
      await nativeShot(stage+'-j4-last',factor,last);
      await reach(hide,'j4 hide',true);await send('{ENTER}');
      check('j4_hidden_focus',await debts.count()===0&&await active(opt)&&exactGets(9));
      scenario='denied';
      await reach(refresh,'j4 denied refresh',true);await send('{ENTER}');
      await visible(briefing.getByText('Accès non autorisé.',{exact:true}));
      check('j4_denial_and_seen',await groups.count()===2&&await debts.count()===0&&await seen.getAttribute('aria-pressed')==='true'&&exactGets(12));
      await reach(opt,'j4 opt-out');await send(' ');
      check('j4_opt_out',!(await opt.isChecked())&&await groups.count()===0&&exactGets(12));
      await reach(close,'close',true);
      check('close_focus_visible',await active(close)&&await hit(close));
      await send('{ENTER}');
      await visible(load);
      check('focus_restored',await active(load)&&await hit(load));
      check('cleared',await tail.count()===0);
      check('header_restored',await page.locator('[data-cb04-compact-header]').count()===0);
      check('guided_restored',await page.getByRole('region',{name:'Conversation Crown Bot — actions guidées CB-03'}).count()===1);
      check('no_implicit_refresh',exactGets(12)&&await notices.count()===0);
      check('zoom_unchanged',await zoom(null)===factor);
      await nativeShot(stage+'-closed',factor);
      item.status='PASS';
      console.log('CB04_NATIVE_PASS '+stage);
    }catch(e){
      if(!report.failures.some(f=>f.stage===stage))report.failures.push({stage,label:'exception_before_check',error:String(e.message).slice(0,200)});
      item.error=String(e.message).slice(0,400);item.startupEvents=startupEvents;
      try{await nativeShot(stage+'-failure',factor);}catch(captureError){item.captureError=String(captureError.message).slice(0,200);}
      throw e;
    }
  }
  assert.equal(report.cases.length,4);
  assert(report.cases.every(c=>c.status==='PASS'));
  assert.equal(report.speech.length,28);
  report.verdict='GREEN';
}finally{
  if(ctx)await ctx.close();
  fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2)+'\n');
}
