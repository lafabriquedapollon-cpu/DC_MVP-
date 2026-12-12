import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync} from 'node:fs';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';
const {chromium}=createRequire(process.env.DC_BROWSER_TOOLS+'/package.json')('playwright-core');
const out=process.env.DC_EVIDENCE;
mkdirSync(out,{recursive:true});
const base='http://127.0.0.1:5198/';
const server=spawn(process.execPath,['node_modules/vite/bin/vite.js','--config','tests/lot07/visual.config.ts','--host','127.0.0.1','--port','5198','--strictPort'],{stdio:'inherit'});
const rows=[];let browser;
try{
 for(let i=0;i<80;i++){try{if((await fetch(base+'visual.html')).ok)break;}catch{}await new Promise(r=>setTimeout(r,250));}
 browser=await chromium.launch({executablePath:process.env.DC_CHROME,headless:true,args:['--no-sandbox']});
 const ctx=await browser.newContext({viewport:{width:1920,height:1000},reducedMotion:'reduce',serviceWorkers:'block'});
 const blocked=[];await ctx.route('**/*',r=>r.request().url().startsWith(base)?r.continue():(blocked.push(new URL(r.request().url()).hostname),r.abort()));
 const page=await ctx.newPage();
 for(const theme of ['elite','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
  for(const mode of ['before','after']){
   await page.goto(base+'visual.html?theme='+theme+(mode==='before'?'&before=1':''));
   await page.getByTestId('synthetic-identity').waitFor();
   await page.locator('[data-v15-071-viewslot]').first().waitFor();
   await page.evaluate(()=>document.fonts.ready.then(()=>undefined));
   const metrics=await page.evaluate(()=>{
    const get=id=>{const e=document.querySelector('[data-testid="'+id+'"]'),s=getComputedStyle(e),r=e.getBoundingClientRect();return {color:s.color,bg:s.backgroundColor,height:r.height,clipped:e.scrollWidth>e.clientWidth+1};};
    return {identity:get('synthetic-identity'),alert:get('synthetic-alert'),command:get('synthetic-command'),bodyWidth:document.documentElement.scrollWidth,viewport:innerWidth,theme:document.body.dataset.theme,card:getComputedStyle(document.body).getPropertyValue('--card-bg').trim()};
   });
   assert.ok(metrics.card,'product CSS token must exist');
   rows.push({theme,mode,...metrics});
   await page.screenshot({path:out+'/j4-'+theme+'-'+mode+'.png',animations:'disabled'});
  }
 }
 // Reduced viewport is a reflow proxy, explicitly NOT native browser zoom.
 await page.setViewportSize({width:960,height:500});
 await page.goto(base+'visual.html?theme=elite');
 await page.getByTestId('r3-three-denied').waitFor();
 const reflow=await page.evaluate(()=>({viewport:innerWidth,scrollWidth:document.documentElement.scrollWidth,identityVisible:!!document.querySelector('[data-testid="synthetic-identity"]')?.getBoundingClientRect().height}));
 rows.push({method:'half-width reflow proxy; native zoom NOT tested',...reflow});
 await page.screenshot({path:out+'/j4-reflow-proxy.png'});
 assert.deepEqual(blocked,[],'remote request forbidden');
 console.log('J4_BASELINE rows='+rows.length+' blocked_hosts='+JSON.stringify([...new Set(blocked)]));
 await ctx.close();
}finally{if(browser)await browser.close();server.kill();writeFileSync(out+'/j4-baseline.json',JSON.stringify({head:process.env.GITHUB_SHA,rows},null,2));}
