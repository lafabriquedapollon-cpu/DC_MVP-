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
const report={head:process.env.GITHUB_SHA,scope:'J4 OFF/ON in real MainLayout and CrownBotChat, synthetic auth and intercepted HTTP; CSS reflow proxy only, not native zoom or dual DB',cases:[],screenshots:[],verdict:'RED'};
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
async function start(enabled,deadlineEnabled=false){
 vite=spawn(process.execPath,['node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','5173','--strictPort'],{
  cwd:path.resolve('frontend'),env:{...process.env,VITE_CB04_J3_MAINLAYOUT_LAB:'true',VITE_CROWN_BOT_CB04_READONLY_ENABLED:'true',VITE_CROWN_BOT_CB04_NOTIFICATIONS_ENABLED:enabled?'true':'false',VITE_CROWN_BOT_CB04_LAB_DEADLINES_ENABLED:deadlineEnabled?'true':'false',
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
   const calls=[],mutations=[],errors=[];let scenario='ok';
   try{
    await ctx.routeWebSocket('**/*',ws=>ws.close());
    await ctx.route('**/*',async route=>{
     const req=route.request(),u=new URL(req.url()),method=req.method();
     if(u.origin!==origin)return route.abort();
     if(!u.pathname.startsWith('/api/'))return ['GET','HEAD'].includes(method)?route.continue():route.abort();
     if(method!=='GET'&&method!=='HEAD')mutations.push({method,path:u.pathname});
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
    page.on('pageerror',e=>errors.push(String(e.message).slice(0,200)));
    assert((await page.goto(origin+'/cb04-j3-mainlayout-lab.html?theme='+m.theme,{waitUntil:'load',timeout:45000}))?.ok());
    await visible(page.locator('[data-cb04-lab-workspace]'));
    check('theme',await page.locator('html').getAttribute('data-theme')===m.theme);
    const launcher=page.getByRole('button',{name:'Ouvrir CrownBot',exact:true});
    await visible(launcher);await launcher.click();
    await visible(page.getByRole('tab',{name:'Chat',exact:true}));
    await sleep(350);
    check('no_implicit_briefing_http',calls.length===0);
    const briefing=page.getByRole('region',{name:'Briefing du jour',exact:true});
    await visible(briefing);
    const load=briefing.getByRole('button',{name:'Charger le briefing',exact:true});
    const refresh=briefing.getByRole('button',{name:'Actualiser',exact:true});
    const scroll=briefing.locator('[aria-busy]');
    const region=briefing.getByRole('region',{name:'Notifications du briefing',exact:true});
    const groups=region.getByRole('group');
    const opt=region.getByRole('checkbox',{name:'Notifications de cette consultation'});
    const waiting=region.getByRole('group',{name:'Rendez-vous en salle d’attente',exact:true});
    const debts=region.getByRole('group',{name:'Patients avec impayé',exact:true});
    const lab=region.getByRole('group',{name:'Travaux sans laboratoire affecté',exact:true});
    const exactGets=n=>calls.length===n&&calls.every(c=>c.method==='GET'&&c.query==='')&&Object.keys(fixtures).every(p=>calls.filter(c=>c.path===p).length===n/3);
    const settled=async()=>{await visible(briefing.getByText('Rendez-vous (tous statuts)',{exact:true}));await scroll.locator('xpath=self::*[@aria-busy="false"]').waitFor({state:'visible'});};
    const hit=async l=>l.evaluate(e=>{const r=e.getBoundingClientRect(),p=e.closest('[aria-busy]'),b=p?.getBoundingClientRect();const h=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);return r.width>0&&r.height>0&&r.left>=-1&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&(!b||(r.top>=b.top-1&&r.bottom<=b.bottom+1))&&!!h&&(h===e||e.contains(h));});
    const key=async(l,k='Enter')=>{await reach(page,l);check('focus_'+item.checks.length,await l.evaluate(e=>document.activeElement===e));await page.keyboard.press(k);};
    await key(load);await settled();
    check('first_three_exact_gets',exactGets(3));
    check('briefing_no_horizontal_overflow',await briefing.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    await shot(page,name+'-initial');
    if(!enabled){
     check('j4_off_absent',await region.count()===0);
     await key(scroll,'End');await sleep(200);
     await shot(page,name+'-end');
     check('no_extra_gets_off',exactGets(3));
    }else{
     await visible(region);check('opt_in_default_off',!(await opt.isChecked()));
     await key(opt,'Space');check('opt_in_explicit',await opt.isChecked());
     check('opt_in_no_retroactive',await groups.count()===0&&exactGets(3));
     await shot(page,name+'-opt-in');
     await key(refresh);await settled();await visible(waiting);
     check('refresh_exact_six_gets',exactGets(6));
     check('three_notifications',await groups.count()===3);
     check('counts',await waiting.getByText('Rendez-vous en salle d’attente : 1',{exact:true}).count()===1&&await debts.getByText('Patients avec impayé : 1',{exact:true}).count()===1&&await lab.getByText('Travaux sans laboratoire affecté : 1',{exact:true}).count()===1);
     check('source_and_timestamp',await region.locator('time[datetime="2026-12-09T12:00:00+01:00"]').count()===3);
     check('no_private_payload',!/(SYNTHETIC_PRIVATE|patient_id|700)/.test(await region.innerText()));
     check('notice_no_overflow',await region.evaluate(e=>e.scrollWidth<=e.clientWidth+1&&[...e.querySelectorAll('[role=group]')].every(x=>x.scrollWidth<=x.clientWidth+1)));
     const seen=waiting.getByRole('button',{name:'Marquer vu : Rendez-vous en salle d’attente',exact:true});
     const hide=debts.getByRole('button',{name:'Masquer : Patients avec impayé',exact:true});
     const last=lab.getByRole('button',{name:'Masquer : Travaux sans laboratoire affecté',exact:true});
     item.geometry=await region.evaluate(e=>{const r=e.getBoundingClientRect(),p=e.closest('[aria-busy]'),b=p.getBoundingClientRect();return {width:r.width,height:r.height,readingHeight:p.clientHeight,scrollMax:p.scrollHeight-p.clientHeight,regionTop:b.top,regionBottom:b.bottom,groups:[...e.querySelectorAll('[role=group]')].map(x=>({name:x.getAttribute('aria-label'),height:x.getBoundingClientRect().height})),controls:[...e.querySelectorAll('button')].map(x=>({width:x.getBoundingClientRect().width,height:x.getBoundingClientRect().height}))};});
     item.noticeGrid=await region.locator('[data-cb04-notice-grid]').evaluate(e=>{
       const r=e.getBoundingClientRect(),style=getComputedStyle(e),gap=parseFloat(style.columnGap),rem=parseFloat(getComputedStyle(document.documentElement).fontSize);
       const rects=[...e.children].map(c=>{const r=c.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};});
       const columns=style.gridTemplateColumns.split(' ').filter(s=>parseFloat(s)>0.5).length;
       return {width:r.width,columns,expected:Math.min(3,Math.max(1,Math.floor((r.width+gap+0.5)/(15*rem+gap)))),order:[...e.children].map(c=>c.getAttribute('aria-label')),noOverflow:e.scrollWidth<=e.clientWidth+1&&[...e.children].every(c=>c.scrollWidth<=c.clientWidth+1),overlap:rects.some((a,i)=>rects.slice(i+1).some(b=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1)),sameRow:rects.every(r=>Math.abs(r.top-rects[0].top)<=1)};
     });
     check('notification_grid_responsive',item.noticeGrid.columns===item.noticeGrid.expected);
     check('notification_grid_order',JSON.stringify(item.noticeGrid.order)===JSON.stringify(['Rendez-vous en salle d’attente','Patients avec impayé','Travaux sans laboratoire affecté']));
     check('notification_grid_no_clipping_or_overlap',item.noticeGrid.noOverflow&&!item.noticeGrid.overlap);
     check('notification_grid_wide_same_row',item.noticeGrid.columns!==3||item.noticeGrid.sameRow);
     item.compactCards=await groups.evaluateAll(es=>es.map(e=>{const copy=e.querySelector('[data-cb04-notice-copy]'),actions=e.querySelector('[data-cb04-notice-actions]');if(!copy||!actions)throw Error('Missing notification layout');const r=e.getBoundingClientRect(),c=copy.getBoundingClientRect(),a=actions.getBoundingClientRect(),s=getComputedStyle(e),available=e.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight);return {name:e.getAttribute('aria-label'),width:r.width,height:r.height,available,copyHeight:c.height,actionHeight:a.height,inline:a.left>=c.right-1&&a.top<c.bottom&&a.bottom>c.top,overlap:Math.min(c.right,a.right)-Math.max(c.left,a.left)>1&&Math.min(c.bottom,a.bottom)-Math.max(c.top,a.top)>1,overflow:e.scrollWidth>e.clientWidth+1||copy.scrollWidth>copy.clientWidth+1||actions.scrollWidth>actions.clientWidth+1};}));
     check('notification_copy_and_actions_no_overlap',item.compactCards.every(c=>!c.overlap&&!c.overflow));
     check('notification_actions_inline_when_space',item.compactCards.every(c=>c.available<352||c.inline));
     // R5 exact-HEAD measured scroll: 825 at 640x450; 343 at 390x844; 131 at 1280x900.
     item.briefingHeader=await briefing.locator('[data-cb04-briefing-header]').evaluate(e=>{const r=e.getBoundingClientRect(),copy=e.firstElementChild.getBoundingClientRect(),buttons=[...e.querySelectorAll('button')].map(b=>{const v=b.getBoundingClientRect();return {label:b.getAttribute('aria-label')||b.textContent,width:v.width,height:v.height,top:v.top,bottom:v.bottom,left:v.left,right:v.right};});return {height:r.height,inline:buttons.every(b=>b.left>=copy.right-1&&b.top<copy.bottom&&b.bottom>copy.top),noOverflow:e.scrollWidth<=e.clientWidth+1,targets:buttons.every(b=>b.width>=44&&b.height>=44),buttons};});
     check('briefing_header_targets_and_no_overflow',item.briefingHeader.noOverflow&&item.briefingHeader.targets);
     if(m.w===640){
       check('short_viewport_header_inline',item.briefingHeader.inline);
       check('short_viewport_reading_gain_32',item.geometry.readingHeight>=153);
       check('short_viewport_r6_scroll_gain_32',item.geometry.scrollMax<=725);
       check('short_viewport_inline_cards',item.compactCards.every(c=>c.inline));
       check('short_viewport_scroll_gain_48',825-item.geometry.scrollMax>=48);
     }
     if(m.w===390)check('narrow_viewport_no_scroll_regression',item.geometry.scrollMax<=343);
     if(m.w===1280)check('wide_r5_no_scroll_regression',item.geometry.scrollMax<=131);
     console.log('CB04_J4_HEADER '+name+' '+JSON.stringify({header:item.briefingHeader,geometry:item.geometry}));
     console.log('CB04_J4_COMPACT '+name+' '+JSON.stringify(item.compactCards));
     if(m.w===1280){
       // R3.1 measured notification region 412 CSS px and scrollMax 363 at both themes.
       check('wide_notification_height_gain_160',412-item.geometry.height>=160);
       check('wide_scroll_gain_160',363-item.geometry.scrollMax>=160);
     }
     console.log('CB04_J4_GRID '+name+' '+JSON.stringify({grid:item.noticeGrid,geometry:item.geometry}));
     const targetsFit=item.geometry.controls.every(r=>r.height>=44&&r.width>=44);
     console.log('CB04_J4_TARGETS '+name+' '+JSON.stringify(item.geometry.controls));
     if(!targetsFit)await shot(page,name+'-target-failure');
     check('notice_buttons_44_height',targetsFit);
     await reach(page,seen);check('first_notice_reachable',await hit(seen));
     await shot(page,name+'-notifications');
     await page.keyboard.press('Enter');check('seen_marked',await seen.getAttribute('aria-pressed')==='true');
     await reach(page,last);check('last_notice_reachable',await hit(last));
     await shot(page,name+'-last');
     await reach(page,hide);check('hide_reachable',await hit(hide));
     await page.keyboard.press('Enter');check('hide_clears_and_focus',await debts.count()===0&&await opt.evaluate(e=>document.activeElement===e));
     check('markers_no_http',exactGets(6));
     await key(refresh);await settled();check('markers_retained',await seen.getAttribute('aria-pressed')==='true'&&await debts.count()===0&&await groups.count()===2&&exactGets(9));
     scenario='denied';await key(refresh);await settled();check('denial_isolated',await debts.count()===0&&await groups.count()===2&&exactGets(12)&&!(await briefing.innerText()).includes('SYNTHETIC_PRIVATE'));
     scenario='malformed';await key(refresh);await settled();check('invalid_source_cleared',await lab.count()===0&&await groups.count()===1&&exactGets(15));
     await key(opt,'Space');check('opt_out_clears',!(await opt.isChecked())&&await groups.count()===0&&exactGets(15));
     await shot(page,name+'-opt-out');
     scenario='ok';
    }
    await key(briefing.getByRole('button',{name:'Fermer le briefing',exact:true}));
    check('close_clears',await region.count()===0&&await briefing.getByText('Rendez-vous (tous statuts)',{exact:true}).count()===0);
    check('close_restores_focus',await load.evaluate(e=>document.activeElement===e));
    check('no_mutations_or_page_errors',mutations.length===0&&errors.length===0);
    check('no_background_gets',exactGets(enabled?15:3));
    if(enabled){
      await key(load);await settled();check('reopen_opt_in_off',!(await opt.isChecked())&&await groups.count()===0&&exactGets(18));
    }
    console.log('CB04_J4_BROWSER '+name+' '+JSON.stringify({checks:item.checks.length,geometry:item.geometry??null,calls:calls.length}));
   }finally{await ctx.close();}
  }
  await stop();
 }
 // Preserve every R7 oracle above with deadlines OFF; qualify the additional
 // cards separately at the same viewports (the new content legitimately adds height).
 await start(true,true);
 for(const m of modes){
   const name='DEADLINES-'+m.w+'x'+m.h+'-'+m.theme;
   const item={name,viewport:[m.w,m.h],theme:m.theme,checks:[]};report.cases.push(item);
   const check=(label,ok)=>{item.checks.push({label,pass:!!ok});assert(ok,name+' '+label)};
   const ctx=await browser.newContext({viewport:{width:m.w,height:m.h},colorScheme:m.theme,serviceWorkers:'block',reducedMotion:'reduce'});
   const f={...fixtures,'/api/intelligence/briefing-cb04-lab-deadlines':{source:'lab_deadlines_verified_v1',total_open_jobs:6,deadline_counts:{overdue:1,due_today:2,upcoming:1,unverified:1,not_applicable:1}}};
   const calls=[],errors=[],mutations=[];let refused=false;
   try{
     await ctx.routeWebSocket('**/*',ws=>ws.close());
     await ctx.route('**/*',async route=>{
       const req=route.request(),url=new URL(req.url()),method=req.method();
       if(url.origin!==origin)return route.abort();
       if(!url.pathname.startsWith('/api/'))return ['GET','HEAD'].includes(method)?route.continue():route.abort();
       if(method!=='GET'&&method!=='HEAD')mutations.push(method);
       if(Object.hasOwn(f,url.pathname)){
         calls.push({path:url.pathname,method,query:url.search});
         if(method!=='GET'||url.search)return route.fulfill({status:405,json:{}});
         if(refused&&url.pathname.endsWith('-lab-deadlines'))return route.fulfill({status:403,json:{detail:'SYNTHETIC_PRIVATE'}});
         return route.fulfill({json:{...f[url.pathname],date:'2026-12-09',as_of:'2026-12-09T12:00:00+01:00'}});
       }
       if(url.pathname==='/api/bot/sessions'&&method==='GET')return route.fulfill({json:[]});
       if(url.pathname==='/api/bot/guided/practitioners'&&method==='GET')return route.fulfill({json:[{id:9,name:'Praticien synthétique',role:'DENTISTE'}]});
       return route.fulfill({status:503,json:{detail:'isolated browser lab: unrelated request blocked'}});
     });
     const page=await ctx.newPage();page.on('pageerror',e=>errors.push(String(e.message).slice(0,200)));
     await page.goto(origin+'/cb04-j3-mainlayout-lab.html?theme='+m.theme,{waitUntil:'load',timeout:45000});
     await visible(page.locator('[data-cb04-lab-workspace]'));
     await page.getByRole('button',{name:'Ouvrir CrownBot',exact:true}).click();
     const briefing=page.getByRole('region',{name:'Briefing du jour',exact:true});
     const region=briefing.getByRole('region',{name:'Notifications du briefing',exact:true});
     const scroll=briefing.locator('[aria-busy]'),opt=region.getByRole('checkbox');
     const groups=region.getByRole('group'),overdue=region.getByRole('group',{name:'Travaux labo en retard vérifié',exact:true}),today=region.getByRole('group',{name:'Travaux labo à échéance aujourd’hui',exact:true});
     const refresh=briefing.getByRole('button',{name:'Actualiser',exact:true});
     const exactGets=n=>calls.length===n&&calls.every(c=>c.method==='GET'&&!c.query)&&Object.keys(f).every(p=>calls.filter(c=>c.path===p).length===n/4);
     const settled=async()=>{await scroll.locator('xpath=self::*[@aria-busy="false"]').waitFor({state:'visible'});await visible(briefing.getByText('Rendez-vous (tous statuts)',{exact:true}));};
     const key=async(l,k='Enter')=>{await reach(page,l);await page.keyboard.press(k)};
     check('no_implicit_get',calls.length===0);
     await key(briefing.getByRole('button',{name:'Charger le briefing',exact:true}));await settled();
     check('four_gets',exactGets(4));check('unknown_count_visible',await briefing.getByText('Échéances non vérifiées',{exact:true}).count()===1);
     await key(opt,'Space');check('opt_in_no_retroactive',await groups.count()===0&&exactGets(4));
     await key(refresh);await settled();await visible(overdue);
     check('five_alerts',await groups.count()===5&&exactGets(8));
     check('verified_counts',await overdue.getByText('Travaux labo en retard vérifié : 1',{exact:true}).count()===1&&await today.getByText('Travaux labo à échéance aujourd’hui : 2',{exact:true}).count()===1);
     check('no_unknown_alert',!(await region.innerText()).includes('Échéances non vérifiées'));
     check('geometry',await region.evaluate(e=>e.scrollWidth<=e.clientWidth+1&&[...e.querySelectorAll('[role=group]')].every(x=>x.scrollWidth<=x.clientWidth+1)&&[...e.querySelectorAll('button')].every(x=>{const r=x.getBoundingClientRect();return r.width>=44&&r.height>=44})));
     const seen=today.getByRole('button',{name:'Marquer vu : Travaux labo à échéance aujourd’hui'}),hide=overdue.getByRole('button',{name:'Masquer : Travaux labo en retard vérifié'});
     await reach(page,seen);check('last_notice_focus',await seen.evaluate(e=>document.activeElement===e));await shot(page,name+'-last');
     await page.keyboard.press('Enter');check('seen',await seen.getAttribute('aria-pressed')==='true');
     await reach(page,hide);await shot(page,name+'-overdue');await page.keyboard.press('Enter');
     check('hide_focus',await overdue.count()===0&&await opt.evaluate(e=>document.activeElement===e)&&exactGets(8));
     await key(refresh);await settled();check('dedup',await overdue.count()===0&&await seen.getAttribute('aria-pressed')==='true'&&exactGets(12));
     refused=true;await key(refresh);await settled();check('refusal_isolated',await today.count()===0&&await groups.count()===3&&exactGets(16)&&!(await briefing.innerText()).includes('SYNTHETIC_PRIVATE'));
     await key(briefing.getByRole('button',{name:'Fermer le briefing',exact:true}));
     check('close_clears',await region.count()===0);
     check('no_mutation_or_error',mutations.length===0&&errors.length===0&&exactGets(16));
     console.log('CB04_J4_DEADLINES '+name+' '+JSON.stringify({checks:item.checks.length,calls:calls.length}));
   }finally{await ctx.close()}
 }
 await stop();
 report.verdict='GREEN';
}finally{
 if(browser)await browser.close();
 await stop();
 fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2)+'\n');
}
