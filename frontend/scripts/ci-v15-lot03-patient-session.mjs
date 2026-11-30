// Isolated CI-only, real FastAPI/SQLCipher, real desktop sessions and ECDH pairing.
// Synthetic patients only; no token minting, credentials in evidence, or mocked authorization.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync,spawn} from 'node:child_process';
import {createHash,randomInt} from 'node:crypto';
const base='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_SYNTH_PASSWORD&&process.env.DC_EVIDENCE);
const evidence=[];
const scope=process.env.DC_TEST_SCOPE;assert(['stock-session','platform-desktop'].includes(scope),'explicit isolated test scope required');
const request=async(label,path,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(base+path,{method,headers:{...headers,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT03_SESSION_CASE '+JSON.stringify(row));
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
const mark=(label)=>{const row={label,pass:true};evidence.push(row);console.log('LOT03_SESSION_CASE '+JSON.stringify(row))};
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
 const p1=await makePatient(A,'Alpha','0600000001');
 const p2=await makePatient(A,'Beta','0600000002');
 const outsider=await makePatient(B,'Foreign','0600000003');
 assert(p1.employer_id===p2.employer_id&&p1.employer_id!==outsider.employer_id);
 await post('owner PIN A',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 await post('owner PIN B',W+'/owner-pin',B,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pinB},200);
 await post('cabinet cannot create station session',S,A,undefined,423);
 const initial=await get('fallback defaults disabled',S+'/config',A,200);assert.equal(initial.body.fallbackMode,'disabled');
 await config('bad PIN cannot enable fallback',A,wrongPin,'phone_dob',403);
 const pair=await post('pair another independent workstation',W+'/pairing-code',A,{ownerPin:pin},200);
 const F=bearer((await login('ci-owner@example.com')).access_token);
 const claimed=await post('annex claims pairing code',W+'/pair',F,{code:pair.body.code,displayName:'CI Station A'},200);
 const c=claimed.cookies.find(c=>c.startsWith('dc_workstation='));assert(c);
 const H={...F,Cookie:c.split(';')[0]};
 await post('annex enters station',W+'/mode',H,{mode:'station',ownerPin:pin},200);
 await post('independent cabinet enters station',W+'/mode',B,{mode:'station',ownerPin:pinB},200);
 const s0=await create(H,'session creation QR/NFC contract');
 assert.equal(s0.fallbackMode,'disabled');
 await status('pending session contains no patient',H,s0,'pending');
 await fallback('disabled fallback refused',H,s0,credentials,403);
 await post('unauthenticated QR claim denied',S+'/claim',{}, {token:s0.token,accessId:'00000000-0000-4000-8000-000000000000'},401);
 await get('different cabinet cannot read session',S+'/'+s0.sessionId,B,404);
 // Purge is intentionally idempotent: an unrelated registered post gets 204 without mutation.
 await purge('different cabinet purge returns opaque 204',B,s0,204);
 await status('foreign purge leaves original session pending',H,s0,'pending');
 await get('cabinet post cannot read station session',S+'/'+s0.sessionId,A,423);
 await get('pending session cannot access appointments',S+'/'+s0.sessionId+'/appointments/today',H,409);
 await config('owner enables phone DOB',A,pin,'phone_dob',200);
 await fallback('foreign cabinet identity cannot match',H,s0,{birthDate,phone:'0600000003'},403);
 const identified=await fallback('correct synthetic fallback identifies A',H,s0,credentials,200);assert.equal(identified.body.status,'identified');assert.match(identified.body.displayName,/alpha/i);cache(identified);
 const st=await status('identified session scoped to A',H,s0,'identified');assert.match(st.displayName,/alpha/i);assert.equal(st.companionPaired,false);
 await fallback('identified fallback replay refused',H,s0,credentials,409);
 const zero=await get('no appointment case',S+'/'+s0.sessionId+'/appointments/today',H,200);assert.equal(zero.body.status,'none');assert.equal(zero.body.staffActionRequired,true);assert.deepEqual(zero.body.appointments,[]);
 await post('second workstation enters Station same cabinet',W+'/mode',A,{mode:'station',ownerPin:pin},200);
 await get('same cabinet different station cannot read session',S+'/'+s0.sessionId,A,404);
 await purge('different station purge returns opaque 204',A,s0,204);
 const afterForeignPurge=await status('different station purge preserves identified session',H,s0,'identified');
 assert.equal(afterForeignPurge.displayName,st.displayName);assert.equal(afterForeignPurge.claimedAt,st.claimedAt);
 const s1=await create(H,'new session replaces prior identity');
 await status('replaced prior session scrubbed',H,s0,'expired');record(s0,null,'STATION_DOCUMENT_SESSION_PURGED_REPLACED');
 const beta=await fallback('second distinct patient identifies',H,s1,{birthDate,phone:'0600000002'},200);assert.match(beta.body.displayName,/beta/i);assert(!/alpha/i.test(beta.body.displayName));
 await purge('explicit purge of second patient',H,s1,204);
 await purge('repeat purge remains idempotent',H,s1,204);
 await status('explicit purge returns expired and no identity',H,s1,'expired');record(s1,null,'STATION_DOCUMENT_SESSION_PURGED_STATION');
 const s2=await create(H,'real TTL session');
 await fallback('identify before real TTL',H,s2,credentials,200);
 const start=performance.now();
 await new Promise(resolve=>setTimeout(resolve,Math.max(0,s2.deadline-Date.now()+2500)));
 assert(performance.now()-start>=110000&&Date.now()>s2.deadline);
 await status('actual deadline expires and scrubs on read',H,s2,'expired');
 record(s2,null,'STATION_DOCUMENT_SESSION_PURGED_TTL');
 // Exercise the real periodic coroutine independently: LAB lifespan intentionally disables it.
 // No HTTP access to this session between successful fallback and persisted TTL audit.
 const sweep=await create(H,'periodic TTL session');
 await fallback('identify before autonomous periodic purge',H,sweep,credentials,200);
 // Keep the Node event loop alive so undici can retire closed idle sockets during the real TTL.
 const swept=await new Promise((resolve,reject)=>{
 const child=spawn(process.env.DC_PYTHON,['-c',`import asyncio,ast,inspect,json,os,sys,time,textwrap
from datetime import datetime
from types import SimpleNamespace
from backend import database,models,main as app_main
from backend.main import _periodic_station_session_cleanup
from backend.core.runtime_safety import MIGRATION_ONLY, REHEARSAL_MIGRATION_ONLY
from backend.services.station_session_cleanup import TTL_PURGE_ACTION,STATION_SESSION_SWEEP_INTERVAL_SECONDS
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
assert database.engine.dialect.driver=='pysqlcipher'
assert STATION_SESSION_SWEEP_INTERVAL_SECONDS==30
p=json.load(sys.stdin)
def read():
    with database.SessionLocal() as db:
        row=db.query(models.WorkstationPatientSession).filter_by(id=p['id']).one()
        audits=db.query(models.AuditLog).filter_by(resource_id=p['id'],action=TTL_PURGE_ACTION).all()
        return row.patient_id,row.patient_access_id,row.purged_at,row.expires_at,[a.details for a in audits]
async def main():
    initial=await asyncio.to_thread(read)
    assert initial[0]==p['patient'] and initial[2] is None and not initial[4] and initial[3]>datetime.utcnow()
    # Execute the exact scheduling and cancellation AST from lifespan, not a copy.
    # Only policy inputs are synthetic; actual process remains isolated rehearsal.
    tree=ast.parse(textwrap.dedent(inspect.getsource(app_main.lifespan.__wrapped__)))
    assignments=[n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='station_ttl_cleanup_task' for t in n.targets) and isinstance(n.value,ast.IfExp)]
    assert len(assignments)==1
    schedule=compile(ast.Module(body=assignments,type_ignores=[]),'<lifespan-station-schedule>','exec')
    stops=[n for n in ast.walk(tree) if isinstance(n,ast.If) and isinstance(n.test,ast.Compare) and isinstance(n.test.left,ast.Name) and n.test.left.id=='station_ttl_cleanup_task']
    assert len(stops)==1 and len(stops[0].body)==1 and ast.unparse(stops[0].body[0])=='station_ttl_cleanup_task.cancel()'
    stop=compile(ast.Module(body=stops,type_ignores=[]),'<lifespan-station-stop>','exec')
    def context(env,policy):
        return {'_cfg':SimpleNamespace(ENVIRONMENT=env),'boot_policy':policy,'REHEARSAL_MIGRATION_ONLY':REHEARSAL_MIGRATION_ONLY,'asyncio':asyncio,'_periodic_station_session_cleanup':_periodic_station_session_cleanup}
    cases=0
    for env in ('cabinet','production','test','development','local','e2e_install_rehearsal'):
        for policy in (MIGRATION_ONLY,REHEARSAL_MIGRATION_ONLY):
            ctx=context(env,policy);exec(schedule,ctx)
            candidate=ctx['station_ttl_cleanup_task']
            enabled=env in ('cabinet','production') and policy!=REHEARSAL_MIGRATION_ONLY
            assert (candidate is not None)==enabled
            if candidate is not None:
                assert candidate.get_coro().__qualname__==_periodic_station_session_cleanup.__qualname__
                exec(stop,ctx)
                try: await candidate
                except asyncio.CancelledError: pass
                assert candidate.cancelled()
            else: exec(stop,ctx)
            cases+=1
    ctx=context('cabinet',MIGRATION_ONLY);exec(schedule,ctx)
    task=ctx['station_ttl_cleanup_task']
    assert isinstance(task,asyncio.Task)
    start=time.monotonic()
    try:
        await asyncio.sleep(2)
        before=await asyncio.to_thread(read)
        assert before[0]==p['patient'] and before[2] is None and not before[4]
        while time.monotonic()-start<165:
            state=await asyncio.to_thread(read)
            if state[2] is not None:
                assert state[0] is None and state[1] is None and state[2]>=state[3]
                assert (state[2]-state[3]).total_seconds()<=STATION_SESSION_SWEEP_INTERVAL_SECONDS+10
                assert state[4]==['patient_binding_cleared=true;actor=ttl_sweep']
                print(json.dumps({'pass':True,'realInterval':STATION_SESSION_SWEEP_INTERVAL_SECONDS,'auditCount':len(state[4]),'delaySeconds':round((state[2]-state[3]).total_seconds(),3),'lifespanPolicyCases':cases}))
                return
            if datetime.utcnow()<state[3]:
                assert state[0]==p['patient'] and not state[4]
            await asyncio.sleep(2)
        raise AssertionError('periodic cleanup did not scrub within bounded window')
    finally:
        exec(stop,ctx)
        try: await task
        except asyncio.CancelledError: pass
        assert task.cancelled()
asyncio.run(main())
 `],{stdio:['pipe','pipe','pipe'],timeout:180000});
 let stdout='',stderr='';
 child.stdout.setEncoding('utf8');child.stderr.setEncoding('utf8');
 child.stdout.on('data',chunk=>{stdout+=chunk});
 child.stderr.on('data',chunk=>{stderr+=chunk});
 child.on('error',reject);
 child.stdin.on('error',reject);
 child.on('close',(code,signal)=>{
   if(code!==0){console.error(stderr);reject(new Error('periodic worker exited '+code+' signal '+signal));return}
   resolve(stdout);
 });
 child.stdin.end(JSON.stringify({id:sweep.sessionId,patient:p1.id}));
 });
 const sweepResult=JSON.parse(swept.trim().split('\n').at(-1));assert(sweepResult.pass&&sweepResult.auditCount===1&&sweepResult.lifespanPolicyCases===12);
 mark('exact lifespan schedule and cancellation policy matrix, actual task in isolated rehearsal');
 mark('real periodic coroutine scrubs expired identity without HTTP read; before TTL preserved; bounded interval; ttl_sweep audit');
 fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-periodic-sweep-results.json',JSON.stringify(sweepResult,null,2));
 await status('API remains expired after autonomous sweep',H,sweep,'expired');
 record(sweep,null,'STATION_DOCUMENT_SESSION_PURGED_TTL');
 // Separate Station A has no previous failures. Five incorrect credentials cannot be reset by replacing the session.
 const bad1=await create(A,'rate limit station session 1');
 for(let i=0;i<3;i++)await fallback('invalid fallback attempt '+(i+1),A,bad1,invalid,403);
 const bad2=await create(A,'rate limit station session 2');
 record(bad1,null,'STATION_DOCUMENT_SESSION_PURGED_REPLACED');
 await fallback('fourth invalid attempt after replacement',A,bad2,invalid,403);
 await fallback('fifth invalid attempt rate limited',A,bad2,invalid,429);
 await fallback('correct credentials still refused after rate limit',A,bad2,credentials,429);
 await purge('purge rate limited session',A,bad2,204);record(bad2,null,'STATION_DOCUMENT_SESSION_PURGED_STATION');
 // An independent SQLCipher connection reads the persisted scrubbed rows; no raw token, patient detail or credential is printed.
 const output=execFileSync(process.env.DC_PYTHON,['-c',`import json,sys,os
from backend import database,models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
assert database.engine.dialect.driver=='pysqlcipher'
rows=json.load(sys.stdin)
with database.SessionLocal() as db:
    for item in rows:
        r=db.query(models.WorkstationPatientSession).filter_by(id=item['id']).one()
        assert r.claim_token_hash==item['hash'] and r.patient_id is None and r.patient_access_id is None and r.purged_at is not None
        count=db.query(models.AuditLog).filter_by(resource_id=item['id'],action=item['action']).count()
        assert count==1
        assert db.query(models.AuditLog).filter(models.AuditLog.resource_id==item['id'],models.AuditLog.action.in_(['STATION_DOCUMENT_SESSION_PURGED_STATION','STATION_DOCUMENT_SESSION_PURGED_REPLACED','STATION_DOCUMENT_SESSION_PURGED_TTL'])).count()==1
    assert db.query(models.WorkstationPatientSession).filter(models.WorkstationPatientSession.patient_id.isnot(None)).count()==0
print(json.dumps({'verified':len(rows),'pass':True}))
`],{input:JSON.stringify(expected),encoding:'utf8',timeout:30000});
 const db=JSON.parse(output.trim().split('\n').at(-1));assert.equal(db.verified,expected.length);assert(db.pass);mark('independent SQLCipher persisted purge and one-shot audit '+db.verified);
 assert(evidence.every(r=>r.pass));
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-patient-session-results.json',JSON.stringify(evidence,null,2))}
