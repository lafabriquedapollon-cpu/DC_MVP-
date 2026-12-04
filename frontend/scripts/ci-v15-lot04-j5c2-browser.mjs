import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
const require=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
const {chromium,webkit}=require('playwright-core');
const f=JSON.parse(fs.readFileSync(path.join(process.env.DC_LAB_ROOT,'j5c1-browser.json'),'utf8'));
const engine=process.env.DC_BROWSER;
const browser=await (engine==='webkit'?webkit:chromium).launch({headless:true,...(engine==='chromium'?{executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync']}:{})});
const evidence=process.env.DC_EVIDENCE,rows=[];
function mark(label){rows.push(label);console.log('J5C2B_BROWSER_CASE '+label);}
async function start(audience){
  const context=await browser.newContext({serviceWorkers:'block',viewport:{width:390,height:900}});
  if(audience==='desktop')await context.addCookies([{name:f.cookieName,value:f.station,url:f.apiBase}]);
  await context.addInitScript(data=>{window.__DC_J5C1_FIXTURE=data;},{patient:f.patient,audience,desktopToken:audience==='desktop'?f.desktopToken:'',mobile:audience==='pocket'?f.mobile:null});
  await context.route('http*://**/*',r=>{const u=new URL(r.request().url());return u.hostname==='127.0.0.1'&&[f.apiBase,'http://127.0.0.1:5173'].includes(u.origin)?r.continue():r.abort();});
  const page=await context.newPage();
  const posts=[];
  page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/virtual-print'))posts.push(r);});
  await page.goto('http://127.0.0.1:5173/scripts/j5c1-browser-fixture.html');
  const panel=page.locator('[data-delivery-lab="'+audience+'"]');await panel.waitFor();
  return {context,page,panel,posts};
}
try{
  const d=await start('desktop');
  const {page,panel,posts}=d;
  const select=page.getByLabel('Type documentaire'),load=panel.getByRole('button',{name:'Charger les versions archivées'});
  const print=panel.getByRole('button',{name:'Imprimer en virtuel (LAB)',exact:true});
  const group=panel.getByRole('group',{name:'Confirmer l’impression virtuelle'});
  const confirm=group.getByRole('button',{name:'Confirmer la soumission LAB'});
  await load.click();await print.waitFor();
  for(const width of [390,1280]){
    await page.setViewportSize({width,height:900});
    await page.screenshot({path:path.join(evidence,engine+'-print-before-'+width+'.png'),animations:'disabled'});
    await print.focus();await page.keyboard.press('Enter');await group.waitFor();
    assert.equal(posts.length,0);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.screenshot({path:path.join(evidence,engine+'-print-confirm-'+width+'.png'),animations:'disabled'});
    await group.getByRole('button',{name:'Annuler'}).click();await group.waitFor({state:'detached'});
    assert.equal(posts.length,0);mark('cancel_'+width);
  }
  // A context transition invalidates the confirmation without any submission.
  await print.click();await group.waitFor();
  await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
  await group.waitFor({state:'detached'});assert.equal(posts.length,0);
  await panel.getByRole('alert').waitFor();mark('offline_cancels');
  for(const [i,kind] of ['libre','certificat','ordonnance','devis','honoraires'].entries()){
    await select.selectOption(kind);await load.click();await print.waitFor();await print.click();await group.waitFor();
    assert((await group.innerText()).includes(f.hashes[kind]));
    assert.equal(posts.length,i);
    const response=page.waitForResponse(r=>r.url().endsWith('/virtual-print')&&r.request().method()==='POST');
    await confirm.focus();await page.keyboard.press('Enter');
    const accepted=await response;
    assert.equal(accepted.status(),202);
    assert.deepEqual(accepted.request().postDataJSON(),{confirm:true,revision:1,size:accepted.request().postDataJSON().size,sha256:f.hashes[kind]});
    assert(accepted.request().url().endsWith('/'+f.receipts[kind]+'/virtual-print'));
    await panel.getByRole('status').filter({hasText:'Sortie non attestée'}).waitFor();
    assert.equal(posts.length,i+1);assert(await print.isDisabled());
    mark('exact_confirm_'+kind);
    if(kind==='libre')await page.screenshot({path:path.join(evidence,engine+'-print-accepted.png'),animations:'disabled'});
  }
  await d.context.close();
  const p=await start('pocket');
  await p.panel.getByRole('button',{name:'Charger les versions archivées'}).click();
  await p.panel.getByRole('button',{name:'Vérifier et télécharger'}).waitFor();
  assert.equal(await p.panel.getByRole('button',{name:'Imprimer en virtuel (LAB)',exact:true}).count(),0);
  assert.equal(p.posts.length,0);mark('pocket_no_print');await p.context.close();
  assert.equal(rows.length,9);
  fs.writeFileSync(path.join(evidence,engine+'-print-results.json'),JSON.stringify({engine,checks:rows}));
  console.log('J5C2B_BROWSER_9_OF_9_PASS');
}finally{await browser.close();}
