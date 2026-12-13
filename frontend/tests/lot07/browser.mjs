import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync} from 'node:fs';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';
const require=createRequire(process.env.DC_BROWSER_TOOLS+'/package.json');
const {chromium}=require('playwright-core');
const out=process.env.DC_EVIDENCE;
mkdirSync(out,{recursive:true});
const server=spawn(process.execPath,['node_modules/vite/bin/vite.js','--config','tests/lot07/browser.config.ts','--host','127.0.0.1','--port','5197','--strictPort'],{stdio:'inherit'});
const base='http://127.0.0.1:5197/';
let browser;
const results=[];
const check=(name,condition)=>{assert.ok(condition,name);results.push(name);console.log('PASS '+name);};
try {
 for(let i=0;i<80;i++){try{if((await fetch(base)).ok)break;}catch{}await new Promise(r=>setTimeout(r,250));}
 browser=await chromium.launch({executablePath:process.env.DC_CHROME,headless:true,args:['--no-sandbox']});
 for(const width of [1524,1920]){
  const context=await browser.newContext({viewport:{width,height:1000},serviceWorkers:'block'});
  const external=[];
  await context.route('**/*',route=>{if(route.request().url().startsWith(base))return route.continue();external.push(route.request().url());return route.abort();});
  const page=await context.newPage();
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base+'?before');await page.locator('[data-v15-071-viewslot]').first().waitFor();
  check('baseline three slots '+width,await page.locator('[data-v15-071-viewslot]').count()===3);
  await page.screenshot({path:out+'/before-'+width+'.png'});
  await page.goto(base);await page.getByTestId('r3-three-workspace').waitFor();
  await page.screenshot({path:out+'/after-'+width+'.png'});
  const panes=()=>page.locator('[data-testid^="r3-three-pane-"]').evaluateAll(els=>els.map(e=>Math.round(e.getBoundingClientRect().width)));
  const start=await panes();
  check('three widths sum '+width,start.length===3&&start.reduce((a,b)=>a+b,0)===width-24);
  const s0=page.getByTestId('r3-three-separator-0'),s1=page.getByTestId('r3-three-separator-1');
  await s0.focus();await page.keyboard.press('ArrowRight');let w=await panes();
  check('keyboard first adjacent '+width,w[0]===start[0]+12&&w[1]===start[1]-12&&w[2]===start[2]);
  await s1.focus();await page.keyboard.press('ArrowRight');let w2=await panes();
  check('keyboard second adjacent '+width,w2[0]===w[0]&&w2[1]===w[1]+12&&w2[2]===w[2]-12);
  const box=await s0.boundingBox();await page.mouse.move(box.x+6,box.y+100);await page.mouse.down();await page.mouse.move(box.x+30,box.y+100);await page.mouse.up();
  let w3=await panes();check('pointer movement '+width,w3[0]>w2[0]&&w3[2]===w2[2]);
  await s0.focus();await page.keyboard.press('Home');check('minimum clamp '+width,(await panes())[0]===440);
  await page.setViewportSize({width:width+100,height:1000});
  // Grid CSS width updates before React commits its recalculated tracks.
  // Wait for the actual pane widths to settle before inducing a separate blur.
  await page.waitForFunction(w=>Array.from(document.querySelectorAll('[data-testid^="r3-three-pane-"]')).reduce((sum,el)=>sum+Math.round(el.getBoundingClientRect().width),0)===w-24,width+100);
  check('resize focus retained '+width,await s0.evaluate(el=>el===document.activeElement));
  await s1.focus();
  check('focus actually lost '+width,await s1.evaluate(el=>{
    if(document.activeElement!==el)return false;
    el.blur();
    return document.activeElement===document.body;
  }));
  // Remain blurred until the next intentional resize, not a late prior commit.
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  check('focus stays lost before next resize '+width,await page.evaluate(()=>document.activeElement===document.body));
  await page.setViewportSize({width:width+120,height:1000});
  await page.waitForFunction(w=>Array.from(document.querySelectorAll('[data-testid^="r3-three-pane-"]')).reduce((sum,el)=>sum+Math.round(el.getBoundingClientRect().width),0)===w-24,width+120);
  check('forced focus restoration same scope '+width,await s1.evaluate(el=>el===document.activeElement));
  const externalControl=page.getByRole('button',{name:'Changer patient synthétique'});
  await externalControl.focus();
  await page.setViewportSize({width:width+140,height:1000});
  await page.waitForFunction(w=>Array.from(document.querySelectorAll('[data-testid^="r3-three-pane-"]')).reduce((sum,el)=>sum+Math.round(el.getBoundingClientRect().width),0)===w-24,width+140);
  check('external focus not stolen '+width,await externalControl.evaluate(el=>el===document.activeElement));
  for(const label of ['Changer tenant','Changer compte','Changer poste']){
   await s0.focus();
   const old=await s0.elementHandle();
   await page.getByRole('button',{name:label,exact:true}).evaluate(el=>el.click());
   await page.waitForFunction(el=>!el.isConnected,old);
   check(label+' old node detached '+width,await old.evaluate(el=>!el.isConnected));
   check(label+' focus not transferred '+width,!(await s0.evaluate(el=>el===document.activeElement)));
   await old.dispose();
  }
  await s0.focus();
  await externalControl.evaluate(el=>el.click());
  await page.getByText('SYNTHETIC 2').first().waitFor();
  check('old patient removed '+width,await page.getByText('SYNTHETIC 1',{exact:true}).count()===0);
  check('no old separator focus '+width,!(await s0.evaluate(el=>el===document.activeElement)));
  await page.setViewportSize({width:1279,height:1000});await page.getByTestId('r3-three-denied').waitFor();
  check('narrow denies all slots '+width,await page.locator('[data-v15-071-viewslot]').count()===0);
  await page.setViewportSize({width,height:1000});await page.getByTestId('r3-three-workspace').waitFor();
  await page.getByRole('button',{name:'Révoquer contexte'}).click();await page.getByTestId('r3-three-denied').waitFor();
  check('revocation removes all slots '+width,await page.locator('[data-v15-071-viewslot]').count()===0);
  check('no external requests/errors '+width,!external.length&&!errors.length);
  await context.close();
 }
} finally {if(browser)await browser.close();server.kill();writeFileSync(out+'/results.json',JSON.stringify({head:process.env.GITHUB_SHA,passed:results},null,2));}
