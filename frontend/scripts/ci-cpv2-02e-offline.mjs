import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {execFileSync} from 'node:child_process';

// Additional qualification on the already authenticated real Pocket, not a second app.
export async function qualifyPocketOffline({pocket,pocketContext,shell,cardC,cardD,dateKey,shot}) {
  assert.equal(process.env.GITHUB_ACTIONS,'true');
  assert.equal(process.env.ENVIRONMENT,'e2e_install_rehearsal');
  const evidence=process.env.DC_EVIDENCE;
  assert(evidence&&process.env.DC_PYTHON);
  const rows=[];
  const record=(label)=>{rows.push({label,pass:true});fs.writeFileSync(path.join(evidence,'cpv2-02e-offline-results.json'),JSON.stringify(rows));console.log('CPV2_02E_CASE '+label);};
  const oracle=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import json,hashlib',
    'from sqlalchemy import select',
    'from backend import database,models',
    'from backend.models_media_core import ClinicalAsset',
    'assert database.engine.dialect.driver=="pysqlcipher"',
    'with database.SessionLocal() as db:',
    ' out={}',
    ' for model in (models.Patient,models.Appointment,ClinicalAsset):',
    '  table=model.__table__',
    '  data=[dict(row) for row in db.execute(select(table).order_by(*table.primary_key.columns)).mappings()]',
    '  out[table.name]={"count":len(data),"sha256":hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()}',
    ' print(json.dumps(out,sort_keys=True))'
  ].join('\n')],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  const rights=state=>pocket.waitForFunction(s=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')===s,state,{timeout:30000});
  const refresh=pocket.getByRole('button',{name:'Synchroniser les données mobiles',exact:true});
  const snapshot=()=>pocket.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/mobile/snapshot'&&u.searchParams.get('target_date')===dateKey&&r.status()===200;},{timeout:30000});
  const sync=async()=>{await refresh.waitFor({state:'visible',timeout:30000});const r=snapshot();await refresh.click({timeout:30000});await r;await rights('ready');};
  await sync();
  await cardC.waitFor({state:'visible',timeout:30000});await cardD.waitFor({state:'visible',timeout:30000});
  record('fresh authorized agenda with both synthetic patients');
  const before=oracle();
  assert.equal(Object.keys(before).length,3);
  record('independent SQLCipher baseline patient appointment media tables');
  const writes=[];
  const observe=r=>{const u=new URL(r.url());if(u.pathname.startsWith('/api/mobile/')&&!['GET','HEAD','OPTIONS'].includes(r.method())&&u.pathname!=='/api/mobile/refresh-token')writes.push(r.method());};
  pocket.on('request',observe);
  try {
    await shot(pocket,'cpv2-02e-before');
    await pocketContext.setOffline(true);
    await pocket.waitForFunction(()=>navigator.onLine===false,{},{timeout:10000});
    await rights('unavailable');
    record('browser offline and live permissions denied');
    await cardC.waitFor({state:'hidden',timeout:15000});await cardD.waitFor({state:'hidden',timeout:15000});
    assert.equal(await pocket.locator('[data-mobile-patient-cockpit],[data-patient-avatar]').count(),0);
    assert(await shell.locator('[data-mobile-nav-item="patients"]').isDisabled());
    record('offline patient identities photos and navigation withheld');
    await refresh.click({timeout:30000});
    await pocket.getByText(/Hors réseau — données du .* mises en cache à/i).waitFor({state:'visible',timeout:30000});
    record('cached date and freshness warning visible');
    await shot(pocket,'cpv2-02e-offline');
    await pocketContext.setOffline(false);
    await pocket.waitForFunction(()=>navigator.onLine===true,{},{timeout:10000});
    await rights('ready');
    record('network restoration revalidates encrypted permissions');
    await sync();
    await cardC.waitFor({state:'visible',timeout:30000});await cardD.waitFor({state:'visible',timeout:30000});
    await pocket.getByText(/Hors réseau — données du .* mises en cache à/i).waitFor({state:'hidden',timeout:15000});
    record('explicit refresh obtains current snapshot and removes stale warning');
    await shot(pocket,'cpv2-02e-reconnected');
    assert.equal(writes.length,0,'unexpected mobile non-read request during offline/reconnect');
    record('no mobile non-read requests except session refresh');
    assert.deepEqual(oracle(),before);
    record('independent SQLCipher table hashes unchanged');
  } finally {
    pocket.off('request',observe);
    await pocketContext.setOffline(false);
  }
}

 // R2 uses the actual browser-paired synthetic device and the same SQLCipher oracle.
 // Client clock acceleration is not a claim of real server-side JWT expiry.
export async function qualifyPocketSession({pocket,pocketContext,shell,dateKey,claimResponse,api,shot}) {
  assert.equal(process.env.GITHUB_ACTIONS,'true');
  assert.equal(process.env.ENVIRONMENT,'e2e_install_rehearsal');
  assert.equal(api,'http://127.0.0.1:8008');
  const evidence=process.env.DC_EVIDENCE;
  const rows=[];
  const record=label=>{rows.push({label,pass:true});fs.writeFileSync(path.join(evidence,'cpv2-02e-session-results.json'),JSON.stringify(rows));console.log('CPV2_02E_R2_CASE '+label);};
  const oracle=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import json,hashlib',
    'from sqlalchemy import select',
    'from backend import database,models',
    'from backend.models_media_core import ClinicalAsset',
    'assert database.engine.dialect.driver=="pysqlcipher"',
    'with database.SessionLocal() as db:',
    ' out={}',
    ' for model in (models.Patient,models.Appointment,ClinicalAsset):',
    '  table=model.__table__',
    '  data=[dict(row) for row in db.execute(select(table).order_by(*table.primary_key.columns)).mappings()]',
    '  out[table.name]={"count":len(data),"sha256":hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()}',
    ' print(json.dumps(out,sort_keys=True))'
  ].join('\n')],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  // The reused A/B write journey selects dateKey+7; observe the real selected date.
  dateKey=await pocket.getByLabel('Choisir la date du planning').inputValue();
  assert(/^\d{4}-\d{2}-\d{2}$/.test(dateKey));
  const before=oracle();
  const rights=state=>pocket.waitForFunction(s=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')===s,state,{timeout:30000});
  const refresh=pocket.getByRole('button',{name:'Synchroniser les données mobiles',exact:true});
  const pathIs=(r,p)=>new URL(r.url()).pathname===p;
  const snapshot=()=>pocket.waitForResponse(r=>pathIs(r,'/api/mobile/snapshot')&&new URL(r.url()).searchParams.get('target_date')===dateKey&&r.status()===200,{timeout:30000});
  await rights('ready');
  await refresh.waitFor({state:'visible',timeout:30000});
  const initial=snapshot();await refresh.click({timeout:30000});const first=await initial;await rights('ready');
  const claim=await claimResponse.json();
  const actual=await first.request().headerValue('authorization');
  assert(typeof claim.access_token==='string'&&typeof claim.refresh_token==='string'&&typeof claim.device_id==='string');
  assert.equal(actual===('Bearer '+claim.access_token),true,'initial browser session differs from pairing');
  const payload=JSON.parse(Buffer.from(claim.access_token.split('.')[1],'base64url').toString('utf8'));
  assert(Number.isFinite(payload.exp)&&payload.device_id===claim.device_id);
  assert(payload.exp*1000>Date.now()+60000);
  record('real pairing and live authenticated snapshot established');
  const rotations=[], snapshotResponses=[];
  const observe=r=>{if(pathIs(r,'/api/mobile/refresh-token')&&r.method()==='POST')rotations.push(1);};
  // There may be another snapshot in flight from an earlier legitimate sync.
  // Observe all successful snapshots, and require the actual rotated bearer
  // rather than assuming the first response after a click belongs to it.
  const observeSnapshot=r=>{
    if(pathIs(r,'/api/mobile/snapshot')&&new URL(r.url()).searchParams.get('target_date')===dateKey&&r.status()===200)snapshotResponses.push(r);
  };
  pocket.on('request',observe);
  pocket.on('response',observeSnapshot);
  let rotated;
  let rotationPhase='start-rotation';
  try {
    const rr=pocket.waitForResponse(r=>pathIs(r,'/api/mobile/refresh-token')&&r.request().method()==='POST',{timeout:30000});
    const started=pocket.waitForRequest(r=>pathIs(r,'/api/mobile/refresh-token')&&r.method()==='POST',{timeout:30000});
    await pocket.clock.setFixedTime(new Date(payload.exp*1000-30000));
    const clicked=refresh.click({timeout:30000});
    await started;
    await pocket.clock.setFixedTime(new Date());
    await clicked;
    const response=await rr;
    assert.equal(response.status(),200);
    rotated=await response.json();
    assert.equal(rotated.device_id===claim.device_id,true);
    assert.equal(rotated.access_token!==claim.access_token&&rotated.refresh_token!==claim.refresh_token,true);
    record('client near-expiry initiates real successful rotating refresh');
    rotationPhase='await-rotated-snapshot';
    const deadline=Date.now()+30000;
    let matched=false;
    while(!matched){
      for(const candidate of snapshotResponses){
        if((await candidate.request().headerValue('authorization'))===('Bearer '+rotated.access_token)){matched=true;break;}
      }
      if(matched)break;
      assert(Date.now()<deadline,'no successful snapshot using rotated bearer');
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    rotationPhase='rights-revalidated';
    await rights('ready');
    assert.equal(rotations.length,1,'refresh must rotate exactly once');
    record('fresh browser snapshot uses rotated bearer with one refresh');
    assert.deepEqual(oracle(),before);
    record('no clinical table delta after refresh');
  } catch(error) {
    const diagnostic={phase:rotationPhase,errorType:error?.name||'Error',refreshRequests:rotations.length,snapshotResponses:snapshotResponses.length};
    fs.writeFileSync(path.join(evidence,'cpv2-02e-session-diagnostic.json'),JSON.stringify(diagnostic));
    console.log('CPV2_E7_SESSION_DIAGNOSTIC '+JSON.stringify(diagnostic));
    throw error;
  } finally {
    pocket.off('request',observe);
    pocket.off('response',observeSnapshot);
    await pocket.clock.setFixedTime(new Date());
  }
  const authorization={'Authorization':'Bearer '+rotated.access_token};
  await pocketContext.setOffline(true);
  try {
    await pocket.waitForFunction(()=>navigator.onLine===false,{},{timeout:10000});
    await rights('unavailable');
    record('device disconnected before revocation');
    const revoke=await fetch(api+'/api/mobile/revoke-device',{method:'POST',headers:authorization,signal:AbortSignal.timeout(20000)});
    assert.equal(revoke.status,200);
    assert.equal((await revoke.json()).revoked,true);
    record('actual API revokes the paired synthetic device while browser offline');
    const denied=await fetch(api+'/api/mobile/snapshot?target_date='+encodeURIComponent(dateKey),{headers:authorization,signal:AbortSignal.timeout(20000)});
    assert.equal(denied.status,401);
    record('revoked access token refused by actual API');
    const deniedRefresh=await fetch(api+'/api/mobile/refresh-token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:rotated.refresh_token}),signal:AbortSignal.timeout(20000)});
    assert.equal(deniedRefresh.status,401);
    record('revoked refresh token refused by actual API');
    await pocketContext.setOffline(false);
    await pocket.waitForURL(u=>u.pathname==='/mobile/onboarding',{timeout:45000});
    assert.equal(await pocket.locator('[data-mobile-patient-cockpit],[data-patient-avatar],[data-dc-mobile-shell]').count(),0);
    record('reconnection fails closed and redirects to onboarding');
    const cleared=await pocket.evaluate(async()=>{
      const keys=await new Promise((resolve,reject)=>{
        const open=indexedDB.open('digital-crown-zka');
        open.onerror=()=>reject(new Error('IndexedDB read failed'));
        open.onsuccess=()=>{const db=open.result;if(!db.objectStoreNames.contains('secure_keys')){db.close();resolve([]);return;}const req=db.transaction('secure_keys','readonly').objectStore('secure_keys').getAllKeys();req.onerror=()=>{db.close();reject(new Error('IndexedDB keys failed'));};req.onsuccess=()=>{db.close();resolve(req.result);};};
      });
      return !keys.some(k=>/^zka_(credentials|last_snapshot|bridge_context|action_queue(?:_v2)?|biometric_vault_v1|platform_approval_v1)$/.test(String(k)))&&!localStorage.getItem('token')&&!localStorage.getItem('refresh_token');
    });
    assert.equal(cleared,true);
    record('session snapshot bridge queue and vault keys absent after invalidation');
    await shot(pocket,'cpv2-02e-revoked-onboarding');
    assert.deepEqual(oracle(),before);
    record('no clinical table delta after revoke and reconnect');
  } finally {await pocketContext.setOffline(false);}
}

// R3 exercises the existing restricted real browser and canonical team API.
// Expired signed fixtures use the ephemeral isolated test key only; no time
// passage or naturally aged device credential is claimed.
export async function qualifyPocketPermissions({page,context,shell,claimResponse,api,owner,foreignOwner,memberId,ownPatientId,foreignPatientId,shot}) {
  assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
  assert.equal(api,'http://127.0.0.1:8008');
  assert.equal(process.env.DATABASE_URL,'sqlite:///'+path.join(process.env.DC_LAB_ROOT,'fresh-rehearsal.db'));
  const evidence=process.env.DC_EVIDENCE, rows=[];
  const record=label=>{rows.push({label,pass:true});fs.writeFileSync(path.join(evidence,'cpv2-02e-permission-results.json'),JSON.stringify(rows));console.log('CPV2_02E_R3_CASE '+label);};
  const oracle=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import json,hashlib',
    'from sqlalchemy import select',
    'from backend import database,models',
    'from backend.models_media_core import ClinicalAsset',
    'assert database.engine.dialect.driver=="pysqlcipher"',
    'with database.SessionLocal() as db:',
    ' out={}',
    ' for model in (models.Patient,models.Appointment,ClinicalAsset):',
    '  table=model.__table__',
    '  data=[dict(row) for row in db.execute(select(table).order_by(*table.primary_key.columns)).mappings()]',
    '  out[table.name]={"count":len(data),"sha256":hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()}',
    ' print(json.dumps(out,sort_keys=True))'
  ].join('\n')],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  const before=oracle();
  const claim=await claimResponse.json();
  assert.equal(claim.user_id,memberId);
  assert(typeof claim.access_token==='string'&&typeof claim.refresh_token==='string');
  const headers={Authorization:'Bearer '+claim.access_token};
  const call=async(p,{status=200,method='GET',h=headers,body}={})=>{
    const r=await fetch(api+p,{method,headers:body===undefined?h:{...h,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(20000)});
    assert.equal(r.status,status,p+' '+method);return r;
  };
  const photo=id=>'/api/mobile/patients/'+id+'/photo';
  const rights=state=>page.waitForFunction(s=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')===s,state,{timeout:30000});
  const nav=shell.locator('[data-mobile-nav-item="patients"]');
  await rights('ready');
  assert(await nav.isDisabled());
  await call('/api/mobile/capabilities');
  record('original paired restricted session valid with patient rights denied');
  // Preserve all claims except timestamps; use the actual JOSE verifier in the running backend.
  // JWT strings are passed via stdin, never CLI arguments, logs, files or evidence.
  const expired=JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import os,sys,json,time',
    'from jose import jwt',
    'from backend.security import SECRET_KEY,ALGORITHM',
    'assert os.environ["GITHUB_ACTIONS"]=="true" and os.environ["ENVIRONMENT"]=="e2e_install_rehearsal" and os.environ["DIGITALCROWN_ISOLATED_RUNTIME"]=="true"',
    'data=json.load(sys.stdin)',
    'result={}',
    'for kind,token in data.items():',
    ' p=jwt.decode(token,SECRET_KEY,algorithms=[ALGORITHM])',
    ' assert p["type"]==kind',
    ' p["iat"]=int(time.time())-3600',
    ' p["exp"]=int(time.time())-120',
    ' result[kind]=jwt.encode(p,SECRET_KEY,algorithm=ALGORITHM)',
    'print(json.dumps(result))'
  ].join('\n')],{input:JSON.stringify({mobile:claim.access_token,mobile_refresh:claim.refresh_token}),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  await call('/api/mobile/capabilities',{h:{Authorization:'Bearer '+expired.mobile},status:401});
  record('actual backend rejects correctly signed expired access JWT');
  await call('/api/mobile/refresh-token',{h:{},method:'POST',body:{refresh_token:expired.mobile_refresh},status:401});
  record('actual backend rejects correctly signed expired refresh JWT');
  await call('/api/mobile/capabilities');
  record('valid paired access still accepted after expired-token negatives');
  const team='/api/team/'+memberId;
  const grant={agenda:true,patients:true}, deny={agenda:true,patients:false};
  const audit=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import sys,json',
    'from backend import database,models',
    'assert database.engine.dialect.driver=="pysqlcipher"',
    'with database.SessionLocal() as db:',
    ' u=db.get(models.User,int(sys.argv[1]))',
    ' a=db.query(models.AuditLog).filter_by(action="TEAM_PERMISSIONS_UPDATED",resource_type="User",resource_id=str(u.id),employer_id=u.employer_id,user_id=u.employer_id).count()',
    ' print(json.dumps({"patients":u.permissions.get("patients"),"agenda":u.permissions.get("agenda"),"audit":a}))'
  ].join('\n'),String(memberId)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  const auditBefore=audit();
  assert.equal(auditBefore.patients,false);assert.equal(auditBefore.agenda,true);
  await call(team,{h:foreignOwner,method:'PUT',body:{permissions:grant},status:404});
  assert.deepEqual(audit(),auditBefore);
  record('foreign cabinet cannot grant rights on this practitioner account');
  let granted=false;
  try {
    const response=await call(team,{h:owner,method:'PUT',body:{permissions:grant}});
    granted=true;
    assert.equal((await response.json()).permissions.patients,true);
    const auditGrant=audit();
    assert.equal(auditGrant.patients,true);assert.equal(auditGrant.audit,auditBefore.audit+1);
    record('canonical owner team API grants permission and persists audited change');
    const own=await call(photo(ownPatientId));
    assert.equal(own.headers.get('content-type'),'image/jpeg');
    assert((own.headers.get('cache-control')||'').includes('no-store'));
    const bytes=Buffer.from(await own.arrayBuffer());assert(bytes[0]===255&&bytes[1]===216);
    const cross=await call(photo(foreignPatientId),{status:403});
    assert((cross.headers.get('content-type')||'').includes('application/json'));
    record('same bearer allows own-cabinet photo but denies other cabinet');
    // Independent decryption of actual synthetic API responses; no key or
    // plaintext is written to evidence. The live backend performs authorization.
    const decrypt=async response=>{
      const encrypted=await response.json();
      assert(typeof encrypted.payload==='string'&&encrypted.payload.length>40);
      return JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',
        'import sys,json; from backend.services.zka_crypto import decrypt_payload; print(json.dumps(decrypt_payload(json.load(sys.stdin)["payload"])))'
      ],{input:JSON.stringify(encrypted),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
    };
    const tenantPatients=JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
      'import sys,json',
      'from backend import database,models',
      'with database.SessionLocal() as db:',
      ' u=db.get(models.User,int(sys.argv[1]))',
      ' p=db.query(models.Patient.id).filter(models.Patient.employer_id==u.employer_id,models.Patient.deleted_at.is_(None)).all()',
      ' print(json.dumps(sorted(x[0] for x in p)))'
    ].join('\n'),String(memberId)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
    const list=await decrypt(await call('/api/mobile/patients'));
    assert.deepEqual(list.data.map(p=>p.id).sort((a,b)=>a-b),tenantPatients);
    assert(tenantPatients.includes(ownPatientId)&&!tenantPatients.includes(foreignPatientId));
    record('patient list matches independent cabinet scope exactly');
    const search=await decrypt(await call('/api/mobile/patient-cockpit/search?q=Fixture'));
    assert(search.patients.some(p=>p.id===ownPatientId));
    assert(search.patients.every(p=>tenantPatients.includes(p.id)));
    record('cockpit search returns only authorized cabinet patients');
    const cockpit='/api/mobile/patient-cockpit/';
    const ownCockpit=await decrypt(await call(cockpit+ownPatientId));
    assert.equal(ownCockpit.patient.id,ownPatientId);
    assert.equal(ownCockpit.clinical_context,null);
    assert.equal(ownCockpit.finance,null);
    assert.equal(ownCockpit.patient.medical_alert_summary,null);
    record('practitioner account with patient-only grant receives no clinical or finance context');
    const resources=await decrypt(await call(cockpit+ownPatientId+'/resources'));
    assert.deepEqual(resources,{documents:[],panoramics:[]});
    record('restricted account cannot access clinical resources even for own cabinet');
    for(const suffix of ['', '/resources']){
      const alien=await call(cockpit+foreignPatientId+suffix,{status:404});
      const absent=await call(cockpit+'2147483647'+suffix,{status:404});
      assert.deepEqual(await alien.json(),await absent.json());
    }
    record('foreign and nonexistent cockpit and resources indistinguishable 404');
    for(const endpoint of [cockpit+ownPatientId+'/context',cockpit+foreignPatientId+'/context']){
      await call(endpoint,{method:'POST',body:{resource_type:'patient'},status:403});
    }
    record('clinical context creation denied for both own and foreign patient');
    await page.reload({waitUntil:'domcontentloaded'});
    await shell.waitFor({timeout:45000});await rights('ready');
    await page.waitForFunction(()=>{const n=document.querySelector('[data-mobile-nav-item="patients"]');return n instanceof HTMLButtonElement&&!n.disabled;},{},{timeout:30000});
    record('same browser session revalidates granted patient navigation on reload');
    await shot(page,'cpv2-02e-permission-granted');
    await context.setOffline(true);
    await page.waitForFunction(()=>navigator.onLine===false,{},{timeout:10000});await rights('unavailable');
    assert(await nav.isDisabled());
    record('offline browser hides granted navigation before remote permission change');
    const revoked=await call(team,{h:owner,method:'PUT',body:{permissions:deny}});
    granted=false;
    assert.equal((await revoked.json()).permissions.patients,false);
    const auditRevoke=audit();
    assert.equal(auditRevoke.patients,false);assert.equal(auditRevoke.audit,auditBefore.audit+2);
    record('owner revokes permission while Pocket offline and DB audit persists');
    const forbidden=await call(photo(ownPatientId),{status:403});
    assert((forbidden.headers.get('content-type')||'').includes('application/json'));
    assert(!(await forbidden.text()).includes('image/jpeg'));
    await call('/api/mobile/capabilities');
    record('same nonrevoked bearer now denied patient photo but still has live session');
    for(const endpoint of ['/api/mobile/patients','/api/mobile/patient-cockpit/search?q=Fixture','/api/mobile/patient-cockpit/'+ownPatientId,'/api/mobile/patient-cockpit/'+ownPatientId+'/resources']){
      const refused=await call(endpoint,{status:403});
      const data=await refused.json();
      assert.equal(Object.hasOwn(data,'payload'),false);
    }
    record('revoked patient permission blocks list search cockpit and resources without encrypted payload');
    for(const endpoint of ['/api/mobile/patients','/api/mobile/patient-cockpit/'+ownPatientId]){
      const unauth=await call(endpoint,{h:{Authorization:'Bearer invalid-synthetic-token'},status:401});
      assert.equal(Object.hasOwn(await unauth.json(),'payload'),false);
    }
    record('invalid bearer denied before patient content serialization');
    await context.setOffline(false);
    await page.waitForFunction(()=>navigator.onLine===true,{},{timeout:10000});await rights('ready');
    await page.goto(new URL('/mobile/dashboard?tab=patients',page.url()).href,{waitUntil:'domcontentloaded'});
    await shell.waitFor({timeout:45000});await rights('ready');
    assert(await nav.isDisabled());
    assert.equal(await page.locator('[data-mobile-patient-search],[data-mobile-patient-cockpit],[data-patient-avatar]').count(),0);
    await shot(page,'cpv2-02e-permission-revoked');
    record('reconnection and direct patient navigation fail closed after grant withdrawal');
    assert.deepEqual(oracle(),before);
    assert.equal(audit().patients,false);
    record('clinical table fingerprints unchanged and restricted permission restored');
  } finally {
    await context.setOffline(false);
    if(granted)await call(team,{h:owner,method:'PUT',body:{permissions:deny}});
  }
}


// R4: actual waiting-room click, real committed HTTP response lost at transport,
// synthetic legacy storage entries, then real reconnect. A stale overwrite is RED.
export async function qualifyPocketReplay({pocket,pocketContext,shell,claimResponse,api,tenantId,shot}) {
  assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
  assert.equal(api,'http://127.0.0.1:8008');
  assert.equal(process.env.DATABASE_URL,'sqlite:///'+path.join(process.env.DC_LAB_ROOT,'fresh-rehearsal.db'));
  const evidence=process.env.DC_EVIDENCE,rows=[];
  const record=(label,pass=true,details={})=>{rows.push({label,pass,...details});fs.writeFileSync(path.join(evidence,'cpv2-02e-replay-results.json'),JSON.stringify(rows));console.log('CPV2_02E_R4_CASE '+JSON.stringify(rows.at(-1)));};
  const claim=await claimResponse.json();
  assert.equal(claim.tenant_id,tenantId);
  const auth={Authorization:'Bearer '+claim.access_token};
  const db=()=>JSON.parse(execFileSync(process.env.DC_PYTHON,['-c',[
    'import json,sys,hashlib',
    'from sqlalchemy import select',
    'from backend import database,models',
    'from backend.models_media_core import ClinicalAsset',
    'assert database.engine.dialect.driver=="pysqlcipher"',
    'tenant=int(sys.argv[1])',
    'with database.SessionLocal() as db:',
    ' p=db.query(models.Patient).filter_by(employer_id=tenant).filter(models.Patient.nom=="CPV2-SYNTHETIC").one()',
    ' a=db.query(models.Appointment).filter_by(patient_id=p.id,employer_id=tenant).one()',
    ' foreign=db.query(models.Appointment).filter(models.Appointment.employer_id!=tenant).order_by(models.Appointment.id).first()',
    ' assert foreign is not None',
    ' def digest(model,exclude=None):',
    '  t=model.__table__',
    '  q=select(t).order_by(*t.primary_key.columns)',
    '  if exclude is not None: q=q.where(t.c.id!=exclude)',
    '  data=[dict(row) for row in db.execute(q).mappings()]',
    '  return {"count":len(data),"sha256":hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()}',
    ' print(json.dumps({"id":a.id,"status":a.status.name,"revision":a.clinical_revision,"date":a.datetime_start.date().isoformat(),"foreign":foreign.id,"patient":digest(models.Patient),"media":digest(ClinicalAsset),"other_appointments":digest(models.Appointment,a.id)}))'
  ].join('\n'),String(tenantId)],{encoding:'utf8',timeout:30000}).trim().split('\n').at(-1));
  const before=db(),target='/api/mobile/appointments/'+before.id+'/status';
  assert.equal(before.status,'PREVU','synthetic appointment initial enum name');
  assert.equal(await pocket.getByLabel('Choisir la date du planning').inputValue(),before.date);
  const sameOther=()=>{const now=db();for(const k of ['patient','media','other_appointments'])assert.deepEqual(now[k],before[k]);return now;};
  // Dedicated loopback transport: no pooled stale socket and no implicit retry.
  // Preserve the precise request, ID and revision; browser traffic is unchanged.
  const patch=async(status,id=crypto.randomUUID(),endpoint=target,revision=db().revision)=>{
    const body=JSON.stringify({status,expected_revision:revision});
    return new Promise((resolve,reject)=>{
      const req=http.request(api+endpoint,{method:'PATCH',agent:false,headers:{...auth,'Content-Type':'application/json','Content-Length':Buffer.byteLength(body),'X-Mobile-Action-Id':id,Connection:'close'}},res=>{
        const chunks=[];let size=0;
        res.on('data',chunk=>{size+=chunk.length;if(size>65536){res.destroy(new Error('E7_RESPONSE_TOO_LARGE'));return;}chunks.push(chunk);});
        res.on('error',reject);
        res.on('end',()=>resolve({status:res.statusCode,json:async()=>JSON.parse(Buffer.concat(chunks).toString('utf8'))}));
      });
      req.setTimeout(20000,()=>req.destroy(new Error('E7_LOOPBACK_TIMEOUT')));
      req.on('error',reject);
      req.end(body);
    });
  };
  const queue=()=>pocket.evaluate(async()=>{
    const d=await new Promise((resolve,reject)=>{const r=indexedDB.open('digital-crown-zka');r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(Error('open queue'));});
    try{return await new Promise((resolve,reject)=>{const r=d.transaction('secure_keys','readonly').objectStore('secure_keys').get('zka_action_queue_v2');r.onsuccess=()=>resolve(Array.isArray(r.result)?r.result.map(x=>({id:x.id,method:x.method,path:new URL(x.url).pathname,status:x.body?.status})):[]);r.onerror=()=>reject(Error('read queue'));});}finally{d.close();}
  });
  const waitQueue=async(predicate)=>{const until=Date.now()+20000;for(;;){const q=await queue();if(predicate(q))return q;assert(Date.now()<until,'queue condition not reached');await new Promise(r=>setTimeout(r,100));}};
  const rights=state=>pocket.waitForFunction(s=>document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status')===s,state,{timeout:30000});
  record('isolated target appointment and independent SQLCipher baseline');
  const other=await patch('EN_ATTENTE',crypto.randomUUID(),'/api/mobile/appointments/'+before.foreign+'/status');
  const missing=await patch('EN_ATTENTE',crypto.randomUUID(),'/api/mobile/appointments/2147483647/status');
  assert.equal(other.status,404);assert.equal(missing.status,404);
  assert.deepEqual(await other.json(),await missing.json());
  assert.equal(sameOther().status,before.status);
  record('cross-cabinet and nonexistent appointment status return indistinguishable 404');
  const observed=[];
  const onRequest=r=>{if(!['GET','HEAD','OPTIONS'].includes(r.method())){const u=new URL(r.url());observed.push({origin:u.origin,path:u.pathname,method:r.method(),action:r.headers()['x-mobile-action-id']||null});}};
  let firstId=null,firstRevision=null,delivered=false,routeInstalled=false;
  let phase='before-waiting-status';
  const routePattern='**'+target;
  const loss=async route=>{
    if(route.request().method()!=='PATCH'||delivered){await route.fallback();return;}
    const req=route.request(),action=req.headers()['x-mobile-action-id'];
    const authorization=await req.headerValue('authorization');
    assert(typeof action==='string'&&action.length>0);
    assert.equal(authorization===auth.Authorization,true,'paired browser bearer mismatch');
    const intent=req.postDataJSON();
    assert.equal(intent.status,'EN_COURS');assert.equal(intent.expected_revision,db().revision);
    const result=await patch('EN_COURS',action,target,intent.expected_revision);
    assert.equal(result.status,200);
    assert.deepEqual(await result.json(),{id:before.id,status:'EN_COURS'});
    firstId=action;firstRevision=intent.expected_revision;delivered=true;
    // Commit occurred in the real API; only the response to the browser is lost.
    await route.abort('failed');
  };
  try {
    phase='waiting-status-request';
    assert.equal((await patch('EN_ATTENTE')).status,200);
    phase='waiting-status-db';
    assert.equal(db().status,'EN_SALLE_ATTENTE');
    phase='wait-rights-before-refresh';
    await rights('ready');
    phase='explicit-snapshot-refresh';
    const refreshed=pocket.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/snapshot'&&new URL(r.url()).searchParams.get('target_date')===before.date&&r.status()===200,{timeout:30000});
    await pocket.getByRole('button',{name:'Synchroniser les données mobiles',exact:true}).click({timeout:30000});await refreshed;
    phase='waiting-room-navigation';
    await rights('ready');
    await shell.locator('[data-mobile-nav-item="today"]').click({timeout:30000});
    await pocket.waitForFunction(()=>{const node=document.querySelector('[data-dc-pocket-waiting-count]');return node&&Number(node.getAttribute('data-dc-pocket-waiting-count'))>0;},{},{timeout:30000});
    await pocket.locator('[data-dc-pocket-waiting-count]').click({timeout:30000});
    const card=pocket.locator('[data-mob5i-waiting-patient="'+before.id+'"]');
    await card.getByRole('button',{name:'Au fauteuil',exact:true}).waitFor({timeout:30000});
    record('real waiting-room action available for synthetic appointment');
    phase='lost-ack-browser-action';
    await pocket.route(routePattern,loss);routeInstalled=true;
    await card.getByRole('button',{name:'Au fauteuil',exact:true}).click({timeout:30000});
    const queued=await waitQueue(q=>q.length===1&&q[0].id===firstId);
    assert(delivered&&firstId);
    assert.equal(queued[0].status,'EN_COURS');assert.equal(queued[0].path,target);
    assert.equal(db().status,'EN_FAUTEUIL');
    record('real status committed but lost ACK leaves same action ID queued');
    phase='offline-queue-fixtures';
    await pocketContext.setOffline(true);await rights('unavailable');
    assert.equal(await pocket.locator('[data-mob5i-waiting-patient]').count(),0);
    assert.equal((await queue()).length,1);
    record('offline hides waiting-room identities and preserves pending action');
    // Inject old unsafe storage records, not mock endpoints or patient content.
    const fixtureCount=await pocket.evaluate(async ({target})=>{
      const d=await new Promise((resolve,reject)=>{const r=indexedDB.open('digital-crown-zka');r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(Error('open fixture'));});
      try{return await new Promise((resolve,reject)=>{
        const tx=d.transaction('secure_keys','readwrite'),s=tx.objectStore('secure_keys'),r=s.get('zka_action_queue_v2');
        r.onsuccess=()=>{
          const q=r.result;if(!Array.isArray(q)||q.length!==1){tx.abort();return;}
          const a=q[0],base=new URL(a.url).origin;
          const x=[
            {...a,id:'r4-legacy-delete',method:'DELETE',url:base+target.replace(/\/status$/,'')},
            {...a,id:'r4-legacy-clinical',method:'POST',url:base+'/api/mobile/patients',body:{nom:'FORBIDDEN-REPLAY-FIXTURE'}},
            {...a,id:'r4-foreign-origin',url:'https://invalid.example'+target},
            {...a,id:'r4-foreign-cabinet',cabinetPublicId:'r4-other-cabinet'},
            {...a,id:'r4-foreign-device',deviceId:'r4-other-device'}
          ];
          s.put([...q,...x],'zka_action_queue_v2');
        };
        tx.oncomplete=()=>resolve(6);tx.onabort=()=>reject(Error('fixture transaction aborted'));tx.onerror=()=>reject(Error('fixture transaction failed'));
      });}finally{d.close();}
    },{target});
    assert.equal(fixtureCount,6);
    assert.equal((await queue()).length,6);
    record('nonempty legacy queue includes destructive clinical foreign-origin and foreign-scope fixtures');
    assert.equal((await patch('TERMINE')).status,200);
    assert.equal(db().status,'TERMINE');
    record('newer authorized server status commits while original browser disconnected');
    phase='reconnect-original-intent';
    await pocket.unroute(routePattern,loss);routeInstalled=false;
    pocket.on('request',onRequest);
    const replay=pocket.waitForResponse(r=>new URL(r.url()).pathname===target&&r.request().method()==='PATCH',{timeout:30000});
    await pocketContext.setOffline(false);
    const response=await replay;
    assert.equal((await response.request().headerValue('x-mobile-action-id'))===firstId,true,'original action ID not reused');
    // A safe implementation may acknowledge a duplicate or reject a conflict.
    assert([200,409].includes(response.status()));
    await rights('ready');
    if(response.status()===200)await waitQueue(q=>q.length===0);
    else await waitQueue(q=>q.length<=1&&q.every(a=>a.id===firstId));
    assert.equal(observed.filter(x=>x.path===target&&x.method==='PATCH'&&x.action===firstId).length,1);
    assert.equal(observed.filter(x=>x.action&&x.action.startsWith('r4-')).length,0);
    assert.equal(observed.filter(x=>x.origin!==new URL(pocket.url()).origin||x.path.startsWith('/api/mobile/patients')||x.method==='DELETE').length,0);
    record('only allowed original action retried; unsafe legacy entries never transmitted');
    phase='conflict-and-concurrency';
    const final=sameOther();
    record('no patient media or other appointment changed during replay');
    // Same scoped action cannot be reused with changed payload, even at current revision.
    const conflict=await patch('PLANIFIE',firstId,target,final.revision);
    assert.equal(conflict.status,409);assert.equal((await conflict.json()).detail,'MOBILE_STATUS_INTENT_CONFLICT');
    assert.equal(db().revision,final.revision);
    record('same action ID with changed intent refused without revision delta');
    const stale=await patch('EN_ATTENTE',crypto.randomUUID(),target,firstRevision);
    assert.equal(stale.status,409);assert.equal((await stale.json()).detail,'MOBILE_STATUS_STALE_REVISION');
    assert.equal(db().revision,final.revision);
    record('first delivery of stale action with fresh ID refused');
    const old=await fetch(api+target,{method:'PATCH',headers:{...auth,'Content-Type':'application/json','X-Mobile-Action-Id':crypto.randomUUID()},body:JSON.stringify({status:'EN_ATTENTE'}),signal:AbortSignal.timeout(20000)});
    assert.equal(old.status,409);assert.equal((await old.json()).detail,'MOBILE_STATUS_INTENT_REQUIRED');
    record('legacy unbound write refused');
    const concurrentId=crypto.randomUUID(), rev=final.revision;
    const concurrent=await Promise.all([patch('TERMINE',concurrentId,target,rev),patch('TERMINE',concurrentId,target,rev)]);
    assert.deepEqual(concurrent.map(r=>r.status),[200,200]);
    assert.equal(db().revision,rev+1);assert.equal(db().status,'TERMINE');
    record('concurrent duplicate commits exactly once');
    const raceRevision=db().revision;
    const race=await Promise.all([patch('TERMINE',crypto.randomUUID(),target,raceRevision),patch('TERMINE',crypto.randomUUID(),target,raceRevision)]);
    assert.deepEqual(race.map(r=>r.status).sort(),[200,409]);
    assert.equal(db().revision,raceRevision+1);
    record('concurrent different intents with same revision admit one write');
    // This is an acceptance assertion, not an expected-failure exemption.
    record('lost-ACK retry preserves newer authoritative appointment status',final.status==='TERMINE',{expected:'TERMINE',actual:final.status,replayHttp:response.status()});
    await shot(pocket,'cpv2-02e-r4-after-replay');
  } catch(error) {
    const safeCode=value=>typeof value==='string'&&/^[A-Z0-9_]{1,48}$/.test(value)?value:null;
    const diagnostic={phase,errorType:error?.name||'Error',code:safeCode(error?.code),causeCode:safeCode(error?.cause?.code),transportFetchFailure:error instanceof TypeError&&error.message==='fetch failed'};
    fs.writeFileSync(path.join(evidence,'cpv2-02e-replay-diagnostic.json'),JSON.stringify(diagnostic));
    console.log('CPV2_E7_REPLAY_DIAGNOSTIC '+JSON.stringify(diagnostic));
    throw error;
  } finally {
    pocket.off('request',onRequest);
    if(routeInstalled)await pocket.unroute(routePattern,loss);
    await pocketContext.setOffline(false);
    // Restore the synthetic fixture through the real route; never touch live DB.
    const restored=await patch('PLANIFIE');
    assert.equal(restored.status,200);
    assert.equal(sameOther().status,before.status);
    record('synthetic appointment baseline restored and other table hashes unchanged');
    await shell.locator('[data-mobile-nav-item="agenda"]').click({timeout:30000});
    await rights('ready');
  }
}

// Generate the exact reused driver outside the large YAML run block.
// Every insertion must match precisely once; the baseline is never patched in place.
if (process.argv[2]==='--generate-cpv2-driver') {
  assert(process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
  assert(process.env.DC_LAB_ROOT);
  let source=fs.readFileSync('frontend/scripts/ci-v15-lot02-photo.mjs','utf8');
  const replaceOnce=(anchor,replacement)=>{
    assert.equal(source.split(anchor).length,2,'unique driver anchor required');
    source=source.replace(anchor,()=>replacement);
  };
  const anchor="  await verifyScaledIdentity('Pocket Agenda 320',[cardC.locator('[data-pocket-appointment-name]'),cardD.locator('[data-pocket-appointment-name]')],'pocket-agenda-320-identity-text200');\n  await pocket.setViewportSize({width:390,height:844});";
  const ownerAnchor=" let pocket;const pocketResponses=[];";
  const restrictedAnchor="  mark('Pocket restricted real browser ECDH claim');";
  replaceOnce(ownerAnchor,ownerAnchor+"\n let verifyRestrictedWrite;");
  replaceOnce(anchor,anchor+"\n  stage='cpv2-r1-pocket-writes';\n  verifyRestrictedWrite=await qualifyPocketWrites({pocket,shell,c,b,C,dateKey,httpCall,jsonHeaders,jsonBody,mark,shot});");
  replaceOnce(restrictedAnchor,restrictedAnchor+"\n  stage='cpv2-r1-restricted-write';\n  assert.equal(typeof verifyRestrictedWrite,'function');\n  await verifyRestrictedWrite(await claim);");
  const eAnchor="  stage='cpv2-r1-pocket-writes';";
  replaceOnce(eAnchor,"  stage='cpv2-02e-offline';\n  await qualifyPocketOffline({pocket,pocketContext,shell,cardC,cardD,dateKey,shot});\n"+eAnchor);
  const r2Anchor="  verifyRestrictedWrite=await qualifyPocketWrites({pocket,shell,c,b,C,dateKey,httpCall,jsonHeaders,jsonBody,mark,shot});";
  replaceOnce(r2Anchor,r2Anchor+"\n  stage='cpv2-02e-replay';\n  await qualifyPocketReplay({pocket,pocketContext,shell,claimResponse:await claimed,api,tenantId:c.employer_id,shot});\n  stage='cpv2-02e-session';\n  await qualifyPocketSession({pocket,pocketContext,shell,dateKey,claimResponse:await claimed,api,shot});");
  const r3Anchor="  await shot(deniedPage,'pocket-restricted-today');";
  replaceOnce(r3Anchor,r3Anchor+"\n  stage='cpv2-02e-permissions';\n  await qualifyPocketPermissions({page:deniedPage,context:deniedContext,shell,claimResponse:await claim,api,owner:C,foreignOwner:A,memberId:restricted.id,ownPatientId:c.id,foreignPatientId:b.id,shot});");
  const eModule=pathToFileURL(path.resolve('frontend/scripts/ci-cpv2-02e-offline.mjs')).href;
  const writeModule=pathToFileURL(path.resolve('frontend/scripts/ci-cpv2-02ab-writes.mjs')).href;
  source="import {qualifyPocketWrites} from "+JSON.stringify(writeModule)+";\n"+"import {qualifyPocketOffline,qualifyPocketSession,qualifyPocketPermissions,qualifyPocketReplay} from "+JSON.stringify(eModule)+";\n"+source;
  fs.writeFileSync(path.join(process.env.DC_LAB_ROOT,'cpv2-r1-driver.mjs'),source);
}
