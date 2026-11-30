// Isolated CI-only, real FastAPI/SQLCipher, real desktop sessions and ECDH pairing.
// No patient fixtures, token minting, credential logging or mocked authorization.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createECDH} from 'node:crypto';
const base='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_SYNTH_PASSWORD&&process.env.DC_EVIDENCE);
const evidence=[];
const scope=process.env.DC_TEST_SCOPE;assert(['stock-session','platform-desktop'].includes(scope),'explicit isolated test scope required');
const request=async(label,path,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(base+path,{method,headers:{...headers,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT01_STOCK_CASE '+JSON.stringify(row));
 assert.equal(r.status,status,label);
 return {body:await r.json().catch(()=>null),cookies:r.headers.getSetCookie(),retryAfter:r.headers.get('Retry-After')};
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
const staff=async(email,cookie)=>{
 const token=await login(email);const headers={...bearer(token.access_token),Cookie:cookie};
 const me=await request('staff identity','/api/auth/me',{headers,status:200});assert(Number.isInteger(me.body.id));
 return {headers,id:me.body.id,token};
};
const pair=async(owner,target,replayStatus=404)=>{
 const issue=await request('owner issues authorized Pocket pairing','/api/mobile/bridge-pairing',{method:'POST',headers:owner,body:{target_user_id:target,destination:'agenda'},status:200});
 assert(issue.body.token_code&&issue.body.target_user_id===target&&issue.body.contains_patient_data===false);
 const key=createECDH('prime256v1');key.generateKeys();
 const claim={token:issue.body.token_code,client_public_key_hex:key.getPublicKey('hex','uncompressed')};
 const paired=await request('real ECDH Pocket claim','/api/mobile/claim-token',{method:'POST',body:claim,status:200});
 assert(paired.body.access_token&&paired.body.refresh_token&&paired.body.user_id===target&&paired.body.server_public_key_hex&&paired.body.encrypted_master_key_hex);
 // Same real loopback client: first two replays prove one-shot consumption (404).
 // The sixth claim attempt must trigger the unmodified server's five-attempt limit.
 const replay=await request(replayStatus===429?'sixth pairing request rate limited':'one-shot pairing replay refused','/api/mobile/claim-token',{method:'POST',body:claim,status:replayStatus});
 if(replayStatus===429){const seconds=Number(replay.retryAfter);assert(Number.isInteger(seconds)&&seconds>=1&&seconds<=600,'Retry-After contract');console.log('LOT01_PAIRING_RATE_LIMIT_PASS');}
 assert(!replay.body?.access_token&&!replay.body?.refresh_token,'refusal must not issue credentials');
 return paired.body;
};
// Actual FastAPI/SQLCipher topology and annex workstation contract; not physical LAN.
const W='/api/workstation';
const phase=process.env.DC_RESTART_PHASE||'initial';
assert(['initial','verify'].includes(phase)&&process.env.DC_LAB_ROOT);
const statePath=process.env.DC_LAB_ROOT+'/restart-state.json';
try{
 if(phase==='verify'){
 const {A,B,id,H}=JSON.parse(fs.readFileSync(statePath,'utf8'));
 const health=await request('topology available after actual restart','/api/health/topology',{status:200});
 assert.equal(health.body.status,'ok');assert.equal(health.body.lanExposed,false);
 const own=await request('revoked annex persists after restart',W+'/registry',{headers:A,status:200});
 assert(own.body.some(x=>x.workstationId===id&&x.revoked===true));
 const other=await request('other tenant remains isolated after restart',W+'/registry',{headers:B,status:200});
 assert(!other.body.some(x=>x.workstationId===id));
 const boot=await request('revoked workstation not restored on bootstrap',W+'/bootstrap',{headers:H,status:200});
 assert.notEqual(boot.body.workstationId,id);
 await request('owner remains operational after restart','/api/auth/me',{headers:A,status:200});
 }else{
 const health=await request('actual topology diagnostic','/api/health/topology',{status:200});
 assert.equal(health.body.status,'ok');assert.equal(health.body.lanExposed,false);
 assert.equal(health.body.connectionUrl,null);assert.equal(health.body.remediation,'LAN_DISABLED_LOOPBACK_ONLY');
 const owner=await login('ci-owner@example.com'),other=await login('ci-other@example.com');
 const A=await register(owner.access_token),B=await register(other.access_token);
 const pin=String(100000+Math.floor(Math.random()*900000));
 await request('owner PIN setup',W+'/owner-pin',{method:'POST',headers:A,body:{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},status:200});
 const issue=await request('single-use annex code issue',W+'/pairing-code',{method:'POST',headers:A,body:{ownerPin:pin},status:200});
 const fresh=await login('ci-owner@example.com');
 const F=bearer(fresh.access_token);
 const bootstrap=await request('unregistered annex bootstrap',W+'/bootstrap',{headers:F,status:200});
 assert.equal(bootstrap.body.workstationId,null);
 const claimed=await request('annex claims code',W+'/pair',{method:'POST',headers:F,body:{code:issue.body.code,displayName:'CI Synthetic Annex'},status:200});
 const cookie=claimed.cookies.find(c=>c.startsWith('dc_workstation='));assert(cookie);
 const H={...F,Cookie:cookie.split(';')[0]};
 const registered=await request('annex registered state',W+'/state',{headers:H,status:200});
 assert(registered.body.workstationId);const id=registered.body.workstationId;
 const duplicate=await login('ci-owner@example.com');
 await request('used annex code replay denied',W+'/pair',{method:'POST',headers:bearer(duplicate.access_token),body:{code:issue.body.code,displayName:'CI Replay'},status:403});
 const own=await request('owner registry',W+'/registry',{headers:A,status:200});assert(own.body.some(x=>x.workstationId===id));
 const oth=await request('other tenant registry isolated',W+'/registry',{headers:B,status:200});assert(!oth.body.some(x=>x.workstationId===id));
 // Station boundary: use real cookies issued by the isolated backend; never print them.
 const wrong=pin==='100000'?'100001':'100000';
 // Reuse the independent real login from the pairing replay; preserve the five-login IP limit.
 const F2=bearer(duplicate.access_token);
 const samePostOtherSession={...F2,Cookie:H.Cookie};
 const restricted=await staff('ci-restricted@example.com',H.Cookie);
 await request('owner workstation protected patient read before station','/api/patients/',{headers:H,status:200});
 await request('wrong PIN cannot switch station',W+'/mode',{method:'POST',headers:H,body:{mode:'station',ownerPin:wrong},status:403});
 const unchanged=await request('wrong PIN leaves workstation unlocked',W+'/state',{headers:H,status:200});assert.equal(unchanged.body.stationLocked,false);
 await request('staff cannot switch workstation even with correct PIN',W+'/mode',{method:'POST',headers:restricted.headers,body:{mode:'station',ownerPin:pin},status:403});
 const mode=await request('owner switches annex to station',W+'/mode',{method:'POST',headers:H,body:{mode:'station',ownerPin:pin},status:200});
 assert.equal(mode.body.stationLocked,true);assert.equal(mode.body.defaultExperience,'station');assert.equal(mode.body.stationEscapeAuthorized,false);
 const locked=await request('station rejects protected patient read','/api/patients/',{headers:H,status:423});assert.equal(locked.body.detail,'WORKSTATION_STATION_LOCKED');
 await request('independent owner workstation still operational','/api/patients/',{headers:A,status:200});
 const refused=await request('wrong PIN cannot escape station',W+'/station/escape',{method:'POST',headers:H,body:{ownerPin:wrong},status:403});assert(!refused.cookies.some(c=>c.startsWith('dc_station_escape=')));
 await request('staff cannot escape station',W+'/station/escape',{method:'POST',headers:restricted.headers,body:{ownerPin:pin},status:403});
 const escape=await request('owner authorizes bounded station escape',W+'/station/escape',{method:'POST',headers:H,body:{ownerPin:pin},status:200});
 assert.equal(escape.body.ok,true);assert.equal(escape.body.expiresInSeconds,300);
 const esc=escape.cookies.find(c=>c.startsWith('dc_station_escape=')&&/httponly/i.test(c)&&/samesite=strict/i.test(c));assert(esc);
 const E={...H,Cookie:H.Cookie+'; '+esc.split(';')[0]};
 const stateE=await request('escape bound to current session',W+'/state',{headers:E,status:200});assert.equal(stateE.body.stationEscapeAuthorized,true);
 await request('authorized temporary escape permits protected read','/api/patients/',{headers:E,status:200});
 const replay=await request('escape copied to separate session denied','/api/patients/',{headers:{...samePostOtherSession,Cookie:E.Cookie},status:423});assert.equal(replay.body.detail,'WORKSTATION_STATION_LOCKED');
 await request('station remains locked without escape cookie','/api/patients/',{headers:H,status:423});
 const relock=await request('owner reapplies station mode revoking old escape',W+'/mode',{method:'POST',headers:E,body:{mode:'station',ownerPin:pin},status:200});assert.equal(relock.body.stationLocked,true);assert.equal(relock.body.stationEscapeAuthorized,false);
 const stale=await request('old escape invalid after revision change','/api/patients/',{headers:E,status:423});assert.equal(stale.body.detail,'WORKSTATION_STATION_LOCKED');
 // Real elapsed-time expiry, no clock manipulation, no token minting, no reduced TTL.
 const renewed=await request('second genuine escape issued',W+'/station/escape',{method:'POST',headers:H,body:{ownerPin:pin},status:200});
 assert.equal(renewed.body.expiresInSeconds,300);assert(Number.isInteger(renewed.body.expiresAt));
 const rc=renewed.cookies.find(c=>c.startsWith('dc_station_escape=')&&/httponly/i.test(c)&&/samesite=strict/i.test(c));assert(rc);
 const T={...H,Cookie:H.Cookie+'; '+rc.split(';')[0]};
 await request('fresh escape permits read before expiry','/api/patients/',{headers:T,status:200});
 const start=performance.now();
 const waitMs=305000;
 console.log('LOT03_REAL_EXPIRY_WAIT_BEGIN seconds=305');
 await new Promise(resolve=>setTimeout(resolve,waitMs));
 const elapsed=performance.now()-start;assert(elapsed>=300000);assert(Date.now()/1000>renewed.body.expiresAt);
 const expired=await request('genuine expired escape replay rejected','/api/patients/',{headers:T,status:423});assert.equal(expired.body.detail,'WORKSTATION_STATION_LOCKED');
 const afterExpiry=await request('station locked after real expiry',W+'/state',{headers:T,status:200});assert.equal(afterExpiry.body.stationLocked,true);assert.equal(afterExpiry.body.stationEscapeAuthorized,false);
 await request('independent owner remains operational after expiry','/api/patients/',{headers:A,status:200});
 console.log('LOT03_REAL_EXPIRY_PASS elapsedSeconds='+Math.floor(elapsed/1000));
 await request('annex revoke',W+'/'+id+'/revoke',{method:'POST',headers:A,body:{ownerPin:pin},status:200});
 const after=await request('revocation persisted in registry',W+'/registry',{headers:A,status:200});assert(after.body.some(x=>x.workstationId===id&&x.revoked===true));
 await request('other tenant remains operational','/api/auth/me',{headers:B,status:200});
 fs.writeFileSync(statePath,JSON.stringify({A,B,id,H}),{mode:0o600,flag:'wx'});
 }
}finally{
 if(phase==='verify')fs.rmSync(statePath,{force:true});
 fs.writeFileSync(process.env.DC_EVIDENCE+'/lot03-workstation-api'+(phase==='verify'?'-restart':'')+'.json',JSON.stringify(evidence,null,2));
}
