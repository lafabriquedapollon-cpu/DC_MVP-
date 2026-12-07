import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { setTimeout as sleep } from 'node:timers/promises';
import { createHash } from 'node:crypto';

assert.equal(process.env.GITHUB_ACTIONS,'true');
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(require('playwright-core/package.json').version,'1.61.0');
const {chromium}=require('playwright-core');
const api=process.env.CB02_API;
const baseOff='http://127.0.0.1:5173';
const baseOn='http://127.0.0.1:5174';
const baseParentOff='http://127.0.0.1:5175';
const route='/labs/cb02-j6b/';
const evidence=process.env.DC_EVIDENCE;
const ids=JSON.parse(process.env.CB02_FIXTURE);
assert(new URL(api).hostname==='127.0.0.1');
const report={schema:'CB02_J6B_BROWSER_R1',head:process.env.CB02_HEAD,
  scope:'actual WorkflowPreview and CB02 React component, real FastAPI SQLCipher, laboratory wrapper not full desktop shell; malformed response probes separately injected',cases:[],screenshots:[],http:[],pageErrors:[]};
const mark=(name)=>{report.cases.push(name);console.log('CB02_J6B_PASS '+name)};
const shot=async(page,name)=>{
  const file=name+'.png';
  await page.screenshot({path:path.join(evidence,file),fullPage:true});
  report.screenshots.push({file,sha256:createHash('sha256').update(fs.readFileSync(path.join(evidence,file))).digest('hex')});
};
async function ready(base){
  for(let i=0;i<60;i++){try{if((await fetch(base+route,{signal:AbortSignal.timeout(1500)})).ok)return;}catch{}await sleep(500);}
  throw new Error('Vite not ready');
}
let browser;
let stage='boot';
try{
  for(const base of [baseOff,baseOn,baseParentOff])await ready(base);
  browser=await chromium.launch({executablePath:process.env.DC_CHROME,headless:true,args:[
    '--disable-background-networking','--disable-sync','--disable-quic',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
  const ctx=await browser.newContext({serviceWorkers:'block'});
  await ctx.route('**/*',r=>{
    const u=new URL(r.request().url());
    if(![api,baseOn,baseOff,baseParentOff].includes(u.origin))return r.abort();
    if(u.origin===api){
      const method=r.request().method();
      report.http.push({method,path:u.pathname});
      if(!['GET','OPTIONS','HEAD'].includes(method)&&!(method==='POST'&&u.pathname==='/api/bot/guided/preview'))return r.abort();
    }
    return r.continue();
  });
  await ctx.addCookies([{name:ids.cookie,value:ids.raw,url:api,httpOnly:true,sameSite:'Lax'}]);
  await ctx.addInitScript(token=>localStorage.setItem('token',token),ids.tok);
  const page=await ctx.newPage();
  page.on('pageerror',e=>{report.pageErrors.push(e.name);});
  const panel=page.getByRole('region',{name:'Français guidé Crown Bot CB-02'});
  const input=page.getByRole('textbox',{name:'Votre demande en français'});
  const submit=page.getByRole('button',{name:'Comprendre la demande',exact:true});
  const result=panel.getByRole('status');
  const call=async(text,expected=200)=>{
    await input.fill(text);
    const wait=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bot/guided/preview'&&r.request().method()==='POST');
    await submit.click();
    const res=await wait;
    assert.equal(res.status(),expected);
    if(expected===200){const p=await res.json();assert.equal(p.executable,false);assert.equal(p.proposal,null);await result.waitFor();}
    else await panel.getByRole('alert').waitFor();
    await submit.waitFor({state:'visible'});
    return res;
  };
  stage='parent_off';
  await page.goto(baseParentOff+route);
  await page.getByText('Assistant désactivé',{exact:true}).waitFor();
  assert.equal(await panel.count(),0);mark('parent_off_child_on_absent');
  for(const [width,height] of [[390,844],[430,932],[1280,900],[1600,900]]){
    stage='viewport_'+width;
    await page.setViewportSize({width,height});
    await page.goto(baseOff+route);
    await page.getByRole('button',{name:'Mon programme'}).waitFor();
    assert.equal(await panel.count(),0);
    await shot(page,'before-'+width);
    await page.goto(baseOn+route);
    await panel.waitFor();
    assert(await submit.isDisabled());
    await call('Mon agenda demain');
    assert((await result.innerText()).includes('Prévisualisation sans écriture'));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    assert.equal(await panel.evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
    await shot(page,'after-'+width);
    mark('viewport_'+width+'_flags_and_real_preview');
  }
  stage='keyboard';
  await input.fill('Mon agenda demain');
  await input.focus();
  await page.keyboard.press('Tab');
  assert.equal(await submit.evaluate(e=>document.activeElement===e),true);
  await page.keyboard.press('Shift+Tab');
  assert.equal(await input.evaluate(e=>document.activeElement===e),true);
  mark('real_tab_shift_tab');
  stage='identity';
  const homonym=await call('Recherche Mme Accenté');
  const data=await homonym.json();
  assert.equal(data.status,'disambiguation');
  assert.deepEqual(data.candidates.map(p=>p.id).sort((a,b)=>a-b),[ids.accent,ids.plain].sort((a,b)=>a-b));
  const choices=panel.getByRole('group',{name:'Choix du dossier vérifié par le serveur'});
  const pick=panel.getByRole('button',{name:/Dossier 900005/});
  await pick.waitFor();
  const selecting=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/bot/guided/preview');
  await pick.click();
  const selected=await selecting;
  assert.equal(selected.status(),200);
  const selectedBody=await selected.json();
  assert.equal(selectedBody.patient.id,ids.accent);
  await panel.locator('[data-cb02-server-patient]').waitFor();
  mark('real_homonyms_and_selection');
  await input.fill('Mon agenda demain');
  assert.equal(await panel.locator('[data-cb02-server-patient]').count(),0);
  assert.equal(await result.count(),0);
  mark('edit_clears_verified_identity');
  await call('Prépare RDV demain 10h contrôle');
  assert((await result.innerText()).includes('Quel patient'));
  await call('Confirme le RDV');
  assert((await result.innerText()).includes('Aucune action disponible'));
  mark('clarification_and_refusal');
  await call('Recherche patient 999999999',404);
  assert.equal(await result.count(),0);
  mark('unknown_patient_no_stale_result');
  stage='fault_injection';
  // Deliberately synthetic browser-only responses, never called real HTTP evidence.
  const bad=[
    {status:'read',intent:'PATIENT_LOOKUP',fields:{},message:'Synthetic fault',proposal:{type:'WRITE'},executable:true},
    {status:'read',intent:'PATIENT_LOOKUP',fields:{patient:null},message:'Synthetic malformed field',proposal:null,executable:false},
    {status:'read',intent:'PATIENT_LOOKUP',fields:{},message:'Synthetic malformed identity',proposal:null,executable:false,patient:{id:0,nom:'FICTIF',prenom:'Invalid',numero_dossier:null}},
  ];
  for(let i=0;i<bad.length;i++){
    await page.route('**/api/bot/guided/preview',r=>r.fulfill({json:bad[i]}),{times:1});
    await input.fill('Recherche patient 101');
    await submit.click();
    await panel.getByRole('alert').waitFor({timeout:5000});
    assert.equal(await result.count(),0);
    mark('synthetic_fault_rejected_'+i);
  }
  assert.deepEqual(report.pageErrors,[]);
  assert(report.http.every(r=>['GET','HEAD','OPTIONS'].includes(r.method)||r.method==='POST'&&r.path==='/api/bot/guided/preview'));
  mark('no_unexpected_mutation_requests');
}catch(e){report.failure={stage,type:e.name};process.exitCode=1;console.error('CB02_J6B_FAIL '+stage+' '+e.name);}
finally{await browser?.close();fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,2));console.log('CB02_J6B_CASES='+report.cases.length);}
