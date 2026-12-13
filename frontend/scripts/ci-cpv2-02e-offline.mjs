import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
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
