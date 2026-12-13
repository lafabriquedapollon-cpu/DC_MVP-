import assert from 'node:assert/strict';
import fs from 'node:fs';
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
  const rotations=[];
  const observe=r=>{if(pathIs(r,'/api/mobile/refresh-token')&&r.method()==='POST')rotations.push(1);};
  pocket.on('request',observe);
  let rotated;
  try {
    const rr=pocket.waitForResponse(r=>pathIs(r,'/api/mobile/refresh-token')&&r.request().method()==='POST',{timeout:30000});
    const started=pocket.waitForRequest(r=>pathIs(r,'/api/mobile/refresh-token')&&r.method()==='POST',{timeout:30000});
    const updated=snapshot();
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
    const updatedResponse=await updated;
    assert.equal((await updatedResponse.request().headerValue('authorization'))===('Bearer '+rotated.access_token),true);
    await rights('ready');
    assert.equal(rotations.length,1);
    record('fresh browser snapshot uses rotated bearer with one refresh');
    assert.deepEqual(oracle(),before);
    record('no clinical table delta after refresh');
  } finally {
    pocket.off('request',observe);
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
  replaceOnce(r2Anchor,r2Anchor+"\n  stage='cpv2-02e-session';\n  await qualifyPocketSession({pocket,pocketContext,shell,dateKey,claimResponse:await claimed,api,shot});");
  const r3Anchor="  await shot(deniedPage,'pocket-restricted-today');";
  replaceOnce(r3Anchor,r3Anchor+"\n  stage='cpv2-02e-permissions';\n  await qualifyPocketPermissions({page:deniedPage,context:deniedContext,shell,claimResponse:await claim,api,owner:C,foreignOwner:A,memberId:restricted.id,ownPatientId:c.id,foreignPatientId:b.id,shot});");
  const eModule=pathToFileURL(path.resolve('frontend/scripts/ci-cpv2-02e-offline.mjs')).href;
  const writeModule=pathToFileURL(path.resolve('frontend/scripts/ci-cpv2-02ab-writes.mjs')).href;
  source="import {qualifyPocketWrites} from "+JSON.stringify(writeModule)+";\n"+"import {qualifyPocketOffline,qualifyPocketSession,qualifyPocketPermissions} from "+JSON.stringify(eModule)+";\n"+source;
  fs.writeFileSync(path.join(process.env.DC_LAB_ROOT,'cpv2-r1-driver.mjs'),source);
}
