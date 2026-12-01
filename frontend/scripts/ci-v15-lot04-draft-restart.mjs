// Real new backend process; synthetic evidence only, never saves auth headers.
import assert from 'node:assert/strict';
import fs from 'node:fs';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
const base='http://127.0.0.1:8008';
const expected=JSON.parse(fs.readFileSync(process.env.DC_EVIDENCE+'/j3-b2-restart-expected.json','utf8'));
assert.equal(expected.length,10);
const checks=[];
const mark=(label,pass)=>{checks.push({label,pass});console.log('LOT04_J2_CASE '+JSON.stringify({label,pass}));assert(pass,label)};
const login=async email=>{
 const attempt=()=>fetch(base+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(15000)});
 let r=await attempt();
 if(r.status===429){
  const s=Number(r.headers.get('retry-after'));assert(Number.isInteger(s)&&s>=1&&s<=600);
  await r.arrayBuffer();await new Promise(resolve=>setTimeout(resolve,(s+2)*1000));r=await attempt();
 }
 assert.equal(r.status,200);
 const auth=await r.json();
 const headers={Authorization:'Bearer '+auth.access_token};
 const station=await fetch(base+'/api/workstation/state',{headers,signal:AbortSignal.timeout(15000)});
 assert.equal(station.status,200);
 const cookie=station.headers.getSetCookie().find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));
 assert(cookie);await station.arrayBuffer();
 return {...headers,Cookie:cookie.split(';')[0]};
};
try{
 const A=await login('ci-owner@example.com'),B=await login('ci-other@example.com');
 for(const row of expected){
  const url=base+'/api/documents/drafts-v15/'+row.patient+'/'+row.type;
  const h=row.side==='A'?A:B,other=row.side==='A'?B:A;
  const r=await fetch(url,{headers:h,signal:AbortSignal.timeout(15000)});
  const d=(await r.json()).draft;
  mark('J3 B2-B restart '+row.side+' '+row.type,r.status===200&&r.headers.get('cache-control')==='no-store'&&d.id===row.id&&d.revision===row.revision&&d.payload_sha256===row.hash);
  const f=await fetch(url,{headers:other,signal:AbortSignal.timeout(15000)});await f.arrayBuffer();
  mark('J3 B2-B restart foreign '+row.side+' '+row.type,f.status===404);
 }
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b2-restart-results.json',JSON.stringify(checks,null,2))}
