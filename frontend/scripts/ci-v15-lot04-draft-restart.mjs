// Real backend restart, same client identity retained exclusively in JS memory.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const base='http://127.0.0.1:8008';
export async function proveDraftRestart({A,B,expected,login}){
 assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
 assert.equal(expected.length,10);
 const checks=[];
 const mark=(label,pass)=>{checks.push({label,pass});console.log('LOT04_J2_CASE '+JSON.stringify({label,pass}));assert(pass,label)};
 const read=async(path,headers)=>{const r=await fetch(base+path,{headers,signal:AbortSignal.timeout(15000)});return {status:r.status,cache:r.headers.get('cache-control'),body:await r.json()}};
 const states={};
 try{
  for(const [side,h] of [['A',A],['B',B]]){
   const x=await read('/api/workstation/state',h);
   mark('J3 B2-B pre-restart '+side+' station identified',x.status===200&&!!x.body.workstationId&&x.body.stationLocked===false);
   states[side]={id:x.body.workstationId,mode:x.body.defaultExperience};
  }
  // Only a constant signal crosses the process boundary. No cookie or JWT on disk.
  fs.writeFileSync(process.env.DC_LAB_ROOT+'/draft-restart-request','READY',{flag:'wx',mode:0o600});
  const deadline=Date.now()+90000;
  while(!fs.existsSync(process.env.DC_LAB_ROOT+'/draft-restart-ready')){
   assert(Date.now()<deadline,'bounded backend restart handshake timeout');
   await new Promise(resolve=>setTimeout(resolve,200));
  }
  assert.equal(fs.readFileSync(process.env.DC_LAB_ROOT+'/draft-restart-ready','utf8'),'READY');
  const headers={};
  for(const [side,old,email] of [['A',A,'ci-owner@example.com'],['B',B,'ci-other@example.com']]){
   const auth=await login(email);
   const fresh={Authorization:'Bearer '+auth.access_token};
   const naked=await read('/api/workstation/state',fresh);
   mark('J3 B2-B restart '+side+' fresh client enrollment required',naked.status===423&&naked.body.detail==='WORKSTATION_ENROLLMENT_REQUIRED');
   const patient=expected.find(r=>r.side===side).patient;
   const denied=await read('/api/documents/drafts-v15/'+patient+'/libre',fresh);
   mark('J3 B2-B restart '+side+' no workstation access denied',denied.status===423&&denied.body.detail==='WORKSTATION_IDENTITY_REQUIRED');
   const h={...fresh,Cookie:old.Cookie};
   const state=await read('/api/workstation/state',h);
   // A registered workstation may legitimately have defaultExperience=null.
   mark('J3 B2-B restart '+side+' same original station',state.status===200&&state.body.workstationId===states[side].id&&state.body.defaultExperience===states[side].mode&&state.body.stationLocked===false);
   headers[side]=h;
  }
  for(const row of expected){
   const path='/api/documents/drafts-v15/'+row.patient+'/'+row.type;
   const r=await read(path,headers[row.side]), d=r.body.draft;
   mark('J3 B2-B restart '+row.side+' '+row.type,r.status===200&&r.cache==='no-store'&&d?.id===row.id&&d.revision===row.revision&&d.payload_sha256===row.hash);
   const f=await read(path,headers[row.side==='A'?'B':'A']);
   mark('J3 B2-B restart foreign '+row.side+' '+row.type,f.status===404);
  }
 }finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b2-restart-results.json',JSON.stringify(checks,null,2))}
}
