// Isolated CI-only, real FastAPI/SQLCipher, real desktop sessions and ECDH pairing.
// Synthetic patients only; no token minting, credentials in evidence, or mocked authorization.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync,spawn} from 'node:child_process';
const isolatedPython=(code,input)=>new Promise((resolve,reject)=>{const child=spawn(process.env.DC_PYTHON,['-c',code],{stdio:['pipe','pipe','ignore']});let output='';const timer=setTimeout(()=>{child.kill('SIGKILL');reject(new Error('SQLCipher oracle timeout'));},30000);child.stdout.setEncoding('utf8');child.stdout.on('data',v=>{output+=v;if(output.length>65536)child.kill('SIGKILL')});child.on('error',e=>{clearTimeout(timer);reject(e)});child.on('close',rc=>{clearTimeout(timer);rc===0?resolve(output):reject(new Error('SQLCipher oracle nonzero exit'))});child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify(input))});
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
 // Baseline characterization of actual five-type endpoint, without asserting new D3-D5 behavior.
 const snapshot=async()=>JSON.parse((await isolatedPython(`import os,json,sys,hashlib
from pathlib import Path
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin); root=Path(os.environ['MEDIA_ROOT']).resolve()
with database.SessionLocal() as db:
    rs=db.query(models.DocumentArchive).filter_by(patient_id=p).all()
    good=0
    for r in rs:
        rel=str(r.file_path).replace(chr(92),'/')
        f=(root/rel.removeprefix('static/')).resolve()
        if f.is_relative_to(root) and f.is_file():
            b=f.read_bytes()
            good+=int(b.startswith(b'%PDF-') and len(b)==r.file_size and hashlib.sha256(b).hexdigest()==r.file_hash)
    print(json.dumps({'archives':len(rs),'verifiedPDF':good}))
`,foreign.id)).trim().split('\n').at(-1));
 const observations=[];
 const data={ordonnance:{medications:[{nom:'CI-SYNTHETIC',dosage:'TEST',posologie:'TEST'}]},certificat:{reason:'CI-SYNTHETIC',content:'CI-SYNTHETIC'},devis:{items:[{acte:'CI-SYNTHETIC',dent:'11',prix_unitaire:100}]},honoraires:{payments:[{acte:'CI-SYNTHETIC',montant:100}]},libre:{title:'CI-SYNTHETIC',content:'CI-SYNTHETIC'}};
 const generate=async(label,h,patient,type,query)=>{
  const before=await snapshot();
  const r=await fetch(base+'/api/documents/generate?'+query,{method:'POST',headers:{...h,'Content-Type':'application/json'},body:JSON.stringify({patient_id:patient.id,type,data:data[type],is_accounted:false,payment_status:'EN_ATTENTE'}),signal:AbortSignal.timeout(30000)});
  const payload=await r.json().catch(()=>null);
  const after=await snapshot();
  const row={label,type,status:r.status,hasPDF:typeof payload?.pdf_url==='string',archiveDelta:after.archives-before.archives,verifiedPDF:after.verifiedPDF};
  observations.push(row);console.log('LOT04_BASELINE_OBSERVATION '+JSON.stringify(row));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/lot04-document-observations.json',JSON.stringify(observations,null,2));
  return row;
 };
 for(const type of Object.keys(data)) await generate('Desktop authenticated preview',B,foreign,type,'archive=false&preview=true');
 for(const type of Object.keys(data)) await generate('Desktop authenticated archive',B,foreign,type,'archive=true&preview=false');
 const foreignDeny=await generate('Cross cabinet owner denied',A,foreign,'certificat','archive=false&preview=true');
 const anonymous=await generate('Anonymous denied',{},foreign,'certificat','archive=false&preview=true');
 const pairStaff=async(target,label)=>{
   const x=await post(label+' bridge', '/api/mobile/bridge-pairing',B,{target_user_id:target,destination:'agenda'},200);
   const pub=execFileSync(process.env.DC_PYTHON,['-c','from cryptography.hazmat.primitives.asymmetric import ec\nfrom cryptography.hazmat.primitives import serialization\nprint(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex())'],{encoding:'utf8',timeout:10000}).trim();
   const y=await post(label+' ECDH claim','/api/mobile/claim-token',{}, {token:x.body.token_code,client_public_key_hex:pub},200);
   assert(y.body.access_token&&y.body.user_id===target);
   return bearer(y.body.access_token);
 };
 const mobile=await pairStaff(foreign.employer_id,'Pocket owner');
 await get('Pocket owner capabilities control','/api/mobile/capabilities',mobile,200);
 for(const type of Object.keys(data)) await generate('Pocket paired scoped preview',mobile,foreign,type,'archive=false&preview=true');
 const options=await get('Pocket bridge options','/api/mobile/bridge-options',B,200);
 const restricted=options.body.targets.find(x=>x.role==='SECRETAIRE'&&x.name==='CI Synthetic Pocket Agenda Only');
 assert(restricted);
 const mr=await pairStaff(restricted.id,'Pocket restricted staff');
 await get('Pocket restricted capabilities control','/api/mobile/capabilities',mr,200);
 for(const type of Object.keys(data)) await generate('Pocket agenda-only negative',mr,foreign,type,'archive=false&preview=true');
 await generate('Pocket cross cabinet negative',mobile,one,'certificat','archive=false&preview=true');
 // Known security contracts are hard gates; other observations are baseline characterization.
 assert([403,404].includes(foreignDeny.status)&&anonymous.status===401,'baseline tenant/anonymous gate');
 await post('configure owner PIN',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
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
 const stationDocs=await get('Station documents after genuine arrival',S+'/'+s1.sessionId+'/documents',A,200);
 assert(stationDocs.body.documents.some(x=>x.kind==='presence_receipt'&&x.documentId===ids.one));
 cache(stationDocs);
 await get('Station direct presence PDF denied',S+'/'+s1.sessionId+'/documents/presence-receipt/'+ids.one,A,423);
 const dp=P+'/station-session/'+s1.sessionId+'/documents';
 const cp=await get('Companion personal documents',dp+'?accessId='+C1.accessId,C1.headers,200);
 assert(cp.body.documents.some(x=>x.kind==='presence_receipt'&&x.documentId===ids.one));cache(cp);
 const receiptPath=dp+'/presence-receipt/'+ids.one+'?accessId='+C1.accessId;
 const pdf=await fetch(base+receiptPath,{headers:C1.headers,signal:AbortSignal.timeout(20000)});
 const bytes=Buffer.from(await pdf.arrayBuffer());
 assert(pdf.status===200&&bytes.subarray(0,5).toString()==='%PDF-'&&String(pdf.headers.get('cache-control')).includes('no-store'));mark('Companion authorized presence PDF bytes and no-store');
 await get('Foreign Companion session refused',dp+'?accessId='+CF.accessId,CF.headers,404);
 await purge('purge one appointment identity',A,s1,204);
 await get('Companion after purge refused',dp+'?accessId='+C1.accessId,C1.headers,404);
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
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot04-j1-api-results.json',JSON.stringify(evidence,null,2))}
