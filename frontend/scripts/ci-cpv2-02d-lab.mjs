import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {execFileSync} from 'node:child_process';

// Existing paired Pocket, real HTTPS/API, disposable SQLCipher. No preview or mock.
export async function qualifyPocketLab({pocket,shell,c,b,shot}) {
 const results=[];
 let phase='fixture';
 const enter=next=>{phase=next;console.log('CPV2_02D_PHASE '+next)};
 const evidence=process.env.DC_EVIDENCE;
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&evidence);
 const record=(label,ok)=>{results.push({label,pass:!!ok});console.log('CPV2_02D_UI_CASE '+JSON.stringify(results.at(-1)));assert(ok,label)};
 const python=(code,...args)=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-B','-c',code,...args.map(String)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
 const fixture=python([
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
   const elements=[...root.querySelectorAll('p,h2,span,button')];
   const button=root.querySelector('article button');
   const target=button?.getBoundingClientRect();
   return box.width>0&&box.width<=721&&document.documentElement.scrollWidth<=innerWidth+1
    &&elements.every(el=>{
     const r=el.getBoundingClientRect();
     return r.width>0&&r.left>=box.left-1&&r.right<=box.right+1
      &&(!el.clientWidth||el.scrollWidth<=el.clientWidth+1)
      &&(!el.clientHeight||el.scrollHeight<=el.clientHeight+1);
    })&&!!target&&target.width>=44&&target.height>=44;
  });
  const contrastCheck=async()=>view.evaluate(root=>{
   // Parse standard computed sRGB directly; do not rely on canvas readback.
   const rgb=value=>{
    const match=/^rgba?\(([^)]+)\)$/.exec(value);
    if(!match)return null;
    const parts=match[1].trim().split(/[,\s/]+/).map(Number);
    if((parts.length!==3&&parts.length!==4)||parts.some(n=>!Number.isFinite(n))||parts.slice(0,3).some(n=>n<0||n>255)||(parts.length===4&&(parts[3]<0||parts[3]>1)))return null;
    return [parts[0],parts[1],parts[2],parts[3]??1];
   };
   const over=(fg,bg)=>fg.slice(0,3).map((x,i)=>x*fg[3]+bg[i]*(1-fg[3])).concat(1);
   const luminance=c=>c.slice(0,3).map(x=>x/255).map(x=>x<=0.04045?x/12.92:((x+0.055)/1.055)**2.4).reduce((sum,x,i)=>sum+x*[0.2126,0.7152,0.0722][i],0);
   const ratio=(a,b)=>{const l1=luminance(a),l2=luminance(b);return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05)};
   if(Math.abs(ratio(rgb('rgb(0, 0, 0)'),rgb('rgb(255, 255, 255)'))-21)>1e-9||ratio(rgb('rgb(255, 255, 255)'),rgb('rgb(255, 255, 255)'))!==1||rgb('rgba(0, 0, 0, 0)')[3]!==0)return {pass:false,min:null,errors:[{reason:'oracle-self-test'}]};
   const errors=[],measured=[];
   const elements=[...root.querySelectorAll('p,h2,span,button')].filter(el=>el.textContent.trim()&&el.getClientRects().length);
   for(const [index,el] of elements.entries()){
    const chain=[];for(let node=el;node;node=node.parentElement)chain.unshift(node);
    const styles=chain.map(node=>{const st=getComputedStyle(node);return {tag:node.tagName,background:st.backgroundColor,image:st.backgroundImage==='none'?'none':'present',opacity:Number(st.opacity),color:st.color}});
    const colors=styles.map(st=>rgb(st.background));
    const base=colors.findLastIndex(c=>c&&c[3]===1);
    const fg=rgb(styles.at(-1).color);
    const fail=reason=>errors.push({index,tag:el.tagName,reason,styles:styles.slice(Math.max(0,base))});
    if(base<0){fail('no-opaque-surface');continue}
    if(styles.some(st=>st.opacity!==1)){fail('ancestor-opacity');continue}
    if(styles.slice(base).some(st=>st.image!=='none')){fail('background-image');continue}
    if(!fg||colors.slice(base).some(c=>!c)){fail('unsupported-computed-color');continue}
    const bg=colors.slice(base+1).reduce((acc,c)=>over(c,acc),colors[base]);
    measured.push({index,tag:el.tagName,ratio:ratio(over(fg,bg),bg),fg:styles.at(-1).color,bg:bg.slice(0,3)});
   }
   const min=measured.length?Math.min(...measured.map(m=>m.ratio)):null;
   return {pass:errors.length===0&&measured.length===elements.length&&min!==null&&min>=4.5,min,measured,errors};
  });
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
     console.log('CPV2_02D_CONTRAST '+JSON.stringify({theme:name,width,...contrast}));
     record('theme '+name+' '+width+' text contrast at least 4.5:1',contrast.pass);
     await shot(pocket,'cpv2-02d-theme-'+name+'-'+width);
    }
   }
   for(const name of ['default','dark']){
    await theme(name);
    for(const width of [390,430,768,1280]){
     await pocket.setViewportSize({width,height:844});
     const elements=await view.locator('p,h2,span,button').elementHandles();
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
