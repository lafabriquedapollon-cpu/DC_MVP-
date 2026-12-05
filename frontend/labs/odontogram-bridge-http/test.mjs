import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
const fixture=JSON.parse(fs.readFileSync(0,'utf8'));
const {chromium}=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'))('playwright-core');
const url='http://127.0.0.1:5173',evidence=process.env.DC_EVIDENCE,rows=[],errors=[],external=[];
let browser;
const check=(label,ok)=>{rows.push({label,pass:!!ok});console.log('BRIDGE_UI_CASE '+JSON.stringify(rows.at(-1)));assert.ok(ok,label)};
try{
 browser=await chromium.launch({headless:false,executablePath:process.env.DC_CHROME,args:['--no-sandbox','--disable-background-networking']});
 const context=await browser.newContext({viewport:{width:1440,height:900}});
 await context.addCookies([{name:fixture.cookie,value:fixture.station,url,httpOnly:true,sameSite:'Lax'}]);
 await context.addInitScript(({token,patients})=>{window.__DC_BRIDGE_LAB__={token,patients}},{token:fixture.token,patients:fixture.patients});
 await context.route('**/*',r=>{if(new URL(r.request().url()).origin===url)return r.continue();external.push('blocked');return r.abort()});
 const page=await context.newPage();page.on('pageerror',()=>errors.push('pageerror'));
 const button=n=>page.getByRole('button',{name:n,exact:true}),status=page.locator('[data-status]');
 const pick=async(a,b,c)=>{await page.getByLabel('Pilier 1',{exact:true}).selectOption(String(a));await page.getByLabel('Intermédiaire',{exact:true}).selectOption(String(b));await page.getByLabel('Pilier 2',{exact:true}).selectOption(String(c));};
 const loaded=()=>page.waitForFunction(()=>document.querySelector('[data-status]')?.textContent==='Dossier chargé');
 for(const width of [1440,390]){await page.setViewportSize({width,height:900});await page.goto(url+'/bridge-ui/?before=1');await page.locator('[data-bridge-role]').first().waitFor();await page.screenshot({path:path.join(evidence,'before-b1-'+width+'.png'),fullPage:true,animations:'disabled'});}
 await page.setViewportSize({width:1440,height:900});await page.goto(url+'/bridge-ui/');await loaded();
 check('initial real API load',await page.getByText('Aucun bridge renseigné.',{exact:true}).isVisible());
 check('no implicit role',await page.locator('[data-bridge-role]').count()===0&&await button('Ajouter au brouillon').isDisabled());
 await pick(14,16,15);check('misplaced pontic refused',await button('Ajouter au brouillon').isDisabled());
 await pick(14,15,16);check('pending role edit blocks patient switch',await page.getByLabel('Dossier synthétique').isDisabled());
 await button('Ajouter au brouillon').click();
 check('explicit roles and two connectors',await page.locator('[data-fdi="15"]').getAttribute('data-bridge-role')==='pontic'&&await page.locator('[data-bridge-link]').count()===2);
 const endpoint=url+'/api/patients/bridge-lab/'+fixture.patients[0],headers={Authorization:'Bearer '+fixture.token};
 check('draft not persisted',await (await context.request.get(endpoint,{headers})).json()===null);
 await pick(16,17,18);check('overlapping group rejected',await button('Ajouter au brouillon').isDisabled());
 await pick(11,12,13);await button('Ajouter au brouillon').click();
 check('adjacent distinct groups do not join',await page.locator('[data-bridge-link]').count()===2&&await page.locator('[data-bridge-role]').count()===3&&await page.getByRole('heading',{name:'Groupes du dossier (2)'}).isVisible());
 await button('Enregistrer les bridges').click();await page.waitForFunction(()=>document.querySelector('[data-status]')?.textContent==='Enregistré — révision 1');
 const stored=await (await context.request.get(endpoint,{headers})).json();
 check('server acknowledgment and exact two groups',stored.revision===1&&stored.snapshot.groups.length===2);
 for(const width of [1440,390,430]){
  await page.setViewportSize({width,height:900});
  check('reflow '+width,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  check('role controls inside own grid cell and no overlap '+width,await page.locator('.fields').evaluate(el=>{
   const children=[...el.querySelectorAll('label')],bounds=el.getBoundingClientRect();
   const rects=children.map(x=>x.querySelector('select').getBoundingClientRect());
   return rects.every((r,i)=>{const l=children[i].getBoundingClientRect();return r.left>=bounds.left-1&&r.right<=bounds.right+1&&r.left>=l.left-1&&r.right<=l.right+1&&r.height>=44&&rects.every((s,j)=>i===j||r.right<=s.left+1||s.right<=r.left+1||r.bottom<=s.top+1||s.bottom<=r.top+1)});
  }));
  check('FDI legible chart width and accessible scroll '+width,await page.locator('.anatomy-scroll').evaluate(el=>el.querySelector('svg').getBoundingClientRect().width>=640&&el.tabIndex===0&&(el.clientWidth>=660||el.scrollWidth>el.clientWidth)));
  check('group role labels full width without clipping '+width,await page.locator('.group').evaluateAll(groups=>groups.every(g=>{
    const box=g.getBoundingClientRect(),labels=g.querySelector('.group-roles'),b=labels.getBoundingClientRect();
    return b.width>=box.width*.95&&[...labels.querySelectorAll('.role-chip')].every(chip=>{const r=chip.getBoundingClientRect();return r.left>=b.left-1&&r.right<=b.right+1&&chip.scrollWidth<=chip.clientWidth+1});
  })));
  for(const n of [0,1]){
   await page.locator('.group button[aria-pressed]').nth(n).click();
   await page.waitForFunction(()=>{const el=document.querySelector('.anatomy-scroll'),b=el.getBoundingClientRect(),nodes=[...el.querySelectorAll('[data-bridge-role]')];return nodes.length===3&&nodes.every(n=>{const r=n.getBoundingClientRect();return r.left>=b.left-1&&r.right<=b.right+1;});});
  }
  check('both active groups automatically centered '+width,await page.locator('.active-roles').evaluate(e=>e.scrollWidth<=e.clientWidth+1&&e.textContent.includes('Intermédiaire')));
  await page.screenshot({path:path.join(evidence,'after-candidate-'+width+'.png'),fullPage:true,animations:'disabled'});
 }
 await page.setViewportSize({width:1440,height:900});await page.bringToFront();
 const zoomBase=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
 try{
  execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);
  for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus']);
  await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,zoomBase,{timeout:8000});
  const region=page.getByRole('region',{name:'Odontogramme défilable horizontalement'});
  await region.focus();
  check('native zoom 200 percent and keyboard scroll focus',await region.evaluate(el=>document.activeElement===el&&document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:path.join(evidence,'after-zoom200.png'),fullPage:false,scale:'css'});
 }finally{execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,zoomBase,{timeout:8000})}
 await page.reload();await loaded();check('reload preserves revision and groups',await page.getByRole('heading',{name:'Groupes du dossier (2)'}).isVisible()&&await page.getByText('Révision 1',{exact:true}).isVisible());
 await page.getByLabel('Dossier synthétique').selectOption(String(fixture.patients[1]));await loaded();
 check('patient switch no leaked group',await page.getByText('Aucun bridge renseigné.',{exact:true}).isVisible()&&await page.locator('[data-bridge-role]').count()===0);
 await page.getByLabel('Dossier synthétique').selectOption(String(fixture.patients[0]));await loaded();
 await page.getByRole('button',{name:'Retirer groupe 1',exact:true}).click();
 const externalWrite=await context.request.put(endpoint,{headers,data:{...stored.snapshot,expected_revision:1}});assert.equal(externalWrite.status(),200);
 await button('Enregistrer les bridges').click();await page.waitForFunction(()=>document.querySelector('[data-status]')?.textContent?.startsWith('Conflit de révision'));
 check('stale write retains draft and blocks switch',await page.getByRole('heading',{name:'Groupes du dossier (1)'}).isVisible()&&await page.getByLabel('Dossier synthétique').isDisabled());
 check('conflict blocks retry until reconciliation',await button('Enregistrer les bridges').isDisabled());
 await button('Abandonner le brouillon').click();await button('Recharger le dossier').click();await loaded();
 check('explicit reconciliation',await page.getByText('Révision 2',{exact:true}).isVisible()&&await page.getByRole('heading',{name:'Groupes du dossier (2)'}).isVisible());
 await page.getByRole('button',{name:'Retirer groupe 1',exact:true}).click();await page.getByRole('button',{name:'Retirer groupe 1',exact:true}).click();await button('Enregistrer les bridges').click();await page.waitForFunction(()=>document.querySelector('[data-status]')?.textContent==='Enregistré — révision 3');
 const final=await (await context.request.get(endpoint,{headers})).json();
 check('explicit removal persisted',final.revision===3&&final.snapshot.groups.length===0);
 await page.goto(url+'/bridge-ui/?default=1');
 await page.getByRole('heading',{name:'Odontogramme enregistré'}).waitFor();
 await page.getByText('Dents renseignées : 14',{exact:true}).waitFor();
 check('normal ClinicalHub has no candidate mount',await page.locator('.bridge-editor').count()===0);
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});
  await page.screenshot({path:path.join(evidence,'before-clinical-'+width+'.png'),fullPage:true,animations:'disabled'});
 }
 await page.setViewportSize({width:1440,height:900});
 await page.goto(url+'/bridge-ui/?clinical=1');await loaded();
 check('actual product Tailwind clinical grid styles',await page.locator('[data-integrated-hub]').evaluate(el=>{
  const grid=el.querySelector('[class*="xl:grid-cols-12"]');return !!grid&&getComputedStyle(grid).display==='grid'&&getComputedStyle(grid).gridTemplateColumns.split(' ').length===12;
 }));
 check('real ClinicalHub mount with recorded adult dentition',await page.locator('[data-integrated-hub] .bridge-editor').count()===1&&await page.getByText('Dents renseignées : 14',{exact:true}).isVisible());
 check('embedded preview collapsed by default and one anatomical chart',await page.locator('[data-integrated-hub] .dc-premium-anatomy-chart').count()===1&&await button('Afficher l’aperçu anatomique').getAttribute('aria-expanded')==='false');
 await pick(14,15,16);
 check('bridge pending blocks clinical tabs and canonical boundary',await page.getByRole('button',{name:'Examens',exact:true}).isDisabled()&&await page.evaluate(()=>window.__dcBridgeBoundary().dirty));
 await button('Ajouter au brouillon').click();
 await button('Abandonner le brouillon').click();
 check('discard unlocks clinical tabs and boundary',!(await page.getByRole('button',{name:'Examens',exact:true}).isDisabled())&&!(await page.evaluate(()=>window.__dcBridgeBoundary().dirty)));
 await pick(14,15,16);await button('Ajouter au brouillon').click();
 await button('Enregistrer les bridges').click();await page.waitForFunction(()=>document.querySelector('.bridge-editor [data-status]')?.textContent==='Enregistré — révision 1');
 const integrated=await (await context.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers})).json();
 check('integrated save exact and five-face revision preserved',integrated.revision===1&&integrated.snapshot.groups.length===1&&await page.getByText('Dents renseignées : 14',{exact:true}).isVisible());
 check('collapsed bridge retains explicit FDI role summary',await page.locator('.bridge-editor .active-roles').innerText()==='16 · Pilier / 15 · Intermédiaire / 14 · Pilier'&&await page.locator('.bridge-editor .dc-premium-anatomy-chart').count()===0);
 await button('Afficher l’aperçu anatomique').click();
 check('on-demand anatomical preview preserves three explicit roles and two links',await page.locator('.bridge-editor [data-bridge-role]').count()===3&&await page.locator('.bridge-editor [data-bridge-link]').count()===2&&await button('Masquer l’aperçu anatomique').getAttribute('aria-expanded')==='true');
 await button('Masquer l’aperçu anatomique').click();
 check('collapsing preview leaves saved revision and boundary intact',await page.locator('.bridge-editor .dc-premium-anatomy-chart').count()===0&&await page.getByText('Révision 1',{exact:true}).isVisible()&&!(await page.evaluate(()=>window.__dcBridgeBoundary().dirty)));
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});
  check('integrated clinical page reflow '+width,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  check('five-face chart readable and keyboard scrollable '+width,await page.getByRole('region',{name:'Odontogramme clinique cinq faces défilable'}).evaluate(el=>el.tabIndex===0&&el.querySelector('svg').getBoundingClientRect().width>=640&&(el.clientWidth>=660||el.scrollWidth>el.clientWidth)));
  await page.screenshot({path:path.join(evidence,'clinical-hub-'+width+'.png'),fullPage:true,animations:'disabled'});
  await page.locator('.bridge-editor').screenshot({path:path.join(evidence,'clinical-bridge-detail-'+width+'.png'),animations:'disabled'});
 }
 // Native zoom, not CSS transform. Capture separate viewport-sized critical task evidence.
 for(const width of [1440,768]){
  await page.setViewportSize({width,height:900});await page.bringToFront();
  const base=await page.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
  // Native Chrome compositor screenshot via CDP: Playwright's page screenshot at
  // non-default browser zoom previously produced uniform/near-empty frames.
  const cdp=await context.newCDPSession(page);
  const capture=async(label,target)=>{
   await target.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   const geometry=await target.evaluate(el=>{const r=el.getBoundingClientRect();const x=Math.max(0,Math.min(innerWidth-1,(r.left+r.right)/2)),y=Math.max(0,Math.min(innerHeight-1,(r.top+r.bottom)/2));return {visible:el.contains(document.elementFromPoint(x,y)),dpr:devicePixelRatio,width:innerWidth,height:innerHeight}});
   assert.ok(geometry.visible&&Math.abs(geometry.dpr/base.dpr-2)<.02,'zoom screenshot target not visible');
   const shot=await cdp.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
   fs.writeFileSync(path.join(evidence,'clinical-zoom200-'+width+'-'+label+'.png'),Buffer.from(shot.data,'base64'));
  };
  try{
   execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);
   for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus']);
   await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,base,{timeout:8000});
   const chart=page.getByRole('region',{name:'Odontogramme clinique cinq faces défilable'});
   await chart.focus();
   check('integrated native zoom 200 and main chart focus '+width,await chart.evaluate(el=>document.activeElement===el&&document.documentElement.scrollWidth<=innerWidth+1&&el.querySelector('svg').getBoundingClientRect().width>=640));
   await capture('five-faces',chart);
   await button('Afficher l’aperçu anatomique').click();
   const preview=page.locator('.bridge-editor .anatomy-scroll');
   await page.waitForFunction(()=>{const el=document.querySelector('.bridge-editor .anatomy-scroll'),b=el.getBoundingClientRect(),nodes=[...el.querySelectorAll('[data-bridge-role]')];return nodes.length===3&&nodes.every(n=>{const r=n.getBoundingClientRect();return r.left>=b.left-1&&r.right<=b.right+1});});
   check('integrated zoom active group visible and no page overflow '+width,await preview.evaluate(el=>el.querySelectorAll('[data-bridge-link]').length===2&&document.documentElement.scrollWidth<=innerWidth+1));
   await capture('preview',preview);
   await button('Masquer l’aperçu anatomique').click();
   const within=el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>=44&&r.left>=0&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1;};
   const controls=[page.getByLabel('Pilier 1',{exact:true}),page.getByLabel('Intermédiaire',{exact:true}),page.getByLabel('Pilier 2',{exact:true}),button('Ajouter au brouillon'),button('Enregistrer les bridges'),button('Abandonner le brouillon')];
   let reachable=true;for(const control of controls){await control.scrollIntoViewIfNeeded();reachable=reachable&&await control.evaluate(within);}
   check('integrated zoom critical controls individually reachable '+width,reachable&&!(await page.evaluate(()=>window.__dcBridgeBoundary().dirty)));
   await capture('roles',controls[1]);await capture('actions',controls[4]);
  }finally{await cdp.detach();execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);await page.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,base,{timeout:8000})}
 }
 // Exercise purge from an actually visible preview and a dirty unsaved role edit.
 await button('Afficher l’aperçu anatomique').click();
 await pick(11,12,13);
 check('session-exit precondition visible group and dirty role edit',await page.locator('.bridge-editor [data-bridge-role]').count()===3&&await page.getByLabel('Intermédiaire',{exact:true}).inputValue()==='12'&&await page.evaluate(()=>window.__dcBridgeBoundary().dirty));
 await page.evaluate(()=>window.dispatchEvent(new Event('digitalcrown:desktop-session-exit')));
 await page.getByText('Accès indisponible — données masquées.',{exact:true}).waitFor({state:'visible',timeout:3000});
 const purged=await page.locator('.bridge-editor').evaluate(el=>!el.querySelector('[data-bridge-role],.group,.active-roles,.fields,.anatomy-scroll')&&el.querySelector('[data-status]')?.textContent==='Accès indisponible — données masquées.');
 const boundaryAfterExit=await page.evaluate(()=>window.__dcBridgeBoundary());
 check('session-exit signal clears clinical bridge content',purged&&!boundaryAfterExit.dirty&&!boundaryAfterExit.saving&&await button('Recharger').isDisabled());
 await page.setViewportSize({width:1440,height:900});
 await page.goto(url+'/bridge-ui/?clinical=1');await loaded();
 await page.getByRole('button',{name:'Retirer groupe 1',exact:true}).click();
 check('dirty bridge before actual server revocation',await page.evaluate(()=>window.__dcBridgeBoundary().dirty));
 assert.ok(typeof fixture.refresh==='string'&&fixture.refresh.length>0,'synthetic refresh fixture required');
 const logout=await context.request.post(url+'/api/auth/logout',{headers,data:{refresh_token:fixture.refresh}});
 check('real server logout revokes token',logout.status()===204&&(await context.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers})).status()===401);
 await button('Enregistrer les bridges').click();
 await page.getByText('Accès indisponible — données masquées.',{exact:true}).waitFor();
 check('revoked session write clears draft and releases boundary',await page.locator('.bridge-editor [data-bridge-role]').count()===0&&!(await page.evaluate(()=>window.__dcBridgeBoundary().dirty))&&!(await button('Recharger').isDisabled()));
 check('no external requests or JS errors',external.length===0&&errors.length===0);
 await context.close();
 // Separate real signed session; R6 revoked its own token.
 const dc=await browser.newContext({viewport:{width:1440,height:900}});
 await dc.addCookies([{name:fixture.cookie,value:fixture.station,url,httpOnly:true,sameSite:'Lax'}]);
 await dc.addInitScript(({token,refresh,patients})=>{window.__DC_BRIDGE_LAB__=location.pathname==='/login'?{shell:true,patients}:{token,refresh,patients}},{token:fixture.dossier_token,refresh:fixture.dossier_refresh,patients:fixture.patients});
 const de=[],dx=[];await dc.route('**/*',r=>{if(new URL(r.request().url()).origin===url)return r.continue();dx.push('blocked');return r.abort()});
 const dp=await dc.newPage();dp.on('pageerror',()=>de.push('pageerror'));
 const db=n=>dp.getByRole('button',{name:n,exact:true}),dh={Authorization:'Bearer '+fixture.dossier_token};
 const identity=async n=>{await dp.getByText('SYNTHETIC HTTP-'+n,{exact:true}).first().waitFor({timeout:20000});};
 const ready=()=>dp.waitForFunction(()=>document.querySelector('.bridge-editor [data-status]')?.textContent==='Dossier chargé');
 const dPick=async()=>{for(const [label,value] of [['Pilier 1','11'],['Intermédiaire','12'],['Pilier 2','13']])await dp.getByLabel(label,{exact:true}).selectOption(value);};
 await dp.goto(url+'/bridge-ui/?dossier=default');await identity(2);
 await dp.getByRole('heading',{name:'Odontogramme enregistré'}).waitFor();
 check('full PatientDetails default has no bridge candidate',await dp.locator('.bridge-editor').count()===0);
 for(const width of [1440,390]){await dp.setViewportSize({width,height:900});await dp.screenshot({path:path.join(evidence,'dossier-before-'+width+'.png'),fullPage:true,animations:'disabled'});}
 await dp.setViewportSize({width:1440,height:900});await dp.goto(url+'/bridge-ui/?dossier=candidate');await identity(2);await ready();
 check('full PatientDetails injected clinical bridge B',await dp.locator('[data-flow-patient-surface="clinical"] .bridge-editor').count()===1&&await dp.getByText('Révision 1',{exact:true}).isVisible());
 await dp.locator('[data-clinical-anatomical-editor] [data-fdi="14"]').click();
 check('full dossier preserves five recorded faces',await dp.getByRole('region',{name:'Faces de la dent 14'}).count()===1&&(await Promise.all(['M','D','O','V','P'].map(f=>dp.getByLabel('Face '+f,{exact:true}).inputValue()))).every(v=>v==='HEALTHY'));
 await dPick();
 check('full dossier pending bridge locks canonical boundary',await dp.evaluate(()=>window.__dcBridgeBoundary().dirty));
 await db('Vue d’ensemble').click();await dp.getByRole('alertdialog').waitFor();
 check('real dossier tab switch blocked',await dp.locator('[data-flow-patient-surface="clinical"]').count()===1&&await dp.getByLabel('Intermédiaire',{exact:true}).inputValue()==='12');
 await db('Rester sur ce dossier').click();
 await dp.getByRole('link',{name:'Dossier LAB A'}).click();await dp.getByRole('alertdialog').waitFor();
 check('inter-patient navigation blocked with draft preserved',await dp.getByText('SYNTHETIC HTTP-2',{exact:true}).first().isVisible()&&await dp.getByLabel('Intermédiaire',{exact:true}).inputValue()==='12');
 await db('Quitter sans sauvegarder').click();await identity(1);await ready();
 check('explicit discard switches patient without leaking B',await dp.getByText('Aucun bridge renseigné.',{exact:true}).isVisible()&&await dp.locator('.bridge-editor [data-bridge-role]').count()===0&&!(await dp.evaluate(()=>window.__dcBridgeBoundary().dirty))&&await dp.getByText('SYNTHETIC HTTP-2',{exact:true}).count()===0);
 await dp.getByRole('link',{name:'Dossier LAB B'}).click();await identity(2);await ready();
 const persistedB=await (await dc.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers:dh})).json();
 check('return to B retains exact acknowledged group and no discarded edit',persistedB.revision===1&&persistedB.snapshot.groups.length===1&&await dp.getByLabel('Intermédiaire',{exact:true}).inputValue()==='');
 for(const width of [1440,390]){await dp.setViewportSize({width,height:900});check('full dossier candidate reflow '+width,await dp.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await dp.screenshot({path:path.join(evidence,'dossier-after-'+width+'.png'),fullPage:true,animations:'disabled'});}
 await dp.setViewportSize({width:1440,height:900});await db('Afficher l’aperçu anatomique').click();await dPick();
 check('full dossier dirty visible prelogout',await dp.locator('.bridge-editor [data-bridge-role]').count()===3&&await dp.evaluate(()=>window.__dcBridgeBoundary().dirty));
 // Registered after the real route effect: observe synchronous unmount at event,
 // before native redirect, storing only a synthetic boolean witness.
 await dp.evaluate(()=>window.addEventListener('digitalcrown:desktop-session-exit',()=>{sessionStorage.setItem('dc-lab-purge-proof',String(!document.querySelector('[data-flow-patient-surface],.bridge-editor')&&!window.__dcBridgeBoundary().dirty));},{once:true}));
 const logoutResponse=dp.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/logout'&&r.request().method()==='POST');
 await db('Déconnexion LAB').click();const lr=await logoutResponse;await dp.waitForURL(u=>u.pathname==='/login',{timeout:15000});
 check('real dossier logout revokes session and synchronously removes patient tree',lr.status()===204&&await dp.evaluate(()=>sessionStorage.getItem('dc-lab-purge-proof')==='true'&&!localStorage.getItem('token')&&!localStorage.getItem('refresh_token')&&!sessionStorage.getItem('token'))&&(await dc.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers:dh})).status()===401);
 check('full dossier no external requests or JS errors',dx.length===0&&de.length===0);
 await dc.close();
 // Real browser router and full App: no MemoryRouter or mocked responses.
 const sc=await browser.newContext({viewport:{width:1440,height:900}});
 await sc.addCookies([{name:fixture.cookie,value:fixture.station,url,httpOnly:true,sameSite:'Lax'}]);
 await sc.addInitScript(({token,refresh,patients})=>{
  const login=location.pathname==='/login';
  if(!login&&!sessionStorage.getItem('dc-shell-seeded')){
   localStorage.setItem('token',token);localStorage.setItem('refresh_token',refresh);sessionStorage.setItem('dc-shell-seeded','1');
  }
  window.__DC_BRIDGE_LAB__={shell:true,candidate:new URLSearchParams(location.search).get('candidate')==='1',patients,token:login?undefined:localStorage.getItem('token')};
 },{token:fixture.shell_token,refresh:fixture.shell_refresh,patients:fixture.patients});
 const se=[],sx=[];await sc.route('**/*',r=>{if(new URL(r.request().url()).origin===url)return r.continue();sx.push('blocked');return r.abort()});
 const sp=await sc.newPage();sp.on('pageerror',()=>se.push('pageerror'));
 const sb=n=>sp.getByRole('button',{name:n,exact:true}),sh={Authorization:'Bearer '+fixture.shell_token};
 const aPath='/patients/'+fixture.patients[0]+'?tab=clinical',bPath='/patients/'+fixture.patients[1]+'?tab=clinical';
 const shellIdentity=async n=>{await sp.getByText('SYNTHETIC HTTP-'+n,{exact:true}).first().waitFor({timeout:30000});};
 const shellReady=()=>sp.waitForFunction(()=>document.querySelector('.bridge-editor [data-status]')?.textContent==='Dossier chargé');
 await sp.goto(url+bPath);await shellIdentity(2);await sp.getByRole('heading',{name:'Odontogramme enregistré'}).waitFor();
 check('real App normal route authorized with MainLayout and no candidate',await sp.locator('[data-cb01-workspace-shell]').count()===1&&await sp.locator('.bridge-editor').count()===0&&new URL(sp.url()).pathname==='/patients/'+fixture.patients[1]);
 await sp.goto(url+bPath+'&candidate=1');await shellIdentity(2);await shellReady();
 check('real App candidate explicit injection under protected shell',await sp.locator('[data-cb01-workspace-shell] .bridge-editor').count()===1&&await sp.getByText('Révision 1',{exact:true}).isVisible());
 const beforeLegacy=await (await sc.request.get(url+'/api/patients/'+fixture.patients[1]+'/odontogram',{headers:sh})).json();
 const beforeBridge=await (await sc.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers:sh})).json();
 const conflict=await sc.request.put(url+'/api/patients/'+fixture.patients[1]+'/odontogram',{headers:sh,data:{dentition_type:'PEDIATRIC',state:{54:{M:'HEALTHY',D:'HEALTHY',O:'HEALTHY',V:'HEALTHY',P:'HEALTHY'}},expected_revision:beforeLegacy.revision}});
 check('legacy incompatible dentition rejected by real API', conflict.status()===409&&(await conflict.json()).detail==='bridge_v1_dentition_conflict');
 const afterLegacy=await (await sc.request.get(url+'/api/patients/'+fixture.patients[1]+'/odontogram',{headers:sh})).json();
 const afterBridge=await (await sc.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers:sh})).json();
 check('legacy conflict preserves exact five faces and bridge revision',JSON.stringify(beforeLegacy)===JSON.stringify(afterLegacy)&&JSON.stringify(beforeBridge)===JSON.stringify(afterBridge));
 const shellPick=async()=>{for(const [label,value] of [['Pilier 1','11'],['Intermédiaire','12'],['Pilier 2','13']])await sp.getByLabel(label,{exact:true}).selectOption(value);};
 await shellPick();
 await sp.evaluate(path=>{void window.__dcLabNavigate(path)},aPath);await sp.getByRole('alertdialog').waitFor();
 check('real App browser navigation veto preserves draft and pathname',new URL(sp.url()).pathname==='/patients/'+fixture.patients[1]&&await sp.getByLabel('Intermédiaire',{exact:true}).inputValue()==='12'&&await sp.evaluate(()=>window.__dcBridgeBoundary().dirty));
 await sb('Rester sur ce dossier').click();await sb('Abandonner le brouillon').click();
 await sp.evaluate(path=>{void window.__dcLabNavigate(path)},aPath);await shellIdentity(1);await shellReady();
 check('real App patient switch isolates identity and bridge',await sp.getByText('Aucun bridge renseigné.',{exact:true}).isVisible()&&await sp.getByText('SYNTHETIC HTTP-2',{exact:true}).count()===0);
 await sp.evaluate(path=>{void window.__dcLabNavigate(path)},bPath);await shellIdentity(2);await shellReady();
 check('real App return restores persisted group only',await sp.getByText('Révision 1',{exact:true}).isVisible()&&await sp.getByLabel('Intermédiaire',{exact:true}).inputValue()==='');
 // Native compositor evidence instead of long fullPage at narrow widths.
 const shellCDP=await sc.newCDPSession(sp);
 for(const width of [1440,390]){
  await sp.setViewportSize({width,height:900});
  const targets=[['identity',sp.getByText('SYNTHETIC HTTP-2',{exact:true}).first()],['chart',sp.getByRole('region',{name:'Odontogramme clinique cinq faces défilable'})],['roles',sp.getByLabel('Intermédiaire',{exact:true})],['actions',sb('Enregistrer les bridges')]];
  let visible=true;
  for(const [label,target] of targets){
   await target.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
   await sp.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   const g=await target.evaluate(el=>{const r=el.getBoundingClientRect(),x=Math.max(0,Math.min(innerWidth-1,(r.left+r.right)/2)),y=Math.max(0,Math.min(innerHeight-1,(r.top+r.bottom)/2));return r.width>0&&r.height>0&&el.contains(document.elementFromPoint(x,y))});
   visible=visible&&g;
   const shot=await shellCDP.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
   fs.writeFileSync(path.join(evidence,'app-viewport-'+width+'-'+label+'.png'),Buffer.from(shot.data,'base64'));
  }
  check('real App viewport critical targets visible '+width,visible&&await sp.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  // Real isolated browser reports offline; do not change navigator.onLine or the queue.
  const notice=sp.locator('[data-offline-queue-clinical-slot] [data-offline-queue-viewer]');
  const show=sb('Afficher le statut hors-ligne'),reduce=sb('Réduire le bandeau hors-ligne');
  await show.waitFor();
  const disjoint=()=>sp.evaluate(()=>{
   const slot=document.querySelector('[data-offline-queue-clinical-slot]'),workspace=document.querySelector('[data-offline-queue-clinical-workspace]'),viewer=slot?.querySelector('[data-offline-queue-viewer]');
   if(!slot||!workspace||!viewer)return false;
   const a=slot.getBoundingClientRect(),b=workspace.getBoundingClientRect(),v=viewer.getBoundingClientRect();
   return document.querySelectorAll('[data-offline-queue-viewer]').length===1&&v.width>0&&v.height>0&&a.bottom<=b.top+1&&a.left>=-1&&a.right<=innerWidth+1&&b.height>0&&getComputedStyle(viewer).position!=='fixed';
  });
  const fullHit=async target=>{
   await target.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
   await sp.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   return target.evaluate(el=>{
    const r=el.getBoundingClientRect();
    if(r.width<24||r.height<24||r.left<0||r.top<0||r.right>innerWidth+1||r.bottom>innerHeight+1)return false;
    return [0.1,0.5,0.9].every(x=>[0.1,0.5,0.9].every(y=>el.contains(document.elementFromPoint(r.left+r.width*x,r.top+r.height*y))));
   });
  };
  check('offline compact status reserves nonoverlapping space '+width,await disjoint()&&await notice.getAttribute('data-offline-queue-inline')==='true'&&await show.getAttribute('aria-expanded')==='false'&&await show.innerText()==='Hors ligne · 0 action');
  await show.focus();await sp.keyboard.press('Enter');await reduce.waitFor();
  check('offline expand keyboard retains focus and reserves space '+width,await disjoint()&&await reduce.evaluate(el=>document.activeElement===el)&&await reduce.getAttribute('aria-expanded')==='true'&&await notice.getByText('Mode Hors-ligne',{exact:true}).isVisible());
  await shellPick();
  const fields=['Pilier 1','Intermédiaire','Pilier 2'].map(n=>sp.getByLabel(n,{exact:true}));
  let complete=true;
  for(const target of [...fields,sb('Ajouter au brouillon')])complete=(await fullHit(target))&&complete;
  await sb('Ajouter au brouillon').click();
  for(const target of [sb('Enregistrer les bridges'),sb('Abandonner le brouillon'),sb('Recharger le dossier')])complete=(await fullHit(target))&&complete&&!(await target.isDisabled());
  await fullHit(sb('Enregistrer les bridges'));
  const expandedShot=await shellCDP.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
  fs.writeFileSync(path.join(evidence,'offline-viewport-'+width+'-expanded.png'),Buffer.from(expandedShot.data,'base64'));
  check('offline expanded all critical control rectangles unobscured '+width,complete&&await disjoint()&&await sp.evaluate(()=>window.__dcBridgeBoundary().dirty));
  await reduce.focus();await sp.keyboard.press('Enter');await show.waitFor();
  let keyboard=await show.evaluate(el=>document.activeElement===el)&&await disjoint();
  await fields[0].focus();await sp.keyboard.press('Tab');keyboard=keyboard&&await fields[1].evaluate(el=>document.activeElement===el);
  await sp.keyboard.press('Tab');keyboard=keyboard&&await fields[2].evaluate(el=>document.activeElement===el);
  for(const target of [...fields,sb('Enregistrer les bridges'),sb('Abandonner le brouillon'),sb('Recharger le dossier')])keyboard=(await fullHit(target))&&keyboard;
  await fullHit(sb('Enregistrer les bridges'));
  const compactShot=await shellCDP.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
  fs.writeFileSync(path.join(evidence,'offline-viewport-'+width+'-compact.png'),Buffer.from(compactShot.data,'base64'));
  await sb('Abandonner le brouillon').focus();await sp.keyboard.press('Enter');
  check('offline collapse keyboard traversal and discard without write '+width,keyboard&&await sp.getByText('Révision 1',{exact:true}).isVisible()&&!(await sp.evaluate(()=>window.__dcBridgeBoundary().dirty))&&await show.isVisible());
 }
 await shellCDP.detach();await sp.setViewportSize({width:1440,height:900});await sb('Afficher l’aperçu anatomique').click();await shellPick();
 check('real App prelogout dirty visible group',await sp.locator('.bridge-editor [data-bridge-role]').count()===3&&await sp.evaluate(()=>window.__dcBridgeBoundary().dirty));
 await sp.evaluate(()=>window.addEventListener('digitalcrown:desktop-session-exit',()=>{sessionStorage.setItem('dc-shell-purge',String(!document.querySelector('[data-flow-patient-surface],.bridge-editor')&&!window.__dcBridgeBoundary().dirty));},{once:true}));
 const shellLogout=sp.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/logout'&&r.request().method()==='POST');
 await sp.getByTitle('Déconnexion',{exact:true}).click();await sb('Confirmer').click();const sl=await shellLogout;
 await sp.waitForURL(u=>u.pathname==='/login',{timeout:20000});await sp.locator('input[type=email]').waitFor({timeout:30000});
 check('real Header logout revokes token and reaches real login UI',sl.status()===204&&await sp.evaluate(()=>sessionStorage.getItem('dc-shell-purge')==='true'&&!localStorage.getItem('token')&&!localStorage.getItem('refresh_token')&&!sessionStorage.getItem('token'))&&(await sc.request.get(url+'/api/patients/bridge-lab/'+fixture.patients[1],{headers:sh})).status()===401);
 await sp.goto(url+bPath);await sp.waitForURL(u=>u.pathname==='/login',{timeout:30000});await sp.locator('input[type=email]').waitFor({timeout:30000});
 check('real App anonymous direct dossier denied',await sp.locator('.bridge-editor,[data-flow-patient-surface]').count()===0);
 check('real App no external requests or JS errors',sx.length===0&&se.length===0);
 await sc.close();
 // FUE-G: a separate browser profile, real local IndexedDB, real App and HTTP.
 // The online/offline events below exercise presentation state; the entire runner
 // still has only loopback, no real Pocket replay and no physical network claim.
 const fc=await browser.newContext({viewport:{width:1440,height:900}});
 await fc.addCookies([{name:fixture.cookie,value:fixture.station,url,httpOnly:true,sameSite:'Lax'}]);
 await fc.addInitScript(({token,refresh,patients})=>{
  localStorage.setItem('token',token);localStorage.setItem('refresh_token',refresh);
  window.__DC_BRIDGE_LAB__={shell:true,candidate:true,fueQueue:true,patients,token,refresh};
 },{token:fixture.fue_token,refresh:fixture.fue_refresh,patients:fixture.patients});
 const fe=[],fx=[],replays=[];
 await fc.route('**/*',r=>{
  const u=new URL(r.request().url());
  if(u.origin!==url){fx.push('external');return r.abort();}
  if(/^\/api\/mobile\/appointments\//.test(u.pathname)&&r.request().method()!=='GET'){replays.push('attempt');return r.abort();}
  return r.continue();
 });
 const fp=await fc.newPage();fp.on('pageerror',()=>fe.push('pageerror'));
 const fb=n=>fp.getByRole('button',{name:n,exact:true});
 const fv=fp.locator('[data-offline-queue-viewer]');
 const fshow=fb('Afficher le statut hors-ligne'),freduce=fb('Réduire le bandeau hors-ligne');
 const fqueue=()=>fp.evaluate(()=>window.__dcFueQueueRead());
 const queueExpected=Array.from({length:4},(_,i)=>({id:'synthetic-fue-'+(i+1),method:'PATCH'}));
 const queueExact=async()=>JSON.stringify(await fqueue())===JSON.stringify(queueExpected);
 const notify=type=>fp.evaluate(type=>window.dispatchEvent(new Event(type)),type);
 const fready=()=>fp.waitForFunction(()=>document.querySelector('.bridge-editor [data-status]')?.textContent==='Dossier chargé');
 const fcdp=await fc.newCDPSession(fp);
 const captureFue=async name=>{
  const shot=await fcdp.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
  fs.writeFileSync(path.join(evidence,'fue-viewport-'+name+'.png'),Buffer.from(shot.data,'base64'));
 };
 const hit=async target=>{
  await target.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
  await fp.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const geometry=await target.evaluate(el=>{
   const r=el.getBoundingClientRect(),points=[.1,.5,.9].flatMap(x=>[.1,.5,.9].map(y=>el.contains(document.elementFromPoint(r.left+r.width*x,r.top+r.height*y))));
   return {control:el.getAttribute('aria-label')||el.textContent.trim(),viewport:[innerWidth,innerHeight],dpr:devicePixelRatio,rect:[r.left,r.top,r.right,r.bottom],points,pass:r.width>=24&&r.height>=24&&r.left>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1&&points.every(Boolean)};
  });
  if(!geometry.pass)console.log('FUE_GEOMETRY_FAIL '+JSON.stringify(geometry));
  return geometry.pass;
 };
 const separated=()=>fp.evaluate(()=>{
  const slot=document.querySelector('[data-offline-queue-clinical-slot]'),workspace=document.querySelector('[data-offline-queue-clinical-workspace]'),v=slot?.querySelector('[data-offline-queue-viewer]');
  return !!v&&!!workspace&&document.querySelectorAll('[data-offline-queue-viewer]').length===1&&slot.getBoundingClientRect().bottom<=workspace.getBoundingClientRect().top+1&&workspace.clientHeight>0&&document.documentElement.scrollWidth<=innerWidth+1;
 });
 await fp.goto(url+bPath+'&candidate=1');await fp.getByText('SYNTHETIC HTTP-2',{exact:true}).first().waitFor({timeout:30000});await fready();
 await fp.waitForFunction(()=>document.querySelector('[data-offline-queue-viewer]')?.textContent.includes('Hors ligne · 4 actions'));
 check('FUE real IndexedDB four synthetic actions and compact notice',await queueExact()&&await separated());
 await fshow.click();await freduce.waitFor();
 check('FUE expanded nonempty queue shows exact four action summaries',await fv.getByText('PATCH',{exact:true}).count()===4&&await queueExact()&&await separated());
 await notify('online');await fv.getByText('Synchronisation...',{exact:true}).waitFor();
 check('FUE simulated online event preserves pending queue',await queueExact()&&await separated());
 await notify('offline');await fv.getByText('Mode Hors-ligne',{exact:true}).waitFor();
 check('FUE simulated offline event preserves pending queue',await queueExact()&&await separated());
 for(const [label,value] of [['Pilier 1','11'],['Intermédiaire','12'],['Pilier 2','13']])await fp.getByLabel(label,{exact:true}).selectOption(value);
 await fb('Ajouter au brouillon').click();
 await fp.evaluate(()=>window.__dcFueToast());
 const notification=fp.getByText('Notification synthétique de qualification',{exact:true});await notification.waitFor();
 const toastSeparated=()=>notification.evaluate(el=>{const slot=el.closest('[data-clinical-toast-slot]'),workspace=document.querySelector('[data-offline-queue-clinical-workspace]');if(!slot||!workspace)return false;const a=slot.getBoundingClientRect(),b=workspace.getBoundingClientRect();return document.querySelectorAll('[data-rht-toaster]').length===1&&a.height>0&&a.bottom<=b.top+1&&a.left>=-1&&a.right<=innerWidth+1&&getComputedStyle(slot).position!=='fixed'&&slot.tabIndex===0;});
 const toastReachable=async()=>{
  const slot=fp.locator('[data-clinical-toast-slot]');await slot.focus();
  await notification.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
  const result=await notification.evaluate(el=>{
   const slot=el.closest('[data-clinical-toast-slot]'),r=el.getBoundingClientRect();
   let top=0,bottom=innerHeight,left=0,right=innerWidth;
   for(let p=el.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),b=p.getBoundingClientRect();if(/auto|scroll|hidden|clip/.test(s.overflowY)){top=Math.max(top,b.top);bottom=Math.min(bottom,b.bottom);}if(/auto|scroll|hidden|clip/.test(s.overflowX)){left=Math.max(left,b.left);right=Math.min(right,b.right);}}
   return {focused:document.activeElement===slot,rect:[r.left,r.top,r.right,r.bottom],clip:[left,top,right,bottom],pass:document.activeElement===slot&&r.width>0&&r.height>0&&r.top>=top-1&&r.bottom<=bottom+1&&r.left>=left-1&&r.right<=right+1};
  });
  if(!result.pass)console.log('FUE_NOTIFICATION_GEOMETRY_FAIL '+JSON.stringify(result));
  return result.pass;
 };
 const critical=[...['Pilier 1','Intermédiaire','Pilier 2'].map(n=>fp.getByLabel(n,{exact:true})),fb('Enregistrer les bridges'),fb('Abandonner le brouillon'),fb('Recharger le dossier')];
 for(const width of [1440,1280,768,430,390]){
  await fp.setViewportSize({width,height:900});
  let accessible=true;
  for(const control of critical)accessible=(await hit(control))&&accessible;
  await hit(fb('Enregistrer les bridges'));await captureFue('queue-toast-'+width);
  check('FUE nonempty queue notification and critical geometry '+width,accessible&&await notification.isVisible()&&await separated()&&await queueExact()&&await toastSeparated()&&await toastReachable());
 }
 // Native zoom with the full shell, not a CSS transform or isolated editor.
 for(const width of [1440,768]){
  await fp.setViewportSize({width,height:900});await fp.bringToFront();
  const base=await fp.evaluate(()=>({dpr:devicePixelRatio,width:innerWidth}));
  try{
   execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);
   for(let i=0;i<5;i++)execFileSync('xdotool',['key','--clearmodifiers','ctrl+plus']);
   await fp.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-2)<.02&&innerWidth<=b.width*.55,base,{timeout:8000});
   // Native scroll and focus are the user-facing contract. A single scripted
   // scrollIntoView immediately after resizing is not an accessibility oracle.
   // Keep its original diagnostic, then exercise real wheel input if needed.
   const userReach=async target=>{
    const initiallyCentered=await hit(target);
    let reached=initiallyCentered;
    if(!reached){
     for(let attempt=0;attempt<3&&!reached;attempt++){
      const g=await target.evaluate(el=>{
       const frame=el.closest('[data-clinical-flow]'),r=el.getBoundingClientRect();
       if(!frame)return null;
       const b=frame.getBoundingClientRect(),top=Math.max(0,b.top),bottom=Math.min(innerHeight,b.bottom);
       return {x:(Math.max(0,b.left)+Math.min(innerWidth,b.right))/2,y:(top+bottom)/2,delta:(r.top+r.bottom)/2-(top+bottom)/2,scroll:frame.scrollTop};
      });
      if(!g||Math.abs(g.delta)<1)break;
      await fp.mouse.move(g.x,g.y);
      await fp.mouse.wheel(0,g.delta);
      await fp.waitForFunction(old=>{const frame=document.querySelector('[data-clinical-flow]');return Math.abs(frame.scrollTop-old)>0.5;},g.scroll,{timeout:1500}).catch(()=>{});
      // Observe final geometry without another scripted scroll.
      const actual=await target.evaluate(el=>{
       const r=el.getBoundingClientRect();
       const points=[.1,.5,.9].flatMap(x=>[.1,.5,.9].map(y=>el.contains(document.elementFromPoint(r.left+r.width*x,r.top+r.height*y))));
       return {rect:[r.left,r.top,r.right,r.bottom],points,pass:r.width>=24&&r.height>=24&&r.left>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1&&points.every(Boolean)};
      });
      console.log('FUE_REAL_WHEEL '+JSON.stringify({width,control:await target.evaluate(el=>el.getAttribute('aria-label')||el.textContent.trim()),attempt:attempt+1,before:g.scroll,delta:g.delta,...actual}));
      reached=actual.pass;
     }
    }
    return reached;
   };
   let accessible=true;for(const control of critical)accessible=(await userReach(control))&&accessible;
   // Verify native Tab traversal from the first select, without refocusing
   // the second and third controls or changing any field value.
   const first=critical[0],second=critical[1],third=critical[2];
   const focusVisible=async target=>target.evaluate(el=>{
    const r=el.getBoundingClientRect();
    return document.activeElement===el&&r.width>=24&&r.height>=24&&r.top>=-1&&r.bottom<=innerHeight+1&&r.left>=-1&&r.right<=innerWidth+1&&[.1,.5,.9].every(x=>[.1,.5,.9].every(y=>el.contains(document.elementFromPoint(r.left+r.width*x,r.top+r.height*y))));
   });
   await first.focus();await userReach(first);
   let keyboard=await focusVisible(first);
   await fp.keyboard.press('Tab');await userReach(second);keyboard=(await focusVisible(second))&&keyboard;
   await fp.keyboard.press('Tab');await userReach(third);keyboard=(await focusVisible(third))&&keyboard;
   check('FUE native zoom keyboard role traversal '+width,keyboard);
   const saveReachable=await userReach(fb('Enregistrer les bridges'));
   accessible=accessible&&saveReachable;
   await captureFue('queue-toast-zoom200-'+width);
   const notificationReachable=await toastReachable();
   await captureFue('notification-zoom200-'+width);
   const queueReachable=await hit(freduce);
   await captureFue('offline-zoom200-'+width);
   const noOverlay=await separated()&&await toastSeparated();
   const flow=await fp.evaluate(()=>{const frame=document.querySelector('[data-clinical-flow]'),workspace=document.querySelector('[data-offline-queue-clinical-workspace]');return !!frame&&!!workspace&&getComputedStyle(frame).overflowY==='auto'&&frame.scrollHeight>frame.clientHeight&&getComputedStyle(workspace).overflowY==='visible';});
   console.log('FUE_ZOOM_GEOMETRY '+JSON.stringify({width,accessible,notificationReachable,queueReachable,noOverlay,flow}));
   check('FUE native 200 percent full shell critical geometry '+width,accessible&&await notification.isVisible()&&notificationReachable&&queueReachable&&noOverlay&&flow&&await queueExact());
  }finally{execFileSync('xdotool',['key','--clearmodifiers','ctrl+0']);await fp.waitForFunction(b=>Math.abs(devicePixelRatio/b.dpr-1)<.02,base,{timeout:8000});}
 }
 await fp.setViewportSize({width:1440,height:900});
 await fp.evaluate(()=>window.__dcFueDismiss());await fb('Abandonner le brouillon').click();
 check('FUE geometry exercises never save clinical draft',!(await fp.evaluate(()=>window.__dcBridgeBoundary().dirty))&&await fp.getByText('Révision 1',{exact:true}).isVisible()&&await queueExact());
 // Distinguish the document navigation tab from the patient quick action.
 await fb('Document').filter({hasText:/Docs\s*Documents/}).click();
 await fp.locator('[data-offline-queue-document-slot] [data-offline-queue-viewer]').waitFor({timeout:20000});
 check('FUE actual document route retains single inline queue',await fv.count()===1&&await fp.locator('[data-offline-queue-clinical-slot]').count()===0&&await fv.getAttribute('data-offline-queue-inline')==='true'&&await queueExact());
 await fb('Vue d’ensemble').click();
 if(await fp.getByRole('alertdialog').isVisible())await fb('Quitter sans sauvegarder').click();
 await fp.locator('[data-flow-patient-surface="tracking"]').waitFor();
 check('FUE tracking retains standard single queue placement',await fv.count()===1&&await fv.getAttribute('data-offline-queue-inline')===null&&await fp.locator('[data-offline-queue-clinical-slot]').count()===0&&await queueExact());
 await fb('Clinique').click();
 if(await fp.getByRole('alertdialog').isVisible())await fb('Quitter sans sauvegarder').click();
 await fready();await fp.waitForFunction(()=>document.querySelector('[data-offline-queue-viewer]')?.textContent.includes('4 actions'));
 check('FUE clinical return restores inline queue and exact bridge revision',await separated()&&await queueExact()&&await fp.getByText('Révision 1',{exact:true}).isVisible());
 await fp.evaluate(()=>window.__dcFueQueueClear());await notify('online');await fv.waitFor({state:'detached',timeout:10000});
 check('FUE explicit local queue clear online removes notice', (await fqueue()).length===0);
 await notify('offline');await fp.waitForFunction(()=>document.querySelector('[data-offline-queue-viewer]')?.textContent.includes('Hors ligne · 0 action'));
 check('FUE offline empty status returns without overlap',await separated()&&(await fqueue()).length===0);
 await fp.evaluate(()=>window.__dcFueQueueCleanup());
 check('FUE no Pocket replay external request or JS error',replays.length===0&&fx.length===0&&fe.length===0);
 await fcdp.detach();await fc.close();
 // Clinical permission denied in the actual protected App, not a fake identity.
 const rc=await browser.newContext({viewport:{width:1440,height:900}});
 await rc.addCookies([{name:fixture.cookie,value:fixture.station,url,httpOnly:true,sameSite:'Lax'}]);
 await rc.addInitScript(({token,patients})=>{localStorage.setItem('token',token);window.__DC_BRIDGE_LAB__={shell:true,candidate:true,patients,token};},{token:fixture.denied_token,patients:fixture.patients});
 const re=[],rx=[],bridgeCalls=[];await rc.route('**/*',r=>{const u=new URL(r.request().url());if(u.origin!==url){rx.push('external');return r.abort();}if(u.pathname.startsWith('/api/patients/bridge-lab/'))bridgeCalls.push('bridge');return r.continue()});
 const rp=await rc.newPage();rp.on('pageerror',()=>re.push('pageerror'));
 await rp.goto(url+bPath+'&candidate=1');await rp.locator('[data-flow-patient-surface="tracking"]').waitFor({timeout:30000});
 check('FUE actual restricted role cannot mount or request bridge candidate',await rp.locator('.bridge-editor').count()===0&&await rp.getByRole('button',{name:'Clinique',exact:true}).count()===0&&bridgeCalls.length===0&&rx.length===0&&re.length===0);
 await rc.close();
}finally{if(browser)await browser.close();fs.writeFileSync(path.join(evidence,'bridge-ui-results.json'),JSON.stringify(rows,null,2));}
