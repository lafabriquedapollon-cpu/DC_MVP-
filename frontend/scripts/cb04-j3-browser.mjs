import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {spawn} from 'node:child_process';
import {setTimeout as sleep} from 'node:timers/promises';
assert.equal(process.env.GITHUB_ACTIONS,'true');
assert.equal(process.env.DC_CB04_BROWSER_LAB,'1');
const root=process.env.DC_LAB_ROOT;
assert(root&&path.resolve(root).startsWith(path.resolve(process.env.RUNNER_TEMP)+path.sep));
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(require('playwright-core/package.json').version,'1.61.0');
const {chromium}=require('playwright-core');
const origin='http://127.0.0.1:5173',evidence=path.join(root,'evidence');
fs.mkdirSync(evidence);
const report={head:process.env.GITHUB_SHA,scope:'real MainLayout and CrownBotChat, synthetic auth and intercepted HTTP; CSS reflow proxy only, not native zoom',cases:[],screenshots:[],verdict:'RED'};
const fixtures={
 '/api/intelligence/briefing-cb04':{source:'appointments',total_appointments:3,status_counts:{'PRÉVU':2,EN_S_ATTENTE:1}},
 '/api/intelligence/briefing-cb04-debts':{source:'active_acts_visible_payments',eligible_patients:2,patients_with_debt:1,patients_without_billing_basis:1,total_known_due:700},
 '/api/intelligence/briefing-cb04-lab':{source:'lab_jobs',total_open_jobs:5,status_counts:{PRESCRIPTION:1,SENT:1,IN_PROGRESS:1,TRY_IN:1,READY:1},unassigned_open_jobs:1,remake_open_jobs:2},
};
const modes=[{w:1600,h:900,theme:'light'},{w:1280,h:900,theme:'light'},{w:1280,h:900,theme:'dark'},{w:390,h:844,theme:'light'},{w:430,h:844,theme:'light'},{w:768,h:768,theme:'dark'},{w:640,h:450,theme:'dark'}];
let vite,browser;
const shot=async(page,name)=>{
 const file=name+'.png',target=path.join(evidence,file);
 await page.screenshot({path:target,animations:'disabled'});
 report.screenshots.push({file,sha256:createHash('sha256').update(fs.readFileSync(target)).digest('hex')});
};
async function stop(){
 if(!vite)return;
 const proc=vite;vite=null;
 if(proc.exitCode===null&&proc.signalCode===null){
  proc.kill('SIGTERM');await Promise.race([new Promise(r=>proc.once('exit',r)),sleep(5000)]);
  if(proc.exitCode===null&&proc.signalCode===null){proc.kill('SIGKILL');await new Promise(r=>proc.once('exit',r));}
 }
}
async function start(enabled){
 vite=spawn(process.execPath,['node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','5173','--strictPort'],{
  cwd:path.resolve('frontend'),env:{...process.env,VITE_CB04_J3_MAINLAYOUT_LAB:'true',VITE_CROWN_BOT_CB04_READONLY_ENABLED:enabled?'true':'false',
  VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED:'true',VITE_CROWN_BOT_ASSOCIATE_SIDECAR_ENABLED:'true',
  VITE_CROWN_BOT_GUIDED_NLU_ENABLED:'true',VITE_CROWN_BOT_CB03_G3_ENABLED:'true',VITE_CROWN_BOT_CB03_CHAT_ENABLED:'true',
  VITE_CB03_G4_NATIVE_A11Y_LAB:'true',VITE_ENABLE_HTTPS:'false',VITE_API_URL:origin},stdio:'inherit'});
 for(let i=0;i<100;i++){
  assert(vite.exitCode===null,'Vite exited');
  try{if((await fetch(origin+'/cb04-j3-mainlayout-lab.html',{signal:AbortSignal.timeout(1000)})).ok)return;}catch{}
  await sleep(500);
 }
 throw Error('Vite not ready');
}
const visible=async(l)=>{await l.waitFor({state:'visible',timeout:25000});};
async function reach(page,l){
 await visible(l);
 for(let i=0;i<120;i++){
  if(await l.evaluate(e=>document.activeElement===e))return;
  await page.keyboard.press('Tab');
 }
 throw Error('Keyboard target unreachable');
}
const boxFits=async(l)=>l.evaluate(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&r.left>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1});
try{
 browser=await chromium.launch({headless:true,args:['--disable-background-networking','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>;127.0.0.1:5173']});
 for(const enabled of [false,true]){
  await start(enabled);
  for(const m of modes){
   const name=(enabled?'AFTER':'BEFORE')+'-'+m.w+'x'+m.h+'-'+m.theme;
   const item={name,viewport:[m.w,m.h],theme:m.theme,checks:[]};
   report.cases.push(item);
   const check=(label,ok)=>{item.checks.push({label,pass:!!ok});assert(ok,name+' '+label);};
   const ctx=await browser.newContext({viewport:{width:m.w,height:m.h},colorScheme:m.theme,serviceWorkers:'block',reducedMotion:'reduce'});
   const calls=[];let scenario='ok';
   try{
    await ctx.routeWebSocket('**/*',ws=>ws.close());
    await ctx.route('**/*',async route=>{
     const req=route.request(),u=new URL(req.url()),method=req.method();
     if(u.origin!==origin)return route.abort();
     if(!u.pathname.startsWith('/api/'))return ['GET','HEAD'].includes(method)?route.continue():route.abort();
     if(Object.hasOwn(fixtures,u.pathname)){
      calls.push({method,path:u.pathname,query:u.search});
      if(method!=='GET'||u.search)return route.fulfill({status:405,json:{}});
      if(scenario==='denied'&&u.pathname.endsWith('-debts'))return route.fulfill({status:403,json:{detail:'SYNTHETIC_PRIVATE'}});
      if(scenario==='malformed'&&u.pathname.endsWith('-lab'))return route.fulfill({json:{...fixtures[u.pathname],patient_id:101,date:'2026-12-09',as_of:'2026-12-09T12:00:00+01:00'}});
      return route.fulfill({json:{...fixtures[u.pathname],date:'2026-12-09',as_of:'2026-12-09T12:00:00+01:00'}});
     }
     if(u.pathname==='/api/bot/sessions'&&method==='GET')return route.fulfill({json:[]});
     if(u.pathname==='/api/bot/guided/practitioners'&&method==='GET')return route.fulfill({json:[{id:9,name:'Praticien synthétique',role:'DENTISTE'}]});
     return route.fulfill({status:503,json:{detail:'isolated browser lab: unrelated request blocked'}});
    });
    const page=await ctx.newPage();
    assert((await page.goto(origin+'/cb04-j3-mainlayout-lab.html?theme='+m.theme,{waitUntil:'load',timeout:45000}))?.ok());
    await visible(page.locator('[data-cb04-lab-workspace]'));
    check('theme',await page.locator('html').getAttribute('data-theme')===m.theme);
    const launcher=page.getByRole('button',{name:'Ouvrir CrownBot',exact:true});
    await visible(launcher);await launcher.click();
    await visible(page.getByRole('tab',{name:'Chat',exact:true}));
    await sleep(350);
    check('no_implicit_briefing_http',calls.length===0);
    const briefing=page.getByRole('region',{name:'Briefing du jour',exact:true});
    if(!enabled){
     check('flag_off_no_panel',await briefing.count()===0);
     check('flag_off_header_unchanged',await page.locator('[data-cb04-compact-header]').count()===0);
     await shot(page,name);
    }else{
     await visible(briefing);
     const load=briefing.getByRole('button',{name:'Charger le briefing'});
     await reach(page,load);
     check('keyboard_focus',await load.evaluate(e=>document.activeElement===e));
     check('load_button_in_viewport',await boxFits(load));
     await page.keyboard.press('Enter');
     await visible(briefing.getByText('Rendez-vous (tous statuts)',{exact:true}));
     check('three_exact_gets',calls.length===3&&calls.every(c=>c.method==='GET'&&c.query==='')&&new Set(calls.map(c=>c.path)).size===3);
     check('three_sources',await briefing.getByText('Source :',{exact:false}).count()===3);
     check('no_horizontal_overflow',await briefing.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
     const scroll=briefing.locator('[aria-busy]');
     check('result_scroll_exists',await scroll.evaluate(e=>e.clientHeight>0&&e.scrollHeight>=e.clientHeight));
     check('guided_chat_hidden',await page.getByRole('region',{name:'Conversation Crown Bot — actions guidées CB-03'}).count()===0);
     check('scroll_region_fits',await boxFits(scroll));
     const compact=page.locator('[data-cb04-compact-header]');
     check('briefing_only_compact_header',await compact.count()===1);
     item.headerGeometry=await compact.evaluate(e=>{const r=e.getBoundingClientRect();return {width:r.width,height:r.height,noOverflow:e.scrollWidth<=e.clientWidth+1};});
     check('header_no_horizontal_overflow',item.headerGeometry.noOverflow);
     for(const name of ['Ouvrir l\'historique Crown Bot','Fermer Crown Bot']){
       const control=compact.getByRole('button',{name,exact:true});
       check('header_control_'+name,await boxFits(control)&&await control.evaluate(e=>{const r=e.getBoundingClientRect();return r.width>=44&&r.height>=44}));
     }
     for(const name of ['Mémoire contextuelle','Chat'])check('tab_visible_'+name,await boxFits(compact.getByRole('tab',{name,exact:true})));
     check('briefing_controls_44',await briefing.getByRole('button').evaluateAll(es=>es.every(e=>{const r=e.getBoundingClientRect();return r.width>=44&&r.height>=44})));
     item.sourceGrid=await briefing.locator('[data-cb04-source-grid]').evaluate(grid=>{
       const cards=[...grid.querySelectorAll(':scope > section')],bounds=grid.getBoundingClientRect(),region=grid.closest('[aria-busy]').getBoundingClientRect();
       const rect=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};};
       const boxes=cards.map(rect),heads=cards.map(c=>rect(c.querySelector('h5')));
       const gap=parseFloat(getComputedStyle(grid).columnGap),rem=parseFloat(getComputedStyle(document.documentElement).fontSize);
       const columns=getComputedStyle(grid).gridTemplateColumns.split(' ').filter(t=>parseFloat(t)>0.5).length;
       const expected=Math.min(3,Math.max(1,Math.floor((bounds.width+gap+0.5)/(15*rem+gap))));
       const overlap=boxes.some((a,i)=>boxes.slice(i+1).some(b=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1));
       return {width:bounds.width,columns,expected,cardOrder:cards.map(c=>c.getAttribute('aria-label')),boxes,heads,regionHeight:region.height,
         noOverflow:grid.scrollWidth<=grid.clientWidth+1&&cards.every(c=>c.scrollWidth<=c.clientWidth+1),overlap,
         headingsInitiallyVisible:heads.every(h=>h.top>=region.top-1&&h.bottom<=region.bottom+1&&h.bottom<=innerHeight+1)};
     });
     check('source_grid_responsive',item.sourceGrid.columns===item.sourceGrid.expected);
     check('source_grid_order',JSON.stringify(item.sourceGrid.cardOrder)===JSON.stringify(['Agenda','Impayés du jour','Laboratoire']));
     check('source_grid_no_clipping_or_overlap',item.sourceGrid.noOverflow&&!item.sourceGrid.overlap);
     check('wide_grid_all_titles_visible',item.sourceGrid.columns!==3||item.sourceGrid.headingsInitiallyVisible);
     console.log('CB04_SOURCE_GRID '+name+' '+JSON.stringify(item.sourceGrid));
     await shot(page,name);
     await reach(page,scroll);
     const tail=briefing.getByText('Les échéances laboratoire ne sont pas évaluées.',{exact:true});
     const measureTail=()=>tail.evaluate(e=>{
       const p=e.closest('[aria-busy]'),r=e.getBoundingClientRect(),b=p.getBoundingClientRect();
       const x=(r.left+r.right)/2,y=(r.top+r.bottom)/2;
       const hit=document.elementFromPoint(x,y);
       return {focus:document.activeElement===p,scrollTop:p.scrollTop,maxScroll:p.scrollHeight-p.clientHeight,
         tailTop:r.top,tailBottom:r.bottom,regionTop:b.top,regionBottom:b.bottom,
         fullyVisible:r.bottom<=b.bottom+1&&r.top>=b.top-1&&r.top>=0&&r.bottom<=innerHeight+1,
         hit:!!hit&&(hit===e||e.contains(hit))};
     });
     item.scrollBefore=await measureTail();
     check('scroll_keyboard_focus',item.scrollBefore.focus);
     await page.keyboard.press('End');
     // One real keyboard event; observe animation settling, never scroll by script or retry the action.
     const deadline=Date.now()+2000;
     let sample=await measureTail();
     while(Date.now()<deadline&&!(sample.focus&&sample.fullyVisible&&sample.hit&&Math.abs(sample.maxScroll-sample.scrollTop)<=1)){
       await sleep(50);sample=await measureTail();
     }
     item.scrollAfter=sample;
     console.log('CB04_SCROLL_GEOMETRY '+name+' '+JSON.stringify({before:item.scrollBefore,after:sample}));
     if(!(sample.focus&&sample.fullyVisible&&sample.hit&&Math.abs(sample.maxScroll-sample.scrollTop)<=1))await shot(page,name+'-scroll-failure');
     check('last_row_reachable',sample.focus&&sample.fullyVisible&&sample.hit&&Math.abs(sample.maxScroll-sample.scrollTop)<=1);
     await shot(page,name+'-scroll');
     if(m.w===1280&&m.theme==='light'){
      scenario='denied';await briefing.getByRole('button',{name:'Actualiser'}).click();
      await visible(briefing.getByText('Accès non autorisé.',{exact:true}));
      check('finance_denial_isolated',await briefing.getByText('Solde connu',{exact:true}).count()===0&&await briefing.getByText('Rendez-vous (tous statuts)',{exact:true}).count()===1);
      scenario='malformed';await briefing.getByRole('button',{name:'Actualiser'}).click();
      await visible(briefing.getByText('Source indisponible. Réessayez manuellement.',{exact:true}));
      check('lab_malformed_rejected',await briefing.getByText('Travaux ouverts',{exact:true}).count()===0);
      check('no_private_error',!(await briefing.innerText()).includes('SYNTHETIC_PRIVATE'));
     }
     await briefing.getByRole('button',{name:'Fermer le briefing'}).click();
     check('close_clears',await briefing.getByText('Rendez-vous (tous statuts)',{exact:true}).count()===0);
     check('focus_restored',await load.evaluate(e=>document.activeElement===e));
     check('closed_header_restored',await page.locator('[data-cb04-compact-header]').count()===0);
     check('guided_chat_restored',await page.getByRole('region',{name:'Conversation Crown Bot — actions guidées CB-03'}).count()===1);
     check('no_background_refresh',calls.length===(m.w===1280&&m.theme==='light'?9:3));
    }
   }finally{await ctx.close();}
  }
  await stop();
 }
 report.verdict='GREEN';
}finally{
 if(browser)await browser.close();
 await stop();
 fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2)+'\n');
}
