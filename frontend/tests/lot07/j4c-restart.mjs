import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const {chromium}=createRequire(process.env.DC_BROWSER_TOOLS+'/package.json')('playwright-core');
const phase=process.argv[2],s=JSON.parse(readFileSync(0,'utf8')),base='http://127.0.0.1:5198';
const browser=await chromium.launch({executablePath:process.env.DC_CHROME,headless:true,args:['--no-sandbox','--disable-background-networking','--disable-sync','--disable-quic']});
// Product CSS declares one remote font stylesheet. Offline qualification blocks
// it explicitly, records the attempted fetch, and never permits network egress.
// Everything else outside the loopback origin remains a hard failure.
const knownFont=new URL("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=Outfit:wght@400;500;600;700;800;900&family=Playfair+Display:ital,wght@0,400..900;1,400..900&family=JetBrains+Mono:wght@400;500;600;700;800&family=Lora:ital,wght@0,400..700;1,400..700&family=Amiri:ital,wght@0,400;0,700;1,400;1,700&display=swap").href;
const results={phase,pass:false,checks:[],external:0,blockedFont:0,unexpectedOrigins:[],shots:[]};
const mark=x=>results.checks.push(x);
try{
 async function open(denied=false){
  const ctx=await browser.newContext({viewport:{width:1920,height:1000},serviceWorkers:'block'});
  await ctx.route('**/*',route=>{
   const req=route.request(),u=new URL(req.url());
   if(u.origin===base)return route.continue();
   if(u.href===knownFont&&req.method()==='GET'&&req.resourceType()==='stylesheet'){
    results.blockedFont++;return route.abort();
   }
   results.external++;
   results.unexpectedOrigins.push({origin:u.origin,method:req.method(),type:req.resourceType()});
   return route.abort();
  });
  await ctx.addCookies([{name:'access_token',value:s.token,url:base,httpOnly:true,sameSite:'Lax'},{name:s.cookieName,value:s.cookie,url:base,httpOnly:true,sameSite:'Lax'}]);
  await ctx.addInitScript(({scope,d3})=>{window.__R14_SCOPE=scope;window.__R14_D3=d3},{scope:{tenantId:s.tenantId,userId:s.userId,workstationId:s.workstationId,patientId:s.patientId,authenticated:true,workstationVerified:true,cssViewportWidth:1920,allowedModules:denied?['agenda']:['dossier','agenda']},d3:phase.startsWith('d3-')});
  const page=await ctx.newPage();
  const requests=[],attempts=[];
  page.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/workstation/r5-preferences'))attempts.push(r.method())});
  page.on('response',r=>{if(new URL(r.url()).pathname.startsWith('/api/workstation/r5-preferences'))requests.push({method:r.request().method(),status:r.status()})});
  await page.goto(base+'/j4c-restart.html');
  return {ctx,page,requests,attempts};
 }
 async function rev(p,n){await p.getByText(new RegExp('poste vérifié · révision '+n+'$')).waitFor({timeout:12000})}
 async function applied(p,value){await p.waitForFunction(v=>document.querySelector('[data-testid="lab-applied"]')?.textContent===v,value)}
 async function select(p,id,ratio){await p.getByTestId('r5-multiview-toggle').click();await p.getByLabel('Disposition R5').selectOption(id);await p.getByLabel('Ratio de test').fill(String(ratio))}
 async function save(p,n){await p.getByRole('button',{name:'Appliquer',exact:true}).click();await rev(p,n)}
 async function shot(p,name){const file='r14-'+name+'.png';const bytes=await p.screenshot({path:join(process.env.DC_EVIDENCE,file)});results.shots.push({file,sha256:createHash('sha256').update(bytes).digest('hex')})}
 async function noStorage(p){assert.deepEqual(await p.evaluate(()=>[Object.keys(localStorage).filter(k=>/r5|layout|preference|digitalcrown_theme/i.test(k)),Object.keys(sessionStorage)]),[[],[]])}
 async function d3rev(p,n){await p.getByTestId('r5-signature-prefs').getByText('Compte et poste vérifiés · révision '+n,{exact:true}).waitFor({timeout:12000})}
 async function appearance(p,theme,density){
  await p.waitForFunction(({theme,density})=>document.documentElement.dataset.theme===(theme==='elite'?'':theme)&&document.documentElement.dataset.r5Density===density,{theme,density});
 }
 async function choose(p,theme,density){await p.getByLabel('Thème R5').selectOption(theme);await p.getByLabel('Densité R5').selectOption(density)}
 async function previewD3(p,theme,density){await choose(p,theme,density);const button=p.getByRole('button',{name:'Aperçu',exact:true});if(await button.isEnabled())await button.click();await appearance(p,theme,density)}
 async function saveD3(p,n){await p.getByRole('button',{name:'Appliquer et enregistrer',exact:true}).click();await d3rev(p,n)}
 async function measureD3(p){
  return p.evaluate(()=>{
   const rgb=v=>v.match(/[\d.]+/g).slice(0,3).map(Number);
   const lum=v=>rgb(v).map(n=>n/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((sum,x,i)=>sum+x*[.2126,.7152,.0722][i],0);
   const contrast=(fg,bg)=>(Math.max(lum(fg),lum(bg))+.05)/(Math.min(lum(fg),lum(bg))+.05);
   const ids=['d3-identity','d3-alert','d3-command'];
   const targets=ids.map(id=>{
    const e=document.querySelector('[data-testid="'+id+'"]'),r=e.getBoundingClientRect(),st=getComputedStyle(e);
    const bg=id==='d3-identity'?getComputedStyle(e.parentElement).backgroundColor:st.backgroundColor;
    return {id,visible:r.width>0&&r.height>0&&st.visibility==='visible',clipped:e.scrollWidth>e.clientWidth+1||e.scrollHeight>e.clientHeight+1,
     contrast:contrast(st.color,bg),height:r.height};
   });
   return {targets,width:innerWidth,scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,
    padding:parseFloat(getComputedStyle(document.querySelector('main')).paddingTop),
    controls:[...document.querySelectorAll('[data-testid="r5-signature-prefs"] .dc-r5-action')].map(e=>e.getBoundingClientRect().height)};
  });
 }
 const a=await open(phase==='permission-denied'),p=a.page;
 if(phase==='save'){
  await rev(p,0);await select(p,'consultation',43);
  await p.getByRole('button',{name:'Aperçu',exact:true}).click();
  await p.getByTestId('r5-multiview-preview').waitFor();await shot(p,'preview');
  await p.getByRole('button',{name:'Annuler',exact:true}).click();
  assert.equal(await p.getByTestId('r5-multiview-preview').count(),0);
  assert.equal(a.attempts.filter(m=>m!=='GET').length,0);await applied(p,'none');mark('preview-cancel-no-write');
  await save(p,1);await applied(p,'consultation:43');
  await select(p,'agenda-cabinet',57);await save(p,2);await applied(p,'agenda-cabinet:57');
  await shot(p,'saved-b');mark('save-a-b');
 }else if(phase==='restore-rollback'){
  await rev(p,2);await applied(p,'agenda-cabinet:57');await shot(p,'restored-b');
  await p.getByTestId('r5-multiview-toggle').click();await p.getByRole('button',{name:'Rollback',exact:true}).click();
  await rev(p,3);await applied(p,'consultation:43');await shot(p,'rollback-a');mark('restore-b-rollback-a');
 }else if(phase==='restore-conflict-offline'){
  await rev(p,3);await applied(p,'consultation:43');
  const b=await open();await rev(b.page,3);await applied(b.page,'consultation:43');
  await select(p,'agenda-cabinet',50);await save(p,4);await applied(p,'agenda-cabinet:50');
  await select(b.page,'agenda-cabinet',55);await b.page.getByRole('button',{name:'Appliquer',exact:true}).click();
  await b.page.getByRole('alert').filter({hasText:'Enregistrement refusé'}).waitFor();await rev(b.page,3);await applied(b.page,'consultation:43');
  assert.ok(b.requests.some(r=>r.method==='PUT'&&r.status===409));mark('stale-tab-409');
  await select(p,'consultation',46);await a.ctx.setOffline(true);
  await p.getByRole('button',{name:'Appliquer',exact:true}).click();
  await p.getByRole('alert').filter({hasText:'Enregistrement refusé'}).waitFor();await rev(p,4);await applied(p,'agenda-cabinet:50');
  await a.ctx.setOffline(false);await shot(p,'offline-refused');await noStorage(b.page);await b.ctx.close();mark('offline-no-false-success');
 }else if(phase==='permission-denied'){
  const deadline=Date.now()+12000;
  while(!a.requests.some(r=>r.method==='GET'&&r.status===200)&&Date.now()<deadline)await p.waitForTimeout(50);
  // Require actual GET and allow the response to settle before verifying fail-closed UI.
  await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.ok(a.requests.some(r=>r.method==='GET'&&r.status===200));
  assert.equal(await p.getByTestId('r5-multiview-prefs').count(),0);await applied(p,'none');mark('restore-denied-by-current-ui-permissions');
 }else if(phase==='d3-save'){
  await d3rev(p,4);await appearance(p,'elite','comfortable');
  const themes=['elite','emerald','rose','prestige','ocean','graphite','dark','high-contrast'];
  results.appearance=[];
  for(const theme of themes){
   let comfort;
   for(const density of ['comfortable','compact']){
    await previewD3(p,theme,density);
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    // Wait for the existing color transition to settle before reading computed contrast.
    await p.waitForTimeout(450);
    const m=await measureD3(p);results.appearance.push({theme,density,...m});
    assert.ok(m.targets.every(t=>t.visible&&!t.clipped&&t.contrast>=4.5));
    assert.ok(m.controls.length>=6&&m.controls.every(h=>h>=44));
    assert.ok(m.scrollWidth<=m.clientWidth+1);
    if(density==='comfortable')comfort=m.padding;
    else assert.ok(m.padding<comfort,'compact spacing did not change');
   }
  }
  assert.equal(a.attempts.filter(m=>m!=='GET').length,0);
  await p.getByTestId('r5-signature-prefs').getByRole('button',{name:'Annuler',exact:true}).click();
  await appearance(p,'elite','comfortable');assert.equal(a.attempts.filter(m=>m!=='GET').length,0);
  await shot(p,'d3-before');mark('d3-16-appearance-previews-cancel-no-write');
  await previewD3(p,'dark','compact');await saveD3(p,5);await appearance(p,'dark','compact');
  await shot(p,'d3-saved-dark');mark('d3-save-dark-compact');
 }else if(phase==='d3-restore-rollback'){
  await d3rev(p,5);await appearance(p,'dark','compact');await shot(p,'d3-restored-dark');
  await p.getByRole('button',{name:'Rollback',exact:true}).click();await d3rev(p,6);
  await appearance(p,'elite','comfortable');await shot(p,'d3-rollback-default');
  mark('d3-process-restart-and-rollback');
 }else if(phase==='d3-restore-conflict-offline'){
  await d3rev(p,6);await appearance(p,'elite','comfortable');
  const b=await open();await d3rev(b.page,6);
  await choose(p,'rose','compact');await saveD3(p,7);await appearance(p,'rose','compact');
  await choose(b.page,'graphite','comfortable');
  await b.page.getByRole('button',{name:'Appliquer et enregistrer',exact:true}).click();
  await b.page.getByRole('alert').filter({hasText:'Enregistrement refusé'}).waitFor();
  await d3rev(b.page,6);await appearance(b.page,'elite','comfortable');
  assert.ok(b.requests.some(r=>r.method==='PUT'&&r.status===409));
  await previewD3(p,'ocean','comfortable');await a.ctx.setOffline(true);
  await p.getByRole('button',{name:'Appliquer et enregistrer',exact:true}).click();
  await p.getByRole('alert').filter({hasText:'Enregistrement refusé'}).waitFor();
  await d3rev(p,7);await appearance(p,'rose','compact');await a.ctx.setOffline(false);
  await shot(p,'d3-offline-refused');await noStorage(b.page);await b.ctx.close();
  mark('d3-stale-tab-offline-refused');
  await p.getByTestId('d3-logout').click();
  await p.getByTestId('r5-signature-locked').waitFor();
  await p.waitForFunction(()=>document.documentElement.dataset.r5Density===undefined&&document.documentElement.dataset.theme==='');
  mark('d3-context-exit-removes-override');
 }else throw Error('unknown phase');
 await noStorage(p);
 assert.equal(results.external,0,'unexpected external request (blocked)');
 results.pass=true;
}catch(e){results.error=String(e?.name||'Error');console.log(JSON.stringify(results));process.exitCode=1}
finally{await browser.close()}
if(results.pass)console.log(JSON.stringify(results));
