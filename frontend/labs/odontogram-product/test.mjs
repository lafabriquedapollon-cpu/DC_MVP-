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
 browser=await chromium.launch({headless:false,executablePath:process.env.DC_CHROME,args:['--no-sandbox','--disable-background-networking']});
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 page.on('pageerror',e=>errors.push(String(e)));
 await page.route('**/*',route=>{if(new URL(route.request().url()).origin===url)return route.continue();external.push(route.request().url());return route.abort()});
 await page.goto(url);
 check('actual React 19',/^19\./.test(await page.locator('main').getAttribute('data-react')));
 const fdis={adult:[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28,48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38],child:[55,54,53,52,51,61,62,63,64,65,85,84,83,82,81,71,72,73,74,75]};
 for(const kind of ['adult','child']){
  const expected=fdis[kind],fixture=JSON.parse(fs.readFileSync(path.join(root,'../odontogram-j6/fixtures/anatomical',kind+'.json')));
  await page.locator('[data-fdi]').first().waitFor();
  check(kind+' FDI exact',JSON.stringify(await page.locator('[data-fdi]').evaluateAll(z=>z.map(p=>Number(p.dataset.fdi))))===JSON.stringify(expected));
  for(const fdi of expected){
   const p=page.locator('[data-fdi="'+fdi+'"]'),center=fixture.zones.find(z=>z.fdi===fdi).center;
   const point=await p.evaluate((el,c)=>{const svg=el.ownerSVGElement,q=svg.createSVGPoint();q.x=c[0];q.y=c[1];const x=q.matrixTransform(svg.getScreenCTM());return{x:x.x,y:x.y}},center);
   const before=Number(await page.getByTestId('calls').textContent());
   await page.mouse.click(point.x,point.y);
   check(kind+' click '+fdi,await p.getAttribute('aria-pressed')==='true'&&Number(await page.getByTestId('calls').textContent())===before+1);
   await p.focus();await page.keyboard.press('Space');
   check(kind+' keyboard '+fdi,await p.getAttribute('aria-pressed')==='false'&&Number(await page.getByTestId('calls').textContent())===before+2);
  }
  const archLength=expected.length/2;
  for(const row of [expected.slice(0,archLength),expected.slice(archLength)])for(let i=1;i<row.length;i++){
   const a=fixture.zones.find(z=>z.fdi===row[i-1]).center,b=fixture.zones.find(z=>z.fdi===row[i]).center;
   const pt=await page.locator('.dc-premium-anatomy-chart').evaluate((el,c)=>{const p=new DOMPoint(...c).matrixTransform(el.getScreenCTM());return [p.x,p.y]},[(a[0]+b[0])/2,(a[1]+b[1])/2]);
   const before=await page.getByTestId('calls').textContent();
   await page.mouse.click(...pt);
   check(kind+' neutral '+row[i-1]+' '+row[i],await page.getByTestId('calls').textContent()===before&&await page.locator('[data-fdi][aria-pressed=true]').count()===0);
  }
  const first=page.locator('[data-fdi]').first();
  await first.focus();await page.keyboard.press('Enter');
  check(kind+' immediate summary',(await page.locator('[data-odontogram-summary]').textContent()).includes(String(expected[0])));
  const summary=await page.locator('[data-odontogram-summary]').boundingBox(),chart=await page.locator('.dc-premium-anatomy-chart').boundingBox();
  check(kind+' summary before chart',summary.y+summary.height<=chart.y+1);
  for(const theme of ['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
   await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
   const v=await first.evaluate(e=>({stroke:getComputedStyle(e).stroke,primary:getComputedStyle(e).getPropertyValue('--primary').trim()}));
   const resolved=await page.evaluate(c=>{let e=document.createElement('span');e.style.color=c;document.body.append(e);let r=getComputedStyle(e).color;e.remove();return r},v.primary);
   check(kind+' token '+theme,v.stroke===resolved);
  }
  for(const w of [390,430,768,1280,1440]){
   await page.setViewportSize({width:w,height:900});
   check(kind+' reflow '+w,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   const bounds=await page.locator('.dc-premium-anatomy-chart').evaluate(svg=>{
    const box=svg.getBBox(),view=svg.viewBox.baseVal,rect=svg.getBoundingClientRect(),anatomy=svg.querySelector('path').getBoundingClientRect();
    return {inside:box.x>=view.x+5&&box.y>=view.y+5&&box.x+box.width<=view.x+view.width-5&&box.y+box.height<=view.y+view.height-5,coverage:anatomy.width/rect.width,ratio:rect.height/rect.width};
   });
   check(kind+' no clipping '+w,bounds.inside);
   check(kind+' useful anatomical width '+w,bounds.coverage>=.90);
   check(kind+' compact aspect '+w,bounds.ratio<=.445);
  }
  for(const width of [1440,390]){
   await page.setViewportSize({width,height:900});
   for(const theme of ['default','dark']){
    await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
    await page.screenshot({path:path.join(evidence,kind+'-'+theme+'-'+width+'.png'),fullPage:true,animations:'disabled'});
   }
  }
  await page.setViewportSize({width:1440,height:900});
  await page.bringToFront();
  const zoomBase=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
  try{
   execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);
   for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus']);
   await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,zoomBase,{timeout:8000});
   await first.focus();
   check(kind+' native browser zoom 200 focus',await first.evaluate(e=>document.activeElement===e&&document.documentElement.scrollWidth<=innerWidth+1));
   await page.screenshot({path:path.join(evidence,kind+'-zoom200.png'),fullPage:true});
  }finally{execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,zoomBase,{timeout:8000})}
  await page.getByRole('button',{name:'Lecture seule'}).click();
  check(kind+' readonly roles',await page.locator('polygon[role=button]').count()===0);
  const before=await page.getByTestId('calls').textContent();
  await first.dispatchEvent('click');
  check(kind+' readonly callback unchanged',await page.getByTestId('calls').textContent()===before);
  await page.getByRole('button',{name:'Lecture seule'}).click();
  await page.getByRole('button',{name:'Numéros'}).click();
  check(kind+' numbers hidden',await page.locator('.dc-premium-anatomy-fdi').count()===0);
  await page.getByRole('button',{name:'Numéros'}).click();
  if(kind==='adult')await page.getByRole('button',{name:'Dentition'}).click();
 }
 // Product renderer only: owner-approved explicit role preview. No persistence.
 await page.getByRole('button',{name:'Dentition',exact:true}).click();
 await page.getByRole('button',{name:'Aperçu bridge',exact:true}).click();
 const tooth=n=>page.locator('[data-fdi="'+n+'"]');
 const keyTooth=async n=>{await tooth(n).focus();await page.keyboard.press('Space')};
 check('normal selection has no inferred bridge roles',await page.locator('[data-bridge-role]').count()===0);
 await keyTooth(14);await keyTooth(16);
 check('gap does not create connector',await page.locator('[data-bridge-link]').count()===0);
 await page.getByRole('button',{name:'Intermédiaire',exact:true}).click();await keyTooth(15);
 check('explicit roles 14 15 16',await tooth(14).getAttribute('data-bridge-role')==='pillar'&&await tooth(15).getAttribute('data-bridge-role')==='pontic'&&await tooth(16).getAttribute('data-bridge-role')==='pillar');
 check('two adjacent connectors only',await page.locator('[data-bridge-link]').count()===2);
 check('role text not color only',(await page.locator('[data-odontogram-summary]').textContent()).includes('15 · Intermédiaire')&&(await tooth(14).getAttribute('aria-label')).includes('Pilier'));
 for(const theme of ['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
   await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
   const style=await page.evaluate(()=>{
     const p=document.querySelector('[data-fdi="14"]'),q=document.querySelector('[data-fdi="15"]'),l=document.querySelector('[data-bridge-link]');
     const a=getComputedStyle(p),b=getComputedStyle(q),c=getComputedStyle(l);
     const probe=document.createElementNS('http://www.w3.org/2000/svg','polygon');p.parentElement.append(probe);
     const color=percent=>{probe.style.fill='color-mix(in srgb,var(--primary) '+percent+'%,transparent)';return getComputedStyle(probe).fill};
     const exact=a.fill===color(25)&&b.fill===color(12);probe.remove();
     return {exact,distinct:a.strokeDasharray==='none'&&b.strokeDasharray!=='none',linked:a.stroke===b.stroke&&a.stroke===c.stroke};
   });
   check('explicit bridge token and distinction '+theme,style.exact&&style.distinct&&style.linked);
 }
 for(const width of [1440,390]){await page.setViewportSize({width,height:900});for(const theme of ['default','dark']){await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);check('bridge reflow '+width+' '+theme,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(evidence,'bridge-'+theme+'-'+width+'.png'),fullPage:true,animations:'disabled'});}}
 await keyTooth(15);check('remove intermediary removes both connectors',await page.locator('[data-bridge-link]').count()===0&&await tooth(15).getAttribute('data-bridge-role')===null);
 await keyTooth(15);check('reapply explicit intermediary restores connectors',await page.locator('[data-bridge-link]').count()===2);
 await page.getByRole('button',{name:'Effacer aperçu',exact:true}).click();
 await page.getByRole('button',{name:'Pilier',exact:true}).click();await keyTooth(28);await keyTooth(48);
 check('arch boundary never connected',await page.locator('[data-bridge-link]').count()===0);
 await page.getByRole('button',{name:'Fixture invalide',exact:true}).click();
 check('unknown FDI refuses full preview',await page.getByRole('alert').isVisible()&&await page.locator('[data-bridge-role]').count()===0&&await page.locator('[data-bridge-link]').count()===0);
 await page.getByRole('button',{name:'Dentition',exact:true}).click();
 check('dentition change clears roles',await page.locator('[data-bridge-role]').count()===0);
 check('tampered reference refused',await page.evaluate(()=>window.checkTamper()));
 check('no page errors',errors.length===0);
 check('no external requests',external.length===0);
 check('no storage writes',await page.evaluate(()=>localStorage.length===0&&sessionStorage.length===0));
}finally{
 fs.writeFileSync(path.join(evidence,'results.json'),JSON.stringify({results,errors,external},null,2));
 if(browser)await browser.close();await new Promise(r=>server.close(r));
}
