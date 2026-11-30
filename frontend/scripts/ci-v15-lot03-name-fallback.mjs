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
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT03_NAME_CASE '+JSON.stringify(row));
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
const mark=(label)=>{const row={label,pass:true};evidence.push(row);console.log('LOT03_NAME_CASE '+JSON.stringify(row))};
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

try{
 const A=await register((await login('ci-owner@example.com')).access_token);
 const B=await register((await login('ci-other@example.com')).access_token);
 const unique=await makePatient(A,'Élodie','0600000001');
 const dup1=await makePatient(A,'Homonyme','0600000002');
 // Verify ordinary duplicate prevention before explicitly confirming a synthetic homonym in the isolated LAB.
 const duplicate={nom:'CI-SYNTHETIC',prenom:'Homonyme',date_naissance:birthDate,sexe:'M',telephone:'0600000003'};
 const denied=await post('ordinary creation rejects duplicate identity','/api/patients/',A,duplicate,409);
 assert.equal(denied.body.detail.existing_patient.id,dup1.id);
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
 const confirmed=await post('explicitly confirmed synthetic homonym','/api/patients/?force_create=true',A,duplicate,200);
 const dup2=confirmed.body;assert(Number.isInteger(dup2.id)&&dup2.id!==dup1.id);
 const foreign=await makePatient(B,'Élodie','0600000004');
 assert(unique.employer_id===dup1.employer_id&&dup1.id!==dup2.id&&foreign.employer_id!==unique.employer_id);
 await post('configure owner PIN',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 await post('station mode',W+'/mode',A,{mode:'station',ownerPin:pin},200);
 await config('wrong PIN cannot enable name fallback',A,wrongPin,'name_dob',403);
 const off=await get('fallback remains disabled',S+'/config',A,200);assert.equal(off.body.fallbackMode,'disabled');
 await config('owner enables name fallback',A,pin,'name_dob',200);
 const s=await create(A,'name fallback session');assert.equal(s.fallbackMode,'name_dob');
 const full={birthDate,firstName:'  ELODIE  ',lastName:'ci-synthetic'};
 await fallback('phone-only cannot identify under name mode',A,s,credentials,422);
 await fallback('wrong birth date denied',A,s,{...full,birthDate:'2002-04-05'},403);
 await status('wrong birthday leaves pending session',A,s,'pending');
 await fallback('ambiguous homonyms denied',A,s,{birthDate,firstName:'Homonyme',lastName:'CI-SYNTHETIC'},403);
 await status('ambiguous identity remains pending',A,s,'pending');
 const result=await fallback('normalized accent case whitespace matches unique tenant patient',A,s,full,200);
 assert.equal(result.body.status,'identified');assert.match(result.body.displayName,/élodie/i);cache(result);
 const st=await status('identified name mode no Companion pairing',A,s,'identified');assert.equal(st.companionPaired,false);
 await fallback('name fallback cannot be replayed',A,s,full,409);
 await purge('name identity scrubbed',A,s,204);await status('purged name identity no longer visible',A,s,'expired');
 await config('owner disables fallback',A,pin,'disabled',200);
 const next=await create(A,'new session after fallback disabled');assert.equal(next.fallbackMode,'disabled');
 await fallback('disabled name fallback fails closed',A,next,full,403);
 await purge('purge disabled session',A,next,204);
 const db=execFileSync(process.env.DC_PYTHON,['-c',`import os,json,sys
from backend import database,models
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and database.engine.dialect.driver=='pysqlcipher'
p=json.load(sys.stdin)
with database.SessionLocal() as db:
    r=db.query(models.WorkstationPatientSession).filter_by(id=p['s']).one()
    assert r.patient_id is None and r.patient_access_id is None and r.purged_at is not None
    assert db.query(models.AuditLog).filter_by(resource_id=p['s'],action='STATION_PATIENT_FALLBACK_IDENTIFIED').count()==1
    assert db.query(models.WorkstationPatientSession).filter(models.WorkstationPatientSession.patient_id.isnot(None)).count()==0
print('PASS')
`],{input:JSON.stringify({s:s.sessionId}),encoding:'utf8',timeout:30000});assert.equal(db.trim().split('\n').at(-1),'PASS');mark('SQLCipher independent name identification and purge audit');
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-name-fallback-results.json',JSON.stringify(evidence,null,2))}
