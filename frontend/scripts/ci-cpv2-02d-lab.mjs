import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {execFileSync} from 'node:child_process';

// Existing paired Pocket, real HTTPS/API, disposable SQLCipher. No preview or mock.
export async function qualifyPocketLab({pocket,shell,c,b,shot}) {
 const results=[];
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
  await pocket.bringToFront();
  await pocket.waitForFunction(()=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')==='ready',{},{timeout:30000});
  await shell.locator('[data-mobile-nav-item="more"]').click({timeout:30000});
  const nav=pocket.locator('[data-mobile-more-item="lab"]');
  await nav.waitFor({state:'visible',timeout:15000});
  const reply=pocket.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/lab-jobs'&&r.request().method()==='GET',{timeout:30000});
  await nav.click({timeout:15000});
  const res=await reply;
  record('real Pocket lab GET 200',res.status()===200);
  const body=await res.json();
  record('encrypted lab projection',Object.keys(body).length===1&&typeof body.payload==='string');
  record('no-store response',(await res.headerValue('cache-control'))==='no-store');
  const view=pocket.locator('[data-mobile-lab]');
  const card=view.locator('article').filter({hasText:'CPV2 D SYNTH LOCAL'});
  await card.waitFor({state:'visible',timeout:30000});
  record('patient bound to canonical command',(await card.locator('[data-lab-patient]').innerText())===fixture.local.patient_name);
  record('practitioner bound to canonical act',(await card.locator('[data-lab-practitioner]').innerText())==='Praticien : '+fixture.local.practitioner_name);
  record('foreign order absent',await view.getByText('CPV2 D SYNTH FOREIGN',{exact:false}).count()===0);
  record('draft status before clipboard',await card.getByText('Brouillon',{exact:true}).isVisible());
  for(const width of [390,430,768,1280]){
   await pocket.setViewportSize({width,height:844});
   await card.scrollIntoViewIfNeeded();
   const layout=await card.evaluate(el=>{
    const button=el.querySelector('button'),r=button?.getBoundingClientRect();
    return {overflow:document.documentElement.scrollWidth>window.innerWidth+1||el.scrollWidth>el.clientWidth+1,target:!!r&&r.height>=44&&r.width>=44};
   });
   record('viewport '+width+' no overflow and 44px target',!layout.overflow&&layout.target);
   await shot(pocket,'cpv2-02d-lab-after-'+width);
  }
  await pocket.setViewportSize({width:390,height:844});
  await pocket.context().grantPermissions(['clipboard-read','clipboard-write'],{origin:new URL(pocket.url()).origin});
  await card.getByRole('button',{name:'Copier le brouillon',exact:true}).click();
  await pocket.waitForFunction(async id=>{try{return (await navigator.clipboard.readText()).includes('Patient: P'+id+'\n')}catch{return false}},fixture.local.patient_id,{timeout:10000});
  record('clipboard contains only intended synthetic draft',await pocket.evaluate(async()=> (await navigator.clipboard.readText()).includes('CPV2 D SYNTH LOCAL')));
  await pocket.evaluate(()=>navigator.clipboard.writeText(''));
  record('draft not marked sent',await card.getByText('Brouillon',{exact:true}).isVisible());
  record('no lab write or clinical DB delta',mutations.length===0&&JSON.stringify(snapshot())===JSON.stringify(before));
  await shot(pocket,'cpv2-02d-lab-after-draft');
 }finally{
  pocket.off('request',watch);
  await pocket.setViewportSize({width:390,height:844});
  fs.writeFileSync(path.join(evidence,'cpv2-02d-ui-results.json'),JSON.stringify(results,null,2));
 }
}
