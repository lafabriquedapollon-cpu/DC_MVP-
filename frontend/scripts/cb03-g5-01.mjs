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
const origin='http://127.0.0.1:5173'; let url=origin+'/cb03-g5-01-mainlayout-lab.html?role=dentist';
const report={scope:'real MainLayout/CrownBotChat/G5, Windows native browser zoom, intercepted API; targeted actual NVDA speech and Windows native keys; separate real HTTP DB jobs',head:process.env.GITHUB_SHA,cases:[],screenshots:[],failures:[],speech:[],diagnostics:[]};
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
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>;127.0.0.1:5173']});
  const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
  const page=ctx.pages()[0]||await ctx.newPage();
  await page.addInitScript(()=>{
    // Diagnostic only: never synthesize events, change focus or record typed text.
    const trace=[];
    Object.defineProperty(window,'__cb03NativeTrace',{value:trace});
    const target=e=>({tag:e?.tagName||'',id:e?.id||'',type:e?.getAttribute?.('type')||'',
      marker:e?.getAttribute?.('data-cb03-focus')||'',
      checked:e?.type==='checkbox'?e.checked:undefined});
    for(const name of ['keydown','keyup','focusin','change'])document.addEventListener(name,e=>{
      if((name==='keydown'||name==='keyup')&&!['Tab','Enter',' ','Shift'].includes(e.key))return;
      trace.push({event:name,key:e.key,shift:e.shiftKey,trusted:e.isTrusted,target:target(e.target),active:target(document.activeElement)});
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
   INPUT i=new INPUT(); i.type=1; i.u.ki.wVk=vk; i.u.ki.dwFlags=up?2u:0u;
   if(SendInput(1,new INPUT[]{i},Marshal.SizeOf(typeof(INPUT)))!=1)
     throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error(),"SendInput");
 }
 public static void Tap(ushort vk,bool shift) {
   if((GetAsyncKeyState(0x10)&0x8000)!=0||(GetAsyncKeyState(0x11)&0x8000)!=0||(GetAsyncKeyState(0x12)&0x8000)!=0)
     throw new InvalidOperationException("Unexpected held modifier");
   if(shift)Edge(0x10,false);
   try {Edge(vk,false);Thread.Sleep(90);Edge(vk,true);}
   finally {if(shift)Edge(0x10,true);}
 }
}`;
  const keyTrace = async()=>page.evaluate(()=>window.__cb03NativeTrace?.slice(-24)||[]);
  async function send(keys) {
    const codes={'{TAB}':9,'+{TAB}':9,'{ENTER}':13,' ':32};
    assert(Object.hasOwn(codes,keys),'Unknown native key');
    const beforeFocus=await focus();
    const beforeTrace=await keyTrace();
    const raw=ps("$ErrorActionPreference='Stop'; Add-Type -TypeDefinition @'\n"+nativeSource+"\n'@\n"+
      "function IsLabForeground { $h=[CB03NativeInput]::GetForegroundWindow(); [uint32]$id=0; [CB03NativeInput]::GetWindowThreadProcessId($h,[ref]$id)|Out-Null; $t=New-Object System.Text.StringBuilder 512; [CB03NativeInput]::GetWindowText($h,$t,512)|Out-Null; $p=Get-Process -Id $id -ErrorAction SilentlyContinue; return [bool]($p.ProcessName -eq 'chrome' -and $t.ToString().Contains('CB03 G5 Windows LAB')) }; "+
      "if(-not (IsLabForeground)){throw 'LAB not foreground before SendInput'}; "+
      "[CB03NativeInput]::Tap("+codes[keys]+","+(keys==='+{TAB}'?'$true':'$false')+"); "+
      "if(-not (IsLabForeground)){throw 'LAB lost foreground after SendInput'}; @{pre=$true;after=$true;sent=$true;transport='Win32 SendInput'}|ConvertTo-Json -Compress");
    const native=JSON.parse(raw.trim());
    await sleep(450);
    const diag={stage,key:keys,native,beforeFocus,afterFocus:await focus(),beforeTrace,afterTrace:await keyTrace()};
    report.diagnostics.push(diag);
    console.log('CB03_G501_FOCUS_NATIVE='+JSON.stringify(diag));
    assert.equal(native.sent,true);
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
      if(n){report.speech.push({label,phrase,matchingLineCount:n,source:'NVDA speech log'});console.log('CB03_G501_NVDA_PASS '+label);return;}
      await sleep(200);
    }
    report.diagnostics.push({label,freshChars:readLog().length-checkpoint});
    throw Error('Missing fresh NVDA speech: '+label);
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
      "if($p.ProcessName -ne 'chrome' -or -not $title.ToString().Contains('CB03 G5 Windows LAB')){throw 'Foreground is not the synthetic Chrome LAB'}; "+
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


  const patient={id:101,nom:'SYNTHETIQUE',prenom:'LAB',numero_dossier:'LAB-101'};
  let role, mode, scenario, id, calls=[], counter=0;
  const blocked=[], fixtureReads=[];
  report.documentScope='Windows NVDA/SendInput/zoom 200%: consent and exact router handoff only; no editor/backend. Real editor evidence: 1682e104d6c44aece52b16d9e87ef67419dc1f31, run 48629007754.';
  report.blockedApi=blocked;
  report.fixtureReads=fixtureReads;
  const summary=()=> mode==='appointment'
    ?{patient,praticien_id:9,resource_id:null,datetime_start:'2026-12-09T10:00:00',duration_minutes:30,motif:'CONTROLE'}
    :{patient,appointment_id:501,datetime_start:'2026-12-09T10:00:00',expected_status:'PREVU',expected_revision:0,new_status:'EN_SALLE_ATTENTE',new_status_label:'En salle d’attente'};
  const outcome=()=>({appointment_id:501,status:mode==='appointment'?'CREATED':'EN_SALLE_ATTENTE'});
  await ctx.routeWebSocket('**/*',ws=>ws.close());
  await ctx.route('**/*',async r=>{
    const req=r.request(), u=new URL(req.url()), method=req.method();
    if(u.origin!==origin)return r.abort();
    if(!u.pathname.startsWith('/api/'))return ['GET','HEAD'].includes(method)?r.continue():r.abort();
    // Explicit, read-only shell fixtures from actual consuming component contracts.
    // No generic catch-all success and no editor, document creation or clinical response.
    const shellReads={
      '/api/clinics/me':{nom_cabinet:'Cabinet LAB',nom_praticien:'Praticien synthétique',header_lines_fr:['Praticien synthétique']},
      '/api/admin/cabinet/me':{nom_cabinet:'Cabinet LAB'},
      '/api/intelligence/connect-hub':{total:0,requires_attention:0,items:[],delivery_semantics:'source_state_only'},
      '/api/intelligence/alerts/today':[],
      '/api/appointments/multi-practitioner':{dentists:[{dentist_id:9,dentist_name:'Praticien synthétique',appointments:[]}]},
      ['/api/intelligence/patient/'+patient.id]:{insights:[]}
    };
    if(method==='GET'&&Object.hasOwn(shellReads,u.pathname)){
      fixtureReads.push({stage,method,path:u.pathname});
      return r.fulfill({json:shellReads[u.pathname]});
    }
    if(u.pathname==='/api/bot/sessions'&&method==='GET')return r.fulfill({json:[]});
    if(u.pathname==='/api/bot/guided/practitioners'&&method==='GET')return r.fulfill({json:[{id:9,name:'Praticien synthétique',role:'DENTISTE'}]});
    if(u.pathname.startsWith('/api/bot/guided/')){
      calls.push({method,path:u.pathname,body:method==='POST'?req.postDataJSON():null});
      if(method==='POST'&&u.pathname==='/api/bot/guided/prepare-'+(mode==='appointment'?'appointment':'status')){
        if(role==='secretary'&&mode==='appointment'&&!req.postDataJSON().praticien_id)return r.fulfill({status:422,json:{detail:'praticien_id est requis pour ce rendez-vous'}});
        return r.fulfill({json:{status:'prepared',executable:false,preparation_id:id,expires_at:'2026-12-09T12:00:00Z',summary:summary()}});
      }
      if(method==='POST'&&u.pathname==='/api/bot/guided/document-handoff'){
        const body=req.postDataJSON();
        assert(['devis','ordonnance'].includes(body.document));
        assert.equal(typeof body.confirm,'boolean');
        if(body.confirm)assert.equal(body.chosen_patient_id,patient.id);
        return r.fulfill({json:{status:body.confirm?'authorized':'verified',document:body.document,patient}});
      }
      if(method==='POST'&&u.pathname==='/api/bot/guided/confirm'){
        assert.deepEqual(req.postDataJSON(),{preparation_id:id,confirm:true});
        if(scenario==='conflict')return r.fulfill({status:409,json:{detail:'synthetic conflict'}});
        if(scenario==='lost_ack')return r.abort('failed');
        return r.fulfill({json:{status:'executed',preparation_id:id,result:outcome()}});
      }
      if(method==='GET'&&u.pathname==='/api/bot/guided/actions/'+id)return r.fulfill({json:{preparation_id:id,action_type:mode==='appointment'?'CREATE_APPOINTMENT':'CHANGE_STATUS',status:scenario==='conflict'?'prepared':'executed',result:scenario==='conflict'?null:outcome(),safe_to_retry_automatically:false,manual_reconciliation_required:false}});
    }
    // All unrelated API requests blocked; no backend exists in this job.
    blocked.push({stage,method,path:u.pathname});
    return r.fulfill({status:503,json:{detail:'isolated browser lab: unrelated request blocked'}});
  });
  const active=l=>l.evaluate(e=>document.activeElement===e);
  // Check real geometry and hit-testing without moving/scrolling the focused control.
  const focusVisible=()=>page.evaluate(()=>{
    const el=document.activeElement;
    const panel=el?.closest('[aria-label="Conversation Crown Bot — actions guidées CB-03"]');
    if(!el||!panel)return false;
    const r=el.getBoundingClientRect(),p=panel.getBoundingClientRect();
    const hit=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
    return r.width>0&&r.height>0&&r.left>=Math.max(0,p.left)-1&&r.right<=Math.min(innerWidth,p.right)+1
      &&r.top>=Math.max(0,p.top)-1&&r.bottom<=Math.min(innerHeight,p.bottom)+1
      &&!!hit&&(hit===el||el.contains(hit));
  });
  async function reach(l){await l.waitFor({state:'visible',timeout:12000});for(let i=0;i<120;i++){if(await active(l))return;await page.keyboard.press('Tab');}throw Error('Keyboard target unreachable');}
  async function press(l,key='Enter'){await reach(l);await page.keyboard.press(key);}
  async function waitActive(l){for(let i=0;i<20;i++){if(await active(l))return true;await sleep(100);}return false;}
  async function nativeReach(l,label){
    await l.waitFor({state:'visible',timeout:12000});
    for(let i=0;i<16;i++){
      if(await active(l))return;
      await send('{TAB}');await sleep(350);
      report.diagnostics.push({stage,label,step:i+1,focus:await focus()});
    }
    throw Error('Native keyboard target unreachable: '+label);
  }
  const chat=page.getByRole('region',{name:'Conversation Crown Bot — actions guidées CB-03'});
  const input=chat.getByRole('textbox',{name:'Votre message à Crown Bot'});
  const ack=chat.getByRole('checkbox',{name:/J’ai vérifié le patient/});
  const confirm=chat.getByRole('button',{name:'Confirmer explicitement cette action'});
  const reconcile=chat.getByRole('button',{name:'Vérifier l’état (lecture seule)'});
  const prepared=chat.getByText('Préparation vérifiée · non exécutée',{exact:true});
  for(const factor of [1,2]){
    for(const spec of [
      ['dentist','appointment','success'],['dentist','appointment','conflict'],['dentist','appointment','lost_ack'],
      ['dentist','status','success'],['secretary','status','success'],['secretary','appointment','success']
    ]){
      [role,mode,scenario]=spec;calls=[];
      id='00000000-0000-4000-8000-'+String(++counter).padStart(12,'0');
      const entry={role,mode,scenario,zoom:factor,checks:[],focus:{},status:'FAIL'};
      report.cases.push(entry);
      const check=(label,pass)=>{entry.checks.push({label,pass:!!pass});if(!pass)report.failures.push({role,mode,scenario,zoom:factor,check:label});};
      const name=factor+'-'+role+'-'+mode+'-'+scenario;
      try{
        stage=name;
        // Fresh document and isolated browser storage for every independent fixture.
        // This is preflight only; never retry or reinitialize a scenario after a business request.
        await page.goto('about:blank',{waitUntil:'load'});
        const reset=await ctx.newCDPSession(page);
        try{await reset.send('Storage.clearDataForOrigin',{origin,storageTypes:'all'});}
        finally{await reset.detach();}
        startupEvents=[];
        url=origin+'/cb03-g5-01-mainlayout-lab.html?role='+role+'&case='+counter;
        const nav=await page.goto(url,{waitUntil:'load',timeout:45000});
        assert(nav?.ok(),'LAB document HTTP status '+nav?.status());
        await page.bringToFront();
        assert.equal(await zoom(factor),factor);
        await page.locator('[data-cb03-g501-workspace]').waitFor({state:'visible',timeout:30000});
        assert.equal(await page.locator('[data-cb03-g501-workspace]').getAttribute('data-role'),role,'Fixture role mismatch');
        const launcher=page.getByRole('button',{name:'Ouvrir CrownBot',exact:true});
        await launcher.waitFor({state:'visible',timeout:12000});await sleep(400);
        assert.equal(calls.length,0,'Business call before launcher');
        await press(launcher);await input.waitFor();
        const nvdaCase=factor===2&&((role==='dentist'&&mode==='appointment'&&scenario==='conflict')||(role==='secretary'&&scenario==='success'));
        const calibration=factor===1&&role==='dentist'&&mode==='appointment'&&scenario==='success';
        stage=name;
        if(factor===1)check('accurate_action_header',await page.getByText('Actions guidées — confirmation explicite requise',{exact:true}).isVisible()&&await page.getByText('Aperçu expérimental — aucune écriture',{exact:true}).count()===0);
        if(calibration){
          const preceding=chat.getByRole('button',{name:'Ouvrir une ordonnance',exact:true});
          await reach(preceding);await page.bringToFront();await sleep(700);
          const checkpoint=readLog().length;await send('{TAB}');await sleep(300);
          assert(await active(input),'Native calibration focus');
          await announced(checkpoint,'Votre message à Crown Bot',name+'-input-calibration');
        }
        check('real_mainlayout_and_g5',await page.locator('[data-cb03-g8-workspace], [data-cb03-g501-workspace]').count()===1&&await chat.count()===1);
        if(role==='secretary'&&mode==='appointment'){
          const choice=chat.getByLabel('Praticien pour le RDV');
          await choice.locator('option[value="9"]').waitFor({state:'attached'});
          check('explicit_no_default',await choice.inputValue()==='');
          await reach(choice);await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter');
          check('explicit_practitioner_selected',await choice.inputValue()==='9');
        }
        await reach(input);
        await page.keyboard.insertText(mode==='appointment'?'Prépare un RDV demain 10h pour Mme Benali contrôle':"Statut RDV 501 en salle d'attente");
        // With NVDA, use the ordinary accessible submit button rather than
        // the textarea's convenience Enter shortcut (which browse mode may consume).
        // No retries or programmatic clicks: verify the next Tab and real speech,
        // then send precisely one native Enter to the actual submit control.
        if(nvdaCase){
          const submit=chat.getByRole('button',{name:'Envoyer',exact:true});
          assert(await active(input),'Composer not focused before submit navigation');
          assert(await submit.isEnabled(),'Submit unavailable for the entered request');
          assert.equal(calls.length,0,'Unexpected guided request before submit');
          const submitCheckpoint=readLog().length;
          await send('{TAB}');await waitActive(submit);
          check('direct_tab_to_submit',await active(submit));
          assert(await active(submit),'Native Tab did not reach Envoyer: '+JSON.stringify(await focus()));
          check('submit_visible_unobscured',await focusVisible());
          await announced(submitCheckpoint,'Envoyer',name+'-submit');
        }
        const prepareCheckpoint=readLog().length;
        if(nvdaCase)await send('{ENTER}');else await page.keyboard.press('Enter');
          await prepared.waitFor({timeout:12000});await sleep(250);
          entry.focus.prepared=await focus();
          if(nvdaCase)await announced(prepareCheckpoint,'Préparation vérifiée',name+'-prepared');
          check('prepared_focus_in_chat',entry.focus.prepared.target==='result'&&entry.focus.prepared.text.includes('Préparation vérifiée'));
          check('prepared_visible_unobscured',await focusVisible());
          check('consent_required',await confirm.isDisabled()&&calls.length===1);
          check('launcher_not_overlapping',await page.getByRole('button',{name:'Fermer CrownBot',exact:true}).count()===0);
          if(role==='secretary'&&mode==='appointment')check('secretary_can_select_and_prepare',calls[0]?.body?.praticien_id===9);
          if(mode==='appointment')check('resource_explicit',await chat.getByText('Ressource :',{exact:true}).count()===1&&await chat.getByText('Non attribuée',{exact:true}).count()===1);
          await nativeShot(name+'-prepared',factor);
          if(nvdaCase)await nativeReach(ack,'consent');else await reach(ack);
          check('consent_visible_unobscured',await focusVisible());await nativeShot(name+'-consent',factor);
          if(nvdaCase){
            // Do not mix CDP Space with OS Tab while NVDA owns the keyboard.
            // Observe native focus, native checkbox activation and React state before moving.
            assert(await active(ack),'Native consent focus lost before Space');
            await send(' ');await sleep(500);
            assert(await ack.isChecked(),'Native consent not checked: '+JSON.stringify(await keyTrace()));
            assert(await active(ack),'Native consent focus lost after Space');
            assert(await confirm.isEnabled(),'Confirmation not enabled after native consent');
            report.diagnostics.push({stage,label:'native_consent_before_tab',focus:await focus(),checked:true,confirmEnabled:true});
          }else{await page.keyboard.press('Space');assert(await ack.isChecked());}
          const confirmCheckpoint=readLog().length;
          if(nvdaCase){await send('{TAB}');await waitActive(confirm);report.diagnostics.push({stage,label:'native_after_tab',focus:await focus()});}else await page.keyboard.press('Tab');
          check('tab_to_confirm',await active(confirm));
          assert(await active(confirm),'Tab did not reach confirmation: '+JSON.stringify(await focus()));
          if(nvdaCase)await announced(confirmCheckpoint,'Confirmer explicitement cette action',name+'-confirm');
          check('confirm_visible_unobscured',await focusVisible());await nativeShot(name+'-confirm',factor);
          if(nvdaCase){await send('+{TAB}');await waitActive(ack);}else await page.keyboard.press('Shift+Tab');check('shift_tab_to_ack',await active(ack));
          assert(await active(ack),'Shift+Tab did not return to consent');
          const outcomeCheckpoint=readLog().length;
          if(nvdaCase){await send('{TAB}');assert(await waitActive(confirm),'Native confirmation focus absent: '+JSON.stringify(await focus()));await send('{ENTER}');}else await press(confirm);
          await reconcile.waitFor();await sleep(300);
          entry.focus.confirmed=await focus();
          if(nvdaCase)await announced(outcomeCheckpoint,scenario==='conflict'?'Résultat incertain':'Exécution déjà vérifiée',name+'-outcome');
          check('outcome_focus_in_chat',entry.focus.confirmed.target===(scenario==='success'?'result':'error'));
          check('outcome_visible_unobscured',await focusVisible());await nativeShot(name+'-outcome',factor);
          check('confirm_removed',await confirm.count()===0);
          if(scenario!=='success')check('no_optimistic_success',await chat.getByText(/Action exécutée et vérifiée · RDV/).count()===0);
          const verifyCheckpoint=readLog().length;
          // The very next Tab after a focused result/error must reach the safe
          // read-only action, not leave Crown Bot or circle the dashboard.
          assert(await reconcile.isEnabled(),'Read-only follow-up not available');
          if(nvdaCase){await send('{TAB}');await waitActive(reconcile);}else await page.keyboard.press('Tab');
          check('direct_tab_to_read_only_reconcile',await active(reconcile));
          assert(await active(reconcile),'Tab did not reach read-only follow-up: '+JSON.stringify(await focus()));
          check('reconcile_control_visible_unobscured',await focusVisible());
          if(nvdaCase)await announced(verifyCheckpoint,'Vérifier l’état',name+'-verify');await nativeShot(name+'-verify',factor);
          const getCheckpoint=readLog().length;
          if(nvdaCase)await send('{ENTER}');else await page.keyboard.press('Enter');await sleep(350);
          entry.focus.reconciled=await focus();
          if(nvdaCase)await announced(getCheckpoint,scenario==='conflict'?'Résultat à réconcilier':'Exécution déjà vérifiée',name+'-reconciled');
          check('reconciliation_focus_in_chat',entry.focus.reconciled.target==='result');
          check('reconciled_visible_unobscured',await focusVisible());
          check('one_confirm_one_get',calls.length===3&&calls[1]?.method==='POST'&&calls[2]?.method==='GET');
          check('no_retry',await confirm.count()===0);
          const dim=await measure();entry.dimensions=dim;
          check('no_horizontal_overflow',dim.scrollWidth<=dim.clientWidth+1);
          check('native_zoom_readback',await zoom(null)===factor);
          await nativeShot(name+'-reconciled',factor);
        entry.status=entry.checks.every(c=>c.pass)?'PASS':'FAIL';
      }catch(e){
        entry.error={type:e.name,message:String(e.message).slice(0,200)};
        if(calls.length===0){
          const snapshot=await page.evaluate(()=>({
            pathname:location.pathname,ready:document.readyState,
            rootPresent:!!document.getElementById('root'),
            rootChildren:document.getElementById('root')?.childElementCount??0,
            workspace:!!document.querySelector('[data-cb03-g501-workspace]'),
            launcher:!!document.querySelector('[aria-label="Ouvrir CrownBot"]'),
            chatOpen:!!document.querySelector('[aria-label="Conversation Crown Bot — actions guidées CB-03"]')
          })).catch(()=>({unavailable:true}));
          entry.startup={snapshot,events:startupEvents.slice()};
          console.log('CB03_G501_STARTUP_FAIL '+JSON.stringify({stage,...entry.startup}));
        }
        report.failures.push({role,mode,scenario,zoom:factor,check:'journey',error:entry.error});
      }
      entry.calls=calls.map(c=>({method:c.method,path:c.path,practitioner:c.body?.praticien_id??null}));
      console.log('CB03_G501_CASE '+JSON.stringify(entry));
    }
  }
  for(const doc of ['devis','ordonnance']){
    role='dentist';mode='document';scenario=doc;calls=[];
    const name='2-dentist-document-'+doc;
    const entry={role,mode,scenario,zoom:2,checks:[],status:'FAIL'};
    report.cases.push(entry);stage=name;
    const check=(label,pass)=>{entry.checks.push({label,pass:!!pass});assert(pass,label);};
    try{
      await page.goto('about:blank',{waitUntil:'load'});
      const reset=await ctx.newCDPSession(page);
      try{await reset.send('Storage.clearDataForOrigin',{origin,storageTypes:'all'});}finally{await reset.detach();}
      url=origin+'/cb03-g5-01-mainlayout-lab.html?role=dentist&case='+String(++counter);
      assert((await page.goto(url,{waitUntil:'load',timeout:45000}))?.ok());
      await page.bringToFront();assert.equal(await zoom(2),2);
      await page.locator('[data-cb03-g501-workspace]').waitFor({state:'visible',timeout:30000});
      await press(page.getByRole('button',{name:'Ouvrir CrownBot',exact:true}));
      await input.waitFor();await reach(input);
      await page.keyboard.insertText('Ouvrir '+(doc==='devis'?'un devis':'une ordonnance')+' pour Mme Benali');
      const submit=chat.getByRole('button',{name:'Envoyer',exact:true});
      await send('{TAB}');assert(await waitActive(submit));
      let checkpoint=readLog().length;
      await send('{ENTER}');
      const card=chat.locator('[aria-label="Document à ouvrir"]');
      await card.waitFor({state:'visible',timeout:12000});
      await announced(checkpoint,'Patient vérifié',name+'-prepared');
      check('prepared_focus_visible',await focusVisible());
      const consent=card.getByRole('checkbox');
      const open=card.getByRole('button',{name:'Confirmer et ouvrir le brouillon'});
      check('consent_required',await open.isDisabled()&&!(await consent.isChecked())&&calls.length===1&&calls[0].body.confirm===false);
      await nativeShot(name+'-prepared',2);
      await nativeReach(consent,'document-consent');
      check('consent_visible',await focusVisible());
      await send(' ');assert(await consent.isChecked());assert(await open.isEnabled());
      checkpoint=readLog().length;
      await send('{TAB}');assert(await waitActive(open));
      await announced(checkpoint,'Confirmer et ouvrir le brouillon',name+'-confirm');
      check('confirmation_visible',await focusVisible());
      await nativeShot(name+'-confirm',2);
      await send('+{TAB}');check('reverse_tab',await waitActive(consent));
      await send('{TAB}');assert(await waitActive(open));
      const blockedBefore=blocked.length, fixtureBefore=fixtureReads.length;
      await send('{ENTER}');
      await page.getByRole('button',{name:'Ouvrir CrownBot',exact:true}).waitFor({state:'visible',timeout:12000});
      const witness=page.getByRole('region',{name:'Destination du transfert synthétique'});
      await witness.waitFor({state:'visible',timeout:12000});
      check('exact_router_patient',await witness.getAttribute('data-native-handoff-patient')===String(patient.id));
      check('exact_router_document',await witness.getAttribute('data-native-handoff-tab')==='admin'&&await witness.getAttribute('data-native-handoff-document')===doc);
      check('explicit_handoff_only',await page.getByText('Éditeur non monté dans ce banc natif. Qualification réelle séparée.',{exact:true}).isVisible()&&await page.locator('[data-tour="document-hub-content"]').count()===0);
      // Wait for the shell patient-intelligence GET caused by the actual route.
      for(let i=0;i<40&&!fixtureReads.slice(fixtureBefore).some(x=>x.path==='/api/intelligence/patient/'+patient.id);i++)await sleep(100);
      check('route_shell_read_fixture',fixtureReads.slice(fixtureBefore).some(x=>x.path==='/api/intelligence/patient/'+patient.id));
      check('no_unmodeled_handoff_api',blocked.length===blockedBefore);
      check('no_server_error_toast',await page.getByText('Erreur Serveur (500)',{exact:true}).count()===0);
      entry.destination={patientId:patient.id,tab:'admin',document:doc,scope:'handoff-only'};

      check('exact_read_only_handoff',calls.length===2&&calls.every(c=>c.path==='/api/bot/guided/document-handoff')&&calls[1].body.confirm===true&&calls[1].body.chosen_patient_id===patient.id);
      const dim=await measure();check('no_horizontal_overflow',dim.scrollWidth<=dim.clientWidth+1);
      check('native_zoom_readback',await zoom(null)===2);
      await nativeShot(name+'-handoff',2);
      entry.status='PASS';
    }catch(e){entry.error={type:e.name,message:String(e.message).slice(0,200)};report.failures.push({role,mode,scenario,check:'journey',error:entry.error});}
    entry.calls=calls.map(c=>({method:c.method,path:c.path,confirm:c.body?.confirm??null}));
    console.log('CB03_G501_CASE '+JSON.stringify(entry));
  }
}catch(e){report.failures.push({stage:'setup',type:e.name,message:String(e.message).slice(0,200)});}
finally{await ctx?.close();report.status=report.cases.length===14&&report.cases.every(c=>c.status==='PASS')&&report.speech.length===23?'PASS':'FAIL';fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2));console.log('CB03_G501_RESULT '+report.status+' '+report.cases.length+'/14');if(report.status!=='PASS')process.exitCode=1;}
