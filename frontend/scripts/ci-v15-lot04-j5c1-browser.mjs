import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
const {chromium,webkit}=req('playwright-core');
const fixture=JSON.parse(fs.readFileSync(path.join(process.env.DC_LAB_ROOT,'j5c1-browser.json'),'utf8'));
const evidence=process.env.DC_EVIDENCE;
const engine=process.env.DC_BROWSER;
const browser=await (engine==='webkit'?webkit:chromium).launch({headless:true,...(engine==='chromium'?{executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync']}:{})});
const rows=[];
function mark(label){rows.push(label);console.log('J5C1_BROWSER_CASE '+label);}
try{
  for(const audience of ['desktop','pocket']){
    const context=await browser.newContext({acceptDownloads:true,serviceWorkers:'block',viewport:{width:390,height:844}});
    if(audience==='desktop')await context.addCookies([{name:fixture.cookieName,value:fixture.station,url:fixture.apiBase}]);
    await context.addInitScript(f=>{window.__DC_J5C1_FIXTURE=f;},{patient:fixture.patient,audience,desktopToken:audience==='desktop'?fixture.desktopToken:'',mobile:audience==='pocket'?fixture.mobile:null});
    await context.route('http*://**/*',r=>{
      const u=new URL(r.request().url());
      if(u.hostname!=='127.0.0.1'||![fixture.apiBase,'http://127.0.0.1:5173'].includes(u.origin))return r.abort();
      return r.continue();
    });
    const page=await context.newPage();
    await page.goto('http://127.0.0.1:5173/scripts/j5c1-browser-fixture.html');
    const panel=page.locator('[data-delivery-lab="'+audience+'"]');
    await panel.waitFor();
    const types=page.getByLabel('Type documentaire');
    const load=panel.getByRole('button',{name:'Charger les versions archivées'});
    for(const width of [390,430,768,1280]){
      await page.setViewportSize({width,height:900});
      await types.selectOption('libre');
      // Recreate the unloaded state without retaining prior document references.
      await types.selectOption('certificat');await types.selectOption('libre');
      await load.waitFor();
      assert.equal(await panel.getByRole('button',{name:'Vérifier et télécharger'}).count(),0);
      await page.screenshot({path:path.join(evidence,engine+'-'+audience+'-before-'+width+'.png'),animations:'disabled'});
      await load.focus();
      await page.keyboard.press('Enter');
      const downloadButton=panel.getByRole('button',{name:'Vérifier et télécharger'});
      await downloadButton.waitFor();
      assert.equal(await downloadButton.count(),1);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await page.screenshot({path:path.join(evidence,engine+'-'+audience+'-after-'+width+'.png'),animations:'disabled'});
      const pending=page.waitForEvent('download');
      await downloadButton.click();
      const download=await pending;
      const data=fs.readFileSync(await download.path());
      assert.equal(crypto.createHash('sha256').update(data).digest('hex'),fixture.hashes.libre);
      await panel.getByRole('status').getByText('PDF exact vérifié.',{exact:false}).waitFor();
      mark(audience+'_'+width+'_exact');
    }
    for(const kind of ['certificat','ordonnance','devis','honoraires']){
      await types.selectOption(kind);
      await load.click();
      const button=panel.getByRole('button',{name:'Vérifier et télécharger'});
      await button.waitFor();
      const pending=page.waitForEvent('download');
      await button.click();
      const file=await pending;
      assert.equal(crypto.createHash('sha256').update(fs.readFileSync(await file.path())).digest('hex'),fixture.hashes[kind]);
      mark(audience+'_'+kind+'_exact');
    }
    await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
    assert.equal(await panel.getByRole('button',{name:'Vérifier et télécharger'}).count(),0);
    await panel.getByRole('alert').waitFor();
    mark(audience+'_invalidation');
    await context.close();
  }
  assert.equal(rows.length,18);
  fs.writeFileSync(path.join(evidence,engine+'-results.json'),JSON.stringify({engine,checks:rows,scope:'component FUE-I real loopback authenticated API, not full shell'}));
  console.log('J5C1_BROWSER_18_OF_18_PASS');
}finally{await browser.close();}
