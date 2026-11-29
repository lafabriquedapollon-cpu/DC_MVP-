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
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT03_WALL_CASE '+JSON.stringify(row));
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
const mark=(label)=>{const row={label,pass:true};evidence.push(row);console.log('LOT03_WALL_CASE '+JSON.stringify(row))};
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
try{
 const A=await register((await login('ci-owner@example.com')).access_token);
 const B=await register((await login('ci-other@example.com')).access_token);
 const patient=await makePatient(A,'WallSynthetic','0600000001'),foreign=await makePatient(B,'ForeignSynthetic','0600000002');
 // Fixture data only: configure number-only explicitly in encrypted synthetic LAB. No change to deployed/default policy.
 const runPython=(code,data)=>execFileSync(process.env.DC_PYTHON,['-c',code],{input:JSON.stringify(data),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1);
 const ids=JSON.parse(runPython(`import os,json,sys
from datetime import datetime,timedelta
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin);out={}
with database.SessionLocal() as db:
    for owner in (p['a'],p['b']):
        cfg=db.query(models.CabinetConfig).filter_by(owner_id=owner).one()
        cfg.wall_display_identity_mode='number_only'
    cases=[('missing',None,'EN_SALLE_ATTENTE',0),('dup1',44,'EN_SALLE_ATTENTE',0),('dup2',44,'EN_SALLE_ATTENTE',0),('invalid',1000,'EN_SALLE_ATTENTE',0),('zero',0,'EN_SALLE_ATTENTE',0),('future',991,'EN_SALLE_ATTENTE',1),('scheduled',992,'PREVU',0),('cancelled',993,'ANNULE',0)]+[('valid'+str(i),100+i,'EN_SALLE_ATTENTE',0) for i in range(10)]
    for key,ticket,state,day in cases+[('foreign',731,'EN_SALLE_ATTENTE',0)]:
        pid=p['foreign'] if key=='foreign' else p['patient'];owner=p['b'] if key=='foreign' else p['a']
        row=db.query(models.Patient).filter_by(id=pid,employer_id=owner).one();assert row.nom=='CI-SYNTHETIC'
        ap=models.Appointment(patient_id=pid,employer_id=owner,praticien_id=owner,datetime_start=datetime.now().replace(hour=9,minute=0,second=0,microsecond=0)+timedelta(days=day),duration_minutes=30,motif='CI-SYNTHETIC-PRIVATE',notes='PRIVATE-SENTINEL',status=getattr(models.AppointmentStatus,state),ticket_number=ticket)
        db.add(ap);db.flush();out[key]=ap.id
    db.commit()
print(json.dumps(out))
`,{a:patient.employer_id,b:foreign.employer_id,patient:patient.id,foreign:foreign.id}));
 await get('cabinet cannot read Station Wall',wall,A,423);
 await post('owner PIN A',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 await post('owner PIN B',W+'/owner-pin',B,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pinB},200);
 const issued=await post('pair wall workstation',W+'/pairing-code',A,{ownerPin:pin},200);
 const F=bearer((await login('ci-owner@example.com')).access_token);
 const pair=await post('wall workstation enrolled',W+'/pair',F,{code:issued.body.code,displayName:'CI Wall'},200);
 const cookie=pair.cookies.find(x=>x.startsWith('dc_workstation='));assert(cookie);
 const H={...F,Cookie:cookie.split(';')[0]};
 await post('wall workstation Station mode',W+'/mode',H,{mode:'station',ownerPin:pin},200);
 await post('foreign Station mode',W+'/mode',B,{mode:'station',ownerPin:pinB},200);
 const before=await read('number-only Wall bounded privacy',H,'number_only');assert.equal(before.waitingCount,15);assert.equal(before.entries.length,8);assert.deepEqual(before.entries.map(x=>x.ticketNumber),[100,101,102,103,104,105,106,107]);assert.equal(before.currentCall,null);
 const other=await read('foreign tenant isolated Wall',B,'number_only');assert.deepEqual(other.entries,[{ticketNumber:731,identityLabel:null}]);assert.equal(other.waitingCount,1);
 await call('foreign appointment denied',A,ids.foreign,{},404);
 await call('future appointment denied',A,ids.future,{},404);
 await call('scheduled appointment denied',A,ids.scheduled,{},404);
 await call('cancelled appointment denied',A,ids.cancelled,{},404);
 await call('missing ticket needs staff assignment',A,ids.missing,{},409);
 await call('ticket below bound refused',A,ids.missing,{ticketNumber:0},422);
 await call('ticket above bound refused',A,ids.missing,{ticketNumber:1000},422);
 await call('occupied ticket refused',A,ids.missing,{ticketNumber:100},409);
 await call('duplicate persisted ticket refused',A,ids.dup1,{},409);
 await call('invalid persisted ticket refused',A,ids.invalid,{},409);
 await call('mismatch with persisted ticket refused',A,ids.valid0,{ticketNumber:888},409);
 const assigned=await call('staff assigns valid ticket and calls',A,ids.missing,{ticketNumber:999},200);cache(assigned);assert.equal(assigned.body.ticketNumber,999);assert.equal(assigned.body.identityLabel,null);assert.equal(assigned.body.status,'CALLED');
 const current=await read('active call visible without identity',H,'number_only');assert.equal(current.currentCall.ticketNumber,999);assert.equal(current.currentCall.identityLabel,null);
 assert.equal((await read('foreign wall does not receive call',B,'number_only')).currentCall,null);
 const deadline=Date.parse(current.currentCall.expiresAt);assert(deadline-Date.now()>15000&&deadline-Date.now()<=21000);
 await new Promise(r=>setTimeout(r,Math.max(0,deadline-Date.now()+1500)));
 assert.equal((await read('real 20 second call expiry',H,'number_only')).currentCall,null);
 const db=runPython(`import os,json,sys
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    for key,value in [('missing',999),('dup1',44),('dup2',44),('invalid',1000),('zero',0),('valid0',100),('foreign',731)]:
        ap=db.query(models.Appointment).filter_by(id=p[key]).one()
        assert ap.ticket_number==value
    events=db.query(models.AuditLog).filter_by(action='STATION_WALL_PATIENT_CALLED').all()
    assert len(events)==1 and events[0].resource_id==str(p['missing'])
print('PASS')
`,ids);assert.equal(db,'PASS');mark('independent SQLCipher ticket integrity and single authorized call audit');
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-wall-api-results.json',JSON.stringify(evidence,null,2))}
