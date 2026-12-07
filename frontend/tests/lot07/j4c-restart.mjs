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
  await ctx.addInitScript(scope=>{window.__R14_SCOPE=scope},{tenantId:s.tenantId,userId:s.userId,workstationId:s.workstationId,patientId:s.patientId,authenticated:true,workstationVerified:true,cssViewportWidth:1920,allowedModules:denied?['agenda']:['dossier','agenda']});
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
 async function noStorage(p){assert.deepEqual(await p.evaluate(()=>[Object.keys(localStorage).filter(k=>/r5|layout|preference/i.test(k)),Object.keys(sessionStorage)]),[[],[]])}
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
 }else throw Error('unknown phase');
 await noStorage(p);
 assert.equal(results.external,0,'unexpected external request (blocked)');
 results.pass=true;
}catch(e){results.error=String(e?.name||'Error');console.log(JSON.stringify(results));process.exitCode=1}
finally{await browser.close()}
if(results.pass)console.log(JSON.stringify(results));
