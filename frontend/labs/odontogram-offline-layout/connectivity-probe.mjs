import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'))('playwright-core');
const baseline=process.argv.includes('--baseline-only');
const report={mode:baseline?'loopback-only':'isolated-veth',observations:[],assertions:[],external:0};
let hits=0,browser;
const server=http.createServer((req,res)=>{
 res.setHeader('Cache-Control','no-store');
 if(req.url==='/'){res.setHeader('Content-Type','text/html');res.end('<!doctype html><title>Connectivity probe</title>');return;}
 if(/^\/probe\?(initial|offline|restored)$/.test(req.url)){hits++;res.end(req.url);return;}
 res.writeHead(404);res.end();
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const url='http://127.0.0.1:'+server.address().port;
const check=(label,ok)=>{report.assertions.push({label,pass:!!ok});assert.ok(ok,label);console.log('PROBE PASS '+label)};
try{
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,args:['--disable-background-networking']});
 report.browser=browser.version();
 const context=await browser.newContext({serviceWorkers:'block'});
 const page=await context.newPage();
 await page.route('**/*',r=>{if(new URL(r.request().url()).origin===url)return r.continue();report.external++;return r.abort()});
 await page.goto(url);
 await page.evaluate(()=>{window.events=[];for(const kind of ['online','offline'])window.addEventListener(kind,()=>window.events.push({kind,online:navigator.onLine}));});
 const observe=async label=>{const v=await page.evaluate(()=>({online:navigator.onLine,events:window.events.slice()}));report.observations.push({label,...v,hits});console.log('PROBE '+label+' '+JSON.stringify(v));return v;};
 const request=async label=>page.evaluate(async name=>{try{const r=await fetch('/probe?'+name,{cache:'no-store',signal:AbortSignal.timeout(5000)});return {ok:r.ok,body:await r.text()};}catch(e){return {ok:false,error:e.name};}},label);
 const initial=await observe('initial');
 const response=await request('initial');
 check('loopback HTTP initial',response.ok&&response.body==='/probe?initial'&&hits===1);
 if(!baseline){
  check('native initial navigator online',initial.online===true);
  await context.setOffline(true);
  await page.waitForFunction(()=>navigator.onLine===false&&window.events.at(-1)?.kind==='offline',null,{timeout:10000});
  const offline=await observe('offline');
  check('offline event with offline state',offline.events.at(-1)?.online===false);
  const blocked=await request('offline');
  check('offline request rejected without reaching server',!blocked.ok&&hits===1);
  await context.setOffline(false);
  await page.waitForFunction(()=>navigator.onLine===true&&window.events.at(-1)?.kind==='online',null,{timeout:10000});
  const restored=await observe('restored');
  check('online event with online state',restored.events.at(-1)?.online===true);
  const reply=await request('restored');
  check('loopback HTTP restored',reply.ok&&reply.body==='/probe?restored'&&hits===2);
  check('exact transition order',restored.events.map(e=>e.kind).join(',')==='offline,online');
 }
 check('no external requests',report.external===0);
}catch(e){report.failure={name:e.name,message:e.message};throw e;}
finally{
 fs.writeFileSync(path.join(process.env.DC_EVIDENCE,baseline?'probe-loopback.json':'probe-isolated-veth.json'),JSON.stringify(report,null,2));
 await browser?.close();await new Promise(r=>server.close(r));
}
