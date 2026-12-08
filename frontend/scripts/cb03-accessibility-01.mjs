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
const origin='http://127.0.0.1:5173', url=origin+'/cb03-g3-visual-lab.html';
const report={scope:'real CB03 React component, Windows Chromium native tab zoom, browser keyboard, synthetic intercepted API only; no DB/NVDA/full app',head:process.env.GITHUB_SHA,cases:[],screenshots:[],failures:[]};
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
  await page.goto(url);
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
  const focus=()=>page.evaluate(()=>({tag:document.activeElement?.tagName, text:(document.activeElement?.getAttribute('aria-label')||document.activeElement?.textContent||'').trim().slice(0,120),id:document.activeElement?.id||'',target:document.activeElement?.getAttribute('data-cb03-focus')||''}));
  const shot=async name=>{const file=name+'.png',target=path.join(evidence,file);await page.screenshot({path:target,fullPage:true,scale:'device'});report.screenshots.push({file,sha256:createHash('sha256').update(fs.readFileSync(target)).digest('hex')});};
  const ps=script=>execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{encoding:'utf8',timeout:20000,windowsHide:true});
  const nativeShot=async(name,expectedZoom,control)=>{
    assert.equal(await zoom(null),expectedZoom);
    if(control)await control.scrollIntoViewIfNeeded();
    await page.bringToFront();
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
      "if($p.ProcessName -ne 'chrome' -or -not $title.ToString().Contains('CB03 Windows LAB')){throw 'Foreground is not the synthetic Chrome LAB'}; "+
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

  const visibleFocused=async()=>page.evaluate(()=>{
    const el=document.activeElement;
    if(!el||el===document.body||el===document.documentElement)return {visible:false,outline:false};
    const r=el.getBoundingClientRect(), css=getComputedStyle(el);
    return {visible:r.width>0&&r.height>0&&r.left>=0&&r.right<=document.documentElement.clientWidth+1&&r.top>=0&&r.bottom<=innerHeight+1,
      outline:css.outlineStyle!=='none'&&parseFloat(css.outlineWidth)>=2};
  });
  const verifyNativeFocus=async(name,factor,check)=>{
    if(factor!==2)return;
    const current=page.locator(':focus');
    assert.equal(await current.count(),1);
    const visibility=await visibleFocused();
    check(name+'_visible_native_viewport',visibility.visible);
    check(name+'_visible_outline',visibility.outline);
    await nativeShot('window-200-'+name,2);
  };
  const active=locator=>locator.evaluate(e=>document.activeElement===e);
  async function reach(locator){await locator.waitFor({state:'visible'});for(let i=0;i<20;i++){if(await active(locator))return;await page.keyboard.press('Tab');}throw Error('Keyboard target unreachable');}
  async function press(locator,key='Enter'){await reach(locator);await page.keyboard.press(key);}
  const prepButton=page.getByRole('button',{name:'Vérifier et préparer · aucune écriture clinique',exact:true});
  const confirm=page.getByRole('button',{name:'Confirmer explicitement cette action',exact:true});
  const ack=page.getByRole('checkbox',{name:/J’ai vérifié le patient/});
  const reconcile=page.getByRole('button',{name:'Vérifier l’état par identifiant (lecture seule)',exact:true});
  const reset=page.getByRole('button',{name:'Nouvelle préparation',exact:true});
  const input=page.getByRole('textbox',{name:'Votre demande en français'});
  let scenario, requests=[],unexpected=[],errors=[],counter=0;
  const patient={id:101,nom:'SYNTHETIQUE',prenom:'LAB',numero_dossier:'LAB-101'};
  const summary={patient,praticien_id:9,resource_id:null,datetime_start:'2026-12-09T10:00:00',duration_minutes:30,motif:'Contrôle fictif'};
  let id;
  await ctx.route('**/*',async r=>{
    const req=r.request(), u=new URL(req.url()), method=req.method();
    if(u.origin!==origin){return r.abort();}
    if(!u.pathname.startsWith('/api/')) {
      if(['GET','HEAD'].includes(method))return r.continue();
      unexpected.push({method,path:u.pathname});return r.abort();
    }
    requests.push({method,path:u.pathname});
    if(method==='POST'&&u.pathname==='/api/bot/guided/prepare-appointment'){
      assert.equal(req.postDataJSON().utterance,'RDV fictif de contrôle');
      return r.fulfill({json:{status:'prepared',executable:false,preparation_id:id,expires_at:'2026-12-09T12:00:00Z',summary}});
    }
    if(method==='POST'&&u.pathname==='/api/bot/guided/confirm'){
      assert.deepEqual(req.postDataJSON(),{preparation_id:id,confirm:true});
      if(scenario==='conflict')return r.fulfill({status:409,json:{detail:'synthetic slot conflict'}});
      if(scenario==='lost_ack')return r.abort('failed');
      return r.fulfill({json:{status:'executed',preparation_id:id,result:{appointment_id:501,status:'CREATED'}}});
    }
    if(method==='GET'&&u.pathname==='/api/bot/guided/actions/'+id){
      return r.fulfill({json:{preparation_id:id,action_type:'CREATE_APPOINTMENT',status:scenario==='conflict'?'prepared':'executed',result:scenario==='conflict'?null:{appointment_id:501,status:'CREATED'},safe_to_retry_automatically:false,manual_reconciliation_required:false}});
    }
    unexpected.push({method,path:u.pathname});return r.abort();
  });
  page.on('pageerror',e=>errors.push(e.name));
  let baseline;
  for(const factor of [1,2]){
    for(const name of ['success','conflict','lost_ack']){
      scenario=name;requests=[];unexpected=[];errors=[];
      id='00000000-0000-4000-8000-'+String(++counter).padStart(12,'0');
      const entry={scenario:name,zoom:factor,focus:{},checks:[],status:'FAIL'};
      report.cases.push(entry);
      const check=(label,v)=>{entry.checks.push({label,pass:!!v});if(!v)report.failures.push({case:name,zoom:factor,check:label});};
      try{
        await page.goto(url);await input.waitFor();await page.bringToFront();
        assert.equal(await zoom(factor),factor);await sleep(400);
        const dimensions=await measure();entry.dimensions=dimensions;
        if(factor===1&&name==='success')baseline=dimensions;
        check('native_zoom_readback',await zoom(null)===factor);
        if(factor===2)check('native_css_viewport_halved',baseline.width/dimensions.width>=1.85&&baseline.width/dimensions.width<=2.15);
        check('initial_reflow',dimensions.scrollWidth<=dimensions.clientWidth+1);
        await reach(input);await page.keyboard.insertText('RDV fictif de contrôle');
        await press(prepButton);
        await page.getByText('Préparation prête · non exécutée',{exact:true}).waitFor();
        await sleep(250);entry.focus.prepared=await focus();
        check('prepared_focus_preserved_or_transferred',entry.focus.prepared.target==='result'&&entry.focus.prepared.text.includes('Préparation prête'));
        check('no_confirm_before_consent',await confirm.isDisabled()&&requests.length===1);
        await shot(factor+'-'+name+'-prepared');
        await verifyNativeFocus(name+'-prepared',factor,check);
        await reach(ack);await page.keyboard.press('Space');assert(await ack.isChecked());
        await page.keyboard.press('Tab');check('tab_to_confirm',await active(confirm));
        await page.keyboard.press('Shift+Tab');check('shift_tab_to_ack',await active(ack));
        await press(confirm);
        if(name==='success')await page.getByText(/Action exécutée et vérifiée · RDV #501/).waitFor();
        else {await page.getByText('Résultat à réconcilier',{exact:true}).waitFor();await page.getByRole('alert').waitFor();}
        await reconcile.waitFor();await sleep(250);
        entry.focus.confirmed=await focus();
        check('outcome_focus_preserved_or_transferred',name==='success'?entry.focus.confirmed.target==='result'&&entry.focus.confirmed.text.includes('Action exécutée et vérifiée'):entry.focus.confirmed.target==='error');
        await verifyNativeFocus(name+'-confirmed',factor,check);
        check('confirm_removed',await confirm.count()===0);
        if(name!=='success')check('no_optimistic_success',await page.getByText(/Action exécutée et vérifiée/).count()===0);
        if(name==='conflict')check('409_message_visible',await page.getByRole('alert').innerText()==='Proposition obsolète ou déjà traitée. Vérifiez son état.');
        await press(reconcile);
        if(name==='conflict')await page.getByText('État serveur : prepared.',{exact:true}).waitFor();
        else await page.getByText('Exécution vérifiée dans le journal serveur.',{exact:true}).waitFor();
        await sleep(250);entry.focus.reconciled=await focus();
        check('reconciliation_focus_preserved_or_transferred',entry.focus.reconciled.target==='result'&&entry.focus.reconciled.text.includes(name==='conflict'?'Résultat à réconcilier':'Action exécutée et vérifiée'));
        check('one_confirm_one_read',requests.length===3&&requests[1]?.method==='POST'&&requests[2]?.method==='GET');
        check('no_retry_button',await confirm.count()===0);
        const final=await measure();check('outcome_reflow',final.scrollWidth<=final.clientWidth+1);
        await shot(factor+'-'+name+'-reconciled');
        await verifyNativeFocus(name+'-reconciled',factor,check);
        await press(reset);await input.waitFor();
        await sleep(250);entry.focus.reset=await focus();
        check('reset_focus_preserved_or_transferred',entry.focus.reset.target==='draft'&&entry.focus.reset.id==='cb03-utterance');
        await verifyNativeFocus(name+'-reset',factor,check);
        check('reset_no_mutation',requests.length===3);
        check('no_unexpected_api_or_page_errors',unexpected.length===0&&errors.length===0);
        const sw=await page.evaluate(async()=>({controlled:!!navigator.serviceWorker.controller,registrations:(await navigator.serviceWorker.getRegistrations()).length}));
        check('no_pwa',!sw.controlled&&sw.registrations===0);
        check('native_zoom_unchanged',await zoom(null)===factor);
        entry.status=entry.checks.every(x=>x.pass)?'PASS':'FAIL';
      }catch(e){entry.error={type:e.name,message:String(e.message).slice(0,220)};report.failures.push({case:name,zoom:factor,check:'journey',error:entry.error});}
      entry.requests=requests.slice();entry.unexpected=unexpected.slice();entry.pageErrors=errors.slice();
      console.log('CB03_A11Y_CASE '+JSON.stringify(entry));
    }
  }
}catch(e){report.failures.push({stage:'setup',type:e.name,message:String(e.message).slice(0,220)});}
finally{await ctx?.close();report.status=report.cases.length===6&&report.cases.every(c=>c.status==='PASS')&&report.screenshots.filter(s=>s.native).length===12?'PASS':'FAIL';fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2));console.log('CB03_A11Y_RESULT '+report.status+' '+report.cases.length+'/6');if(report.status!=='PASS')process.exitCode=1;}
