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
