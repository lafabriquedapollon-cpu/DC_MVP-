// Isolated CI-only, real FastAPI/SQLCipher, real desktop sessions and ECDH pairing.
// Synthetic patients only; no token minting, credentials in evidence, or mocked authorization.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync} from 'node:child_process';
import {createHash,randomInt} from 'node:crypto';
const base='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_SYNTH_PASSWORD&&process.env.DC_EVIDENCE);
const evidence=[];
const scope=process.env.DC_TEST_SCOPE;assert(['stock-session','platform-desktop'].includes(scope),'explicit isolated test scope required');
const request=async(label,path,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(base+path,{method,headers:{...headers,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT03_ARRIVAL_CASE '+JSON.stringify(row));
 assert.equal(r.status,status,label);
 return {body:await r.json().catch(()=>null),cookies:r.headers.getSetCookie(),retryAfter:r.headers.get('Retry-After'),cache:r.headers.get('Cache-Control')};
};
const bearer=t=>({Authorization:'Bearer '+t});
const login=async email=>{
 const r=await fetch(base+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD})});
 assert.equal(r.status,200,'synthetic login');const b=await r.json();assert(b.access_token&&b.refresh_token);return b;
};
const register=async t=>{
 const state=await request('desktop workstation registration','/api/workstation/state',{headers:bearer(t),status:200});
 const c=state.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(c);
 return {...bearer(t),Cookie:c.split(';')[0]};
};

const W='/api/workstation',S=W+'/patient-session';
assert(process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.DC_LAB_ROOT&&process.env.DC_PYTHON);
const mark=(label)=>{const row={label,pass:true};evidence.push(row);console.log('LOT03_ARRIVAL_CASE '+JSON.stringify(row))};
const post=(label,path,headers,body,status)=>request(label,path,{method:'POST',headers,body,status});
const get=(label,path,headers,status)=>request(label,path,{headers,status});
const config=(label,headers,pin,mode,status)=>request(label,S+'/config',{method:'PATCH',headers,body:{ownerPin:pin,fallbackMode:mode},status});
const pin=String(randomInt(100000,1000000));
const pinB=String(randomInt(100000,1000000));
const wrongPin=pin==='100000'?'100001':'100000';
const birthDate='2001-04-05';
const credentials={birthDate,phone:'0600000001'};
const invalid={birthDate,phone:'0600000099'};
const expected=[];
const cache=x=>assert.equal(x.cache,'no-store');
const makePatient=async(h,first,phone)=>{const r=await post('create synthetic identity','/api/patients/',h,{nom:'CI-SYNTHETIC',prenom:first,date_naissance:birthDate,sexe:'M',telephone:phone},200);assert(Number.isInteger(r.body.id));return r.body};
const create=async(h,label)=>{const x=await post(label,S,h,undefined,201);cache(x);const s=x.body;assert(s.sessionId&&s.handoffUrl===s.nfcPayload&&s.qrDataUrl.startsWith('data:image/png;base64,'));const u=new URL(s.handoffUrl);assert.equal(u.origin,base);assert.equal(u.pathname,'/companion');assert.equal([...u.searchParams.keys()].join(','),'stationSession');const token=u.searchParams.get('stationSession');assert(token.length>=32);assert(Buffer.from(s.qrDataUrl.split(',')[1],'base64').subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])));const deadline=Date.parse(s.expiresAt.endsWith('Z')?s.expiresAt:s.expiresAt+'Z');assert(deadline-Date.now()>110000&&deadline-Date.now()<=121000);return {...s,token,deadline}};
const status=async(label,h,s,expect)=>{const r=await get(label,S+'/'+s.sessionId,h,200);assert.equal(r.body.status,expect);assert.equal(r.body.sessionId,s.sessionId);if(expect!=='identified')assert(!('displayName' in r.body)&&!('patientId' in r.body));if(expect!=='expired')cache(r);return r.body};
const fallback=(label,h,s,c,code)=>post(label,S+'/'+s.sessionId+'/fallback',h,c,code);
const purge=(label,h,s,code)=>post(label,S+'/'+s.sessionId+'/purge',h,undefined,code);
const record=(s,patientId,action)=>expected.push({id:s.sessionId,hash:createHash('sha256').update(s.token).digest('hex'),patientId,action});

const P='/api/patient-companion';
const pairPatient=async(h,p)=>{
 const inv=await post('authorized local invitation',P+'/admin/patients/'+p.id+'/local-invitation',h,{relationship_type:'SELF',expires_in_minutes:15},201);cache(inv);assert(inv.body.manual_code);
 const pair=await post('genuine local patient device pairing',P+'/pair',{}, {manual_code:inv.body.manual_code},201);cache(pair);assert(pair.body.access_token&&pair.body.context.access_id&&pair.body.storage_policy==='local_encrypted_device');assert.equal(pair.body.remote_transport.status,'not_enrolled');
 return {headers:bearer(pair.body.access_token),accessId:pair.body.context.access_id};
};
const claim=(label,s,p,code)=>post(label,S+'/claim',p.headers,{token:s.token,accessId:p.accessId},code);
const today=(label,h,s,code)=>get(label,S+'/'+s.sessionId+'/appointments/today',h,code);
const arrive=(label,h,s,id,code)=>post(label,S+'/'+s.sessionId+'/appointments/'+id+'/arrive',h,undefined,code);
const ids={};
try{
 const A=await register((await login('ci-owner@example.com')).access_token);
 const B=await register((await login('ci-other@example.com')).access_token);
 const staffToken=(await login('ci-owner@example.com')).access_token;
 const missing=await get('second workstation implicit enrollment denied',W+'/state',bearer(staffToken),423);
 assert(['WORKSTATION_ENROLLMENT_REQUIRED','WORKSTATION_IDENTITY_REQUIRED'].includes(missing.body?.detail));
 mark('missing workstation identity denied: '+missing.body.detail);
 const enrolled=await post('explicit owner workstation enrollment',W+'/enroll',bearer(staffToken),{accountPassword:process.env.DC_SYNTH_PASSWORD},200);
 const staffCookie=enrolled.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(staffCookie);
 const staff={...bearer(staffToken),Cookie:staffCookie.split(';')[0]};
 const staffState=await get('enrolled staff workstation state',W+'/state',staff,200);
 const originalState=await get('original workstation state',W+'/state',A,200);
 assert(staff.Cookie!==A.Cookie&&staffState.body.workstationId===enrolled.body.workstationId&&staffState.body.workstationId!==originalState.body.workstationId);
 mark('separate genuine staff workstation');
 const zero=await makePatient(A,'Zero','0600000001'),one=await makePatient(A,'One','0600000002'),many=await makePatient(A,'Many','0600000004'),foreign=await makePatient(B,'Foreign','0600000003');
 const C0=await pairPatient(A,zero),C1=await pairPatient(A,one),CN=await pairPatient(A,many),CF=await pairPatient(B,foreign);
 await post('foreign owner cannot invite patient',P+'/admin/patients/'+one.id+'/local-invitation',B,{relationship_type:'SELF'},404);
 // Explicit fixture-only DB setup avoids weekday/calendar availability affecting arrival qualification.
 const fixture=execFileSync(process.env.DC_PYTHON,['-c',`import os,json,sys
from datetime import datetime,timedelta
from backend import database,models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
assert database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
out={}
with database.SessionLocal() as db:
    for key,owner,pid,hour,day,state in [('one','a','one',9,0,'PREVU'),('many1','a','many',10,0,'CONFIRME'),('many2','a','many',11,0,'PREVU'),('cancelled','a','many',12,0,'ANNULE'),('tomorrow','a','many',10,1,'PREVU'),('foreign','b','foreign',9,0,'PREVU')]:
        patient=db.query(models.Patient).filter_by(id=p[pid]).one()
        assert patient.nom=='CI-SYNTHETIC' and patient.employer_id==p[owner]
        ap=models.Appointment(patient_id=patient.id,employer_id=patient.employer_id,praticien_id=patient.employer_id,datetime_start=datetime.now().replace(hour=hour,minute=0,second=0,microsecond=0)+timedelta(days=day),duration_minutes=30,motif='CI-SYNTHETIC',status=getattr(models.AppointmentStatus,state))
        db.add(ap);db.flush();out[key]=ap.id
    db.commit()
print(json.dumps(out))
`],{input:JSON.stringify({a:one.employer_id,b:foreign.employer_id,one:one.id,many:many.id,foreign:foreign.id}),encoding:'utf8',timeout:30000});
 Object.assign(ids,JSON.parse(fixture.trim().split('\n').at(-1)));
 await post('configure owner PIN',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 const staffMode=await post('staff workstation enters cabinet mode',W+'/mode',staff,{mode:'cabinet',ownerPin:pin},200);
 assert(staffMode.body.defaultExperience==='cabinet');mark('staff cabinet mode verified');
 await post('station enters mode',W+'/mode',A,{mode:'station',ownerPin:pin},200);
 const s0=await create(A,'zero appointment QR session');
 await claim('foreign companion cannot claim station',s0,CF,404);
 await claim('genuine companion QR claim',s0,C0,200);
 await claim('QR replay rejected',s0,C0,409);
 const z=await status('paired identity visible only at station',A,s0,'identified');assert(z.companionPaired===true);assert.match(z.displayName,/zero/i);
 const empty=await today('zero appointments',A,s0,200);assert.equal(empty.body.status,'none');assert.equal(empty.body.staffActionRequired,true);assert.deepEqual(empty.body.appointments,[]);
 const help=await post('notify staff for zero appointments',S+'/'+s0.sessionId+'/staff-assistance',A,undefined,200);
 const help2=await post('repeat staff assistance idempotent',S+'/'+s0.sessionId+'/staff-assistance',A,undefined,200);assert.equal(help.body.alertId,help2.body.alertId);assert.equal(help.body.status,'STAFF_NOTIFIED');
 await purge('purge zero identity',A,s0,204);
 const s1=await create(A,'one appointment QR session');
 await claim('companion claims one appointment session',s1,C1,200);
 const single=await today('one appointment',A,s1,200);assert.equal(single.body.status,'single');assert.deepEqual(single.body.appointments.map(x=>x.appointmentId),[ids.one]);assert.equal(single.body.staffActionRequired,false);
 assert.deepEqual(Object.keys(single.body.appointments[0]).sort(),['appointmentId','datetimeStart','durationMinutes','schedulingType','status'].sort());
 await arrive('different patient arrival refused',A,s1,ids.many1,404);
 await arrive('foreign appointment arrival refused',A,s1,ids.foreign,404);
 await post('assistance not needed when appointment exists',S+'/'+s1.sessionId+'/staff-assistance',A,undefined,409);
 const a1=await arrive('single appointment arrival',A,s1,ids.one,200);assert.equal(a1.body.status,'ARRIVED');
 await arrive('single arrival replay idempotent',A,s1,ids.one,200);
 const stationPath=S+'/'+s1.sessionId+'/documents';
 const dp=P+'/station-session/'+s1.sessionId+'/documents';
 const ap='/api/appointments/'+ids.one+'/presence-confirmation';
 const match=x=>x.kind==='presence_receipt'&&x.documentId===ids.one;
 const before=await get('Station list before staff confirmation',stationPath,A,200);
 assert(!before.body.documents.some(match));cache(before);mark('arrival alone cannot authorize receipt');
 const cb=await get('Companion list before staff confirmation',dp+'?accessId='+C1.accessId,C1.headers,200);
 assert(!cb.body.documents.some(match));cache(cb);mark('Companion cannot list unconfirmed receipt');
 const receiptPath=dp+'/presence-receipt/'+ids.one+'?accessId='+C1.accessId;
 await get('Companion unconfirmed receipt denied',receiptPath,C1.headers,409);
 await get('Station direct PDF denied before confirmation',stationPath+'/presence-receipt/'+ids.one,A,423);
 const proof=await post('real cabinet staff presence confirmation',ap,staff,undefined,200);
 assert(proof.body.status==='CONFIRMED'&&Number.isInteger(proof.body.proofId));mark('staff proof issued via product API');
 const again=await post('staff confirmation repeated',ap,staff,undefined,200);
 assert.equal(again.body.proofId,proof.body.proofId);mark('staff proof idempotent');
 const stationAfter=await get('Station list after staff confirmation',stationPath,A,200);
 assert(stationAfter.body.documents.some(match));cache(stationAfter);mark('staff proof makes presence receipt eligible');
 await get('Station direct PDF denied after confirmation',stationPath+'/presence-receipt/'+ids.one,A,423);
 const cp=await get('Companion list after staff confirmation',dp+'?accessId='+C1.accessId,C1.headers,200);
 assert(cp.body.documents.some(match));cache(cp);mark('Companion lists confirmed personal receipt');
 const pdf=await fetch(base+receiptPath,{headers:C1.headers,signal:AbortSignal.timeout(20000)});
 const bytes=Buffer.from(await pdf.arrayBuffer());
 assert(pdf.status===200&&bytes.subarray(0,5).toString()==='%PDF-'&&String(pdf.headers.get('cache-control')).includes('no-store'));mark('Companion actual presence PDF bytes and no-store');
 await get('Foreign Companion session refused',dp+'?accessId='+CF.accessId,CF.headers,404);
 await purge('purge one appointment identity',A,s1,204);
 await get('Companion receipt after purge refused',receiptPath,C1.headers,404);
 const sn=await create(A,'multiple appointment QR session');
 await claim('companion claims multiple appointments',sn,CN,200);
 const m=await today('multiple appointments ordered and filtered',A,sn,200);assert.equal(m.body.status,'multiple');assert.deepEqual(m.body.appointments.map(x=>x.appointmentId),[ids.many1,ids.many2]);
 await arrive('tomorrow appointment refused',A,sn,ids.tomorrow,404);
 await arrive('cancelled appointment refused',A,sn,ids.cancelled,409);
 await arrive('selected second appointment arrival',A,sn,ids.many2,200);
 const after=await today('other appointment remains unchanged',A,sn,200);assert.deepEqual(after.body.appointments.map(x=>x.status),['CONFIRMÉ','EN_S_ATTENTE']);
 await purge('purge multiple appointment identity',A,sn,204);
 const check=execFileSync(process.env.DC_PYTHON,['-c',`import json,sys,os
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    for k,wanted in [('one','EN_SALLE_ATTENTE'),('many1','CONFIRME'),('many2','EN_SALLE_ATTENTE'),('cancelled','ANNULE'),('tomorrow','PREVU'),('foreign','PREVU')]:
        r=db.query(models.Appointment).filter_by(id=p[k]).one()
        assert r.status==getattr(models.AppointmentStatus,wanted)
        assert r.ticket_number is None
        count=db.query(models.AuditLog).filter_by(resource_id=str(r.id),action='STATION_APPOINTMENT_ARRIVED').count()
        assert count==(1 if k in ('one','many2') else 0)
    assert db.query(models.AuditLog).filter_by(action='STATION_STAFF_ASSISTANCE_REQUESTED',resource_id=p['zeroSession']).count()==1
    assert db.query(models.WorkstationPatientSession).filter(models.WorkstationPatientSession.patient_id.isnot(None)).count()==0
print('PASS')
`],{input:JSON.stringify({...ids,zeroSession:s0.sessionId}),encoding:'utf8',timeout:30000});assert.equal(check.trim().split('\n').at(-1),'PASS');mark('independent SQLCipher exact arrivals and one-shot audits');
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot04-j1-station-proof-results.json',JSON.stringify(evidence,null,2))}
