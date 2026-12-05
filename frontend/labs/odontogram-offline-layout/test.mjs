import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('.',import.meta.url)),dist=path.join(root,'dist');
const {chromium}=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'))('playwright-core');
const evidence=process.env.DC_EVIDENCE;
const server=http.createServer((req,res)=>{
 const p=path.resolve(dist,'.'+new URL(req.url,'http://127.0.0.1').pathname);
 const target=p===dist?path.join(dist,'index.html'):p;
 if(!target.startsWith(dist+path.sep)||!fs.existsSync(target)||!fs.statSync(target).isFile()){res.writeHead(404);res.end();return}
 const mime={'.html':'text/html','.js':'text/javascript','.css':'text/css'}[path.extname(target)]||'application/octet-stream';
 res.writeHead(200,{'Content-Type':mime,'Cache-Control':'no-store'});res.end(fs.readFileSync(target));
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const url='http://127.0.0.1:'+server.address().port;
let browser;const results=[],errors=[],external=[];
const check=(label,condition)=>{assert.ok(condition,label);results.push({label,pass:true});console.log('PASS '+label)};
try{
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking']});
 const context=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 const page=await context.newPage();
 page.on('pageerror',()=>errors.push('pageerror'));
 await page.route('**/*',route=>{if(new URL(route.request().url()).origin===url)return route.continue();external.push('external');return route.abort()});
 await page.goto(url);await page.locator('[data-fdi]').first().waitFor();
 // Native initial connectivity qualified by the independent probe.
 await page.evaluate(()=>{window.__networkEvents=[];for(const kind of ['online','offline'])window.addEventListener(kind,()=>window.__networkEvents.push({kind,online:navigator.onLine}));});
 await page.waitForFunction(()=>navigator.onLine===true,null,{timeout:10000});
 const connectivity=async offline=>{
  await context.setOffline(offline);
  await page.waitForFunction(expected=>navigator.onLine===expected&&window.__networkEvents.at(-1)?.kind===(expected?'online':'offline'),!offline,{timeout:10000});
 };
 await connectivity(true);
 check('browser reports emulated offline',await page.evaluate(()=>navigator.onLine===false&&window.__networkEvents.some(e=>e.kind==='offline'&&!e.online)));
 const notice=page.locator('[data-offline-queue-document-slot] [data-offline-queue-viewer]');
 await notice.waitFor();
 check('single inline offline notice',await page.locator('[data-offline-queue-viewer]').count()===1&&await notice.getAttribute('data-offline-queue-inline')==='true');
 for(const w of [1440,768,390]){
  await page.setViewportSize({width:w,height:900});
  for(const expanded of [false,true]){
   if(expanded)await page.getByRole('button',{name:'Afficher le statut hors-ligne'}).click();
   const a=await notice.boundingBox(),b=await page.locator('[data-premium-odontogram]').boundingBox();
   check('no overlap '+w+' '+expanded,a&&b&&a.y+a.height<=b.y+1);
   check('notice remains visible '+w+' '+expanded,a.x>=0&&a.x+a.width<=w+1);
   await page.screenshot({path:path.join(evidence,'inline-'+w+'-'+expanded+'.png'),animations:'disabled'});
   if(expanded)await page.getByRole('button',{name:'Réduire le bandeau hors-ligne'}).click();
  }
  const tooth=page.getByRole('button',{name:'Dent 16',exact:true});
  await tooth.focus();await page.keyboard.press('Enter');
  check('tooth selection remains accessible '+w,await tooth.getAttribute('aria-pressed')==='true');
  await page.keyboard.press('Space');
  check('tooth selection reversible '+w,await tooth.getAttribute('aria-pressed')==='false');
 }
 await page.getByRole('link',{name:'Autre espace'}).click();
 await page.locator('[data-offline-queue-viewer]').waitFor();
 check('other route retains one floating notice',await page.locator('[data-offline-queue-viewer]').count()===1&&await page.locator('[data-offline-queue-viewer]').getAttribute('data-offline-queue-inline')===null);
 await page.getByRole('link',{name:'Connexion'}).click();
 await page.locator('[data-public-connectivity]').waitFor();
 check('public route retains advisory only',await page.locator('[data-offline-queue-viewer]').count()===0);
 await page.getByRole('link',{name:'Document'}).click();
 await notice.waitFor();check('document return restores inline notice',await page.locator('[data-offline-queue-viewer]').count()===1);
 await connectivity(false);
 check('browser reports emulated online',await page.evaluate(()=>navigator.onLine===true));
 await page.waitForFunction(()=>window.__networkEvents.some(e=>e.kind==='online'&&e.online));
 check('browser online event delivered',await page.evaluate(()=>window.__networkEvents.at(-1)?.kind==='online'));
 await notice.waitFor({state:'detached'});check('online empty queue hides notice',await page.locator('[data-offline-queue-viewer]').count()===0);
 await page.screenshot({path:path.join(evidence,'online-restored.png'),animations:'disabled'});
 check('no external requests or browser errors',external.length===0&&errors.length===0);
} finally {
 fs.writeFileSync(path.join(evidence,'results.json'),JSON.stringify({results,errors,external},null,2));
 await browser?.close();await new Promise(r=>server.close(r));
}
