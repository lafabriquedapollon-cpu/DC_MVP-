import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
const root=fileURLToPath(new URL('.',import.meta.url)),dist=path.join(root,'dist'),evidence=process.env.DC_EVIDENCE;
assert(process.env.GITHUB_ACTIONS==='true'&&evidence);
const {chromium}=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'))('playwright-core');
const originalManifest=JSON.parse(fs.readFileSync(path.join(dist,'manifest.json'),'utf8'));
const bad=JSON.parse(fs.readFileSync(path.join(dist,'adult.json'),'utf8'));bad.zones[1].points=bad.zones[0].points;bad.zones[1].center=bad.zones[0].center;
const invalid=Buffer.from(JSON.stringify(bad));
const invalidManifest=Buffer.from(JSON.stringify({...originalManifest,hashes:{...originalManifest.hashes,adult:createHash('sha256').update(invalid).digest('hex')}}));
let scenario='normal';const requests=[];
const server=http.createServer((req,res)=>{
 const pathname=new URL(req.url,'http://127.0.0.1:5187').pathname;
 if(req.method!=='GET'||!/^\/(?:index\.html|manifest\.json|adult\.json|child\.json|assets\/[A-Za-z0-9_.-]+|)$/.test(pathname)){res.writeHead(404).end();return}
 requests.push(pathname);
 const name=pathname==='/'?'index.html':pathname.slice(1);
 if(scenario==='missing'&&name==='adult.json'){res.writeHead(404).end();return}
 let bytes;try{bytes=fs.readFileSync(path.join(dist,name))}catch{res.writeHead(404).end();return}
 if(scenario==='corrupt'&&name==='adult.json')bytes=Buffer.concat([bytes,Buffer.from(' ')]);
 if(scenario==='invalid'&&name==='adult.json')bytes=invalid;
 if(scenario==='invalid'&&name==='manifest.json')bytes=invalidManifest;
 const type=name.endsWith('.json')?'application/json':name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html';
 res.writeHead(200,{'content-type':type,'cache-control':'no-store','x-content-type-options':'nosniff'});res.end(bytes);
});
const cases=[];function check(label,ok){cases.push({label,pass:!!ok});console.log('ODONTO_CASE '+JSON.stringify(cases.at(-1)));assert(ok,label)}
const rows={adult:[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]],child:[[55,54,53,52,51,61,62,63,64,65],[85,84,83,82,81,71,72,73,74,75]]};
let browser;
try{
 await new Promise(r=>server.listen(5187,'127.0.0.1',r));
 browser=await chromium.launch({headless:false,executablePath:process.env.DC_CHROME,args:['--disable-background-networking','--disable-sync','--disable-quic','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],proxy:{server:'http://127.0.0.1:1',bypass:'127.0.0.1,localhost'}});
 const context=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});let external=0;
 await context.route('**/*',r=>{if(new URL(r.request().url()).origin==='http://127.0.0.1:5187')return r.continue();external++;return r.abort()});
 const page=await context.newPage();await page.goto('http://127.0.0.1:5187/');await page.locator('[data-fdi]').first().waitFor();
 check('actual React 19',/^19\./.test(await page.locator('main').getAttribute('data-react')));
 for(const kind of ['adult','child']){
  if(kind==='child')await page.getByRole('button',{name:'Enfant · 20 dents'}).click();
  await page.waitForFunction(n=>document.querySelectorAll('[data-fdi]').length===n,rows[kind].flat().length);
  const source=JSON.parse(fs.readFileSync(path.join(dist,kind+'.json'),'utf8'));
  for(const z of source.zones){
   const target=page.locator('[data-fdi="'+z.fdi+'"]');
   await target.scrollIntoViewIfNeeded();
   const p=await target.evaluate((el,c)=>{const q=new DOMPoint(...c).matrixTransform(el.getScreenCTM());return [q.x,q.y]},z.center);
   await page.mouse.click(...p);
   check(kind+' mouse '+z.fdi,await target.getAttribute('aria-pressed')==='true'&&(await page.locator('[data-result]').textContent()).includes('Dent '+z.fdi));
   for(const code of ['M','D','O','V','P']){
    const b=page.getByRole('button',{name:new RegExp('^'+code+' ·')});await b.click();
    check(kind+' face '+z.fdi+' '+code,await b.getAttribute('aria-pressed')==='true'&&(await page.locator('[data-result]').textContent()).includes('Dent '+z.fdi+' · Face '+code));
   }
   await page.getByRole('button',{name:'Effacer',exact:true}).click();await target.focus();await page.keyboard.press('Enter');
   check(kind+' keyboard '+z.fdi,await target.getAttribute('aria-pressed')==='true');
  }
  for(const row of rows[kind])for(let i=1;i<row.length;i++){
   const a=source.zones.find(z=>z.fdi===row[i-1]).center,b=source.zones.find(z=>z.fdi===row[i]).center;
   await page.getByRole('button',{name:'Effacer',exact:true}).click();
   const p=await page.locator('.chart').evaluate((el,c)=>{const q=new DOMPoint(...c).matrixTransform(el.getScreenCTM());return [q.x,q.y]},[(a[0]+b[0])/2,(a[1]+b[1])/2]);
   await page.mouse.click(...p);check(kind+' neutral '+row[i-1]+' '+row[i],await page.locator('[data-fdi][aria-pressed=true]').count()===0);
  }
  await page.getByRole('button',{name:'Effacer',exact:true}).click();
  await page.screenshot({path:path.join(evidence,kind+'-anatomy.png'),animations:'disabled'});
 }
 await page.getByRole('button',{name:'Adulte · 32 dents'}).click();await page.locator('[data-fdi="14"]').waitFor();await page.getByRole('button',{name:'Sélection bridge'}).click();
 const adultModel=JSON.parse(fs.readFileSync(path.join(dist,'adult.json'),'utf8'));
 async function clickCrown(id){
  const target=page.locator('[data-fdi="'+id+'"]'),center=adultModel.zones.find(z=>z.fdi===id).center;
  await target.scrollIntoViewIfNeeded();
  const point=await target.evaluate((el,c)=>{const q=new DOMPoint(...c).matrixTransform(el.getScreenCTM());return [q.x,q.y]},center);
  await page.mouse.click(...point);
 }
 for(const id of [14,16])await clickCrown(id);
 await page.getByRole('button',{name:'Intermédiaire',exact:true}).click();await clickCrown(15);
 check('bridge roles explicit',await page.locator('[data-fdi="14"]').getAttribute('data-selection')==='pillar'&&await page.locator('[data-fdi="16"]').getAttribute('data-selection')==='pillar'&&await page.locator('[data-fdi="15"]').getAttribute('data-selection')==='pontic'&&await page.locator('[data-link]').count()===2);
 for(const theme of ['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
  await page.getByLabel('Thème').selectOption(theme);
  await page.waitForFunction(t=>document.documentElement.dataset.theme===t,theme);
  const matches=await page.locator('[data-fdi="14"]').evaluate(el=>{const probe=document.createElement('span');probe.style.color='var(--primary)';document.body.append(probe);const expected=getComputedStyle(probe).color;probe.remove();return getComputedStyle(el).stroke===expected});
  check('theme '+theme,matches);
  const bridgePaint=await page.evaluate(()=>{
   const a=document.querySelector('[data-fdi="14"]'),b=document.querySelector('[data-fdi="15"]'),c=document.querySelector('[data-fdi="16"]');
   const probe=document.createElementNS('http://www.w3.org/2000/svg','rect');
   a.parentNode.append(probe);
   try{
    probe.style.fill='color-mix(in srgb,var(--primary) 25%,transparent)';const strong=getComputedStyle(probe).fill;
    probe.style.fill='color-mix(in srgb,var(--primary) 12%,transparent)';const soft=getComputedStyle(probe).fill;
    const x=getComputedStyle(a),y=getComputedStyle(b),z=getComputedStyle(c);
    return strong!==soft&&x.fill===strong&&z.fill===strong&&y.fill===soft&&x.stroke===y.stroke&&x.stroke===z.stroke&&x.strokeDasharray==='none'&&y.strokeDasharray!=='none'&&z.strokeDasharray==='none';
   }finally{probe.remove()}
  });
  check('bridge token intensity '+theme,bridgePaint);
  check('bridge labels '+theme,(await page.locator('[data-summary]').textContent()).includes('14 · Pilier')&&(await page.locator('[data-summary]').textContent()).includes('15 · Intermédiaire')&&(await page.locator('[data-summary]').textContent()).includes('16 · Pilier'));
  await page.screenshot({path:path.join(evidence,'bridge-'+theme+'.png'),animations:'disabled'});
 }
 const dynamic=await page.evaluate(()=>{
  const root=document.documentElement,a=document.querySelector('[data-fdi="14"]'),b=document.querySelector('[data-fdi="15"]'),before=getComputedStyle(a).stroke;
  const probe=document.createElementNS('http://www.w3.org/2000/svg','rect');a.parentNode.append(probe);
  try{
   root.style.setProperty('--primary','rgb(17, 99, 171)');
   probe.style.fill='color-mix(in srgb,var(--primary) 25%,transparent)';const strong=getComputedStyle(probe).fill;
   probe.style.fill='color-mix(in srgb,var(--primary) 12%,transparent)';const soft=getComputedStyle(probe).fill;
   const x=getComputedStyle(a),y=getComputedStyle(b);
   return x.stroke!==before&&x.stroke==='rgb(17, 99, 171)'&&x.stroke===y.stroke&&x.fill===strong&&y.fill===soft&&strong!==soft;
  }finally{root.style.removeProperty('--primary');probe.remove()}
 });
 check('bridge dynamic primary token',dynamic);
 await page.getByRole('button',{name:'Intermédiaire',exact:true}).click();await page.locator('[data-fdi="15"]').focus();await page.keyboard.press('Space');
 check('bridge keyboard remove intermediate',await page.locator('[data-fdi="15"]').getAttribute('data-selection')==='none'&&await page.locator('[data-link]').count()===0);
 await page.locator('[data-fdi="15"]').focus();await page.keyboard.press('Enter');
 check('bridge keyboard restore intermediate',await page.locator('[data-fdi="15"]').getAttribute('data-selection')==='pontic'&&await page.locator('[data-link]').count()===2);
 for(const width of [390,430,768,1280,1440]){await page.setViewportSize({width,height:900});check('reflow '+width,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))}
 await page.bringToFront();const base=await page.evaluate(()=>({width:innerWidth,dpr:devicePixelRatio}));
 try{execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus']);await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,base,{timeout:8000});const control=page.getByRole('button',{name:'Effacer',exact:true});await control.scrollIntoViewIfNeeded();await control.focus();check('real browser zoom 200 and focus',await control.evaluate(el=>{const r=el.getBoundingClientRect(),h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return document.activeElement===el&&!!h&&(h===el||el.contains(h))}));await page.screenshot({path:path.join(evidence,'zoom200.png'),animations:'disabled'})}finally{execFileSync('xdotool',['key','--clearmodifiers','ctrl+0'])}
 for(const failure of ['missing','corrupt','invalid']){scenario=failure;await page.reload();await page.getByText('Référence indisponible ou invalide. Sélection bloquée.',{exact:true}).waitFor();check('fail closed '+failure,await page.locator('[data-fdi]').count()===0&&await page.getByRole('button',{name:/^M ·/}).isDisabled())}
 check('no external browser requests',external===0);check('no storage mutation',await page.evaluate(()=>localStorage.length===0&&sessionStorage.length===0));check('real local HTTP received both inputs',requests.includes('/adult.json')&&requests.includes('/child.json'));
 assert.equal(cases.length,453,'Expected complete qualification campaign');
 assert.equal(new Set(cases.map(x=>x.label)).size,453,'Duplicate assertion labels');
 await context.close();
}finally{if(browser)await browser.close();server.close();fs.writeFileSync(path.join(evidence,'test-results.json'),JSON.stringify(cases,null,2))}
