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
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT03_WALL_AUTH_CASE '+JSON.stringify(row));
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
const mark=(label)=>{const row={label,pass:true};evidence.push(row);console.log('LOT03_WALL_AUTH_CASE '+JSON.stringify(row))};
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

const wall=W+'/wall-display';
const call=(label,h,id,body,code)=>post(label,wall+'/appointments/'+id+'/call',h,body,code);
const read=async(label,h,mode)=>{const r=await get(label,wall,h,200);cache(r);assert.equal(r.body.identityMode,mode);assert.equal(r.body.callTtlSeconds,20);assert.deepEqual(Object.keys(r.body).sort(),['waitingCount','entries','currentCall','callTtlSeconds','identityMode'].sort());assert(r.body.entries.length<=8);for(const e of r.body.entries){assert.deepEqual(Object.keys(e).sort(),['ticketNumber','identityLabel'].sort());assert(Number.isInteger(e.ticketNumber)&&e.ticketNumber>=1&&e.ticketNumber<=999);if(mode==='number_only')assert.equal(e.identityLabel,null)}if(r.body.currentCall){assert.deepEqual(Object.keys(r.body.currentCall).sort(),['ticketNumber','identityLabel','expiresAt'].sort());if(mode==='number_only')assert.equal(r.body.currentCall.identityLabel,null)}return r.body};

const verdict=(label,pass,extra={})=>{const row={label,pass,...extra};evidence.push(row);console.log('LOT03_WALL_AUTH_CASE '+JSON.stringify(row))};
try{
 const A=await register((await login('ci-owner@example.com')).access_token);
 const patient=await makePatient(A,'AuthoritySynthetic','0600000001');
 const visitor=await makePatient(A,'AssistanceSynthetic','0600000002');assert(visitor.id!==patient.id);
 const runPython=(code,data)=>execFileSync(process.env.DC_PYTHON,['-c',code],{input:JSON.stringify(data),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1);
 const ids=JSON.parse(runPython(`import os,json,sys
from datetime import datetime
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin);out=[]
with database.SessionLocal() as db:
    patient=db.query(models.Patient).filter_by(id=p['patient'],employer_id=p['owner']).one()
    assert patient.nom=='CI-SYNTHETIC'
    db.query(models.CabinetConfig).filter_by(owner_id=p['owner']).one().wall_display_identity_mode='initials'
    for i in range(8):
        ap=models.Appointment(patient_id=patient.id,employer_id=patient.employer_id,praticien_id=patient.employer_id,datetime_start=datetime.now().replace(hour=9,minute=0,second=0,microsecond=0),duration_minutes=30,status=models.AppointmentStatus.EN_SALLE_ATTENTE,ticket_number=None)
        db.add(ap);db.flush();out.append(ap.id)
    db.commit()
print(json.dumps(out))
`,{patient:patient.id,owner:patient.employer_id}));
 await post('owner PIN',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 const issued=await post('pair separate wall',W+'/pairing-code',A,{ownerPin:pin},200);
 const F=bearer((await login('ci-owner@example.com')).access_token);
 const pair=await post('enroll separate wall',W+'/pair',F,{code:issued.body.code,displayName:'CI Wall Authority'},200);
 const cookie=pair.cookies.find(x=>x.startsWith('dc_workstation='));assert(cookie);
 const H={...F,Cookie:cookie.split(';')[0]};
 await post('wall locked Station',W+'/mode',H,{mode:'station',ownerPin:pin},200);
 const permitted=bearer((await login('ci-stock-reader@example.com')).access_token);
 const restricted=bearer((await login('ci-restricted@example.com')).access_token);
 await get('locked owner clinical route denied','/api/patients/',H,423);
 const read=await get('locked wall snapshot permitted',wall,H,200);cache(read);assert.equal(read.body.identityMode,'number_only');
 // Collect all real negative results before assertion, retaining only HTTP status and persisted booleans.
 const probe=async(label,headers,index,expected)=>{
   const res=await fetch(base+wall+'/appointments/'+ids[index]+'/call',{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({ticketNumber:501+index}),signal:AbortSignal.timeout(15000)});
   await res.arrayBuffer();
   verdict(label,res.status===expected,{status:res.status,expected});
 };
 await probe('anonymous cannot trigger Wall',{},0,401);
 await probe('locked Station owner cannot trigger Wall',H,1,423);
 await probe('locked Station staff with agenda cannot trigger Wall',{...permitted,Cookie:H.Cookie},2,423);
 await probe('unregistered staff cannot trigger Wall',permitted,3,423);
 await probe('registered cabinet staff without agenda cannot trigger Wall',{...restricted,Cookie:A.Cookie},4,403);
 await probe('registered cabinet staff with agenda can trigger Wall',{...permitted,Cookie:A.Cookie},5,200);
 const afterCall=await get('legacy initials setting cannot disclose identity',wall,H,200);cache(afterCall);assert.equal(afterCall.body.identityMode,'number_only');assert(afterCall.body.entries.length>0);assert(afterCall.body.entries.every(e=>e.identityLabel===null));assert.equal(afterCall.body.currentCall?.identityLabel,null);
 // Patient-facing assistance remains available; its staff list/ack are protected.
 await config('owner authorizes synthetic fallback',A,pin,'phone_dob',200);
 const session=await create(H,'patient assistance session');
 await fallback('patient identification for assistance',H,session,{birthDate,phone:'0600000002'},200);
 const help=await post('Station patient can request assistance',S+'/'+session.sessionId+'/staff-assistance',H,undefined,200);
 const alert=help.body.alertId;assert(Number.isInteger(alert));
 const staffPath=W+'/staff-assistance';
 const ack=staffPath+'/'+alert+'/acknowledge';
 for(const [label,headers,expected] of [['locked owner',H,423],['locked staff',{...permitted,Cookie:H.Cookie},423],['unenrolled staff',permitted,423],['no agenda',{...restricted,Cookie:A.Cookie},403]]){
   await get(label+' cannot list staff assistance',staffPath,headers,expected);
   await post(label+' cannot acknowledge staff assistance',ack,headers,undefined,expected);
 }
 const staffCabinet={...permitted,Cookie:A.Cookie};
 const alerts=await get('registered staff sees pending assistance',staffPath,staffCabinet,200);cache(alerts);assert(alerts.body.alerts.some(x=>x.alertId===alert));
 await post('registered staff acknowledges assistance',ack,staffCabinet,undefined,200);
 await post('repeated acknowledgement remains idempotent',ack,staffCabinet,undefined,200);
 assert(!(await get('acknowledged assistance no longer pending',staffPath,staffCabinet,200)).body.alerts.some(x=>x.alertId===alert));
 await purge('purge assistance identity',H,session,204);
 // The canonical owner-PIN escape remains valid only for its originating authenticated session.
 const escape=await post('owner explicitly unlocks Station',W+'/station/escape',H,{ownerPin:pin},200);
 const escapeCookie=escape.cookies.find(c=>c.startsWith('dc_station_escape='));assert(escapeCookie);
 const E={...H,Cookie:H.Cookie+'; '+escapeCookie.split(';')[0]};
 await probe('authorized owner escape can trigger Wall',E,6,200);
 const another=bearer((await login('ci-owner@example.com')).access_token);
 await probe('copied escape from different session refused',{...another,Cookie:E.Cookie},7,423);
 const persisted=JSON.parse(runPython(`import os,json,sys
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin);ids=p['ids'];out=[]
with database.SessionLocal() as db:
    for i,id in enumerate(ids):
        ap=db.query(models.Appointment).filter_by(id=id).one()
        audits=db.query(models.AuditLog).filter_by(action='STATION_WALL_PATIENT_CALLED',resource_id=str(id)).count()
        out.append({'ticketUnchanged':ap.ticket_number is None,'auditCount':audits,'expectedTicketAssigned':ap.ticket_number==501+i})
    acks=db.query(models.AuditLog).filter_by(action='STATION_STAFF_ASSISTANCE_ACKNOWLEDGED',resource_id=str(p['alert'])).count()
    assert acks==1
    row=db.query(models.WorkstationPatientSession).filter_by(id=p['session']).one()
    assert row.patient_id is None and row.patient_access_id is None and row.purged_at is not None
print(json.dumps(out))
`,{ids,alert,session:session.sessionId}));
 mark('independent SQLCipher single assistance acknowledgement and purge');
 for(let i=0;i<5;i++)verdict('negative case '+i+' leaves ticket and audit untouched',persisted[i].ticketUnchanged&&persisted[i].auditCount===0,persisted[i]);
 verdict('authorized case persists exactly one ticket and audit',persisted[5].expectedTicketAssigned&&persisted[5].auditCount===1,persisted[5]);
 verdict('authorized escape persists exactly one ticket and audit',persisted[6].expectedTicketAssigned&&persisted[6].auditCount===1,persisted[6]);
 verdict('copied escape leaves ticket and audit untouched',persisted[7].ticketUnchanged&&persisted[7].auditCount===0,persisted[7]);
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-wall-authority-results.json',JSON.stringify(evidence,null,2))}
assert(evidence.length>0&&evidence.every(x=>x.pass),'Wall staff authority boundary violated');
