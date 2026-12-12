import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';

// Runs inside the existing authenticated Pocket browser FUE. No alternate app,
// credentials injection, mock endpoints or patient data outside the synthetic DB.
export async function qualifyPocketWrites({pocket, shell, c, b, C, dateKey, httpCall, jsonHeaders, jsonBody, mark, shot}) {
 const fixture={nom:'CPV2-SYNTHETIC',prenom:'Pocketwrite',date_naissance:'2001-02-03',sexe:'M'};
 const day=new Date(dateKey+'T12:00:00Z');day.setUTCDate(day.getUTCDate()+7);
 const date=day.toISOString().slice(0,10);
 const endpoint=(r,path)=>new URL(r.url()).pathname===path&&r.request().method()==='POST';
 const launcher=pocket.getByRole('button',{name:'Ouvrir les actions rapides',exact:true});
 const hub=pocket.locator('[data-mobile-quick-action-hub]');
 // Capability refresh deliberately denies all until the new snapshot is checked.
 // Use the same continuous-ready criterion as the existing real browser FUE.
 const waitReady=async()=>{
  await pocket.evaluate(()=>{window.__cpv2WriteReadySince=0;});
  await pocket.waitForFunction(()=>{
   const shell=document.querySelector('[data-dc-mobile-shell]');
   const launcher=document.querySelector('button[aria-label="Ouvrir les actions rapides"]');
   const ready=document.visibilityState==='visible'&&document.hasFocus()&&shell?.getAttribute('data-pocket-read-status')==='ready'&&launcher instanceof HTMLButtonElement&&!launcher.disabled;
   if(!ready){window.__cpv2WriteReadySince=0;return false;}
   const now=performance.now();if(!window.__cpv2WriteReadySince)window.__cpv2WriteReadySince=now;
   return now-window.__cpv2WriteReadySince>=750;
  },{},{timeout:20000,polling:'raf'});
 };
 const open=async(name)=>{
  await waitReady();
  await launcher.click({timeout:30000});
  await hub.getByRole('button',{name,exact:true}).waitFor({state:'visible',timeout:10000});
  mark('CPV2 R1 quick hub action visible '+name);
  await hub.getByRole('button',{name,exact:true}).click({timeout:10000});
 };
 await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
 const agenda=pocket.locator('[data-dc-pocket-agenda]');
 await agenda.waitFor({timeout:30000});
 const snapshot=pocket.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===date&&r.status()===200},{timeout:30000});
 await pocket.getByLabel('Choisir la date du planning').fill(date);await snapshot;
 await open('Nouveau patient');
 const form=pocket.locator('[data-mobile-quick-new-patient]');
 await form.getByPlaceholder('Nom',{exact:true}).fill(fixture.nom);
 await form.getByPlaceholder('Prénom',{exact:true}).fill(fixture.prenom);
 await form.locator('input[type=date]').fill(fixture.date_naissance);
 await form.getByRole('button',{name:'Masculin',exact:true}).click();
 await shot(pocket,'cpv2-r1-patient-before');
 const patientReply=pocket.waitForResponse(r=>endpoint(r,'/api/mobile/patients'),{timeout:30000});
 const refreshed=pocket.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===date&&r.status()===200},{timeout:30000});
 await form.getByRole('button',{name:'Créer le patient',exact:true}).click();
 const pr=await patientReply;assert.equal(pr.status(),200);
 const created=await pr.json();assert(Number.isInteger(created.id)&&created.id>0);
 await form.waitFor({state:'hidden',timeout:30000});mark('CPV2 R1 actual Pocket patient creation 200');
 const desktop=await (await httpCall('CPV2 R1 Desktop patient read','/api/patients/'+created.id,{headers:C,status:200})).json();
 assert.equal(desktop.id,created.id);assert.equal(desktop.employer_id,c.employer_id);mark('CPV2 R1 canonical Desktop patient identity and tenant');
 await refreshed;await waitReady();mark('CPV2 R1 post-create snapshot and permissions stable');
 await open('Nouveau RDV');
 const modal=pocket.getByRole('heading',{name:'Nouveau rendez-vous',exact:true}).locator('xpath=../..');
 await modal.waitFor({state:'visible',timeout:10000});mark('CPV2 R1 appointment modal visible');
 const select=modal.locator('select').first();
 await select.locator('option[value="'+created.id+'"]').waitFor({state:'attached',timeout:15000});
 mark('CPV2 R1 new patient available in canonical appointment selector');
 await select.selectOption(String(created.id));
 await modal.locator('input[type=time]').fill('14:00');
 await modal.locator('input[type=number]').fill('30');
 await shot(pocket,'cpv2-r1-appointment-before');
 const appointmentReply=pocket.waitForResponse(r=>endpoint(r,'/api/mobile/appointments'),{timeout:30000});
 await modal.getByRole('button',{name:'Créer le RDV',exact:true}).click();mark('CPV2 R1 appointment submit clicked');
 const ar=await appointmentReply;assert.equal(ar.status(),200);
 const appt=await ar.json();assert(Number.isInteger(appt.id)&&appt.id>0);assert.equal(appt.patient_id,created.id);
 await modal.waitFor({state:'hidden',timeout:30000});
 await agenda.getByRole('button',{name:/Ouvrir le dossier de .*Pocketwrite/i}).waitFor({timeout:30000});
 await shot(pocket,'cpv2-r1-appointment-after');
 mark('CPV2 R1 actual Pocket appointment and refreshed agenda');
 const audit=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
 'import json,sys',
 'from backend import database,models',
 'from datetime import datetime',
 'pid,aid,tenant=map(int,sys.argv[1:4])',
 'date=sys.argv[4]',
 'with database.SessionLocal() as db:',
 ' p=db.query(models.Patient).filter_by(id=pid).one()',
 ' a=db.query(models.Appointment).filter_by(id=aid).one()',
 ' assert database.engine.dialect.driver=="pysqlcipher"',
 ' assert p.employer_id==tenant and a.employer_id==tenant and a.patient_id==pid and a.praticien_id==tenant',
 ' assert a.datetime_start.replace(tzinfo=None)==datetime.fromisoformat(date+"T14:00:00") and a.duration_minutes==30',
 ' assert p.nom.upper()=="CPV2-SYNTHETIC" and p.prenom.lower()=="pocketwrite"',
 ' assert db.query(models.Patient).filter_by(employer_id=tenant,nom=p.nom,prenom=p.prenom).count()==1',
 ' assert db.query(models.Appointment).filter_by(patient_id=pid).count()==1',
 ' assert db.query(models.AuditLog).filter_by(employer_id=tenant,action="CREATE",resource_type="Appointment",resource_id=str(aid)).count()==1',
 ' print(json.dumps({"patient_count":db.query(models.Patient).count(),"appointment_count":db.query(models.Appointment).count()}))'
 ].join('\n'),String(created.id),String(appt.id),String(c.employer_id),date],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
 const before=audit();mark('CPV2 R1 independent SQLCipher identity date practitioner and audit');
 const body={patient_id:created.id,patient_name:'Pocketwrite CPV2-SYNTHETIC',datetime_start:date+'T14:00:00',duration_minutes:30,motif:'Consultation',scheduling_type:'EXACT_TIME'};
 // Reuse the exact bearer from the actual successful browser mutation.
 // Never print the bearer, response body or headers.
 const authorization=await ar.request().headerValue('authorization');
 assert(typeof authorization==='string'&&authorization.startsWith('Bearer '),'real Pocket mutation bearer missing');
 const owner={Authorization:authorization};
 mark('CPV2 R1 actual owner browser session reused');
 await httpCall('CPV2 R1 duplicate patient refused','/api/mobile/patients',{method:'POST',headers:jsonHeaders(owner),body:jsonBody(fixture),status:409});
 await httpCall('CPV2 R1 overlapping appointment refused','/api/mobile/appointments',{method:'POST',headers:jsonHeaders(owner),body:jsonBody(body),status:409});
 await httpCall('CPV2 R1 cross-tenant appointment refused','/api/mobile/appointments',{method:'POST',headers:jsonHeaders(owner),body:jsonBody({...body,patient_id:b.id}),status:403});
 assert.deepEqual(audit(),before);mark('CPV2 R1 no patient or appointment delta after owner negatives');
 // Executed by the existing separate restricted browser after its real claim.
 return async function verifyRestricted(claimResponse) {
  assert.equal(claimResponse.status(),200);
  const claim=await claimResponse.json();
  assert(typeof claim.access_token==='string'&&claim.access_token.length>0,'restricted browser claim bearer missing');
  const denied={Authorization:'Bearer '+claim.access_token};
  await httpCall('CPV2 R1 restricted patient mutation refused','/api/mobile/patients',{method:'POST',headers:jsonHeaders(denied),body:jsonBody({...fixture,prenom:'Deniedwrite'}),status:403});
  assert.deepEqual(audit(),before);mark('CPV2 R1 no patient or appointment delta after all negative cases');
 };
}
