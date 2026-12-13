import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';
import http from 'node:http';
import net from 'node:net';

 const python=(code,...args)=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-B','-c',code,...args.map(String)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
export function preparePocketLabFixture({c,b}) {
 return python([
 'import json,sys,os',
 'from datetime import datetime,timedelta',
 'from backend import database,models',
 'assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"]=="true"',
 'assert database.engine.dialect.driver=="pysqlcipher"',
 'local,foreign=map(int,sys.argv[1:3])',
 'with database.SessionLocal() as db:',
 ' def create(pid,label):',
 '  p=db.get(models.Patient,pid)',
 '  assert p.nom=="CI-SYNTHETIC" and p.deleted_at is None',
 '  practitioner=db.get(models.User,p.employer_id)',
 '  assert practitioner and practitioner.nom_complet',
 '  a=models.Acte(patient_id=pid,praticien_id=practitioner.id,type_acte=models.ActeType.PROTHESE,libelle=label,montant=0)',
 '  db.add(a);db.flush()',
 '  j=models.LabJob(patient_id=pid,act_id=a.id,type=label,material="SYNTH",tooth_number="26",deadline=datetime.now()+timedelta(days=2),status=models.LabJobStatus.PRESCRIPTION)',
 '  db.add(j);db.flush()',
 '  return dict(id=j.id,patient_id=pid,practitioner_id=practitioner.id,patient_name=f"{p.prenom} {p.nom}".strip(),practitioner_name=practitioner.nom_complet)',
 ' x=create(local,"CPV2 D SYNTH LOCAL");y=create(foreign,"CPV2 D SYNTH FOREIGN")',
 ' assert x["practitioner_id"]!=y["practitioner_id"]',
 ' db.commit()',
 ' print(json.dumps({"local":x,"foreign":y}))'
 ].join('\n'),c.id,b.id);
}

// Existing paired Pocket, real HTTPS/API, disposable SQLCipher. No preview or mock.
export async function qualifyPocketLab({pocket,shell,c,b,extraPatient,shot}) {
 const results=[];
 let phase='fixture';
 const enter=next=>{phase=next;console.log('CPV2_02D_PHASE '+next)};
 const evidence=process.env.DC_EVIDENCE;
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&evidence);
 const record=(label,ok)=>{results.push({label,pass:!!ok});console.log('CPV2_02D_UI_CASE '+JSON.stringify(results.at(-1)));assert(ok,label)};
 const fixture=preparePocketLabFixture({c,b});
 const second=python([
 'import json,sys',
 'from datetime import datetime,timedelta',
 'from backend import database,models',
 'with database.SessionLocal() as db:',
 ' p=db.get(models.Patient,int(sys.argv[1]))',
 ' u=db.query(models.User).filter_by(email="ci-multi-dentist@example.com").one()',
 ' assert p.nom=="CI-SYNTHETIC-MULTI" and p.employer_id==u.employer_id and p.deleted_at is None',
 ' a=models.Acte(patient_id=p.id,praticien_id=u.id,type_acte=models.ActeType.PROTHESE,libelle="CPV2 D SYNTH SECOND",montant=0)',
 ' db.add(a);db.flush()',
 ' j=models.LabJob(patient_id=p.id,act_id=a.id,type="CPV2 D SYNTH SECOND",material="SYNTH",tooth_number="27",deadline=datetime.now()+timedelta(days=3),status=models.LabJobStatus.READY)',
 ' db.add(j);db.flush()',
 ' out=dict(patient_id=p.id,practitioner_id=u.id,patient_name=f"{p.prenom} {p.nom}".strip(),practitioner_name=u.nom_complet)',
 ' db.commit();print(json.dumps(out))'
 ].join('\n'),extraPatient.id);
 assert(second.patient_id!==fixture.local.patient_id&&second.practitioner_id!==fixture.local.practitioner_id);
 const snapshot=()=>python([
 'import json,hashlib',
 'from backend import database',
 'import sqlalchemy as sa',
 'with database.SessionLocal() as db:',
 ' conn=db.connection();meta=sa.MetaData()',
 ' out={}',
 ' for n in ("lab_jobs","actes","patients","appointments"):',
 '  table=sa.Table(n,meta,autoload_with=conn)',
 '  rows=sorted(json.dumps(dict(r._mapping),sort_keys=True,default=str) for r in conn.execute(sa.select(table)))',
 '  out[n]=[len(rows),hashlib.sha256(json.dumps(rows).encode()).hexdigest()]',
 ' print(json.dumps(out))'
 ].join('\n'));
 const before=snapshot();
 const mutations=[];
 const watch=r=>{if(/^\/api\/mobile\/lab-jobs(?:\/|$)/.test(new URL(r.url()).pathname)&&!['GET','OPTIONS','HEAD'].includes(r.method()))mutations.push(r.method())};
 pocket.on('request',watch);
 try {
  enter('foreground-more');
  await pocket.bringToFront();
  const more=shell.locator('[data-mobile-nav-item="more"]');
  await more.scrollIntoViewIfNeeded();
  // Wait for actual hit testing, including transient overlays and nav scroll.
  // No forced clicks, hidden overlays or mocked navigation.
  await pocket.waitForFunction(()=>{
   const shell=document.querySelector('[data-dc-mobile-shell]');
   const button=shell?.querySelector('[data-mobile-nav-item="more"]');
   if(document.visibilityState!=='visible'||!document.hasFocus()||shell?.getAttribute('data-pocket-read-status')!=='ready'||!(button instanceof HTMLButtonElement)||button.disabled)return false;
   const r=button.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
   return !!hit&&button.contains(hit)&&r.width>=44&&r.height>=44;
  },{},{timeout:30000});
  enter('click-more');
  await more.click({timeout:15000});
  enter('menu-lab');
  const nav=pocket.locator('[data-mobile-more-item="lab"]');
  await nav.waitFor({state:'visible',timeout:15000});
  await nav.scrollIntoViewIfNeeded();
  enter('lab-get');
  const reply=pocket.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/lab-jobs'&&r.request().method()==='GET',{timeout:30000});
  await nav.click({timeout:15000});
  const res=await reply;
  record('real Pocket lab GET 200',res.status()===200);
  const body=await res.json();
  record('encrypted lab projection',Object.keys(body).length===1&&typeof body.payload==='string');
  record('no-store response',(await res.headerValue('cache-control'))==='no-store');
  const view=pocket.locator('[data-mobile-lab]');
  const card=view.locator('article').filter({hasText:'CPV2 D SYNTH LOCAL'});
  enter('render-card');
  await card.waitFor({state:'visible',timeout:30000});
  record('patient bound to canonical command',(await card.locator('[data-lab-patient]').innerText())===fixture.local.patient_name);
  record('practitioner bound to canonical act',(await card.locator('[data-lab-practitioner]').innerText())==='Praticien : '+fixture.local.practitioner_name);
  record('foreign order absent',await view.getByText('CPV2 D SYNTH FOREIGN',{exact:false}).count()===0);
  record('draft status before clipboard',await card.getByText('Brouillon',{exact:true}).isVisible());
  enter('contextual-filters');
  const patientFilter=view.getByRole('combobox',{name:'Filtrer par patient'});
  const practitionerFilter=view.getByRole('combobox',{name:'Filtrer par praticien'});
  const secondCard=view.locator('article').filter({hasText:'CPV2 D SYNTH SECOND'});
  await secondCard.waitFor({timeout:30000});
  const options=async loc=>loc.locator('option').evaluateAll(opts=>opts.map(o=>o.value).sort());
  record('patient filter options only current authorized projection',JSON.stringify(await options(patientFilter))===JSON.stringify(['',String(fixture.local.patient_id),String(second.patient_id)].sort()));
  record('practitioner filter options only current authorized projection',JSON.stringify(await options(practitionerFilter))===JSON.stringify(['',String(fixture.local.practitioner_id),String(second.practitioner_id)].sort()));
  await patientFilter.selectOption(String(second.patient_id));
  record('filter second patient isolates exact job',await secondCard.isVisible()&&await card.count()===0);
  await practitionerFilter.selectOption(String(fixture.local.practitioner_id));
  record('combined disjoint filters show empty state',await view.getByText('Aucun travail pour ces filtres.',{exact:true}).isVisible()&&await view.locator('article').count()===0);
  await patientFilter.selectOption('');
  record('practitioner filter isolates original job',await card.isVisible()&&await secondCard.count()===0);
  await practitionerFilter.selectOption('');
  record('reset filters restores both authorized jobs',await card.isVisible()&&await secondCard.isVisible());
  await shot(pocket,'cpv2-02d-filter-all');
  await patientFilter.selectOption(String(fixture.local.patient_id));
  record('filter original patient retains canonical job',await card.isVisible()&&await secondCard.count()===0);
  await shot(pocket,'cpv2-02d-filter-patient');
  for(const width of [390,430,768,1280]){
   enter('viewport-'+width);
   await pocket.setViewportSize({width,height:844});
   await card.scrollIntoViewIfNeeded();
   const layout=await card.evaluate(el=>{
    const button=el.querySelector('button'),r=button?.getBoundingClientRect();
    return {overflow:document.documentElement.scrollWidth>window.innerWidth+1||el.scrollWidth>el.clientWidth+1,target:!!r&&r.height>=44&&r.width>=44};
   });
   record('viewport '+width+' no overflow and 44px target',!layout.overflow&&layout.target);
   await shot(pocket,'cpv2-02d-lab-after-'+width);
  }
  // Exercise actual theme tokens and 200% text on the rendered Pocket route.
  // Test-only style changes are restored; this is text resizing, not native browser zoom.
  enter('theme-and-text-matrix');
  const originalTheme=await pocket.evaluate(()=>document.documentElement.getAttribute('data-theme'));
  const themes=['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast'];
  const theme=async name=>pocket.evaluate(name=>{
   if(name==='default')document.documentElement.removeAttribute('data-theme');
   else document.documentElement.setAttribute('data-theme',name);
  },name);
  const layoutCheck=async()=>view.evaluate(root=>{
   const box=root.getBoundingClientRect();
   const elements=[...root.querySelectorAll('p,h2,span,button,select')];
   const button=root.querySelector('article button');
   const target=button?.getBoundingClientRect();
   return box.width>0&&box.width<=721&&document.documentElement.scrollWidth<=innerWidth+1
    &&elements.every(el=>{
     const r=el.getBoundingClientRect();
     return r.width>0&&r.left>=box.left-1&&r.right<=box.right+1
      &&(!el.clientWidth||el.scrollWidth<=el.clientWidth+1)
      &&(!el.clientHeight||el.scrollHeight<=el.clientHeight+1);
    })&&!!target&&target.width>=44&&target.height>=44&&[...root.querySelectorAll('select')].every(el=>el.getBoundingClientRect().height>=44);
  });
  // Independent raster oracle: sample the actual composited background beneath
  // each text range. Only glyph fill is hidden temporarily; surfaces stay intact.
  const rasterOracle=String.raw`
import io,json,math,sys
from PIL import Image
def lum(rgb):
    vals=[c/255 for c in rgb]
    return sum(w*(v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),vals))
def ratio(fg,bg):
    a,b=lum(fg),lum(bg)
    return (max(a,b)+.05)/(min(a,b)+.05)
assert abs(ratio((0,0,0),(255,255,255))-21)<1e-9
assert ratio((255,255,255),(255,255,255))==1
meta=json.loads(sys.argv[1])
img=Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGB')
assert abs(img.width-meta['width'])<=2 and abs(img.height-meta['height'])<=2
fg=meta['fg']
assert len(fg)==3 and all(0<=v<=255 for v in fg)
minimum=21.0
count=0
for rect in meta['rects']:
    x0,y0,x1,y1=rect
    left=max(0,math.floor(x0));top=max(0,math.floor(y0))
    right=min(img.width,math.ceil(x1));bottom=min(img.height,math.ceil(y1))
    assert right>left and bottom>top
    for bg in set(img.crop((left,top,right,bottom)).getdata()):
        minimum=min(minimum,ratio(fg,bg))
    count+=(right-left)*(bottom-top)
assert count>0
print(json.dumps(dict(min=minimum,pixels=count)))
`;
  const contrastCheck=async()=>{
   const measured=[],errors=[];
   const locators=view.locator('p,h2,span,button');
   const count=await locators.count();
   for(let index=0;index<count;index++){
    const el=locators.nth(index);
    if(!(await el.isVisible()))continue;
    if(!(await el.innerText()).trim())continue;
    await el.scrollIntoViewIfNeeded();
    const meta=await el.evaluate(node=>{
     const st=getComputedStyle(node),box=node.getBoundingClientRect();
     const m=/^rgb\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)$/.exec(st.webkitTextFillColor||st.color);
     const walker=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
     const rects=[];let text;
     while((text=walker.nextNode())){
      if(!text.textContent.trim())continue;
      const range=document.createRange();range.selectNodeContents(text);
      for(const r of range.getClientRects()){
       if(r.width<=0||r.height<=0)continue;
       // Prove actual foreground hit-testing, not an obscured screenshot.
       const x=(r.left+r.right)/2,y=(r.top+r.bottom)/2;
       const hit=document.elementFromPoint(x,y);
       if(!hit||!node.contains(hit))return {error:'text-obscured',tag:node.tagName};
       rects.push([r.left-box.left,r.top-box.top,r.right-box.left,r.bottom-box.top]);
      }
     }
     if(!m||!rects.length||st.textShadow!=='none'||parseFloat(st.webkitTextStrokeWidth||'0')!==0)return {error:'unsupported-text-rendering',tag:node.tagName,color:st.color,fill:st.webkitTextFillColor};
     for(let p=node;p;p=p.parentElement)if(Number(getComputedStyle(p).opacity)!==1)return {error:'ancestor-opacity',tag:node.tagName};
     return {tag:node.tagName,fg:m.slice(1).map(Number),width:box.width,height:box.height,rects,style:node.getAttribute('style')};
    });
    if(meta.error){errors.push({index,...meta});continue}
    let bytes;
    try{
     await el.evaluate(node=>node.style.setProperty('-webkit-text-fill-color','transparent','important'));
     // Assert the glyph fill was hidden without altering box geometry.
     const hidden=await el.evaluate(node=>getComputedStyle(node).webkitTextFillColor);
     assert(hidden==='rgba(0, 0, 0, 0)'||hidden==='transparent','glyph fill not transparent');
     bytes=await el.screenshot({animations:'disabled',scale:'css',timeout:10000});
    }finally{
     await el.evaluate((node,style)=>{if(style===null)node.removeAttribute('style');else node.setAttribute('style',style)},meta.style);
    }
    const raster=JSON.parse(execFileSync(process.env.DC_PYTHON,['-B','-c',rasterOracle,JSON.stringify(meta)],{input:bytes,encoding:'utf8',timeout:10000}).trim());
    measured.push({index,tag:meta.tag,fg:meta.fg,...raster});
   }
   const min=measured.length?Math.min(...measured.map(m=>m.min)):null;
   return {pass:errors.length===0&&measured.length>0&&min!==null&&min>=4.5,min,measured,errors};
  };
  try{
   for(const name of themes){
    await theme(name);
    for(const width of [390,1280]){
     await pocket.setViewportSize({width,height:844});
     await card.scrollIntoViewIfNeeded();
     record('theme '+name+' '+width+' readable bounded layout',await layoutCheck());
     // Wait for the real route's fade-in to settle before computing contrast.
     await pocket.waitForFunction(()=>{
      const root=document.querySelector('[data-mobile-lab]');
      if(!root)return false;
      for(let el=root;el;el=el.parentElement)if(Number(getComputedStyle(el).opacity)!==1)return false;
      return true;
     },{},{timeout:10000});
     await pocket.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
     const contrast=await contrastCheck();
     await card.scrollIntoViewIfNeeded();
     console.log('CPV2_02D_CONTRAST '+JSON.stringify({theme:name,width,...contrast}));
     record('theme '+name+' '+width+' text contrast at least 4.5:1',contrast.pass);
     await shot(pocket,'cpv2-02d-theme-'+name+'-'+width);
    }
   }
   for(const name of ['default','dark']){
    await theme(name);
    for(const width of [390,430,768,1280]){
     await pocket.setViewportSize({width,height:844});
     const elements=await view.locator('p,h2,span,button,select').elementHandles();
     const previous=[];
     try{
      for(const el of elements){
       const old=await el.evaluate(node=>({style:node.getAttribute('style'),font:parseFloat(getComputedStyle(node).fontSize)}));
       previous.push({el,old});
       await el.evaluate((node,font)=>{node.style.fontSize=(font*2)+'px';node.style.lineHeight='1.35';},old.font);
      }
      const sizes=await Promise.all(previous.map(({el,old})=>el.evaluate((node,font)=>Math.abs(parseFloat(getComputedStyle(node).fontSize)-font*2)<0.1,old.font)));
      await card.scrollIntoViewIfNeeded();
      record('text 200% '+name+' '+width+' readable bounded layout',sizes.every(Boolean)&&await layoutCheck());
      const cta=card.getByRole('button',{name:'Copier le brouillon',exact:true});
      await cta.click({trial:true,timeout:10000});
      record('text 200% '+name+' '+width+' CTA reachable by real hit test',await cta.evaluate(el=>{
       const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
       return !!hit&&el.contains(hit)&&r.width>=44&&r.height>=44;
      }));
      await shot(pocket,'cpv2-02d-text200-'+name+'-'+width);
     }finally{
      for(const {el,old} of previous)await el.evaluate((node,style)=>{if(style===null)node.removeAttribute('style');else node.setAttribute('style',style);},old.style);
      for(const el of elements)await el.dispose();
     }
    }
   }
  }finally{
   await pocket.evaluate(value=>{if(value===null)document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme',value);},originalTheme);
  }
  await pocket.setViewportSize({width:390,height:844});
  enter('clipboard');
  await pocket.context().grantPermissions(['clipboard-read','clipboard-write'],{origin:new URL(pocket.url()).origin});
  await card.getByRole('button',{name:'Copier le brouillon',exact:true}).click();
  await pocket.waitForFunction(async id=>{try{return (await navigator.clipboard.readText()).includes('Patient: P'+id+'\n')}catch{return false}},fixture.local.patient_id,{timeout:10000});
  record('clipboard contains only intended synthetic draft',await pocket.evaluate(async()=> (await navigator.clipboard.readText()).includes('CPV2 D SYNTH LOCAL')));
  await pocket.evaluate(()=>navigator.clipboard.writeText(''));
  record('draft not marked sent',await card.getByText('Brouillon',{exact:true}).isVisible());
  record('no lab write or clinical DB delta',mutations.length===0&&JSON.stringify(snapshot())===JSON.stringify(before));
  await shot(pocket,'cpv2-02d-lab-after-draft');
 }catch(error){
  const state=await pocket.evaluate(()=>{
   const summarize=selector=>{
    const el=document.querySelector(selector);
    if(!el)return {present:false};
    const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
    return {present:true,hit:!!hit&&el.contains(hit),width:r.width,height:r.height,expanded:el.getAttribute('aria-expanded')};
   };
   return {more:summarize('[data-mobile-nav-item="more"]'),menu:summarize('[data-mobile-more-menu]'),lab:summarize('[data-mobile-more-item="lab"]'),view:!!document.querySelector('[data-mobile-lab]'),online:navigator.onLine,visibility:document.visibilityState,focus:document.hasFocus(),rights:document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')??null};
  }).catch(()=>null);
  const diagnostic={phase,errorType:error?.name??'Error',state};
  fs.writeFileSync(path.join(evidence,'cpv2-02d-ui-diagnostic.json'),JSON.stringify(diagnostic,null,2));
  console.log('CPV2_02D_DIAGNOSTIC '+JSON.stringify(diagnostic));
  await shot(pocket,'cpv2-02d-lab-failure').catch(()=>{});
  throw error;
 }finally{
  pocket.off('request',watch);
  await pocket.setViewportSize({width:390,height:844});
  fs.writeFileSync(path.join(evidence,'cpv2-02d-ui-results.json'),JSON.stringify(results,null,2));
 }
}

/** Independent real Pocket pairing on WebKit, same isolated backend and fixtures.
 *  No Chromium storage import, no mock, no native Safari or clipboard claim. */
export async function qualifyPocketLabWebKit({c,C,shot}){
 const evidence=process.env.DC_EVIDENCE;
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
 const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
 assert.equal(req('playwright-core/package.json').version,'1.61.0');
 const {webkit,devices}=req('playwright-core');
 const origin='https://digitalcrown.local:8005';
 const results=[],writes=[];
 const record=(label,ok)=>{results.push({label,pass:!!ok});console.log('CPV2_02D_WEBKIT_CASE '+JSON.stringify(results.at(-1)));assert(ok,label)};
 let browser,context,page,tunnel,iosContext,phase='launch';
 const sockets=new Set();let connects=0,deniedConnects=0;
 const network=[];
 const safePath=url=>{try{const u=new URL(url);return u.origin===origin?u.pathname.replace(/\/\d+(?=\/|$)/g,'/:id'):'other-origin'}catch{return 'unparseable'}};
 try{
  // A loopback-only CONNECT tunnel avoids .local/mDNS resolution inside
  // WebKit's network process. It cannot reach any other destination.
  tunnel=http.createServer((req,res)=>res.writeHead(403).end());
  tunnel.on('connection',socket=>{sockets.add(socket);socket.on('close',()=>sockets.delete(socket));socket.on('error',()=>{});});
  tunnel.on('connect',(req,client,head)=>{
   if(req.url!=='digitalcrown.local:8005'){deniedConnects++;client.end('HTTP/1.1 403 Forbidden\r\n\r\n');return}
   const upstream=net.connect(8005,'127.0.0.1');
   sockets.add(upstream);upstream.on('close',()=>sockets.delete(upstream));
   upstream.on('error',()=>client.destroy());client.on('error',()=>upstream.destroy());
   upstream.once('connect',()=>{connects++;client.write('HTTP/1.1 200 Connection Established\r\n\r\n');if(head.length)upstream.write(head);client.pipe(upstream);upstream.pipe(client)});
  });
  await new Promise((resolve,reject)=>{tunnel.once('error',reject);tunnel.listen(0,'127.0.0.1',resolve)});
  browser=await webkit.launch({headless:true,proxy:{server:'http://127.0.0.1:'+tunnel.address().port}});
  // Ephemeral self-signed certificate in loopback-only LAB. Not a TLS-trust test.
  // Exercise the intentionally fail-closed iOS Safari (not installed) branch
  // separately. Never fake standalone or import a Chromium session.
  phase='ios-install-guard';
  iosContext=await browser.newContext({...devices['iPhone 13'],ignoreHTTPSErrors:true,serviceWorkers:'block'});
  await iosContext.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  const iosPage=await iosContext.newPage();let iosClaims=0;
  iosPage.on('request',r=>{if(new URL(r.url()).pathname==='/api/mobile/claim-token')iosClaims++});
  const iosReply=await iosPage.goto(origin+'/mobile/onboarding',{waitUntil:'domcontentloaded',timeout:30000});
  assert(iosReply&&iosReply.status()===200);
  await iosPage.locator('[data-dc-pocket-install-first]').waitFor({timeout:30000});
  record('WebKit iOS browser requires Pocket installation',await iosPage.evaluate(()=>/iphone|ipad|ipod/i.test(navigator.userAgent)&&!matchMedia('(display-mode: standalone)').matches&&navigator.standalone!==true));
  record('WebKit iOS guard disables claim without request',await iosPage.getByLabel("Code d'appairage à 6 chiffres").isDisabled()&&await iosPage.getByRole('button',{name:"Valider le code d'appairage"}).isDisabled()&&iosClaims===0);
  await shot(iosPage,'cpv2-02d-webkit-ios-install-guard');
  await iosContext.close();iosContext=undefined;
  phase='desktop-context';
  // Genuine desktop WebKit user agent, narrow viewport, no emulated installed PWA.
  context=await browser.newContext({viewport:{width:390,height:844},isMobile:false,hasTouch:false,deviceScaleFactor:1,ignoreHTTPSErrors:true,serviceWorkers:'block'});
  await context.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  page=await context.newPage();
  page.on('request',r=>{if(/^\/api\/mobile\/lab-jobs(?:\/|$)/.test(new URL(r.url()).pathname)&&!['GET','HEAD','OPTIONS'].includes(r.method()))writes.push(r.method())});
  page.on('requestfailed',r=>{if(network.length<30)network.push({path:safePath(r.url()),kind:'requestfailed',error:(r.failure()?.errorText||'').match(/ERR_[A-Z_]+|NS_ERROR_[A-Z_]+|SSL|TLS|certificate|connection|resolve|cancelled/i)?.[0]??'other'})});
  page.on('response',r=>{if(network.length<30&&r.request().isNavigationRequest())network.push({path:safePath(r.url()),kind:'navigation',status:r.status()})});
  phase='pairing-issue';
  const issue=await fetch('http://127.0.0.1:8008/api/mobile/bridge-pairing',{method:'POST',headers:{...C,'Content-Type':'application/json'},body:JSON.stringify({target_user_id:c.employer_id,destination:'agenda'}),signal:AbortSignal.timeout(20000)});
  assert.equal(issue.status,200);
  const issued=await issue.json();assert.equal(issued.contains_patient_data,false);
  phase='pairing-navigation';
  const navigation=await page.goto(origin+'/mobile/onboarding',{waitUntil:'domcontentloaded',timeout:30000});
  assert(navigation&&navigation.status()===200&&connects>0,'WebKit loopback HTTPS navigation not established');
  phase='pairing-form';
  const code=page.getByLabel("Code d'appairage à 6 chiffres");
  await code.waitFor({timeout:30000});
  const submit=page.getByRole('button',{name:"Valider le code d'appairage"});
  const env=await page.evaluate(()=>({online:navigator.onLine,ios:/iphone|ipad|ipod/i.test(navigator.userAgent),secure:window.isSecureContext,installGuard:!!document.querySelector('[data-dc-pocket-install-first]'),indexedDB:typeof indexedDB!=='undefined',random:typeof crypto?.getRandomValues==='function'}));
  console.log('CPV2_02D_WEBKIT_ENV '+JSON.stringify(env));
  assert(env.online&&!env.ios&&env.secure&&!env.installGuard&&env.indexedDB&&env.random,'WebKit desktop context preconditions');
  assert(await code.isEnabled(),'pairing input disabled');
  await code.fill(issued.token_code);
  await page.waitForFunction(()=>{const el=document.querySelector('button[aria-label="Valider le code d\'appairage"]');return !!el&&!el.disabled},{},{timeout:10000});
  phase='pairing-claim';
  await submit.click({trial:true,timeout:10000});
  const [claim]=await Promise.all([
   page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:30000}),
   submit.click({timeout:10000})
  ]);
  record('WebKit real ECDH claim',claim.status()===200);
  phase='pairing-rights';
  const shell=page.locator('[data-dc-mobile-shell]');
  await shell.waitFor({timeout:45000});
  await page.bringToFront();
  await page.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready'&&!!window.isSecureContext,{},{timeout:30000});
  record('WebKit paired rights and secure context',true);
  phase='lab';
  const more=shell.locator('[data-mobile-nav-item="more"]');
  await more.click({timeout:30000});
  const nav=page.locator('[data-mobile-more-item="lab"]');
  await nav.waitFor({timeout:15000});
  const [response]=await Promise.all([
   page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/lab-jobs'&&r.request().method()==='GET',{timeout:30000}),
   nav.click({timeout:15000})
  ]);
  record('WebKit real lab GET',response.status()===200);
  const body=await response.json();
  record('WebKit encrypted projection and no-store',Object.keys(body).length===1&&typeof body.payload==='string'&&(await response.headerValue('cache-control'))==='no-store');
  const view=page.locator('[data-mobile-lab]');
  const card=view.locator('article').filter({hasText:'CPV2 D SYNTH LOCAL'});
  await card.waitFor({timeout:30000});
  const expected=JSON.parse(execFileSync(process.env.DC_PYTHON,['-B','-c',[
   'import json,sys',
   'from backend import database,models',
   'with database.SessionLocal() as db:',
   ' p=db.get(models.Patient,int(sys.argv[1]))',
   ' u=db.get(models.User,p.employer_id)',
   ' print(json.dumps({"patient":f"{p.prenom} {p.nom}".strip(),"practitioner":u.nom_complet}))'
  ].join('\n'),String(c.id)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  record('WebKit canonical patient',(await card.locator('[data-lab-patient]').innerText())===expected.patient);
  record('WebKit canonical practitioner',(await card.locator('[data-lab-practitioner]').innerText())==='Praticien : '+expected.practitioner);
  record('WebKit foreign order absent',await view.getByText('CPV2 D SYNTH FOREIGN',{exact:false}).count()===0);
  record('WebKit draft status',await card.getByText('Brouillon',{exact:true}).isVisible());
  const cta=card.getByRole('button',{name:'Copier le brouillon',exact:true});
  const check=async()=>{
   await cta.click({trial:true,timeout:10000});
   return view.evaluate(root=>{
    const box=root.getBoundingClientRect(),button=root.querySelector('article button'),r=button?.getBoundingClientRect();
    const hit=r&&document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    return box.width>0&&box.width<=721&&document.documentElement.scrollWidth<=innerWidth+1&&!!hit&&button.contains(hit)&&r.width>=44&&r.height>=44&&root.scrollWidth<=root.clientWidth+1;
   });
  };
  phase='responsive';
  for(const width of [390,430,768,1280]){
   await page.setViewportSize({width,height:844});
   record('WebKit responsive and CTA '+width,await check());
   await shot(page,'cpv2-02d-webkit-'+width);
  }
  phase='text200';
  for(const theme of ['default','dark']){
   await page.evaluate(value=>{if(value==='default')document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme',value)},theme);
   for(const width of [390,1280]){
    await page.setViewportSize({width,height:844});
    const elements=await view.locator('p,h2,span,button,select').elementHandles(),previous=[];
    try{
     for(const el of elements){
      const old=await el.evaluate(node=>({style:node.getAttribute('style'),font:parseFloat(getComputedStyle(node).fontSize)}));previous.push({el,old});
      await el.evaluate((node,font)=>{node.style.fontSize=(font*2)+'px';node.style.lineHeight='1.35'},old.font);
     }
     const sizes=await Promise.all(previous.map(({el,old})=>el.evaluate((node,font)=>Math.abs(parseFloat(getComputedStyle(node).fontSize)-font*2)<.1,old.font)));
     record('WebKit 200% text and reachable CTA '+theme+' '+width,sizes.every(Boolean)&&await check());
     await shot(page,'cpv2-02d-webkit-text200-'+theme+'-'+width);
    }finally{
     for(const {el,old} of previous)await el.evaluate((node,style)=>{if(style===null)node.removeAttribute('style');else node.setAttribute('style',style)},old.style);
     for(const el of elements)await el.dispose();
    }
   }
  }
  record('WebKit read-only lab requests',writes.length===0);
 }catch(error){
  const message=String(error?.message??'');
  const state=page?await page.evaluate(()=>({online:navigator.onLine,offlineBanner:!!document.querySelector('[data-offline-queue-viewer]'),secure:window.isSecureContext,ios:/iphone|ipad|ipod/i.test(navigator.userAgent),installGuard:!!document.querySelector('[data-dc-pocket-install-first]'),inputDisabled:document.querySelector('input[aria-label="Code d\'appairage à 6 chiffres"]')?.disabled??null,cryptoError:document.body.innerText.includes('module cryptographique indisponible'),alreadyPaired:document.body.innerText.includes('déjà lié à un cabinet'),rights:document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')??null})).catch(()=>null):null;
  const diagnostic={phase,errorType:error?.name??'Error',category:message.match(/ERR_[A-Z_]+|NS_ERROR_[A-Z_]+|SSL|TLS|certificate|connection|resolve|timeout|cancelled|loopback HTTPS navigation|pairing input disabled|desktop context preconditions/i)?.[0]??'other',connects,deniedConnects,network,state};
  fs.writeFileSync(path.join(evidence,'cpv2-02d-webkit-diagnostic.json'),JSON.stringify(diagnostic,null,2));
  console.log('CPV2_02D_WEBKIT_FAILURE '+JSON.stringify(diagnostic));
  if(page)await shot(page,'cpv2-02d-webkit-failure').catch(()=>{});
  throw error;
 }finally{
  if(iosContext)await iosContext.close().catch(()=>{});
  if(context)await context.close().catch(()=>{});
  if(browser)await browser.close().catch(()=>{});
  for(const socket of sockets)socket.destroy();
  if(tunnel)await new Promise(resolve=>tunnel.close(()=>resolve()));
  fs.writeFileSync(path.join(evidence,'cpv2-02d-webkit-results.json'),JSON.stringify(results,null,2));
 }
}

// Native browser tab zoom, not CSS zoom, CDP pageScaleFactor or device emulation.
// Runs a new, independently paired actual Pocket in an isolated Chromium profile.
export async function qualifyPocketLabNativeZoom({c,C,shot}){
 const evidence=process.env.DC_EVIDENCE,lab=process.env.DC_LAB_ROOT;
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DISPLAY);
 const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
 assert.equal(req('playwright-core/package.json').version,'1.61.0');
 const {chromium}=req('playwright-core');
 const origin='https://digitalcrown.local:8005';
 const extension=path.join(lab,'lab-native-zoom-extension');
 fs.mkdirSync(extension,{mode:0o700});
 fs.writeFileSync(path.join(extension,'manifest.json'),JSON.stringify({manifest_version:3,name:'Local Pocket native zoom probe',version:'1.0',permissions:['tabs'],host_permissions:[origin+'/*'],background:{service_worker:'worker.js'}}));
 fs.writeFileSync(path.join(extension,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
 const results=[],writes=[],measurements=[];
 const record=(label,ok)=>{results.push({label,pass:!!ok});console.log('CPV2_02D_NATIVE_ZOOM_CASE '+JSON.stringify(results.at(-1)));assert(ok,label)};
 let ctx,page,phase='launch';
 try{
  ctx=await chromium.launchPersistentContext(path.join(lab,'lab-native-zoom-profile'),{headless:false,viewport:null,args:[
   '--disable-extensions-except='+extension,'--load-extension='+extension,'--window-size=1280,900','--force-device-scale-factor=1',
   '--disable-background-networking','--disable-sync','--disable-quic','--no-proxy-server',
   '--host-resolver-rules=MAP digitalcrown.local 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
   '--ignore-certificate-errors-spki-list='+process.env.DC_TLS_SPKI
  ]});
  await ctx.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
  page=ctx.pages()[0]||await ctx.newPage();
  page.on('request',r=>{if(/^\/api\/mobile\/lab-jobs(?:\/|$)/.test(new URL(r.url()).pathname)&&!['GET','HEAD','OPTIONS'].includes(r.method()))writes.push(r.method())});
  phase='pairing';
  const issue=await fetch('http://127.0.0.1:8008/api/mobile/bridge-pairing',{method:'POST',headers:{...C,'Content-Type':'application/json'},body:JSON.stringify({target_user_id:c.employer_id,destination:'agenda'}),signal:AbortSignal.timeout(20000)});
  assert.equal(issue.status,200);
  const issued=await issue.json();assert.equal(issued.contains_patient_data,false);
  await page.goto(origin+'/mobile/onboarding');
  const code=page.getByLabel("Code d'appairage à 6 chiffres");
  await code.waitFor({timeout:30000});await code.fill(issued.token_code);
  const [claim]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:30000}),page.getByRole('button',{name:"Valider le code d'appairage"}).click({timeout:15000})]);
  record('native zoom real independent ECDH claim',claim.status()===200);
  const shell=page.locator('[data-dc-mobile-shell]');
  await page.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready'&&window.isSecureContext,{},{timeout:45000});
  record('native zoom secure paired rights',true);
  await page.bringToFront();
  await shell.locator('[data-mobile-nav-item="more"]').click({timeout:15000});
  const [res]=await Promise.all([page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/lab-jobs'&&r.request().method()==='GET',{timeout:30000}),page.locator('[data-mobile-more-item="lab"]').click({timeout:15000})]);
  const body=await res.json();
  record('native zoom real encrypted Labo GET',res.status()===200&&Object.keys(body).length===1&&typeof body.payload==='string'&&(await res.headerValue('cache-control'))==='no-store');
  const view=page.locator('[data-mobile-lab]'),card=view.locator('article').filter({hasText:'CPV2 D SYNTH LOCAL'}),second=view.locator('article').filter({hasText:'CPV2 D SYNTH SECOND'});
  await card.waitFor({timeout:30000});await second.waitFor({timeout:30000});
  const patient=view.getByRole('combobox',{name:'Filtrer par patient'}),practitioner=view.getByRole('combobox',{name:'Filtrer par praticien'}),cta=card.getByRole('button',{name:'Copier le brouillon',exact:true});
  const zoom=factor=>worker.evaluate(async ({origin,factor})=>{
   const tabs=(await chrome.tabs.query({})).filter(t=>t.url&&new URL(t.url).origin===origin);
   if(tabs.length!==1||tabs[0].id===undefined)throw Error('exact LAB tab missing');
   if(factor!==null)await chrome.tabs.setZoom(tabs[0].id,factor);
   return chrome.tabs.getZoom(tabs[0].id);
  },{origin,factor});
  const measure=()=>page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,client:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth}));
  phase='native-baseline';
  assert.equal(await zoom(1),1);await page.waitForFunction(()=>Math.abs(devicePixelRatio-1)<.01);
  const before=await measure();measurements.push({zoom:1,...before});
  record('native 100 percent readback and desktop viewport',await zoom(null)===1&&before.width>=1000&&before.width<=1600&&before.scroll<=before.client+1);
  await shot(page,'cpv2-02d-native100');
  phase='native-200';
  assert.equal(await zoom(2),2);
  await page.waitForFunction(w=>Math.abs(devicePixelRatio-2)<.01&&innerWidth<=w/1.85&&innerWidth>=w/2.15,before.width,{timeout:15000});
  const after=await measure();measurements.push({zoom:2,...after});
  record('native 200 percent readback DPR and CSS viewport halved',await zoom(null)===2&&before.width/after.width>=1.85&&before.width/after.width<=2.15&&after.dpr/before.dpr>=1.99&&after.dpr/before.dpr<=2.01);
  const reachable=async control=>{
   await control.click({trial:true,timeout:10000});
   return control.evaluate(el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return !!hit&&el.contains(hit)&&r.width>=44&&r.height>=44});
  };
  const layout=()=>view.evaluate(root=>{const r=root.getBoundingClientRect();return r.width>0&&r.width<=721&&root.scrollWidth<=root.clientWidth+1&&document.documentElement.scrollWidth<=document.documentElement.clientWidth+1});
  for(const theme of ['default','dark']){
   phase='native-'+theme;
   await page.evaluate(t=>{if(t==='default')document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme',t)},theme);
   record('native 200 '+theme+' reflow and filter controls reachable',await zoom(null)===2&&await layout()&&await reachable(patient)&&await reachable(practitioner));
   await shot(page,'cpv2-02d-native200-'+theme+'-filters');
   record('native 200 '+theme+' draft action reachable',await reachable(cta)&&await zoom(null)===2);
   await shot(page,'cpv2-02d-native200-'+theme+'-draft');
  }
  phase='native-filter';
  await patient.scrollIntoViewIfNeeded();
  await patient.focus();
  await page.keyboard.press('Home');await page.keyboard.press('ArrowDown');
  await page.waitForFunction(()=>document.querySelector('[data-lab-filters] select')?.value!=='');
  record('native 200 keyboard patient filter retains one authorized job',await view.locator('article').count()===1&&await zoom(null)===2);
  await patient.selectOption('');
  record('native 200 filter reset restores both jobs',await card.isVisible()&&await second.isVisible());
  phase='restore';
  assert.equal(await zoom(1),1);
  await page.waitForFunction(w=>Math.abs(devicePixelRatio-1)<.01&&Math.abs(innerWidth-w)<=2,before.width,{timeout:15000});
  const restored=await measure();measurements.push({zoom:1,...restored});
  record('native zoom restored to original viewport',await zoom(null)===1&&Math.abs(restored.width-before.width)<=2);
  record('native zoom no Labo write or foreign command',writes.length===0&&await view.getByText('CPV2 D SYNTH FOREIGN',{exact:false}).count()===0);
 }catch(error){
  console.log('CPV2_02D_NATIVE_ZOOM_FAILURE '+JSON.stringify({phase,errorType:error?.name??'Error',measurements}));
  if(page)await shot(page,'cpv2-02d-native-failure').catch(()=>{});
  throw error;
 }finally{
  if(ctx)await ctx.close().catch(()=>{});
  fs.writeFileSync(path.join(evidence,'cpv2-02d-native-zoom-results.json'),JSON.stringify(results,null,2));
  fs.writeFileSync(path.join(evidence,'cpv2-02d-native-zoom-measurements.json'),JSON.stringify(measurements,null,2));
 }
}
