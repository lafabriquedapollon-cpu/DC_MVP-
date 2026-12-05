// Isolated CI-only, real FastAPI/SQLCipher, real desktop sessions and ECDH pairing.
// Synthetic patients only; no token minting, credentials in evidence, or mocked authorization.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {proveDraftRestart} from './ci-v15-lot04-draft-restart.mjs';
import {execFileSync,spawn} from 'node:child_process';
const isolatedPython=(code,input)=>new Promise((resolve,reject)=>{const child=spawn(process.env.DC_PYTHON,['-c',code],{stdio:['pipe','pipe','ignore']});let output='';const timer=setTimeout(()=>{child.kill('SIGKILL');reject(new Error('SQLCipher oracle timeout'));},30000);child.stdout.setEncoding('utf8');child.stdout.on('data',v=>{output+=v;if(output.length>65536)child.kill('SIGKILL')});child.on('error',e=>{clearTimeout(timer);reject(e)});child.on('close',rc=>{clearTimeout(timer);rc===0?resolve(output):reject(new Error('SQLCipher oracle nonzero exit'))});child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify(input))});
import {createHash,randomInt} from 'node:crypto';
const base='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&process.env.DC_SYNTH_PASSWORD&&process.env.DC_EVIDENCE);
const evidence=[];
const scope=process.env.DC_TEST_SCOPE;assert(['stock-session','platform-desktop','archive-boundary','cycle-preview'].includes(scope),'explicit isolated test scope required');
const request=async(label,path,{method='GET',headers={},body,status}={})=>{
 const r=await fetch(base+path,{method,headers:{...headers,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
 const row={label,method,status:r.status,expected:status,pass:r.status===status};evidence.push(row);console.log('LOT04_J2_CASE '+JSON.stringify(row));
 assert.equal(r.status,status,label);
 return {body:await r.json().catch(()=>null),cookies:r.headers.getSetCookie(),retryAfter:r.headers.get('Retry-After'),cache:r.headers.get('Cache-Control')};
};
const bearer=t=>({Authorization:'Bearer '+t});
const login=async email=>{
 const attempt=()=>fetch(base+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:email,password:process.env.DC_SYNTH_PASSWORD}),signal:AbortSignal.timeout(15000)});
 let r=await attempt();
 if(r.status===429){
  // Respect the real persisted backend limiter; do not reset it or vary IP.
  const header=r.headers.get('retry-after');
  const seconds=Number(header);
  assert(header!==null&&/^\d+$/.test(header)&&Number.isInteger(seconds)&&seconds>=1&&seconds<=600,'bounded real Retry-After required');
  await r.arrayBuffer();
  mark('synthetic login rate limit enforced with bounded Retry-After',true);
  observe('synthetic login throttled; honor Retry-After before one retry',429,{retryAfterSeconds:seconds});
  await new Promise(resolve=>setTimeout(resolve,(seconds+2)*1000));
  r=await attempt();
  mark('synthetic login succeeds after real rate-limit window',r.status===200);
 }
 assert.equal(r.status,200,'synthetic login');const b=await r.json();assert(b.access_token&&b.refresh_token);return b;
};
const register=async t=>{
 const state=await request('desktop workstation registration','/api/workstation/state',{headers:bearer(t),status:200});
 const c=state.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(c);
 return {...bearer(t),Cookie:c.split(';')[0]};
};


assert(process.env.ENVIRONMENT==='e2e_install_rehearsal'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&process.env.DC_LAB_ROOT&&process.env.DC_PYTHON);
const post=(label,path,headers,body,status)=>request(label,path,{method:'POST',headers,body,status});
const get=(label,path,headers,status)=>request(label,path,{headers,status});
const put=(label,path,headers,body,status)=>request(label,path,{method:'PUT',headers,body,status});
const mark=(label,pass)=>{evidence.push({label,pass});console.log('LOT04_J2_CASE '+JSON.stringify({label,pass}));assert(pass,label)};
const observations=[];
const deferred=[];
const deferredMark=(label,pass)=>{evidence.push({label,pass});console.log('LOT04_J2_CASE '+JSON.stringify({label,pass}));if(!pass)deferred.push(label)};
const observe=(label,status,details={})=>{const row={label,status,...details};observations.push(row);console.log('LOT04_J2_OBSERVATION '+JSON.stringify(row));fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-observations.json',JSON.stringify(observations,null,2))};
const oracle=async(code,input)=>JSON.parse((await isolatedPython(code,input)).trim().split('\n').at(-1));
const W='/api/workstation', D='/api/documents', M='/api/mobile';
const data={ordonnance:{medications:[{nom:'CI-SYNTHETIC',dosage:'TEST',posologie:'TEST'}]},certificat:{reason:'CI-SYNTHETIC',content:'CI-SYNTHETIC'},devis:{items:[{acte:'CI-SYNTHETIC',dent:'11',prix_unitaire:100}]},honoraires:{payments:[{acte:'CI-SYNTHETIC',montant:100}]},libre:{title:'CI-SYNTHETIC',content:'CI-SYNTHETIC'}};
const generate=(label,h,p,type,status,archive=false)=>post(label,D+'/generate?archive='+archive+'&preview='+!archive,h,{patient_id:p.id,type,data:data[type]||{},is_accounted:false,payment_status:'EN_ATTENTE'},status);
const guardPython="import os,json,sys\nfrom backend import database,models\nassert os.environ['GITHUB_ACTIONS']=='true' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true' and os.environ['ENVIRONMENT']=='e2e_install_rehearsal' and database.engine.dialect.driver=='pysqlcipher'\n";
const checkSignedArchiveBoundary=async(B,adminHeaders,ownerId,patient)=>{
 // A13: reproduce whether a generic archive upload can replace a signed P3 PDF.
 // Only synthetic generated material, real owner signature, actual delegated ADMIN API.
 const a13Patient=await patient(B,'SignedArchiveBoundary','0600000093');
 await generate('A13 owner creates synthetic certificate',B,a13Patient,'certificat',200,true);
 const a13Fixture=await oracle(guardPython+`
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
from io import BytesIO
from reportlab.pdfgen import canvas
import base64
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.query(models.DocumentArchive).filter_by(patient_id=p['patient'],document_type=models.DocumentType.CERTIFICAT).one()
 assert doc.author_practitioner_id==p['owner'] and doc.signed_at is None
 buf=BytesIO();c=canvas.Canvas(buf,invariant=1);c.drawString(20,700,'CI SYNTHETIC ALTERED PDF - NOT A CERTIFICATE');c.showPage();c.save()
 print(json.dumps({'id':doc.id,'filename':doc.original_filename,'replacement':base64.b64encode(buf.getvalue()).decode()}))
`,{patient:a13Patient.id,owner:ownerId});
 await post('A13 owner signs own synthetic certificate',D+'/'+a13Fixture.id+'/sign',B,undefined,200);
 const a13StateCode=guardPython+`
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
from backend.services.document_signature_p3 import verification_state_for_document,resolve_document_storage_path
from hashlib import sha256
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 d=db.get(models.DocumentArchive,p['doc'])
 st=verification_state_for_document(d)
 print(json.dumps({'fileHash':d.file_hash,'bytesHash':sha256(resolve_document_storage_path(d).read_bytes()).hexdigest(),'author':d.author_practitioner_id,'signer':d.signed_by_practitioner_id,'signedAt':str(d.signed_at),'valid':st.is_valid,'signed':st.is_signed,'count':db.query(models.DocumentArchive).filter_by(patient_id=d.patient_id).count()}))
`;
 const a13Before=await oracle(a13StateCode,{doc:a13Fixture.id});
 mark('A13 real signed fixture is valid',a13Before.valid&&a13Before.signed&&a13Before.fileHash===a13Before.bytesHash&&a13Before.author===a13Before.signer);
 const a13Form=new FormData();
 a13Form.append('file',new Blob([Buffer.from(a13Fixture.replacement,'base64')],{type:'application/pdf'}),a13Fixture.filename);
 const a13Resp=await fetch(base+D+'/archive?'+new URLSearchParams({patient_id:String(a13Patient.id),doc_type:'CERTIFICAT',on_conflict:'OVERWRITE'}),{method:'POST',headers:adminHeaders,body:a13Form,signal:AbortSignal.timeout(15000)});
 await a13Resp.arrayBuffer();
 const a13After=await oracle(a13StateCode,{doc:a13Fixture.id});
 const a13Unchanged=JSON.stringify(a13After)===JSON.stringify(a13Before);
 const a13Proof={status:a13Resp.status,unchanged:a13Unchanged,changedBytes:a13Before.bytesHash!==a13After.bytesHash,retainedSignature:a13After.signed&&a13Before.signer===a13After.signer&&a13Before.signedAt===a13After.signedAt,validAfter:a13After.valid};
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a13-archive-boundary.json',JSON.stringify(a13Proof));
 mark('A13 signed archive cannot be replaced by nonclinical ADMIN',a13Resp.status===409&&a13Unchanged);
 const ownerForm=new FormData();
 ownerForm.append('file',new Blob([Buffer.from(a13Fixture.replacement,'base64')],{type:'application/pdf'}),a13Fixture.filename);
 const ownerResp=await fetch(base+D+'/archive?'+new URLSearchParams({patient_id:String(a13Patient.id),doc_type:'CERTIFICAT',on_conflict:'OVERWRITE'}),{method:'POST',headers:B,body:ownerForm,signal:AbortSignal.timeout(15000)});
 await ownerResp.arrayBuffer();
 mark('A13 signed archive immutable even for owner',ownerResp.status===409&&JSON.stringify(await oracle(a13StateCode,{doc:a13Fixture.id}))===JSON.stringify(a13Before));
 const directProof=await oracle(guardPython+`
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
from backend.services.archive_service import ArchiveService,SignedArchiveReplacementDenied
from backend.services.document_signature_p3 import resolve_document_storage_path
from hashlib import sha256
import base64
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 d=db.get(models.DocumentArchive,p['doc'])
 try:
  ArchiveService(db).archive_document(patient_id=d.patient_id,file_content=base64.b64decode(p['replacement']),filename=d.original_filename,doc_type=d.document_type,uploaded_by_id=p['owner'],clinical_data={'_replace_archive_id':d.id},is_accounted=False)
 except SignedArchiveReplacementDenied:
  db.rollback()
  print(json.dumps({'denied':True,'unchanged':sha256(resolve_document_storage_path(d).read_bytes()).hexdigest()==d.file_hash}))
 else:
  print(json.dumps({'denied':False,'unchanged':False}))
`,{doc:a13Fixture.id,replacement:a13Fixture.replacement,owner:ownerId});
 mark('A13 explicit replacement service refuses signed archive before write',directProof.denied&&directProof.unchanged&&JSON.stringify(await oracle(a13StateCode,{doc:a13Fixture.id}))===JSON.stringify(a13Before));
 const importForm=new FormData();
 importForm.append('file',new Blob([Buffer.from(a13Fixture.replacement,'base64')],{type:'application/pdf'}),'CI_UNSIGNED_IMPORT.pdf');
 const importResp=await fetch(base+D+'/archive?'+new URLSearchParams({patient_id:String(a13Patient.id),doc_type:'AUTRE',on_conflict:'CREATE_VERSION'}),{method:'POST',headers:adminHeaders,body:importForm,signal:AbortSignal.timeout(15000)});
 await importResp.arrayBuffer();
 mark('A13 delegated ADMIN retains ordinary unsigned PDF import',importResp.status===200);
 const finalState=await oracle(a13StateCode,{doc:a13Fixture.id});
 mark('A13 original signed archive unchanged after ordinary import',JSON.stringify({...finalState,count:a13Before.count})===JSON.stringify(a13Before)&&finalState.count===a13Before.count+1);
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a13-final.json',JSON.stringify({ownerStatus:ownerResp.status,directProof,ordinaryImportStatus:importResp.status,originalPreserved:true}));
 // A13-R4: separate sessions, stale state, partial signature and unsigned import provenance.
 const racePatient=await patient(B,'ConcurrentArchiveBoundary','0600000094');
 await generate('A13-R4 owner creates unsigned race fixture',B,racePatient,'certificat',200,true);
 const raceProof=await oracle(guardPython+`
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
from backend.services.archive_service import ArchiveService,ArchiveMutationConflict,lock_archive_mutation
from backend.services.document_signature_p3 import sign_document,resolve_document_storage_path
from fastapi import HTTPException
from hashlib import sha256
from datetime import datetime
import base64
p=json.load(sys.stdin)
replacement=base64.b64decode(p['replacement'])
with database.SessionLocal() as first, database.SessionLocal() as second:
 d=first.query(models.DocumentArchive).filter_by(patient_id=p['patient'],document_type=models.DocumentType.CERTIFICAT).one()
 assert d.author_practitioner_id==p['owner'] and d.signed_at is None
 stale=second.get(models.DocumentArchive,d.id)
 assert stale.signed_at is None
 before=d.file_hash
 actor=first.get(models.User,p['owner'])
 sign_document(first,d,actor)
 try:
  ArchiveService(second).archive_document(patient_id=stale.patient_id,file_content=replacement,filename=stale.original_filename,doc_type=stale.document_type,uploaded_by_id=p['owner'],clinical_data={'_replace_archive_id':stale.id},is_accounted=False)
 except ArchiveMutationConflict:
  second.rollback()
  staleDenied=True
 else:
  staleDenied=False
 first.refresh(d)
 stalePreserved=d.file_hash==before and sha256(resolve_document_storage_path(d).read_bytes()).hexdigest()==before and d.signed_at is not None
 # Two individually incomplete signature states must be rejected.
 partial=[]
 for signer,timestamp in [(p['owner'],None),(None,datetime.utcnow())]:
  d.signed_by_practitioner_id=signer;d.signed_at=timestamp;first.commit()
  try:
   ArchiveService(first).archive_document(patient_id=d.patient_id,file_content=replacement,filename=d.original_filename,doc_type=d.document_type,uploaded_by_id=p['owner'],clinical_data={'_replace_archive_id':d.id},is_accounted=False)
  except ArchiveMutationConflict:
   first.rollback();partial.append(d.file_hash==before and sha256(resolve_document_storage_path(d).read_bytes()).hexdigest()==before)
  else:
   partial.append(False)
 # Reset only the deliberately manufactured LAB fixture to unsigned.
 d.signed_by_practitioner_id=None;d.signed_at=None;first.commit()
 first.refresh(d);second.expire_all();stale=second.get(models.DocumentArchive,d.id)
 oldHash=stale.file_hash
 ArchiveService(first).archive_document(patient_id=d.patient_id,file_content=replacement,filename=d.original_filename,doc_type=d.document_type,uploaded_by_id=p['owner'],clinical_data={'_replace_archive_id':d.id},is_accounted=False)
 first.refresh(d)
 authorCleared=d.author_practitioner_id is None and d.file_hash!=oldHash and d.signed_at is None
 try:
  sign_document(second,stale,second.get(models.User,p['owner']))
 except HTTPException as e:
  second.rollback();staleSignDenied=e.status_code==409
 else:
  staleSignDenied=False
 print(json.dumps({'staleReplacementDenied':staleDenied,'staleReplacementPreserved':stalePreserved,'partialSignerDenied':partial[0],'partialTimestampDenied':partial[1],'unsignedReplacementClearsAuthor':authorCleared,'staleSignatureDenied':staleSignDenied}))
`,{patient:racePatient.id,owner:ownerId,replacement:a13Fixture.replacement});
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a13-r4.json',JSON.stringify(raceProof));
 for(const [name,pass] of Object.entries(raceProof))mark('A13-R4 '+name,pass===true);

};

if(scope==='cycle-preview'){
 try{
  const A=await register((await login('ci-owner@example.com')).access_token);
  const B=await register((await login('ci-other@example.com')).access_token);
  const patient=async(h,tel)=>(await post('J3 synthetic patient','/api/patients/',h,{nom:'CI-SYNTHETIC',prenom:'PreviewBoundary',date_naissance:'2001-04-05',sexe:'M',telephone:tel},200)).body;
  const pa=await patient(A,'0600000095'),pb=await patient(B,'0600000096');
  mark('J3 separate cabinets with matching synthetic patient names',pa.id!==pb.id&&pa.employer_id!==pb.employer_id);
  const snapshotCode=guardPython+`
from sqlalchemy import MetaData,Table,select
from hashlib import sha256
from pathlib import Path
p=json.load(sys.stdin)
names=['document_archives','actes','payments','installment_plans','installments','appointments','doctor_act_habits','cabinet_catalog_act_preferences']
with database.SessionLocal() as db:
 out={}
 for name in names:
  t=Table(name,MetaData(),autoload_with=db.get_bind())
  rows=sorted(json.dumps(dict(row),sort_keys=True,default=str) for row in db.execute(select(t)).mappings())
  out[name]={'count':len(rows),'hash':sha256(json.dumps(rows).encode()).hexdigest()}
 root=Path(os.environ['MEDIA_ROOT'])/'archives'
 out['archived_media']={str(x.relative_to(root)):sha256(x.read_bytes()).hexdigest() for x in sorted(root.rglob('*')) if x.is_file()}
 print(json.dumps(out,sort_keys=True))
`;
  const snapshot=()=>oracle(snapshotCode,null);
  const preview=async(h,p,type,payload=data[type])=>post('J3 '+type+' preview with archive=true',D+'/generate?archive=true&preview=true',h,{patient_id:p.id,type,data:payload,is_accounted:true,payment_status:'PAYE'},200);
  const readPdf=async(h,url,extractText=false)=>{
   assert(typeof url==='string'&&url.startsWith('static/documents/')&&url.includes('preview_token='));
   const res=await fetch(base+'/api/'+url,{headers:h,signal:AbortSignal.timeout(15000)});
   const bytes=Buffer.from(await res.arrayBuffer());
   const pdf=bytes.subarray(0,5).toString()==='%PDF-';
   const text=extractText&&pdf?await oracle(guardPython+`
from io import BytesIO
import base64
from PyPDF2 import PdfReader
p=json.load(sys.stdin)
print(json.dumps(' '.join(page.extract_text() or '' for page in PdfReader(BytesIO(base64.b64decode(p['pdf']))).pages)))
`,{pdf:bytes.toString('base64')}):null;
   return {status:res.status,pdf,hash:createHash('sha256').update(bytes).digest('hex'),text};
  };
  const before=await snapshot(), proof={types:{},collision:[]};
  const refused=await post('J3 paid honoraires missing explicit payment method refused',D+'/generate?archive=true&preview=true',A,{patient_id:pa.id,type:'honoraires',data:data.honoraires,is_accounted:true,payment_status:'PAYE'},422);
  proof.missingPaymentMethodDenied=Array.isArray(refused.body?.detail)&&refused.body.detail.some(e=>e.type==='honoraires_payment_method_required');
  deferredMark('J3 exact financial validation reason',proof.missingPaymentMethodDenied);
  deferredMark('J3 refused financial preview leaves DB and archive unchanged',JSON.stringify(before)===JSON.stringify(await snapshot()));
  for(const type of ['ordonnance','certificat','devis','honoraires','libre']){
   const payload=type==='honoraires'?{...data.honoraires,payments:data.honoraires.payments.map(p=>({...p,mode_reglement:'Espèces'}))}:data[type];
   const x=await preview(A,pa,type,payload),url=x.body?.pdf_url;
   const own=await readPdf(A,url),foreign=await readPdf(B,url);
   const noToken=await fetch(base+'/api/'+url.split('?')[0],{headers:A,signal:AbortSignal.timeout(15000)});
   await noToken.arrayBuffer();
   const after=await snapshot();
   const row={validPdf:own.status===200&&own.pdf,foreignDenied:[403,404].includes(foreign.status),missingTokenDenied:[403,404].includes(noToken.status),noBusinessMutation:JSON.stringify(before)===JSON.stringify(after),noAppointmentSuggestion:x.body?.rdv_suggestion==null};
   proof.types[type]=row;
   for(const [key,value] of Object.entries(row))deferredMark('J3 '+type+' '+key,value);
  }
  const retained=[];
  for(let i=0;i<3;i++){
   const markerA='CISYNTHALPHA'+i,markerB='CISYNTHBETA'+i;
   const [x,y]=await Promise.all([preview(A,pa,'libre',{title:'CI-COLLISION',content:markerA}),preview(B,pb,'libre',{title:'CI-COLLISION',content:markerB})]);
   const u=x.body?.pdf_url,v=y.body?.pdf_url;
   const [a,b,foreignA,foreignB]=await Promise.all([readPdf(A,u,true),readPdf(B,v,true),readPdf(B,u),readPdf(A,v)]);
   const row={separatePaths:u.split('?')[0]!==v.split('?')[0],differentPdfBytes:a.pdf&&b.pdf&&a.hash!==b.hash,ownReads:a.status===200&&b.status===200,ownContent:a.text?.includes(markerA)===true&&b.text?.includes(markerB)===true&&!a.text.includes(markerB)&&!b.text.includes(markerA),crossTenantDenied:[403,404].includes(foreignA.status)&&[403,404].includes(foreignB.status)};
   proof.collision.push(row);
   retained.push([A,u,a.hash],[B,v,b.hash]);
   for(const [key,value] of Object.entries(row))deferredMark('J3 concurrent two-tenant preview '+i+' '+key,value);
  }
  const [s,t]=await Promise.all([preview(A,pa,'libre',{title:'CI-SAME',content:'CISYNTHGAMMA'}),preview(A,pa,'libre',{title:'CI-SAME',content:'CISYNTHDELTA'})]);
  const su=s.body?.pdf_url,tu=t.body?.pdf_url;
  const [sa,ta]=await Promise.all([readPdf(A,su,true),readPdf(A,tu,true)]);
  proof.samePatientSeparate=su.split('?')[0]!==tu.split('?')[0]&&sa.status===200&&ta.status===200&&sa.hash!==ta.hash&&sa.text?.includes('CISYNTHGAMMA')===true&&ta.text?.includes('CISYNTHDELTA')===true&&!sa.text.includes('CISYNTHDELTA')&&!ta.text.includes('CISYNTHGAMMA');
  deferredMark('J3 same-patient concurrent previews independently preserved',proof.samePatientSeparate);
  retained.push([A,su,sa.hash],[A,tu,ta.hash]);
  const rereads=await Promise.all(retained.map(async([h,url,hash])=>{const r=await readPdf(h,url);return r.status===200&&r.pdf&&r.hash===hash}));
  proof.retainedBytesUnchanged=rereads.every(Boolean);
  deferredMark('J3 all earlier collision PDFs retain exact bytes',proof.retainedBytesUnchanged);
  const payloadFor=(type,marker)=>({
   ordonnance:{medications:[{nom:marker,dosage:'TEST',posologie:'TEST'}]},
   certificat:{reason:'CI-SYNTHETIC',content:marker},
   devis:{items:[{acte:marker,dent:'11',prix_unitaire:100}]},
   honoraires:{payments:[{acte:marker,montant:100,mode_reglement:'Espèces'}]}
  })[type];
  proof.otherCollisions={};
  for(const type of ['ordonnance','certificat','devis','honoraires']){
   const mA='CISYNTHALPHA',mB='CISYNTHBETA';
   const [x,y]=await Promise.all([preview(A,pa,type,payloadFor(type,mA)),preview(B,pb,type,payloadFor(type,mB))]);
   const u=x.body.pdf_url,v=y.body.pdf_url;
   const [a,b,fa,fb]=await Promise.all([readPdf(A,u,true),readPdf(B,v,true),readPdf(B,u),readPdf(A,v)]);
   const row={separatePaths:u.split('?')[0]!==v.split('?')[0],ownReads:a.status===200&&b.status===200&&a.pdf&&b.pdf,ownContent:a.text?.includes(mA)===true&&b.text?.includes(mB)===true&&!a.text.includes(mB)&&!b.text.includes(mA),differentPdfBytes:a.hash!==b.hash,crossTenantDenied:[403,404].includes(fa.status)&&[403,404].includes(fb.status)};
   proof.otherCollisions[type]=row;
   for(const [key,value] of Object.entries(row))deferredMark('J3 concurrent '+type+' '+key,value);
   retained.push([A,u,a.hash],[B,v,b.hash]);
  }
  const rereadAll=await Promise.all(retained.map(async([h,url,hash])=>{const r=await readPdf(h,url);return r.status===200&&r.pdf&&r.hash===hash}));
  deferredMark('J3 all five types retained exact bytes',rereadAll.every(Boolean));
  const expired=(await preview(A,pa,'libre',{title:'CI-RETENTION',content:'CISYNTHEXPIRED'})).body.pdf_url;
  const rel=expired.split('?')[0].slice('static/documents/'.length);
  const retention=await oracle(guardPython+`
from pathlib import Path
import time
from backend.services.cycle_preview_retention import ROOT_NAME, MARKER, GRACE_SECONDS
from backend.services.document_preview_token import create_document_preview_token, PREVIEW_TOKEN_TTL_SECONDS
from backend.main import _cycle_preview_sweep_once
p=json.load(sys.stdin)
docs=Path(os.environ['MEDIA_ROOT'])/'documents'
root=docs/ROOT_NAME
pdf=docs/p['expired']
directory=root/Path(p['expired']).parts[1]
marker=directory/MARKER
record=json.loads(marker.read_text())
assert pdf.is_file()
now=int(time.time())
# Controlled-clock fixture, never modifies real time or other PDFs.
record['expires']=now-GRACE_SECONDS-1
marker.write_text(json.dumps(record))
legacy=docs/'CI-RETENTION-KEEP.pdf'
legacy.write_bytes(b'CI SYNTHETIC LEGACY')
unknown=root/'preview-unknown'
unknown.mkdir()
(unknown/'keep.pdf').write_bytes(b'CI SYNTHETIC UNKNOWN')
outside=root/'preview-outside'
outside.symlink_to(unknown, target_is_directory=True)
removed=_cycle_preview_sweep_once(now=now)
again=_cycle_preview_sweep_once(now=now)
with database.SessionLocal() as db:
 owner=db.query(models.User).filter_by(email='ci-owner@example.com').one()
 token=create_document_preview_token(owner.get_employer_id(),p['expired'],now=now-PREVIEW_TOKEN_TTL_SECONDS-1)
 print(json.dumps({'removed':removed==1,'expiredGone':not pdf.exists(),'idempotent':again==0,'legacyPreserved':legacy.read_bytes()==b'CI SYNTHETIC LEGACY','unknownPreserved':(unknown/'keep.pdf').exists(),'symlinkPreserved':outside.is_symlink(),'expiredToken':token}))
`,{expired:rel});
  const {expiredToken,...retentionChecks}=retention;
  proof.retention=retentionChecks;
  for(const [key,value] of Object.entries(retentionChecks))deferredMark('J3 retention '+key,value);
  const expiredRead=await readPdf(A,'static/documents/'+rel+'?preview_token='+expiredToken);
  deferredMark('J3 expired preview denied', [403,404].includes(expiredRead.status));
  // Preserve the original 16-way pressure and 15s deadline; no retries.
  // allSettled records every outcome and lets the final DB oracle run.
  assert.equal(retained.length,16,'J3 exact original concurrency pressure');
  const start=performance.now();
  const stillLive=await Promise.allSettled(retained.map(async([h,url,hash],i)=>{
   const t=performance.now();
   try{
    const r=await readPdf(h,url);
    return {index:i,ok:r.status===200&&r.pdf&&r.hash===hash,status:r.status,elapsedMs:Math.round(performance.now()-t)};
   }catch(error){
    return {index:i,ok:false,error: error?.name==='TimeoutError'?'TimeoutError':'ReadError',elapsedMs:Math.round(performance.now()-t)};
   }
  }));
  proof.retentionStress={concurrency:retained.length,elapsedMs:Math.round(performance.now()-start),reads:stillLive.map((r,i)=>r.status==='fulfilled'?r.value:{index:i,ok:false,error:'Rejected'})};
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b1-retention-stress.json',JSON.stringify(proof.retentionStress));
  for(const row of proof.retentionStress.reads)deferredMark('J3 post-purge concurrent read '+row.index,row.ok);
  deferredMark('J3 retention preserves every live PDF',proof.retentionStress.reads.every(r=>r.ok));
  // Real retention service, actual SQLCipher reference, actual scheduler first pass.
  const retentionEdges=await oracle(guardPython+`
import asyncio,time
from pathlib import Path
from hashlib import sha256
from backend.services.cycle_preview_retention import allocate_preview,complete_preview,MARKER,GRACE_SECONDS
from backend.services.document_preview_token import PREVIEW_TOKEN_TTL_SECONDS
from backend.main import _cycle_preview_sweep_once,_periodic_cycle_preview_cleanup
p=json.load(sys.stdin)
docs=Path(os.environ['MEDIA_ROOT'])/'documents'
source=docs/p['live']
payload=source.read_bytes()
assert payload.startswith(b'%PDF-')
now=int(time.time())
def fixture(issued,register=True):
 directory=Path(allocate_preview(docs))
 pdf=directory/'2026'/'12'/'CI-SYNTHETIC.pdf'
 pdf.parent.mkdir(parents=True)
 pdf.write_bytes(payload)
 if register:
  complete_preview(docs,str(pdf),issued)
 return directory,pdf
old=now-PREVIEW_TOKEN_TTL_SECONDS-GRACE_SECONDS-10
grace_dir,grace=fixture(now-PREVIEW_TOKEN_TTL_SECONDS-GRACE_SECONDS)
mal_dir,mal=fixture(old)
(mal_dir/MARKER).write_text('{invalid json')
bad_dir,bad=fixture(old)
(bad_dir/MARKER).write_text(json.dumps({'pdf':'../../CI-RETENTION-KEEP.pdf','expires':old}))
pending_dir,pending=fixture(old,False)
link_dir,link=fixture(old)
link.unlink()
link.symlink_to(source)
ref_dir,ref=fixture(old)
ref_path='static/documents/'+ref.relative_to(docs).as_posix()
checks={}
ref_id=None
try:
 with database.SessionLocal() as db:
  owner=db.query(models.User).filter_by(email='ci-owner@example.com').one()
  row=models.DocumentArchive(patient_id=p['patient'],uploaded_by_id=owner.id,document_type=models.DocumentType.AUTRE,filename='CI-SYNTHETIC.pdf',original_filename='CI-SYNTHETIC.pdf',document_group_id='ci-retention-reference',file_hash=sha256(payload).hexdigest(),file_size=len(payload),file_path=ref_path,is_accounted=False)
  db.add(row)
  db.flush()
  ref_id=row.id
  db.commit()
 checks['graceBoundaryPreserved']=_cycle_preview_sweep_once(now=now)==0 and grace.read_bytes()==payload
 checks['graceBoundaryDeletesNextSecond']=_cycle_preview_sweep_once(now=now+1)==1 and not grace.exists()
 checks['archiveReferencePreserved']=ref.read_bytes()==payload and (ref_dir/MARKER).is_file()
 checks['malformedMetadataPreserved']=mal.read_bytes()==payload
 checks['traversalMetadataPreserved']=bad.read_bytes()==payload and (docs/'CI-RETENTION-KEEP.pdf').read_bytes()==b'CI SYNTHETIC LEGACY'
 checks['incompleteRenderPreserved']=pending.read_bytes()==payload
 checks['pdfSymlinkPreserved']=link.is_symlink() and source.read_bytes()==payload
 sched_dir,sched=fixture(old)
 async def scheduler():
  task=asyncio.create_task(_periodic_cycle_preview_cleanup())
  try:
   deadline=time.monotonic()+10
   while sched.exists() and time.monotonic()<deadline:
    await asyncio.sleep(.05)
   return not sched.exists() and ref.read_bytes()==payload
  finally:
   task.cancel()
   try:
    await task
   except asyncio.CancelledError:
    checks['schedulerCancellationPropagates']=True
 checks['schedulerRealFirstPass']=asyncio.run(scheduler())
finally:
 if ref_id is not None:
  with database.SessionLocal() as db:
   row=db.get(models.DocumentArchive,ref_id)
   assert row is not None and row.file_path==ref_path and row.document_group_id=='ci-retention-reference'
   db.delete(row)
   db.commit()
checks['unreferencedNowPurged']=_cycle_preview_sweep_once(now=now+2)==1 and not ref.exists()
print(json.dumps(checks))
`,{live:retained[0][1].split('?')[0].slice('static/documents/'.length),patient:pa.id});
  proof.retentionEdges=retentionEdges;
  for(const [key,value] of Object.entries(retentionEdges))deferredMark('J3 retention edge '+key,value);
  const end=await snapshot();
  proof.finalBusinessUnchanged=JSON.stringify(before)===JSON.stringify(end);
  deferredMark('J3 all previews leave business DB and archived bytes unchanged',proof.finalBusinessUnchanged);
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b1-preview.json',JSON.stringify(proof));
  assert.equal(deferred.length,0,'J3 preview contract violations: '+deferred.join('; '));
  const draftUrl=(p,type)=>D+'/drafts-v15/'+p.id+'/'+type;
  await get('J3 B2-B absent schema fail closed',draftUrl(pa,'libre'),A,503);
  const draftProof=await oracle(guardPython+`
from backend.scripts.ci_v15_lot04_draft_store import run
p=json.load(sys.stdin)
print(json.dumps(run(p['pa'],p['pb'])))
`,{pa:pa.id,pb:pb.id});
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b2-draft-store.json',JSON.stringify(draftProof));
  for(const [key,value] of Object.entries(draftProof))deferredMark('J3 B2-A '+key,value);
  deferredMark('J3 B2-A no business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  assert.equal(deferred.length,0,'J3 draft contract violations: '+deferred.join('; '));
  const restartRows=[];
  for(const type of ['ordonnance','certificat','devis','honoraires','libre']){
   const path=draftUrl(pa,type), otherPath=draftUrl(pb,type);
   const first=await get('J3 B2-B '+type+' GET',path,A,200);
   mark('J3 B2-B '+type+' no-store',first.cache==='no-store');
   const current=first.body.draft;
   const payload={data:data[type],is_accounted:false,payment_status:'EN_ATTENTE'};
   const saved=await put('J3 B2-B '+type+' PUT',path,A,{expected_revision:current.revision,payload},200);
   const row=saved.body.draft;
   assert.deepEqual(row.payload,payload);
   mark('J3 B2-B '+type+' exact payload and revision',saved.cache==='no-store'&&row.id===current.id&&row.revision===current.revision+1);
   await put('J3 B2-B '+type+' stale denied',path,A,{expected_revision:current.revision,payload},409);
   await get('J3 B2-B '+type+' foreign denied',path,B,404);
   await put('J3 B2-B '+type+' foreign write denied',path,B,{expected_revision:row.revision,payload},404);
   const other=await get('J3 B2-B '+type+' other owner read',otherPath,B,200);
   mark('J3 B2-B '+type+' distinct cabinet draft',other.body.draft.id!==row.id);
   for(const [side,patient,value] of [['A',pa,row],['B',pb,other.body.draft]]){
    restartRows.push({side,patient:patient.id,type,id:value.id,revision:value.revision,hash:value.payload_sha256});
   }
  }
  const lp=draftUrl(pa,'libre');
  await get('J3 B2-B anonymous denied',lp,{},401);
  await put('J3 B2-B strict revision denied',lp,A,{expected_revision:"4",payload:{data:{}}},422);
  await put('J3 B2-B extra field denied',lp,A,{expected_revision:4,payload:{data:{}},actor_id:1},422);
  await put('J3 B2-B internal flag denied',lp,A,{expected_revision:4,payload:{data:{_replace_archive_id:1}}},422);
  mark('J3 B2-B final no business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b2-restart-expected.json',JSON.stringify(restartRows));
  // Keep the pre-restart client cookies solely in this live process.
  await proveDraftRestart({A,B,expected:restartRows,login});
  mark('J3 B2-B post-restart no business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  // D4-A1: one real editor codec first, no issuance consumer and no legacy route changes.
  const vpath=D+'/validation-v15/'+pb.id+'/libre';
  await post('D4-A1 absent validation schema fails closed',vpath+'/preview',B,{expected_revision:1,author_practitioner_id:pb.employer_id},503);
  await oracle(guardPython+`
import importlib.util
from pathlib import Path
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from backend.core.schema_runtime import assert_database_at_current_head
spec=importlib.util.spec_from_file_location("validation_candidate",Path("backend/alembic/versions/neo000000035_document_validation_v15.py"))
migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)
assert_database_at_current_head(database.engine)
with database.engine.begin() as conn:
 assert "document_validation_v15" not in sa.inspect(conn).get_table_names()
 with Operations.context(MigrationContext.configure(conn)):
  migration.upgrade()
assert_database_at_current_head(database.engine)
print(json.dumps(True))
`,null);
  const dpath=draftUrl(pb,'libre');
  const prior=(await get('D4-A1 current private draft',dpath,B,200)).body.draft;
  await post('D4-A1 generic draft is not validated editor schema',vpath+'/preview',B,{expected_revision:prior.revision,author_practitioner_id:pb.employer_id},422);
  const editor={editor_schema:'libre-v1',title:'CI SYNTHETIC VALIDATION',content:'CI SYNTHETIC EXACT VERSION',custom_patient:'',custom_date:'',doc_date:'2026-11-26',hide_patient_header:false,page_size:'A5',alignment:'left'};
  const saved=(await put('D4-A1 save exact editor',dpath,B,{expected_revision:prior.revision,payload:{data:editor}},200)).body.draft;
  const opts={expected_revision:saved.revision,author_practitioner_id:pb.employer_id};
  await post('D4-A1 foreign patient denied',vpath+'/preview',A,{...opts,author_practitioner_id:pa.employer_id},404);
  await post('D4-A1 substituted author denied',vpath+'/preview',B,{...opts,author_practitioner_id:pa.employer_id},403);
  await post('D4-A1 stale revision denied',vpath+'/preview',B,{...opts,expected_revision:saved.revision-1},409);
  await post('D4-A1 caller supplied PDF forbidden',vpath+'/preview',B,{...opts,pdf_url:'arbitrary'},422);
  await post('D4-A1 unsupported kind remains closed',D+'/validation-v15/'+pb.id+'/lettre/preview',B,opts,503);
  const p=(await post('D4-A1 server renders exact saved Libre draft',vpath+'/preview',B,opts,200)).body;
  const read=await readPdf(B,p.pdf_url,true);
  mark('D4-A1 actual PDF exact hash and synthetic content',read.status===200&&read.pdf&&read.hash===p.preview_sha256&&read.text.includes('CI SYNTHETIC EXACT VERSION')&&p.draft_sha256===saved.payload_sha256&&p.issuance_authorized===false);
  const c={proof_id:p.proof_id,expected_revision:saved.revision,preview_sha256:p.preview_sha256,confirm:true};
  await post('D4-A1 explicit confirmation required',vpath+'/confirm',B,{...c,confirm:false},422);
  await post('D4-A1 strict confirmation required',vpath+'/confirm',B,{...c,confirm:'true'},422);
  await post('D4-A1 forged hash denied',vpath+'/confirm',B,{...c,preview_sha256:'0'.repeat(64)},409);
  await post('D4-A1 foreign confirmation denied',vpath+'/confirm',A,c,404);
  const confirmed=(await post('D4-A1 explicit confirm exact version',vpath+'/confirm',B,c,200)).body;
  mark('D4-A1 confirmed evidence never grants issuance',confirmed.proof_id===p.proof_id&&confirmed.preview_sha256===p.preview_sha256&&confirmed.issuance_authorized===false&&Number.isInteger(confirmed.confirmed_at));
  await post('D4-A1 replay confirmation denied',vpath+'/confirm',B,c,409);
  const p2=(await post('D4-A1 second independent exact preview',vpath+'/preview',B,opts,200)).body;
  await put('D4-A1 change invalidates old proof',dpath,B,{expected_revision:saved.revision,payload:{data:{...editor,content:'CI SYNTHETIC CHANGED VERSION'}}},200);
  await post('D4-A1 changed revision refuses confirmation',vpath+'/confirm',B,{...c,proof_id:p2.proof_id,preview_sha256:p2.preview_sha256},409);
  const persisted=await oracle(guardPython+`
import sqlalchemy as sa
from backend.core.schema_runtime import assert_database_at_current_head
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows=db.execute(sa.select(t)).mappings().all()
 ok=len(rows)==2 and sum(r["confirmed_at"] is not None for r in rows)==1 and any(r["id"]==p["id"] and r["preview_sha256"]==p["hash"] and r["confirmed_at"] is not None for r in rows)
assert_database_at_current_head(database.engine)
print(json.dumps(ok))
`,{id:p.proof_id,hash:p.preview_sha256});
  mark('D4-A1 persisted confirmation distinct from unconfirmed preview',persisted===true);
  mark('D4-A1 no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  {
  // D4-A2: independent real HTTP probes against synthetic-only DB/PDF fixtures.
  const fresh=(await get('D4-A2 current changed draft',dpath,B,200)).body.draft;
  const freshOpts={...opts,expected_revision:fresh.revision};
  const confirmBody=q=>({proof_id:q.proof_id,expected_revision:fresh.revision,preview_sha256:q.preview_sha256,confirm:true});
  const newProof=async label=>(await post(label,vpath+'/preview',B,freshOpts,200)).body;
  const expired=await newProof('D4-A2 expiration fixture real preview');
  const damaged=await newProof('D4-A2 byte alteration fixture real preview');
  const missing=await newProof('D4-A2 missing PDF fixture real preview');
  const contextProof=await newProof('D4-A2 identity change fixture real preview');
  const invalid=await oracle(guardPython+`
from pathlib import Path
import time,sqlalchemy as sa
p=json.load(sys.stdin)
root=Path(os.environ["MEDIA_ROOT"]).resolve()/"documents"
assert root.is_relative_to(Path(os.environ["DC_LAB_ROOT"]).resolve())
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 def getrow(key):
  r=db.execute(sa.select(t).where(t.c.id==p[key])).mappings().one()
  assert r["patient_id"]==p["patient"] and r["confirmed_at"] is None
  return r
 expired=getrow("expired");db.execute(t.update().where(t.c.id==expired["id"]).values(expires_at=int(time.time())-1))
 for key in ("damaged","missing"):
  row=getrow(key);path=(root/row["preview_path"]).resolve()
  assert path.is_relative_to(root/"cycle-previews-v1") and path.is_file() and path.read_bytes().startswith(b"%PDF-")
  if key=="damaged":
   content=path.read_bytes();path.write_bytes(content+b"\\nCI-SYNTHETIC-TAMPER")
  else:
   path.unlink()
 db.commit()
 print(json.dumps(True))
`,{patient:pb.id,expired:expired.proof_id,damaged:damaged.proof_id,missing:missing.proof_id});
  mark('D4-A2 isolated negative fixtures manufactured',invalid===true);
  await post('D4-A2 expired proof refused',vpath+'/confirm',B,confirmBody(expired),409);
  await post('D4-A2 altered PDF refused',vpath+'/confirm',B,confirmBody(damaged),409);
  await post('D4-A2 missing PDF refused',vpath+'/confirm',B,confirmBody(missing),409);
  const changeContext=async(restore,field)=>oracle(guardPython+`
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 if p["field"]=="patient":
  obj=db.get(models.Patient,p["patient"]);field="prenom";value="CI-SYNTHETIC-CHANGED"
 else:
  obj=db.query(models.CabinetConfig).filter_by(owner_id=p["owner"]).one();field="primary_color";value="#FEDCBA"
 old=getattr(obj,field)
 setattr(obj,field,p["restore"] if p["restore"] is not None else value);db.commit()
 print(json.dumps(old))
`,{patient:pb.id,owner:pb.employer_id,field,restore});
  const oldName=await changeContext(null,'patient');
  try{await post('D4-A2 changed patient context refused',vpath+'/confirm',B,confirmBody(contextProof),409)}
  finally{await changeContext(oldName,'patient')}
  // Independent controls need fresh proof after a committed context change.
  const brandingProof=await newProof('D4-A2 cabinet change fixture real preview');
  const oldColor=await changeContext(null,'branding');
  try{await post('D4-A2 changed cabinet branding refused',vpath+'/confirm',B,confirmBody(brandingProof),409)}
  finally{await changeContext(oldColor,'branding')}
  const raceProof=await newProof('D4-A2 concurrency fixture real preview');
  const raceBody=confirmBody(raceProof);
  const attempts=await Promise.all([0,1].map(async()=>{
   const response=await fetch(base+vpath+'/confirm',{method:'POST',headers:{...B,'Content-Type':'application/json'},body:JSON.stringify(raceBody),signal:AbortSignal.timeout(30000)});
   const body=await response.json();return {status:response.status,nonIssuing:body.issuance_authorized===false};
  }));
  mark('D4-A2 concurrent confirmation exactly one success',attempts.map(x=>x.status).sort((a,b)=>a-b).join(',')==='200,409'&&attempts.filter(x=>x.nonIssuing).length===1);
  const resistance=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows=db.execute(sa.select(t).where(t.c.id.in_(p["ids"]))).mappings().all()
 print(json.dumps({"rowCount":len(rows),"confirmedCount":sum(r["confirmed_at"] is not None for r in rows),"raceConfirmed":any(r["id"]==p["race"] and r["confirmed_at"] is not None for r in rows)}))
`,{ids:[expired,damaged,missing,contextProof,brandingProof,raceProof].map(q=>q.proof_id),race:raceProof.proof_id});
  mark('D4-A2 negative proofs remain unconfirmed',resistance.rowCount===6&&resistance.confirmedCount===1&&resistance.raceConfirmed===true);
  mark('D4-A2 no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-resistance.json',JSON.stringify({attempts,resistance,businessUnchanged:true}));
  // D4-A2-C: diagnostic only. Keep all independent probes observable even on a refusal regression.
  const observationsC=[];
  const probe=async(label,q,want)=>{
   const r=await fetch(base+vpath+'/confirm',{method:'POST',headers:{...B,'Content-Type':'application/json'},body:JSON.stringify(confirmBody(q)),signal:AbortSignal.timeout(30000)});
   const body=await r.json();
   const ok=r.status===want&&(want!==200||body.issuance_authorized===false);
   observationsC.push({label,status:r.status,expected:want,pass:ok});
   deferredMark(label,ok);
  };
  const aba=await newProof('D4-A2-C patient ABA preview');
  const old=await changeContext(null,'patient');
  try{await probe('D4-A2-C patient B refused',aba,409)}
  finally{await changeContext(old,'patient')}
  await probe('D4-A2-C patient ABA remains invalid',aba,409);
  const cabAba=await newProof('D4-A2-C cabinet ABA preview');
  const priorColor=await changeContext(null,'branding');
  try{await probe('D4-A2-C cabinet B refused',cabAba,409)}
  finally{await changeContext(priorColor,'branding')}
  await probe('D4-A2-C cabinet ABA remains invalid',cabAba,409);
  const asset=async(mode,restore=null,proofId=null)=>oracle(guardPython+`
from pathlib import Path
from PIL import Image
from hashlib import sha256
from PyPDF2 import PdfReader
import sqlalchemy as sa
p=json.load(sys.stdin)
root=Path(os.environ["MEDIA_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True))
name="ci-synthetic-d4-letterhead.png"
path=root/name
assert path.parent==root and not path.is_symlink()
with database.SessionLocal() as db:
 cfg=db.query(models.CabinetConfig).filter_by(owner_id=p["owner"]).one()
 fields=("letterhead_path","use_letterhead","hide_header","hide_footer")
 if p["mode"]=="setup":
  assert not path.exists()
  old={k:getattr(cfg,k) for k in fields}
  Image.new("RGB",(7,9),(17,91,183)).save(path)
  cfg.letterhead_path=name;cfg.use_letterhead=True;cfg.hide_header=True;cfg.hide_footer=True
  db.commit();out=old
 elif p["mode"]=="inspect":
  t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
  row=db.execute(sa.select(t).where(t.c.id==p["proof"])).mappings().one()
  pdf=(root/"documents"/row["preview_path"]).resolve(strict=True)
  assert pdf.is_relative_to(root/"documents"/"cycle-previews-v1")
  seen=False
  for page in PdfReader(str(pdf)).pages:
   objects=page["/Resources"].get("/XObject")
   if objects:
    for ref in objects.get_object().values():
     obj=ref.get_object()
     if obj.get("/Subtype")=="/Image" and obj.get("/Width")==7 and obj.get("/Height")==9:
      seen=seen or obj.get_data()==bytes([17,91,183])*63
  out=seen
 elif p["mode"]=="replace":
  assert path.is_file()
  old=sha256(path.read_bytes()).hexdigest()
  Image.new("RGB",(7,9),(211,39,71)).save(path)
  out=old!=sha256(path.read_bytes()).hexdigest()
 elif p["mode"]=="remove":
  assert path.is_file();path.unlink();out=True
 else:
  assert p["mode"]=="restore"
  for k in fields:setattr(cfg,k,p["restore"][k])
  db.commit()
  if path.exists():path.unlink()
  out=True
print(json.dumps(out))
`,{mode,restore,proof:proofId,owner:pb.employer_id});
  const oldAsset=await asset('setup');
  try{
   const changedAsset=await newProof('D4-A2-C real letterhead preview');
   const absentAsset=await newProof('D4-A2-C second letterhead preview');
   mark('D4-A2-C exact synthetic pixels embedded in PDF',await asset('inspect',null,changedAsset.proof_id)===true);
   mark('D4-A2-C letterhead bytes changed at same path',await asset('replace')===true);
   await probe('D4-A2-C same-path replacement refuses old proof',changedAsset,409);
   mark('D4-A2-C letterhead removed at same path',await asset('remove')===true);
   await probe('D4-A2-C missing letterhead refuses old proof',absentAsset,409);
  }finally{await asset('restore',oldAsset)}
  const restartValid=await newProof('D4-A2-C unconfirmed preview before restart');
  const restartConfirmed=await newProof('D4-A2-C confirmed preview before restart');
  await probe('D4-A2-C confirmation before restart',restartConfirmed,200);
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-complement.json',JSON.stringify(observationsC,null,2));
  fs.writeFileSync(process.env.DC_LAB_ROOT+'/validation-restart-request','READY',{flag:'wx',mode:0o600});
  const restartDeadline=Date.now()+90000;
  while(!fs.existsSync(process.env.DC_LAB_ROOT+'/validation-restart-ready')){
   assert(Date.now()<restartDeadline,'validation restart handshake timeout');
   await new Promise(resolve=>setTimeout(resolve,200));
  }
  assert.equal(fs.readFileSync(process.env.DC_LAB_ROOT+'/validation-restart-ready','utf8'),'READY');
  const persistedPdf=await readPdf(B,restartValid.pdf_url);
  mark('D4-A2-C restarted preview bytes exact',persistedPdf.status===200&&persistedPdf.pdf&&persistedPdf.hash===restartValid.preview_sha256);
  await probe('D4-A2-C unconfirmed proof confirms after restart',restartValid,200);
  await probe('D4-A2-C confirmed replay refused after restart',restartConfirmed,409);
  await probe('D4-A2-C expired proof refused after restart',expired,409);
  await probe('D4-A2-C tampered proof refused after restart',damaged,409);
  await probe('D4-A2-C missing proof refused after restart',missing,409);
  const restartOracle=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows=db.execute(sa.select(t).where(t.c.id.in_(p["ids"]))).mappings().all()
 print(json.dumps(len(rows)==2 and all(r["confirmed_at"] is not None for r in rows)))
`,{ids:[restartValid.proof_id,restartConfirmed.proof_id]});
  mark('D4-A2-C restarted confirmation persistence SQLCipher',restartOracle===true);
  mark('D4-A2-C no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-complement.json',JSON.stringify(observationsC,null,2));
  assert.equal(deferred.length,0,'unresolved D4-A2-C diagnostic controls');
  // D4-A2-D: committed mutations through real HTTP, cross-cabinet scope,
  // rollback atomicity, and unobserved A->B->A (no intervening confirmation).
  const patientRoute='/api/patients/'+pb.id;
  const clinicRoute='/api/clinics/me';
  const original=(await get('D4-A2-D read patient B',patientRoute,B,200)).body;
  const configB=(await get('D4-A2-D read cabinet B',clinicRoute,B,200)).body;
  const directPatient=await newProof('D4-A2-D patient API ABA proof');
  await put('D4-A2-D actual patient mutation',patientRoute,B,{prenom:'Synthetic epoch mutation'},200);
  await put('D4-A2-D actual patient restoration',patientRoute,B,{prenom:original.prenom},200);
  await probe('D4-A2-D unobserved patient ABA refused',directPatient,409);
  const directCabinet=await newProof('D4-A2-D cabinet API ABA proof');
  const color=configB.primary_color==='#123ABC'?'#234BCD':'#123ABC';
  await put('D4-A2-D actual cabinet mutation',clinicRoute,B,{primary_color:color},200);
  await put('D4-A2-D actual cabinet restoration',clinicRoute,B,{primary_color:configB.primary_color},200);
  await probe('D4-A2-D unobserved cabinet ABA refused',directCabinet,409);
  const isolated=await newProof('D4-A2-D unrelated cabinet isolation proof');
  const originalA=(await get('D4-A2-D read patient A','/api/patients/'+pa.id,A,200)).body;
  const configA=(await get('D4-A2-D read cabinet A',clinicRoute,A,200)).body;
  await put('D4-A2-D other cabinet patient mutation','/api/patients/'+pa.id,A,{prenom:'Unrelated synthetic mutation'},200);
  await put('D4-A2-D other cabinet config mutation',clinicRoute,A,{primary_color:configA.primary_color==='#345ABC'?'#456BCD':'#345ABC'},200);
  await probe('D4-A2-D unrelated cabinet does not invalidate B',isolated,200);
  await put('D4-A2-D other cabinet patient restoration','/api/patients/'+pa.id,A,{prenom:originalA.prenom},200);
  await put('D4-A2-D other cabinet config restoration',clinicRoute,A,{primary_color:configA.primary_color},200);
  const rollback=await newProof('D4-A2-D rollback isolation proof');
  const rolled=await oracle(guardPython+`
from backend.services.document_validation_v15 import context_epochs
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 def epochs():return context_epochs(db,p["patient"],p["owner"],p["owner"])
 before=epochs()
 patient=db.get(models.Patient,p["patient"])
 cabinet=db.query(models.CabinetConfig).filter_by(owner_id=p["owner"]).one()
 patient.prenom="CI-SYNTHETIC-ROLLBACK";cabinet.primary_color="#FED123"
 db.flush()
 during=epochs()
 db.rollback()
 after=epochs()
 print(json.dumps({"incremented":during[0]>before[0] and during[1]>before[1],"rolledBack":after==before}))
`,{patient:pb.id,owner:pb.employer_id});
  mark('D4-A2-D epochs change inside transaction and rollback atomically',rolled.incremented&&rolled.rolledBack);
  await probe('D4-A2-D rolled back context leaves proof valid',rollback,200);
  const stale=await newProof('D4-A2-D missing epoch trigger proof');
  const trigger=await oracle(guardPython+`
import sqlalchemy as sa
with database.engine.begin() as conn:
 name="dv15_epoch_patient_update"
 ddl=conn.execute(sa.text("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=:n"),{"n":name}).scalar_one()
 conn.execute(sa.text("DROP TRIGGER "+name))
 print(json.dumps(ddl))
`,null);
  try{await probe('D4-A2-D missing trigger fails closed',stale,503)}
  finally{await oracle(guardPython+`
import sqlalchemy as sa
ddl=json.load(sys.stdin)
assert ddl.startswith("CREATE TRIGGER dv15_epoch_patient_update ")
with database.engine.begin() as conn:conn.exec_driver_sql(ddl)
print(json.dumps(True))
`,trigger)}
  // Missing trigger is not permission to consume stale evidence: do not
  // reuse this proof; a later complete schema/restore gate is still required.
  const freshAfterSchema=await newProof('D4-A2-D fresh proof after restoring trigger');
  await probe('D4-A2-D fresh proof confirms with complete schema',freshAfterSchema,200);
  mark('D4-A2-D no financial or clinical archive mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-complement.json',JSON.stringify(observationsC,null,2));
  assert.equal(deferred.length,0,'unresolved D4-A2-D authority controls');
  // D4-A2-E: actual upload routes and same-path ABA on synthetic branding.
  const png=async(rgb)=>Buffer.from(await oracle(guardPython+`
from PIL import Image,ImageDraw
from io import BytesIO
import base64
p=json.load(sys.stdin)
im=Image.new("RGB",(80,100),"white")
ImageDraw.Draw(im).rectangle((10,10,70,65),fill=tuple(p))
buf=BytesIO();im.save(buf,format="PNG")
print(json.dumps(base64.b64encode(buf.getvalue()).decode()))
`,rgb),'base64');
  const upload=async(label,h,kind,bytes)=>{
   const form=new FormData();form.set('file',new Blob([bytes],{type:'image/png'}),'ci-synthetic.png');
   const r=await fetch(base+clinicRoute+'/'+kind,{method:'POST',headers:h,body:form,signal:AbortSignal.timeout(30000)});
   const body=await r.json();mark(label,r.status===200&&typeof body[kind+'_url']==='string');return body[kind+'_url'];
  };
  const image1=await png([27,91,151]),image2=await png([167,42,71]);
  const beforeLogo=await newProof('D4-A2-E pre-logo-upload proof');
  const logo1=await upload('D4-A2-E actual logo upload',B,'logo',image1);
  await probe('D4-A2-E logo upload invalidates old proof',beforeLogo,409);
  const afterLogo=await newProof('D4-A2-E valid proof after logo upload');
  await probe('D4-A2-E new logo proof confirms',afterLogo,200);
  const beforeLetter=await newProof('D4-A2-E pre-letterhead upload proof');
  const letter1=await upload('D4-A2-E actual letterhead upload',B,'letterhead',image1);
  await probe('D4-A2-E actual letterhead upload invalidates old proof',beforeLetter,409);
  const afterLetter=await newProof('D4-A2-E pre-replacement proof');
  const letter2=await upload('D4-A2-E actual letterhead replacement',B,'letterhead',image2);
  mark('D4-A2-E distinct upload paths',letter1!==letter2&&logo1!==letter1);
  await probe('D4-A2-E actual letterhead replacement invalidates old proof',afterLetter,409);
  const otherUpload=await newProof('D4-A2-E unrelated upload isolation proof');
  await upload('D4-A2-E other cabinet logo upload',A,'logo',image2);
  await probe('D4-A2-E unrelated upload leaves proof valid',otherUpload,200);
  const fileABA=await newProof('D4-A2-E same-path asset ABA proof');
  const fileResult=await oracle(guardPython+`
from pathlib import Path
from hashlib import sha256
import time,os
p=json.load(sys.stdin)
root=Path(os.environ["MEDIA_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True))
with database.SessionLocal() as db:
 cfg=db.query(models.CabinetConfig).filter_by(owner_id=p["owner"]).one()
 path=(root/cfg.letterhead_path).resolve(strict=True)
 assert path.is_relative_to(root/"clinics"/cfg.public_id)
 before=path.read_bytes(); st=path.stat()
 try:
  path.write_bytes(before+b"CI-SYNTHETIC-ABA")
  time.sleep(.02)
 finally:
  path.write_bytes(before)
  os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
 after=path.stat()
 print(json.dumps({"bytesRestored":sha256(before).hexdigest()==sha256(path.read_bytes()).hexdigest(),"mtimeRestored":after.st_mtime_ns==st.st_mtime_ns,"ctimeChanged":after.st_ctime_ns!=st.st_ctime_ns}))
`,{owner:pb.employer_id});
  mark('D4-A2-E same-path bytes and mtime restored but ctime changed',fileResult.bytesRestored&&fileResult.mtimeRestored&&fileResult.ctimeChanged);
  await probe('D4-A2-E restored bytes cannot revive old proof',fileABA,409);
  // Force real font preference through the public settings route, with
  // explicit native PDF font-resource oracle rather than a UI-only check.
  await put('D4-A2-E actual font preference and visible header',clinicRoute,B,{use_letterhead:false,font_fr:'serif',hide_header:false,hide_footer:false,header_lines_fr:['CI SYNTHETIC FONT HEADER'],header_lines_ar:['اختبار']},200);
  const fontProof=await newProof('D4-A2-E actual serif render proof');
  const embeddedLatinFonts=async q=>oracle(guardPython+`
from pathlib import Path
from PyPDF2 import PdfReader
import sqlalchemy as sa
p=json.load(sys.stdin)
root=Path(os.environ["MEDIA_ROOT"]).resolve(strict=True)/"documents"
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 row=db.execute(sa.select(t).where(t.c.id==p["id"])).mappings().one()
 path=(root/row["preview_path"]).resolve(strict=True)
 assert path.is_relative_to(root/"cycle-previews-v1")
 fonts=set()
 for page in PdfReader(str(path)).pages:
  refs=page["/Resources"].get("/Font")
  if refs:
   for ref in refs.get_object().values():
    obj=ref.get_object()
    desc=obj.get("/FontDescriptor")
    if desc and desc.get_object().get("/FontFile2"):
     fonts.add(str(obj.get("/BaseFont","")))
 print(json.dumps({"fonts":sorted(fonts),"fontCount":len(fonts)}))
`,{id:q.proof_id});
  const fontEvidence=await embeddedLatinFonts(fontProof);
  mark('D4-A2-E real PDF serif resource present and embedded',fontEvidence.fonts.some(x=>x.includes('DejaVuSerif'))&&fontEvidence.fontCount>0);
  await put('D4-A2-E change actual font preference',clinicRoute,B,{font_fr:'mono'},200);
  await probe('D4-A2-E font preference change invalidates proof',fontProof,409);
  const mono=await newProof('D4-A2-E fresh mono proof');
  const monoEvidence=await embeddedLatinFonts(mono);
  mark('D4-A2-E real PDF mono resource embedded',monoEvidence.fonts.some(x=>x.includes('DejaVuSansMono')));
  await probe('D4-A2-E fresh mono confirms',mono,200);
  mark('D4-A2-E no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-branding.json',JSON.stringify({fileResult,fontEvidence,observations:observationsC.filter(x=>x.label.startsWith('D4-A2-E'))}));
  assert.equal(deferred.length,0,'unresolved D4-A2-E authority controls');
  // D4-A2-F: real embedded font dependency and schema restoration gap.
  // The selected TTF is a disposable copy, not a system or release file.
  const fontNames=async(q)=>oracle(guardPython+`
from pathlib import Path
from PyPDF2 import PdfReader
import sqlalchemy as sa
p=json.load(sys.stdin)
root=Path(os.environ["MEDIA_ROOT"]).resolve(strict=True)/"documents"
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 row=db.execute(sa.select(t).where(t.c.id==p["id"])).mappings().one()
 path=(root/row["preview_path"]).resolve(strict=True)
 assert path.is_relative_to(root/"cycle-previews-v1")
 names=[]
 for page in PdfReader(str(path)).pages:
  refs=page["/Resources"].get("/Font")
  if refs:
   for ref in refs.get_object().values():
    obj=ref.get_object()
    desc=obj.get("/FontDescriptor")
    if desc and desc.get_object().get("/FontFile2"):
     names.append(str(obj.get("/BaseFont","")))
 print(json.dumps(sorted(set(names))))
`,{id:q.proof_id});
  const fontOld=await newProof('D4-A2-F old embedded font proof');
  const initialFonts=await fontNames(fontOld);
  mark('D4-A2-F disposable selected TTF embedded',initialFonts.some(x=>x.includes('DejaVuSans')&&!x.includes('Mono')));
  const selected=process.env.DIGITAL_CROWN_ARABIC_FONT;
  assert.equal(selected,process.env.DC_LAB_ROOT+'/ci-validation-font.ttf');
  const oldFont=fs.readFileSync(selected);
  const newFont=fs.readFileSync('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf');
  assert(!oldFont.equals(newFont));
  try{
   fs.writeFileSync(selected,newFont);
   await probe('D4-A2-F changed font bytes refuse old proof',fontOld,409);
   const r=await fetch(base+vpath+'/preview',{method:'POST',headers:{...B,'Content-Type':'application/json'},body:JSON.stringify(freshOpts),signal:AbortSignal.timeout(30000)});
   const body=await r.json();
   let names=[];
   if(r.status===200)names=await fontNames(body);
   deferredMark('D4-A2-F new proof must not use stale registered font',[409,503].includes(r.status)||(r.status===200&&names.some(x=>x.includes('DejaVuSansMono'))));
   fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-font-cache.json',JSON.stringify({initialFonts,afterStatus:r.status,afterFonts:names}));
  }finally{fs.writeFileSync(selected,oldFont)}
  await probe('D4-A2-F restored font bytes cannot revive old proof',fontOld,409);
  const restoredFont=await newProof('D4-A2-F fresh proof with restored coherent cache');
  await probe('D4-A2-F restored coherent cache allows fresh confirmation',restoredFont,200);
  // R12: mutate only the pinned, provisioned LAB copy in this isolated checkout.
  const latinDir=process.env.DC_CHECKOUT+'/backend/static/assets/fonts/dc-latin-v1';
  const latinFile=latinDir+'/DejaVuSansMono.ttf';
  assert(scope==='cycle-preview'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true');
  assert(fs.realpathSync(latinDir)===latinDir&&fs.realpathSync(latinFile)===latinFile);
  const latinBytes=fs.readFileSync(latinFile);
  assert.equal(createHash('sha256').update(latinBytes).digest('hex'),'602ec86b8948cfcd956482fe64f94c36c867770149ef2f791d4613f443bcecb3');
  const alteredLatin=Buffer.from(latinBytes);alteredLatin[0]^=1;
  const latinOld=await newProof('R12 original Latin font proof');
  try{
   fs.writeFileSync(latinFile,alteredLatin);
   await probe('R12 changed Latin font bytes deny confirmation',latinOld,409);
   const r=await fetch(base+vpath+'/preview',{method:'POST',headers:{...B,'Content-Type':'application/json'},body:JSON.stringify(freshOpts),signal:AbortSignal.timeout(30000)});
   mark('R12 changed Latin font bytes deny new preview',[409,503].includes(r.status));
  }finally{fs.writeFileSync(latinFile,latinBytes)}
  await probe('R12 restoring Latin source cannot revive rejected proof',latinOld,409);
  const latinABA=await newProof('R12 Latin ABA proof');
  try{fs.writeFileSync(latinFile,alteredLatin)}
  finally{fs.writeFileSync(latinFile,latinBytes)}
  await probe('R12 restored Latin bytes with new identity deny untouched old proof',latinABA,409);
  const latinFresh=await newProof('R12 fresh Latin font proof after restoration');
  await probe('R12 fresh coherent Latin font proof confirms',latinFresh,200);
  // Drop/recreate a trigger and mutate the same patient while protection is
  // absent. A and B are committed, then A is restored without a confirmation.
  // This is a schema repair simulation, not a backup restoration.
  const gapProof=await newProof('D4-A2-F schema repair old proof');
  const gap=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
name="dv15_epoch_patient_update"
with database.engine.begin() as conn:
 ddl=conn.execute(sa.text("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=:n"),{"n":name}).scalar_one()
 original=conn.execute(sa.text("SELECT prenom FROM patients WHERE id=:id"),{"id":p["patient"]}).scalar_one()
 before=conn.exec_driver_sql("PRAGMA schema_version").scalar_one()
 conn.exec_driver_sql("DROP TRIGGER "+name)
 conn.execute(sa.text("UPDATE patients SET prenom='CI-SYNTHETIC-REPAIR' WHERE id=:id"),{"id":p["patient"]})
 conn.execute(sa.text("UPDATE patients SET prenom=:value WHERE id=:id"),{"value":original,"id":p["patient"]})
 conn.exec_driver_sql(ddl)
 after=conn.exec_driver_sql("PRAGMA schema_version").scalar_one()
 print(json.dumps({"schemaChanged":after!=before}))
`,{patient:pb.id});
  mark('D4-A2-F schema repair fixture changed generation',gap.schemaChanged);
  await probe('D4-A2-F pre-repair proof permanently refused',gapProof,409);
  const afterGap=await newProof('D4-A2-F new proof after schema repair');
  await probe('D4-A2-F fresh proof after schema repair confirms',afterGap,200);
  mark('D4-A2-F no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-f.json',JSON.stringify({gap,observations:observationsC.filter(x=>x.label.startsWith('D4-A2-F'))}));
  assert.equal(deferred.length,0,'unresolved D4-A2-F authority controls');
  // D4-A2-G: actual HTTP concurrency; a success is admissible only if its
  // ordering and exact PDF agree with the committed state. No simulated lock.
  const invoke=async(path,body)=>{
   const r=await fetch(base+vpath+path,{method:'POST',headers:{...B,'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
   return {status:r.status,body:await r.json()};
  };
  const concurrentEvidence=[];
  for(let i=0;i<3;i++){
   const name='Concurrency'+['Alpha','Beta','Gamma'][i];
   const oldProof=await newProof('D4-A2-G pre-mutation proof '+i);
   const [candidate,mutation]=await Promise.all([
    invoke('/preview',freshOpts),
    put('D4-A2-G concurrent actual patient update '+i,patientRoute,B,{prenom:name},200)
   ]);
   deferredMark('D4-A2-G concurrent preview bounded outcome '+i,[200,409].includes(candidate.status));
   await probe('D4-A2-G pre-mutation proof refused after concurrent commit '+i,oldProof,409);
   let status=null,matched=null;
   if(candidate.status===200){
    const pdf=await readPdf(B,candidate.body.pdf_url,true);
    matched=pdf.status===200&&pdf.pdf&&pdf.hash===candidate.body.preview_sha256&&pdf.text.toUpperCase().includes(name.toUpperCase());
    const confirmation=await invoke('/confirm',confirmBody(candidate.body));status=confirmation.status;
    deferredMark('D4-A2-G concurrent candidate matches committed identity or refuses '+i,status===409||(status===200&&matched&&confirmation.body.issuance_authorized===false));
   }else{
    deferredMark('D4-A2-G concurrent candidate matches committed identity or refuses '+i,candidate.status===409);
   }
   const after=await newProof('D4-A2-G fresh committed patient proof '+i);
   const pdf=await readPdf(B,after.pdf_url,true);
   mark('D4-A2-G fresh PDF contains committed identity '+i,pdf.status===200&&pdf.pdf&&pdf.hash===after.preview_sha256&&pdf.text.toUpperCase().includes(name.toUpperCase()));
   await probe('D4-A2-G fresh proof confirms '+i,after,200);
   concurrentEvidence.push({iteration:i,previewStatus:candidate.status,confirmationStatus:status,matched});
  }
  const brandBefore=await newProof('D4-A2-G concurrent branding first proof');
  const brandSecond=await newProof('D4-A2-G concurrent branding second proof');
  const [brandConfirm]=await Promise.all([
   invoke('/confirm',confirmBody(brandBefore)),
   upload('D4-A2-G concurrent real same-cabinet letterhead upload',B,'letterhead',image1)
  ]);
  deferredMark('D4-A2-G simultaneous confirmation serializes or refuses',[200,409].includes(brandConfirm.status)&&(brandConfirm.status!==200||brandConfirm.body.issuance_authorized===false));
  await probe('D4-A2-G remaining old proof refuses after branding commit',brandSecond,409);
  const brandAfter=await newProof('D4-A2-G fresh branding proof');
  await probe('D4-A2-G fresh branding confirmation',brandAfter,200);
  const isolation=await newProof('D4-A2-G unrelated concurrent upload proof');
  const [isolationConfirm]=await Promise.all([
   invoke('/confirm',confirmBody(isolation)),
   upload('D4-A2-G concurrent real other-cabinet upload',A,'logo',image1)
  ]);
  deferredMark('D4-A2-G unrelated concurrent upload does not prevent confirmation',isolationConfirm.status===200&&isolationConfirm.body.issuance_authorized===false);
  const gRows=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows={r["id"]:r for r in db.execute(sa.select(t).where(t.c.id.in_(p["ids"]))).mappings()}
 assert len(rows)==len(p["ids"])
 print(json.dumps([rows[i]["confirmed_at"] is not None for i in p["ids"]]))
`,{ids:[brandBefore,brandSecond,brandAfter,isolation].map(x=>x.proof_id)});
  mark('D4-A2-G persisted confirmation matches HTTP outcomes',JSON.stringify(gRows)===JSON.stringify([brandConfirm.status===200,false,true,true]));
  mark('D4-A2-G no business mutation or archive',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a2-g.json',JSON.stringify({concurrentEvidence,brandConfirm:brandConfirm.status,isolationConfirm:isolationConfirm.status,gRows,observations:observationsC.filter(x=>x.label.startsWith('D4-A2-G'))}));
  assert.equal(deferred.length,0,'unresolved D4-A2-G authority controls');
  {
  // D4-A3-CERT: real editor contract and PDF, three native certificate modes.
  // Isolate adversarial branding fixtures from the normal visual qualification.
  await put('D4-A3 normal visual branding',clinicRoute,B,{use_letterhead:false,hide_header:false,hide_footer:false,watermark_enabled:false,font_fr:'serif'},200);
  const invalidPdf=await oracle(guardPython+`
from pathlib import Path
from tempfile import TemporaryDirectory
from reportlab.pdfgen.canvas import Canvas
from fastapi import HTTPException
from backend.services.document_validation_v15 import pdf_bytes
import fitz
with TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as directory:
 root=Path(directory)
 relative="cycle-previews-v1/preview-certnegative/2026/12/zero.pdf"
 path=root/relative
 path.parent.mkdir(parents=True)
 Canvas(str(path)).save()
 with fitz.open(path) as document:
  count=document.page_count
 try:
  pdf_bytes(root,relative)
 except HTTPException as exc:
  rejected=exc.status_code==409
 else:
  rejected=False
 print(json.dumps({"pages":count,"rejected":rejected}))
`,{});
  mark('D4-A3-CERT zero page PDF rejected by production validation',invalidPdf.pages===0&&invalidPdf.rejected===true);
  const certDraft=draftUrl(pb,'certificat');
  const certPath=D+'/validation-v15/'+pb.id+'/certificat';
  let certRev=(await get('D4-A3-CERT initial private certificate draft',certDraft,B,200)).body.draft?.revision||0;
  const certBase={editor_schema:'certificat-v1',certif_type:'Certificat médical',days:0,start_date:'',custom_content:'CI SYNTHETIC CERTIFICATE EXACT TEXT',doc_date:'2026-11-26'};
  const saveCert=async(label,data)=>{
   const result=await put(label,certDraft,B,{expected_revision:certRev,payload:{data}},200);
   certRev=result.body.draft.revision;return result.body.draft;
  };
  const certOpts=()=>({expected_revision:certRev,author_practitioner_id:pb.employer_id});
  const certConfirm=q=>({proof_id:q.proof_id,expected_revision:q.revision,preview_sha256:q.preview_sha256,confirm:true});
  const negatives=[
   ['empty nature',{...certBase,certif_type:''}],
   ['legacy nature',{...certBase,certif_type:'Repos médical'}],
   ['empty free content',{...certBase,custom_content:'   '}],
   ['invalid calendar date',{...certBase,doc_date:'2026-02-30'}],
   ['zero work stop',{...certBase,certif_type:'Arrêt de travail',days:0}],
   ['boolean days',{...certBase,days:true}],
   ['unknown field',{...certBase,extra:'CI'}],
   ['wrong editor schema',{...certBase,editor_schema:'libre-v1'}]
  ];
  for(const [label,data] of negatives){
   await saveCert('D4-A3-CERT store invalid '+label,data);
   await post('D4-A3-CERT reject '+label,certPath+'/preview',B,certOpts(),422);
  }
  const stored=await saveCert('D4-A3-CERT save exact medical certificate',certBase);
  await post('D4-A3-CERT foreign actor denied',certPath+'/preview',A,{...certOpts(),author_practitioner_id:pa.employer_id},404);
  await post('D4-A3-CERT substituted author denied',certPath+'/preview',B,{...certOpts(),author_practitioner_id:pa.employer_id},403);
  const cert=(await post('D4-A3-CERT actual medical certificate preview',certPath+'/preview',B,certOpts(),200)).body;
  const certPdf=await readPdf(B,cert.pdf_url,true);
  mark('D4-A3-CERT exact PDF and draft bytes',certPdf.pdf&&certPdf.hash===cert.preview_sha256&&certPdf.text.includes('CI SYNTHETIC CERTIFICATE EXACT TEXT')&&cert.draft_sha256===stored.payload_sha256&&cert.issuance_authorized===false);
  await post('D4-A3-CERT foreign confirmation denied',certPath+'/confirm',A,certConfirm(cert),404);
  await post('D4-A3-CERT forged hash denied',certPath+'/confirm',B,{...certConfirm(cert),preview_sha256:'0'.repeat(64)},409);
  await post('D4-A3-CERT cross-type proof denied',vpath+'/confirm',B,{...certConfirm(cert),expected_revision:fresh.revision},404);
  const certYes=(await post('D4-A3-CERT explicit medical confirmation',certPath+'/confirm',B,certConfirm(cert),200)).body;
  mark('D4-A3-CERT confirmation no issuance',certYes.issuance_authorized===false&&certYes.proof_id===cert.proof_id);
  await post('D4-A3-CERT replay denied',certPath+'/confirm',B,certConfirm(cert),409);
  const stale=(await post('D4-A3-CERT second medical proof',certPath+'/preview',B,certOpts(),200)).body;
  await saveCert('D4-A3-CERT explicit work stop editor',{...certBase,certif_type:'Arrêt de travail',days:3,start_date:'2026-11-27',custom_content:''});
  await post('D4-A3-CERT previous revision denied',certPath+'/confirm',B,certConfirm(stale),409);
  const stop=(await post('D4-A3-CERT actual work stop preview',certPath+'/preview',B,certOpts(),200)).body;
  const stopPdf=await readPdf(B,stop.pdf_url,true);
  // Independently extract and retain the actual synthetic PDF bytes. Do not
  // weaken the oracle: require the explicit start, inclusive end and duration
  // in the work-stop sentence, not merely a match in unrelated header text.
  const actualStop=await fetch(base+'/api/'+stop.pdf_url,{headers:B,signal:AbortSignal.timeout(15000)});
  const actualStopBytes=Buffer.from(await actualStop.arrayBuffer());
  const stopHashMatch=actualStop.status===200&&actualStopBytes.subarray(0,5).toString()==='%PDF-'&&createHash('sha256').update(actualStopBytes).digest('hex')===stop.preview_sha256;
  mark('D4-A3-CERT second actual PDF fetch exact hash',stopHashMatch);
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-cert-work-stop-synthetic.pdf',actualStopBytes);
  const independent=await oracle(guardPython+
    'from pathlib import Path\nimport re, fitz\nfrom hashlib import sha256\n'+
    'p=json.load(sys.stdin)\nroot=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True)\n'+
    'assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))\n'+
    'path=root/"j3-d4-a3-cert-work-stop-synthetic.pdf"\n'+
    'raw=path.read_bytes();assert sha256(raw).hexdigest()==p["hash"]\n'+
    'with fitz.open(stream=raw,filetype="pdf") as doc:\n'+
    ' text=" ".join(page.get_text(sort=True) for page in doc)\n'+
    ' body=" ".join(text.split())\n'+
    ' compact=re.sub(r"\\s+","",body).casefold()\n'+
    ' matches=re.findall(r"du27/11/2026au29/11/2026inclus\\(3jours\\)",compact)\n'+
    ' print(json.dumps({"hashMatch":True,"exactSentence":bool(matches),"issueDate":"26/11/2026" in compact,"text":body[:4000],"pageCount":len(doc)}))\n',
    {hash:stop.preview_sha256});
  const dateTokens=stopPdf.text.match(/\d{2}\s*\/\s*\d{2}\s*\/\s*\d{4}/g)||[];
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-cert-dates.json',JSON.stringify({dateTokens,expected:['27/11/2026','29/11/2026'],hashMatch:stopHashMatch,pyPDF2Text:stopPdf.text.slice(0,4000),independent}));
  deferredMark('D4-A3-CERT actual dates and duration',stopPdf.pdf&&stopPdf.hash===stop.preview_sha256&&stopHashMatch&&independent.hashMatch&&independent.exactSentence&&independent.issueDate&&independent.pageCount>=1);
  await post('D4-A3-CERT work stop confirm',certPath+'/confirm',B,certConfirm(stop),200);
  await saveCert('D4-A3-CERT explicit presence editor',{...certBase,certif_type:'Certificat de Présence',custom_content:'',days:0});
  const presence=(await post('D4-A3-CERT actual presence preview',certPath+'/preview',B,certOpts(),200)).body;
  const presencePdf=await readPdf(B,presence.pdf_url,true);
  mark('D4-A3-CERT presence exact PDF without work stop dates',presencePdf.pdf&&presencePdf.hash===presence.preview_sha256&&!presencePdf.text.includes('27/11/2026')&&!presencePdf.text.includes('29/11/2026')&&/pr[ée]sence/i.test(presencePdf.text));
  await post('D4-A3-CERT presence confirm',certPath+'/confirm',B,certConfirm(presence),200);
  const certRows=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows={r["id"]:r for r in db.execute(sa.select(t).where(t.c.id.in_(p["ids"]))).mappings()}
 print(json.dumps([rows[i]["kind"]=="certificat" and (rows[i]["confirmed_at"] is not None) for i in p["ids"]]))
`,{ids:[cert,stale,stop,presence].map(x=>x.proof_id)});
  mark('D4-A3-CERT persisted certificate proof states',JSON.stringify(certRows)===JSON.stringify([true,false,true,true]));
  mark('D4-A3-CERT no archive or business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-cert.json',JSON.stringify({certRows,validatedModes:3,issuance:false}));
  // Actual preview on a paper-like letterhead after the normal-branding PDF.
  const paper=Buffer.from(await oracle(guardPython+
   'from PIL import Image,ImageDraw\nfrom io import BytesIO\nimport base64\n'+
   'im=Image.new("RGB",(592,840),"white");d=ImageDraw.Draw(im);d.line((30,55,562,55),fill=(20,60,90),width=2);d.line((30,785,562,785),fill=(20,60,90),width=2)\n'+
   'buf=BytesIO();im.save(buf,format="PNG");print(json.dumps(base64.b64encode(buf.getvalue()).decode()))\n',{}),'base64');
  await upload('D4-A3 realistic white letterhead upload',B,'letterhead',paper);
  await put('D4-A3 realistic letterhead settings',clinicRoute,B,{use_letterhead:true,hide_header:true,hide_footer:true,watermark_enabled:false,margin_top:3.6,margin_bottom:3.2,primary_color:'#1B5B97'},200);
  const paperProof=(await post('D4-A3 realistic letterhead certificate preview',certPath+'/preview',B,certOpts(),200)).body;
  const paperResponse=await fetch(base+'/api/'+paperProof.pdf_url,{headers:B,signal:AbortSignal.timeout(15000)});
  const paperBytes=Buffer.from(await paperResponse.arrayBuffer());
  mark('D4-A3 realistic letterhead exact bytes',paperResponse.status===200&&createHash('sha256').update(paperBytes).digest('hex')===paperProof.preview_sha256);
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-cert-letterhead.pdf',paperBytes);
  const layout=await oracle(guardPython+
   'from pathlib import Path\nimport fitz, re\nfrom reportlab.pdfgen.canvas import Canvas\nfrom reportlab.lib.pagesizes import A5\nfrom backend.services.generators.certificat_gen import CertificateSignatureSpace\n'+
   'root=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True);assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))\n'+
   'name="CI SYNTHETIC LONG PRACTITIONER NAME ALPHA BETA GAMMA DELTA EPSILON ZETA ETA THETA"\n'+
   'path=root/"j3-d4-a3-signature-long.pdf";canvas=Canvas(str(path),pagesize=A5);flow=CertificateSignatureSpace("Helvetica",signer_name=name);w,h=flow.wrap(A5[0]-90,400);flow.drawOn(canvas,45,100);canvas.showPage();canvas.save()\n'+
   'results=[]\nfor filename in ("j3-d4-a3-cert-work-stop-synthetic.pdf","j3-d4-a3-cert-letterhead.pdf","j3-d4-a3-signature-long.pdf"):\n'+
   ' with fitz.open(root/filename) as doc:\n'+
   '  text=" ".join(" ".join(p.get_text().split()) for p in doc); words=[(p.rect,w) for p in doc for w in p.get_text("words")];bounds=all(r.x0<=w[0] and r.y0<=w[1] and w[2]<=r.x1 and w[3]<=r.y1 for r,w in words)\n'+
   '  results.append({"file":filename,"pages":len(doc),"caption":"Signature manuscrite du praticien" in text,"bounds":bounds,"name":name in text if filename.endswith("signature-long.pdf") else True})\n'+
   'print(json.dumps(results))\n', {});
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-layout.json',JSON.stringify(layout));
  deferredMark('D4-A3 complete signature and bounded text on normal and letterhead PDFs and long name',layout.length===3&&layout.every(x=>x.pages>=1&&x.caption&&x.bounds&&x.name));
  await post('D4-A3 realistic letterhead proof confirm',certPath+'/confirm',B,certConfirm(paperProof),200);
  await put('D4-A3 restore normal branding for financial variants',clinicRoute,B,{use_letterhead:false,hide_header:false,hide_footer:false,watermark_enabled:false,primary_color:'#1B5B97'},200);

  }
  {
  // Grouped D4-A3: each document gets its own real HTTP contract, PDF oracle,
  // persisted proof and independent negative cases. Continue on deferred
  // semantic failures, but do not waive any failed assertion.
  const drug={id:1,name:'CI SYNTHETIC MEDICATION',dosage:'CI DOSE',forme:'Comprime',posologie:'CI INSTRUCTION',type:'MEDICAMENT',quantite:2,quantiteExplicit:true,non_substituable:false};
  const item={id:1,description:'CI SYNTHETIC ACT',dent:'16, 26',toothNumbers:[16,26],price:450.25};
  const rx={editor_schema:'ordonnance-v1',drugs:[drug],indication:'',show_legal_annotations:true,doc_date:'2026-11-26'};
  const quote={editor_schema:'devis-v1',items:[item],doc_date:'2026-11-26'};
  const fees={editor_schema:'honoraires-v1',items:[item],doc_date:'2026-11-26',payment_status:'EN_ATTENTE',payment_mode:'',is_accounted:true,is_global_note:false,installments:[]};
  const cases=[
   ['ordonnance',rx,['CI SYNTHETIC MEDICATION','CI INSTRUCTION','CI DOSE'],[
     {...rx,indication:'CI UNREPRESENTED INDICATION'},{...rx,drugs:[{...drug,non_substituable:true}]},{...rx,drugs:[]},{...rx,drugs:[{...drug,quantite:true}]},{...rx,drugs:[drug,drug]}]],
   ['devis',quote,['CI SYNTHETIC ACT','450.25','16, 26'],[
     {...quote,items:[]},{...quote,items:[{...item,price:-1}]},{...quote,items:[{...item,toothNumbers:[99],dent:'99'}]},{...quote,items:[{...item,dent:'16'}]},{...quote,items:[{...item,price:true}]}]],
   ['honoraires',fees,['CI SYNTHETIC ACT','450.25','16, 26'],[
     {...fees,items:[]},{...fees,items:[{...item,price:0}]},{...fees,payment_status:'PAYE'},{...fees,payment_status:'PARTIEL'},{...fees,installments:[{id:1,date:'2026-12-01',amount:450.25,label:'CI'}]}]]
  ];
  const results=[];
  for(const [kind,value,tokens,invalids] of cases){
   const dp=draftUrl(pb,kind),vp=D+'/validation-v15/'+pb.id+'/'+kind;
   let rev=(await get('D4-A3 '+kind+' initial draft',dp,B,200)).body.draft?.revision||0;
   const save=async(label,d)=>{
    const x=await put(label,dp,B,{expected_revision:rev,payload:{data:d}},200);
    rev=x.body.draft.revision;return x.body.draft;
   };
   const options=()=>({expected_revision:rev,author_practitioner_id:pb.employer_id});
   const confirm=q=>({proof_id:q.proof_id,expected_revision:q.revision,preview_sha256:q.preview_sha256,confirm:true});
   for(let i=0;i<invalids.length;i++){
    await save('D4-A3 '+kind+' save negative '+i,invalids[i]);
    await post('D4-A3 '+kind+' reject negative '+i,vp+'/preview',B,options(),422);
   }
   const stored=await save('D4-A3 '+kind+' exact editor',value);
   await post('D4-A3 '+kind+' foreign patient denied',vp+'/preview',A,{...options(),author_practitioner_id:pa.employer_id},404);
   const proof=(await post('D4-A3 '+kind+' native preview',vp+'/preview',B,options(),200)).body;
   const pdf=await readPdf(B,proof.pdf_url,true);
   const normalized=(pdf.text||'').replace(/\s+/g,' ').toUpperCase();
   const matches=tokens.map(t=>normalized.includes(t.toUpperCase()));
   deferredMark('D4-A3 '+kind+' exact PDF content and hash',pdf.pdf&&pdf.hash===proof.preview_sha256&&proof.draft_sha256===stored.payload_sha256&&matches.every(Boolean)&&proof.issuance_authorized===false);
   await post('D4-A3 '+kind+' foreign confirmation denied',vp+'/confirm',A,confirm(proof),404);
   await post('D4-A3 '+kind+' forged digest refused',vp+'/confirm',B,{...confirm(proof),preview_sha256:'0'.repeat(64)},409);
   const yes=(await post('D4-A3 '+kind+' confirm exact proof',vp+'/confirm',B,confirm(proof),200)).body;
   mark('D4-A3 '+kind+' no issuance authority',yes.issuance_authorized===false&&yes.proof_id===proof.proof_id);
   await post('D4-A3 '+kind+' replay refused',vp+'/confirm',B,confirm(proof),409);
   const stale=(await post('D4-A3 '+kind+' second preview',vp+'/preview',B,options(),200)).body;
   await save('D4-A3 '+kind+' revision update',value);
   await post('D4-A3 '+kind+' stale revision denied',vp+'/confirm',B,confirm(stale),409);
   const states=await oracle(guardPython+`
import sqlalchemy as sa
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
 rows={r["id"]:r for r in db.execute(sa.select(t).where(t.c.id.in_(p["ids"]))).mappings()}
 print(json.dumps([rows[i]["kind"]==p["kind"] and rows[i]["confirmed_at"] is not None for i in p["ids"]]))
`,{kind,ids:[proof.proof_id,stale.proof_id]});
   mark('D4-A3 '+kind+' persisted proof states',JSON.stringify(states)===JSON.stringify([true,false]));
   mark('D4-A3 '+kind+' no business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
   results.push({kind,matches,states});
  }
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-group.json',JSON.stringify(results));
  // Additional real draft/preview/confirm variants; no accounting or archive writes.
  const item2={id:2,description:'CI SECOND ACT',dent:'36',toothNumbers:[36],price:49.75};
  const planned={...fees,items:[item,item2],is_global_note:true,installments:[{id:1,date:'2026-12-10',amount:200,label:'CI FIRST DUE'},{id:2,date:'2026-12-20',amount:300,label:'CI SECOND DUE'}]};
  const variants=[
   ['exam','ordonnance',{...rx,drugs:[drug,{id:2,name:'CI SYNTHETIC EXAM',dosage:'',forme:'',posologie:'CI EXAM INSTRUCTION',type:'EXAMEN'}]},['CI SYNTHETIC EXAM','CI EXAM INSTRUCTION','QUANTITÉ : 2','RADIOPROTECTION'],[]],
   ['multi','devis',{...quote,items:[item,{id:3,description:'--- CI PHASE ---',dent:'',price:0},item2]},['CI SYNTHETIC ACT','CI SECOND ACT','500.00','36'],['CI PHASE']],
   ['paid','honoraires',{...fees,payment_status:'PAYE',payment_mode:'Virement'},['CI SYNTHETIC ACT','VIREMENT','450.25'],[]],
   ['planned','honoraires',planned,['GLOBALE','ÉCHÉANCIER PRÉVISIONNEL','CI FIRST DUE','CI SECOND DUE','CI FIRST DUE 10/12/2026 200.00','CI SECOND DUE 20/12/2026 300.00','TOTAL PRÉVU 500.00 MAD','NON PLANIFIÉ 0.00 MAD'],['TOTAL VERSÉ','RESTE À PAYER','SUIVI DES RÈGLEMENTS']]
  ];
  // Retain an independent forced-page-split oracle for the real table builder.
  const splitEvidence=await oracle(guardPython+
   'from pathlib import Path\nfrom datetime import date\nfrom types import SimpleNamespace\nfrom reportlab.platypus import SimpleDocTemplate,Spacer\nfrom reportlab.lib.pagesizes import A5\nfrom reportlab.lib import colors\nimport fitz\nfrom backend.services.generators.accounting_gen import AccountingGenerator\n'+
   'root=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True);assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))\n'+
   'gen=AccountingGenerator(base_output_dir=str(root));rows=[SimpleNamespace(label="CI FIRST DUE",date=date(2026,12,10),amount=200),SimpleNamespace(label="CI SECOND DUE",date=date(2026,12,20),amount=300)]\n'+
   'out=[]\nfor planned in (False,True):\n'+
   ' path=root/("j3-d4-a3-split-planned.pdf" if planned else "j3-d4-a3-split-legacy.pdf");table=gen._create_installments_table(rows,500,colors.HexColor("#1B5B97"),planned=planned);SimpleDocTemplate(str(path),pagesize=A5,topMargin=90,bottomMargin=90,leftMargin=42,rightMargin=42).build([Spacer(1,300),table])\n'+
   ' with fitz.open(path) as doc:\n'+
   '  pages=[" ".join(page.get_text().split()).upper() for page in doc];text=" ".join(pages);total="TOTAL PRÉVU" if planned else "TOTAL VERSÉ";balance="NON PLANIFIÉ" if planned else "RESTE À PAYER";out.append({"planned":planned,"pages":len(pages),"rows":all(text.count(x)==1 for x in ("CI FIRST DUE 10/12/2026 200.00","CI SECOND DUE 20/12/2026 300.00",total+" 500.00 MAD",balance+" 0.00 MAD")),"lastGroup":any(all(x in page for x in ("CI SECOND DUE 20/12/2026 300.00",total,balance)) for page in pages)})\n'+
   'print(json.dumps(out))\n',{});
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-split.json',JSON.stringify(splitEvidence));
  deferredMark('D4-A3 forced pagination preserves every due date and groups last installment with summaries in both modes',splitEvidence.length===2&&splitEvidence.every(x=>x.pages>=2&&x.rows&&x.lastGroup));
  const variantResults=[];
  for(const [label,kind,value,required,forbidden] of variants){
   const dp=draftUrl(pb,kind),vp=D+'/validation-v15/'+pb.id+'/'+kind;
   let rev=(await get('D4-A3 variant '+label+' current draft',dp,B,200)).body.draft?.revision||0;
   const save=async(d)=>{const x=await put('D4-A3 variant '+label+' save',dp,B,{expected_revision:rev,payload:{data:d}},200);rev=x.body.draft.revision;return x.body.draft;};
   const opts=()=>({expected_revision:rev,author_practitioner_id:pb.employer_id});
   if(label==='planned'){
    await save({...planned,installments:[{...planned.installments[0],amount:199},planned.installments[1]]});
    await post('D4-A3 planned mismatch denied',vp+'/preview',B,opts(),422);
    await save({...planned,installments:[{...planned.installments[0],date:''},planned.installments[1]]});
    await post('D4-A3 planned invalid date denied',vp+'/preview',B,opts(),422);
   }
   const stored=await save(value);
   const proof=(await post('D4-A3 variant '+label+' preview',vp+'/preview',B,opts(),200)).body;
   const r=await fetch(base+'/api/'+proof.pdf_url,{headers:B,signal:AbortSignal.timeout(15000)});
   const bytes=Buffer.from(await r.arrayBuffer());
   const hashOK=r.status===200&&createHash('sha256').update(bytes).digest('hex')===proof.preview_sha256&&proof.draft_sha256===stored.payload_sha256;
   fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-variant-'+label+'.pdf',bytes);
   const native=await oracle(guardPython+
    'from pathlib import Path\nimport fitz\np=json.load(sys.stdin);root=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True);assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))\n'+
    'with fitz.open(root/("j3-d4-a3-variant-"+p["label"]+".pdf")) as doc:\n'+
    ' text=" ".join(" ".join(page.get_text().split()) for page in doc).upper();print(json.dumps({"pages":len(doc),"text":text[:10000]}))\n',{label});
   const matches=required.map(x=>native.text.includes(x)),absent=forbidden.map(x=>!native.text.includes(x));
   deferredMark('D4-A3 variant '+label+' exact native PDF semantics',hashOK&&native.pages>=1&&matches.every(Boolean)&&absent.every(Boolean)&&proof.issuance_authorized===false);
   const yes=(await post('D4-A3 variant '+label+' confirmation',vp+'/confirm',B,{proof_id:proof.proof_id,expected_revision:rev,preview_sha256:proof.preview_sha256,confirm:true},200)).body;
   mark('D4-A3 variant '+label+' no issuance',yes.issuance_authorized===false);
   variantResults.push({label,kind,proofId:proof.proof_id,hashOK,required,matches,forbidden,absent,native});
  }
  const persisted=await oracle(guardPython+
   'import sqlalchemy as sa\np=json.load(sys.stdin)\nwith database.SessionLocal() as db:\n t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection());rows={r["id"]:r for r in db.execute(sa.select(t).where(t.c.id.in_(p))).mappings()};print(json.dumps([rows[i]["confirmed_at"] is not None for i in p]))\n',variantResults.map(x=>x.proofId));
  mark('D4-A3 variant confirmations persisted',persisted.every(Boolean)&&persisted.length===variants.length);
  mark('D4-A3 variants no business mutation',JSON.stringify(before)===JSON.stringify(await snapshot()));
  fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-d4-a3-variants.json',JSON.stringify({variantResults,persisted}));
  assert.equal(deferred.length,0,'unresolved grouped D4-A3 document controls');
  }







  }
 }finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/j3-b1-results.json',JSON.stringify(evidence,null,2))}
}else if(scope==='archive-boundary'){
 try{
  const seed=await oracle(guardPython+`
with database.SessionLocal() as db:
 b=db.query(models.User).filter_by(email='ci-other@example.com').one()
 assert b.employer_id is None and b.role==models.UserRole.DENTISTE and db.query(models.Patient).count()==0
 u=models.User(email='ci-j2-a13-admin@example.com',hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),role=models.UserRole.ADMIN,employer_id=b.id,is_active=True,is_licensed=True,approval_status='approved',nom_complet='CI Synthetic Archive ADMIN',permissions={'patients':True})
 db.add(u);db.commit()
 print(json.dumps({'owner':b.id}))
`,null);
  const B=await register((await login('ci-other@example.com')).access_token);
  const adminHeaders={...bearer((await login('ci-j2-a13-admin@example.com')).access_token),Cookie:B.Cookie};
  const patient=async(h,prenom,tel)=>(await post('create synthetic patient','/api/patients/',h,{nom:'CI-SYNTHETIC',prenom,date_naissance:'2001-04-05',sexe:'M',telephone:tel},200)).body;
  await checkSignedArchiveBoundary(B,adminHeaders,seed.owner,patient);
 }finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-authority-results.json',JSON.stringify(evidence,null,2))}
}else{
try{
 const users=await oracle(guardPython+`
with database.SessionLocal() as db:
 b=db.query(models.User).filter_by(email='ci-other@example.com').one()
 assert b.employer_id is None and db.query(models.Patient).count()==0
 result={}
 for name,role in [('legacy-secretary','SECRETAIRE'),('legacy-dentist','DENTISTE')]:
  email='ci-j2-'+name+'@example.com'
  u=models.User(email=email,hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),role=getattr(models.UserRole,role),employer_id=b.id,is_active=True,is_licensed=True,approval_status='approved',nom_complet='CI Synthetic '+name,permissions={})
  db.add(u);db.flush();result[name]=u.id
 db.commit()
 result['restricted']=db.query(models.User).filter_by(email='ci-pocket-agenda-only@example.com').one().id
print(json.dumps(result))
`,null);
 const ownerAToken=(await login('ci-owner@example.com')).access_token;
 const ownerBToken=(await login('ci-other@example.com')).access_token;
 const A=await register(ownerAToken),B=await register(ownerBToken);
 const sameWorkstation=token=>({...bearer(token),Cookie:B.Cookie});
 const S=sameWorkstation((await login('ci-j2-legacy-secretary@example.com')).access_token);
 const T=sameWorkstation((await login('ci-j2-legacy-dentist@example.com')).access_token);
 const R=sameWorkstation((await login('ci-pocket-agenda-only@example.com')).access_token);
 const patient=async(h,prenom,tel)=>(await post('create synthetic patient','/api/patients/',h,{nom:'CI-SYNTHETIC',prenom,date_naissance:'2001-04-05',sexe:'M',telephone:tel},200)).body;
 const pa=await patient(A,'CabinetA','0600000011'),pb=await patient(B,'CabinetB','0600000012'),pc=await patient(B,'CabinetBSecond','0600000013');
 // Real archives only as fixtures; no lifecycle qualification.
 for(const type of Object.keys(data)) await generate('owner fixture archive '+type,B,pb,type,200,true);
 await generate('foreign fixture archive',A,pa,'devis',200,true);
 const docs=await oracle(guardPython+`
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 out={}
 for name,pid in p.items():
  rows=db.query(models.DocumentArchive).filter_by(patient_id=pid).all()
  out[name]={d.document_type.value.lower():d.id for d in rows}
print(json.dumps(out))
`,{a:pa.id,b:pb.id,c:pc.id});
 mark('five distinct archive types own cabinet, one foreign, second patient empty',Object.keys(docs.b).length===5&&Object.keys(docs.a).length===1&&Object.keys(docs.c).length===0);
 const ownIds=Object.values(docs.b),foreignId=docs.a.devis;
 const download=id=>D+'/'+id+'/download';
 const list=p=>D+'/?patient_id='+p.id+'&page_size=100';
 const ownerList=await get('owner sees own patient archives',list(pb),B,200);
 mark('owner list exactly five',ownerList.body.total===5&&ownerList.body.documents.every(d=>ownIds.includes(d.id)));
 const empty=await get('second same cabinet patient empty',list(pc),B,200);mark('no archive leaks to second patient',empty.body.total===0&&empty.body.documents.length===0);
 await get('anonymous list denied',list(pb),{},401);
 await get('foreign owner list denied',list(pb),A,403);
 await get('foreign owner download denied',download(foreignId),B,403);
 await get('missing archive denied',download(2147483647),B,404);
 for(const type of Object.keys(data)) await generate('foreign patient generation denied '+type,A,pb,type,403);
 const before=await oracle(guardPython+`
with database.SessionLocal() as db:
 print(json.dumps({'archives':db.query(models.DocumentArchive).count(),'signed':sum(bool((d.clinical_data or {}).get('signed')) for d in db.query(models.DocumentArchive).all())}))
`,null);
 const matrix=[
 ['legacy secretary',S,{ordonnance:403,certificat:422,devis:403,honoraires:403,libre:403}],
 ['legacy dentist',T,{ordonnance:200,certificat:200,devis:403,honoraires:403,libre:403}],
 ['agenda only',R,{ordonnance:403,certificat:403,devis:403,honoraires:403,libre:403}]
 ];
 for(const [name,h,expected] of matrix) for(const [type,status] of Object.entries(expected)){
  const outcome=await generate(name+' historical preview '+type,h,pb,type,status);
  if(name==='legacy secretary'&&type==='certificat'){
   const reason='Auteur praticien requis pour générer ce document';
   const direct=await oracle(guardPython+`
from backend.services.certificate_signer_policy import resolve_certificate_signer_name
from backend.services.certificate_payload_policy import normalize_and_validate_certificate_data
from backend import schemas
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 u=db.query(models.User).filter_by(id=p['secretary']).one()
 dentist=db.query(models.User).filter_by(id=p['dentist']).one()
 assert u.role==models.UserRole.SECRETAIRE and dentist.role==models.UserRole.DENTISTE
 payload=normalize_and_validate_certificate_data(schemas.CertificatData(**p['data']))
 try:
  resolve_certificate_signer_name(u)
  denied=False
 except ValueError as e:
  denied=str(e)=='Seul un médecin-dentiste autorisé peut émettre un certificat.'
 print(json.dumps({'payloadValid':bool(payload.content),'secretaryExactRefusal':denied,'dentistAllowed':bool(resolve_certificate_signer_name(dentist))}))
`,{secretary:users['legacy-secretary'],dentist:users['legacy-dentist'],data:data.certificat});
   const detail=outcome.body?.detail;
   const norm=s=>s.normalize('NFKC').trim().replace(/\s+/g,' ');
   const knownReasons=[reason,'Praticien signataire introuvable.','Le nom du praticien signataire est requis.','La nature du certificat doit être choisie explicitement par le praticien.','Nature de certificat absente ou non reconnue.','Le contenu du certificat médical est requis.'];
   const knownReason=typeof detail==='string'?knownReasons.find(s=>norm(detail)===norm(s))??null:null;
   const diag={httpStatus:422,bodyType:outcome.body===null?'null':Array.isArray(outcome.body)?'array':typeof outcome.body,detailType:Array.isArray(detail)?'array':typeof detail,knownReason,detailLength:typeof detail==='string'?detail.length:null,detailSha256:typeof detail==='string'?createHash('sha256').update(detail).digest('hex'):null,validationErrors:Array.isArray(detail)?detail.slice(0,8).map(e=>({type:typeof e?.type==='string'&&/^[a-z_]{1,48}$/.test(e.type)?e.type:'unknown',loc:Array.isArray(e?.loc)?e.loc.filter(v=>['body','query','path','reason','content','type','patient_id','data','days','doc_date','start_date','observations'].includes(v)):[]})):[],...direct};
   observe('certificate HTTP refusal classification and independent signer oracle',422,diag);
   deferredMark('certificate independent signer policy and valid payload',direct.payloadValid&&direct.secretaryExactRefusal&&direct.dentistAllowed);
   deferredMark('certificate HTTP refusal attributed to P3 missing explicit author',knownReason===reason&&diag.detailSha256==='f2e15dcfb6fbde6468fad36b4b5a4017640a0e40feb1d6b21898308dec28ca7e');
  }
 }
 const blockedArchive=await generate('nonclinical certificate archive without author denied',S,pb,'certificat',422,true);
 mark('archive refusal exact missing author',blockedArchive.body?.detail==='Auteur praticien requis pour générer ce document');
 const withAuthor=(label,h,p,author,status)=>post(label,D+'/generate?archive=false&preview=true',h,{patient_id:p.id,type:'certificat',data:data.certificat,is_accounted:false,payment_status:'EN_ATTENTE',author_practitioner_id:author},status);
 await withAuthor('secretary cannot designate foreign author',S,pb,pa.employer_id,403);
 await withAuthor('secretary cannot designate herself as practitioner',S,pb,users['legacy-secretary'],403);
 const delegated=await withAuthor('historical explicit same cabinet practitioner preview',S,pb,pb.employer_id,200);
 mark('delegated preview returned PDF locator only',typeof delegated.body?.pdf_url==='string');
 observe('P3 explicit author preview is historical behavior not clinical validation',200,{policyReview:true});
 const routeProof=await oracle(guardPython+`
from backend.main import app
from backend.routers.document_provenance_p3 import generate_document_with_provenance
routes=[r for r in app.routes if getattr(r,'path',None)=='/api/documents/generate' and 'POST' in (getattr(r,'methods',None) or set())]
print(json.dumps({'unique':len(routes)==1,'canonical':len(routes)==1 and routes[0].endpoint is generate_document_with_provenance}))
`,null);
 mark('actual FastAPI route resolves uniquely to P3 facade',routeProof.unique&&routeProof.canonical);
 const sl=await get('legacy secretary filtered list',list(pb),S,200);
 const tl=await get('legacy dentist filtered list',list(pb),T,200);
 mark('financial and clinical archive metadata excluded from secretary',sl.body.total===1&&sl.body.documents.every(d=>String(d.document_type).toLowerCase()==='certificat'));
 mark('legacy dentist list exact permissions',tl.body.total===2&&tl.body.documents.every(d=>['certificat','ordonnance'].includes(String(d.document_type).toLowerCase())));
 await get('agenda only list denied',list(pb),R,403);
 for(const [kind,id] of Object.entries(docs.b)){
  const expected=['certificat'].includes(kind)?200:403;
  await get('legacy secretary download '+kind,download(id),S,expected);
  await get('agenda-only download '+kind,download(id),R,403);
 }
 await post('restricted trash denied',D+'/'+docs.b.devis+'/trash',R,undefined,403);
 await post('foreign trash denied',D+'/'+foreignId+'/trash',B,undefined,403);
 await put('restricted self escalation denied','/api/team/'+users.restricted,R,{permissions:{patients:true,accounting:true,prescriptions:true,clinical:true}},403);
 await put('foreign team permission change denied','/api/team/'+users.restricted,A,{permissions:{patients:true}},404);
 const pin=String(randomInt(100000,1000000));
 await post('nonowner pin setup denied',W+'/owner-pin',S,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},403);
 await post('owner pin setup and audit',W+'/owner-pin',B,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 const options=await get('owner bridge options',M+'/bridge-options',B,200);
 mark('owner bridge scoped own cabinet',options.body.targets.some(x=>x.id===users.restricted)&&!options.body.targets.some(x=>x.id===pa.employer_id));
 await post('staff bridge escalation denied',M+'/bridge-pairing',S,{target_user_id:pb.employer_id,destination:'agenda'},403);
 await post('cross cabinet pairing denied',M+'/bridge-pairing',B,{target_user_id:pa.employer_id,destination:'agenda'},404);
 const pair=async(target,label)=>{
  const x=await post(label+' bridge',M+'/bridge-pairing',B,{target_user_id:target,destination:'agenda'},200);
  const pub=execFileSync(process.env.DC_PYTHON,['-c','from cryptography.hazmat.primitives.asymmetric import ec\nfrom cryptography.hazmat.primitives import serialization\nprint(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex())'],{encoding:'utf8',timeout:10000}).trim();
  const y=await post(label+' ECDH claim',M+'/claim-token',{}, {token:x.body.token_code,client_public_key_hex:pub},200);assert(y.body.access_token&&y.body.user_id===target);return bearer(y.body.access_token);
 };
 const mobileOwner=await pair(pb.employer_id,'Pocket owner'),mobileRestricted=await pair(users.restricted,'Pocket agenda only'),mobileSecretary=await pair(users['legacy-secretary'],'Pocket legacy secretary');
 await get('Pocket owner capabilities',M+'/capabilities',mobileOwner,200);
 await get('Pocket agenda only capabilities',M+'/capabilities',mobileRestricted,200);
 for(const type of Object.keys(data)){
  await generate('Pocket owner generic audience denied '+type,mobileOwner,pb,type,401);
  await generate('Pocket restricted generic audience denied '+type,mobileRestricted,pb,type,401);
 }
 const decodeQuoteList=async response=>{
  assert.equal(typeof response.body?.payload,'string');
  const summary=await oracle(guardPython+`
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from backend.core.key_material import mobile_pairing_key_hex
p=json.load(sys.stdin)
raw=base64.b64decode(p['payload'],validate=True)
assert len(raw)>28
body=json.loads(AESGCM(bytes.fromhex(mobile_pairing_key_hex())).decrypt(raw[:12],raw[12:],None))
with database.SessionLocal() as db:
 expected=db.query(models.DocumentArchive).filter_by(patient_id=p['patient'],document_type=models.DocumentType.DEVIS,status=models.DocumentStatus.ACTIF).all()
 expected=[d.id for d in expected if not (d.clinical_data or {}).get('signed',False)]
 rows=body['data']
 assert isinstance(rows,list)
 print(json.dumps({'exact':sorted(d['id'] for d in rows)==sorted(expected) and len(rows)==1 and all(str(d['document_type']).lower()=='devis' and d['signed'] is False for d in rows)}))
`,{payload:response.body.payload,patient:pb.id});
  return summary.exact===true;
 };
 const ownerQuotes=await get('Pocket owner dedicated document list',M+'/patients/'+pb.id+'/documents',mobileOwner,200);
 mark('Pocket owner decrypted list matches independent DB oracle',await decodeQuoteList(ownerQuotes));
 await get('Pocket foreign patient document list denied',M+'/patients/'+pa.id+'/documents',mobileOwner,404);
 await get('Pocket agenda only document list denied',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 const mlist=await get('legacy secretary Pocket quote list patients-only denied',M+'/patients/'+pb.id+'/documents',mobileSecretary,403);
 mark('denied list returns no encrypted payload',!mlist.body?.payload);
 await post('legacy secretary Pocket quote sign patients-only denied',M+'/documents/'+docs.b.devis+'/sign',mobileSecretary,{signature_base64:'CI-INVALID'},403);
 await post('Pocket foreign sign denied before signature processing',M+'/documents/'+foreignId+'/sign',mobileOwner,{signature_base64:'CI-INVALID'},403);
 await post('Pocket restricted sign denied before signature processing',M+'/documents/'+docs.b.devis+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},403);
 await post('Pocket owner revoke own device',M+'/revoke-device',mobileOwner,undefined,200);
 await get('revoked device document list refused',M+'/patients/'+pb.id+'/documents',mobileOwner,401);
 await get('revoked device capabilities refused',M+'/capabilities',mobileOwner,401);
 await get('other device remains active',M+'/capabilities',mobileSecretary,200);
 // Authorized setting mutation using actual owner endpoint, then recheck existing sessions.
 const changed=await put('owner changes explicit restricted staff permission','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:true}},200);
 mark('owner update applied without unrequested privileges',changed.body.permissions.patients===true&&changed.body.permissions.accounting===false&&changed.body.permissions.prescriptions===false);
 await get('existing staff token now reads only permitted archive types',list(pb),R,200);
 await generate('staff cannot gain accounting by patients grant',R,pb,'devis',403);
 await get('existing Pocket patients-only grant still denied',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 await post('Pocket patients-only quote sign denied',M+'/documents/'+docs.b.devis+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},403);
 await put('owner adds payments without accounting','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:true,payments:true}},200);
 await get('Pocket patients and payments without accounting denied',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 await post('Pocket patients and payments sign denied',M+'/documents/'+docs.b.devis+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},403);
 await put('owner explicitly grants accounting and patients','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:true,accounting:true}},200);
 const grantedQuotes=await get('existing Pocket device with accounting and patients admitted',M+'/patients/'+pb.id+'/documents',mobileRestricted,200);
 mark('Pocket delegated decrypted list matches independent DB oracle',await decodeQuoteList(grantedQuotes));
 await get('Pocket delegated foreign patient still denied',M+'/patients/'+pa.id+'/documents',mobileRestricted,404);
 await post('Pocket delegated foreign quote sign still denied',M+'/documents/'+foreignId+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},403);
 await post('Pocket delegated quote reaches signature validation only',M+'/documents/'+docs.b.devis+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},422);
 await put('owner removes patients but retains accounting','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:false,accounting:true}},200);
 await get('Pocket accounting without patients denied',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 await post('Pocket accounting without patients sign denied',M+'/documents/'+docs.b.devis+'/sign',mobileRestricted,{signature_base64:'CI-INVALID'},403);
 await put('owner removes patient permission again','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:false}},200);
 await get('existing desktop token sees immediate removal',list(pb),R,403);
 await get('existing Pocket token sees immediate removal',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 const trigger=async install=>oracle(guardPython+`
from sqlalchemy import text
import re
from pathlib import Path
assert os.environ['DATABASE_URL']=='sqlite:///'+str(Path(os.environ['DC_LAB_ROOT'],'fresh-rehearsal.db'))
p=json.load(sys.stdin)
table=models.AuditLog.__table__.name
assert re.fullmatch(r'[a-z_]+',table)
with database.engine.begin() as c:
 if p:
  c.execute(text("CREATE TRIGGER j2_lab_deny_permission_audit BEFORE INSERT ON "+table+" WHEN NEW.action = 'TEAM_PERMISSIONS_UPDATED' BEGIN SELECT RAISE(ABORT, 'J2_LAB_AUDIT_FAILURE'); END"))
 else:
  c.execute(text("DROP TRIGGER j2_lab_deny_permission_audit"))
print(json.dumps({'ok':True}))
`,install);
 mark('LAB audit fault installed',(await trigger(true)).ok===true);
 try{
  const failure=await put('owner permission change fails closed if audit insert fails','/api/team/'+users.restricted,B,{permissions:{agenda:true,patients:true,accounting:true}},500);
  mark('audit commit failure explicit',failure.body?.detail==='TEAM_PERMISSION_AUDIT_COMMIT_FAILED');
  await get('failed grant leaves existing desktop token denied',list(pb),R,403);
  await get('failed grant leaves existing Pocket token denied',M+'/patients/'+pb.id+'/documents',mobileRestricted,403);
 }finally{mark('LAB audit fault removed',(await trigger(false)).ok===true)}
 const result=await oracle(guardPython+`
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 rows=db.query(models.DocumentArchive).all()
 u=db.query(models.User).filter_by(id=p['staff']).one()
 assert u.permissions.get('patients') is False and not u.permissions.get('accounting') and not u.permissions.get('prescriptions')
 actions=db.query(models.AuditLog).filter_by(employer_id=p['tenant']).all()
 pin=sum(a.action=='WORKSTATION_OWNER_PIN_CONFIGURED' and a.user_id==p['tenant'] for a in actions)
 team_rows=sorted([a for a in actions if a.resource_id==str(p['staff']) and a.user_id==p['tenant'] and a.action=='TEAM_PERMISSIONS_UPDATED' and a.resource_type=='User'],key=lambda a:a.id)
 applied=[json.loads(a.details)['applied_permissions'] for a in team_rows]
 team=len(team_rows)
 exact=team==5 and [(g.get('patients'),g.get('accounting'),g.get('payments')) for g in applied]==[(True,False,False),(True,False,True),(True,True,False),(False,True,False),(False,False,False)] and all(g.get('agenda') is True and g.get('prescriptions') is False for g in applied)
 devices=db.query(models.MobilePairedDevice).filter_by(employer_id=p['tenant']).all()
 print(json.dumps({'archives':len(rows),'signed':sum(bool((d.clinical_data or {}).get('signed')) for d in rows),'pinAudit':pin,'teamAudit':team,'teamAuditExact':exact,'activeDevices':sum(d.revoked_at is None for d in devices),'revokedDevices':sum(d.revoked_at is not None for d in devices)}))
`,{staff:users.restricted,tenant:pb.employer_id});
 mark('independent SQLCipher no new archive or signature from preview/denials',before.archives===result.archives&&before.signed===result.signed);
 mark('owner pin exactly one audit and one device revoked',result.pinAudit===1&&result.revokedDevices===1&&result.activeDevices===2);
 mark('atomic owner permission audit exactly five applied grant sets and failed change rolled back',result.teamAudit===5&&result.teamAuditExact===true);
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-db.json',JSON.stringify(result));
 // A6 diagnostic: existing BILAN read entitlement and real actor authority.
 // Fixtures are deliberately created only after the unchanged A5 oracle completed.
 const bilan=await oracle(guardPython+`
import hashlib,uuid,fitz
from pathlib import Path
from backend.core.media_paths import get_media_root
p=json.load(sys.stdin)
root=Path(os.environ['DC_LAB_ROOT']).resolve()
assert os.environ['DATABASE_URL']=='sqlite:///'+str(root/'fresh-rehearsal.db')
media=get_media_root().resolve()
assert media==root/'rehearsal-media'
folder=media/'archives'/'ci-j2-a6'
folder.mkdir(parents=True,exist_ok=False)
with database.SessionLocal() as db:
 owner=db.query(models.User).filter_by(id=p['tenant']).one()
 assert owner.role==models.UserRole.DENTISTE and owner.employer_id is None
 result={}
 for name,grants in [('admin-read',{'bilan_read':True}),('admin-denied',{}),('admin-string',{'bilan_read':'true'}),('secretary-read',{'patients':True,'bilan_read':True})]:
  role=models.UserRole.SECRETAIRE if name=='secretary-read' else models.UserRole.ADMIN
  u=models.User(email='ci-j2-'+name+'@example.com',hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),role=role,employer_id=owner.id,is_active=True,is_licensed=True,approval_status='approved',nom_complet='CI Synthetic '+name,permissions=grants)
  db.add(u);db.flush();result[name]=u.id
 for name,pid in [('own',p['own']),('foreign',p['foreign'])]:
  patient=db.query(models.Patient).filter_by(id=pid).one()
  assert patient.nom=='CI-SYNTHETIC'
  f=folder/(name+'.pdf')
  with fitz.open() as pdf:
   page=pdf.new_page(width=595,height=842)
   page.insert_text((70,70),'CI-SYNTHETIC BILAN '+name)
   pdf.save(str(f))
  raw=f.read_bytes()
  d=models.DocumentArchive(patient_id=pid,uploaded_by_id=patient.employer_id,document_type=models.DocumentType.BILAN,filename=f.name,original_filename=f.name,document_group_id=str(uuid.uuid4()),version_number=1,is_latest_version=True,file_hash=hashlib.sha256(raw).hexdigest(),file_size=len(raw),file_path='static/archives/ci-j2-a6/'+f.name,status=models.DocumentStatus.ACTIF,is_accounted=False,clinical_data={'fixture':'CI-SYNTHETIC'})
  db.add(d);db.flush();result[name]={'id':d.id,'sha':d.file_hash,'size':d.file_size}
 db.commit()
 print(json.dumps(result))
`,{tenant:pb.employer_id,own:pb.id,foreign:pa.id});
 const H={};
 for(const name of ['admin-read','admin-denied','admin-string','secretary-read']){
  H[name]=sameWorkstation((await login('ci-j2-'+name+'@example.com')).access_token);
 }
 const vpath=id=>D+'/bilan/'+id+'/view';
 const ppath=id=>D+'/bilan/'+id+'/page?page=1';
 const own=bilan.own.id, other=bilan.foreign.id;
 const binary=async(label,path,headers,kind)=>{
  const res=await fetch(base+path,{headers,signal:AbortSignal.timeout(15000)});
  const bytes=Buffer.from(await res.arrayBuffer());
  mark(label+' status and content type',res.status===200&&(res.headers.get('content-type')||'').startsWith(kind));
  mark(label+' no-store',String(res.headers.get('cache-control')).includes('no-store'));
  return {bytes,headers:res.headers};
 };
 for(const [label,h] of [['owner',B],['explicit admin',H['admin-read']]]){
  const pdf=await binary(label+' BILAN read',vpath(own),h,'application/pdf');
  mark(label+' exact BILAN bytes',pdf.bytes.length===bilan.own.size&&createHash('sha256').update(pdf.bytes).digest('hex')===bilan.own.sha);
  const png=await binary(label+' BILAN page',ppath(own),h,'image/png');
  mark(label+' valid PNG and page count',png.bytes.subarray(0,8).toString('hex')==='89504e470d0a1a0a'&&png.headers.get('x-bilan-page-count')==='1');
  const patientDocs=await get(label+' patient documents','/api/patients/'+pb.id+'/documents',h,200);
  const row=patientDocs.body.find(d=>String(d.id)===String(own));
  mark(label+' BILAN dedicated URL',row?.type==='BILAN'&&row.url===vpath(own));
  const generic=await get(label+' generic archive list',list(pb),h,200);
  mark(label+' generic list hides BILAN',generic.body.total===5&&!generic.body.documents.some(d=>d.id===own));
  await get(label+' BILAN generic download denied',download(own),h,403);
  await post(label+' BILAN trash denied',D+'/'+own+'/trash',h,undefined,403);
  await post(label+' BILAN restore denied',D+'/'+own+'/restore',h,undefined,403);
  await post(label+' BILAN practitioner sign denied',D+'/'+own+'/sign',h,undefined,403);
  await request(label+' BILAN permanent delete denied',D+'/'+own+'?confirm=true',{method:'DELETE',headers:h,status:403});
  // Historical BILAN cannot enter P3 generation: its request Literal excludes bilan.
  const deniedGeneration=await generate(label+' BILAN generation rejected by request schema',h,pb,'bilan',422);
  const validation=deniedGeneration.body?.detail;
  mark(label+' exact BILAN type validation refusal',Array.isArray(validation)&&validation.length===1&&validation[0]?.type==='literal_error'&&JSON.stringify(validation[0]?.loc)===JSON.stringify(['body','type'])&&validation[0]?.input==='bilan');
  const schemaProof=await oracle(guardPython+`
from pydantic import ValidationError
from backend.routers.document_provenance_p3 import DocumentRequestP3
p=json.load(sys.stdin)
try:
 DocumentRequestP3.model_validate({'type':'bilan','patient_id':p['patient'],'data':{},'is_accounted':False,'payment_status':'EN_ATTENTE'})
except ValidationError as e:
 errors=e.errors()
 print(json.dumps({'exact':len(errors)==1 and errors[0]['type']=='literal_error' and tuple(errors[0]['loc'])==('type',) and errors[0]['input']=='bilan'}))
else:
 print(json.dumps({'exact':False}))
`,{patient:pb.id});
  mark(label+' independent P3 schema excludes historical BILAN',schemaProof.exact===true);
  await get(label+' BILAN foreign read denied',vpath(other),h,403);
  await get(label+' BILAN foreign page denied',ppath(other),h,403);
 }
 for(const [label,h] of [['admin without grant',H['admin-denied']],['admin nonboolean grant',H['admin-string']],['secretary explicit grant',H['secretary-read']],['employee dentist',T],['legacy secretary',S]]){
  await get(label+' BILAN read denied',vpath(own),h,403);
  await get(label+' BILAN page denied',ppath(own),h,403);
  const rows=await get(label+' patient documents','/api/patients/'+pb.id+'/documents',h,200);
  mark(label+' no BILAN metadata',!rows.body.some(d=>String(d.id)===String(own)||d.type==='BILAN'));
 }
 await get('anonymous BILAN view denied',vpath(own),{},401);
 await get('foreign owner BILAN read denied',vpath(own),A,403);
 await get('Pocket BILAN generic audience denied',vpath(own),mobileSecretary,401);
 await post('admin employee cannot sign owner clinical archive',D+'/'+docs.b.certificat+'/sign',H['admin-read'],undefined,403);
 await post('secretary cannot sign owner clinical archive',D+'/'+docs.b.certificat+'/sign',H['secretary-read'],undefined,403);
 await post('employee dentist cannot sign other author archive',D+'/'+docs.b.certificat+'/sign',T,undefined,403);
 await put('admin employee cannot self grant BILAN','/api/team/'+bilan['admin-denied'],H['admin-denied'],{permissions:{bilan_read:true}},403);
 // Characterize existing API, do not treat inability to administer grant as accepted.
 const mutation=await put('owner submits existing explicit BILAN grant','/api/team/'+bilan['admin-read'],B,{permissions:{patients:true,bilan_read:true}},200);
 const stored=await oracle(guardPython+`
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 u=db.query(models.User).filter_by(id=p['actor']).one()
 a=db.query(models.AuditLog).filter_by(user_id=p['owner'],action='TEAM_PERMISSIONS_UPDATED',resource_id=str(u.id)).order_by(models.AuditLog.id.desc()).first()
 print(json.dumps({'present':isinstance(u.permissions,dict) and 'bilan_read' in u.permissions,'grant':u.permissions.get('bilan_read') is True,'auditMatches':bool(a and json.loads(a.details)['applied_permissions']==u.permissions)}))
`,{actor:bilan['admin-read'],owner:pb.employer_id});
 mark('BILAN mutation response matches durable grant state',(mutation.body.permissions?.bilan_read===true)===stored.grant&&stored.auditMatches);
 mark('owner explicit strict BILAN grant persisted and audited',stored.present&&stored.grant&&stored.auditMatches);
 await get('existing ADMIN session re-evaluates stored grant',vpath(own),H['admin-read'],200);
 const omitted=await put('legacy editor omits BILAN grant','/api/team/'+bilan['admin-read'],B,{permissions:{patients:true}},200);
 mark('legacy editor preserves explicit BILAN entitlement',omitted.body.permissions?.bilan_read===true);
 await get('existing ADMIN reads after legacy edit',vpath(own),H['admin-read'],200);
 const invalid=await put('nonboolean BILAN grant rejected','/api/team/'+bilan['admin-read'],B,{permissions:{patients:true,bilan_read:'false'}},422);
 mark('exact strict boolean refusal',invalid.body?.detail==='BILAN_READ_BOOLEAN_REQUIRED');
 await get('invalid grant request leaves valid entitlement intact',vpath(own),H['admin-read'],200);
 await put('foreign owner cannot change BILAN entitlement','/api/team/'+bilan['admin-read'],A,{permissions:{bilan_read:false}},404);
 const otherRole=await put('secretary cannot receive BILAN entitlement','/api/team/'+bilan['secretary-read'],B,{permissions:{patients:true,bilan_read:true}},200);
 mark('non-ADMIN grant not persisted by API',otherRole.body.permissions?.bilan_read!==true);
 await get('secretary remains denied after attempted grant',vpath(own),H['secretary-read'],403);
 const newGrant=await put('owner explicitly grants existing ADMIN without grant','/api/team/'+bilan['admin-denied'],B,{permissions:{bilan_read:true}},200);
 mark('explicit existing ADMIN grant returned',newGrant.body.permissions?.bilan_read===true);
 await get('same ADMIN session reads after explicit grant',vpath(own),H['admin-denied'],200);
 await put('owner revokes newly granted ADMIN','/api/team/'+bilan['admin-denied'],B,{permissions:{bilan_read:false}},200);
 await get('newly granted ADMIN denied after revoke',vpath(own),H['admin-denied'],403);
 observe('BILAN explicit grant owner API roundtrip',stored.grant?200:403,{present:stored.present,grant:stored.grant,requiresCorrection:!stored.grant,auditMatches:stored.auditMatches});
 await put('owner explicitly revokes BILAN','/api/team/'+bilan['admin-read'],B,{permissions:{patients:true,bilan_read:false}},200);
 await get('existing admin session denied after explicit revoke',vpath(own),H['admin-read'],403);
 const a6=await oracle(guardPython+`
from pathlib import Path
import hashlib
from backend.core.media_paths import get_media_root
from backend.services.practitioner_policy import is_assignable_practitioner
from sqlalchemy import text
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 rows=db.query(models.DocumentArchive).all()
 b=[d for d in rows if d.document_type==models.DocumentType.BILAN]
 invariant=len(b)==2 and all(d.status==models.DocumentStatus.ACTIF and d.is_latest_version and d.file_hash==hashlib.sha256((get_media_root()/d.file_path.removeprefix('static/')).read_bytes()).hexdigest() for d in b)
 # The P3 ORM attributes are installed by runtime bootstrap, not bare models.
 # Read actual persisted columns directly; missing columns still fail closed.
 no_sign=db.execute(text("SELECT COUNT(*) FROM document_archives WHERE signed_at IS NOT NULL OR signed_by_practitioner_id IS NOT NULL")).scalar_one()==0 and all(not (d.clinical_data or {}).get('signed') for d in rows)
 # Verify the exact ordered successful owner writes for each existing ADMIN.
 def grant_audits(uid):
  audits=db.query(models.AuditLog).filter_by(user_id=p['tenant'],action='TEAM_PERMISSIONS_UPDATED',resource_id=str(uid)).order_by(models.AuditLog.id).all()
  return [json.loads(a.details)['applied_permissions'].get('bilan_read') for a in audits]
 grant_history=grant_audits(p['admin'])==[True,True,False] and grant_audits(p['new_admin'])==[True,False]
 new_admin=db.query(models.User).filter_by(id=p['new_admin']).one()
 other_role=db.query(models.User).filter_by(id=p['secretary']).one()
 no_extra_grants=new_admin.permissions.get('bilan_read') is False and other_role.permissions.get('bilan_read') is not True
 actor=db.query(models.User).filter_by(id=p['admin']).one()
 root_admin=db.query(models.User).filter_by(email='ci-platform-admin@example.com').one()
 assert root_admin.role==models.UserRole.ADMIN and root_admin.employer_id is None
 print(json.dumps({'archives':len(rows),'bilans':len(b),'immutable':invariant,'unsigned':no_sign,'employeeAdminAssignable':is_assignable_practitioner(actor,p['tenant']),'legacyRootAdminAssignable':is_assignable_practitioner(root_admin,root_admin.id),'revoked':actor.permissions.get('bilan_read') is False,'grantHistory':grant_history,'noExtraGrants':no_extra_grants}))
`,{admin:bilan['admin-read'],new_admin:bilan['admin-denied'],secretary:bilan['secretary-read'],tenant:pb.employer_id});
 mark('BILAN fixture DB and bytes immutable and no clinical signatures',a6.archives===8&&a6.bilans===2&&a6.immutable&&a6.unsigned&&a6.revoked&&a6.grantHistory&&a6.noExtraGrants&&!a6.employeeAdminAssignable);
 mark('reserved platform root ADMIN is not an assignable clinical author',a6.legacyRootAdminAssignable===false);
 observe('legacy field name refers to reserved platform fixture, not a nonreserved legacy cabinet',200,{assignable:a6.legacyRootAdminAssignable,policyReview:true});
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a6-db.json',JSON.stringify({...a6,grantRoundtrip:stored}));
 // A7: preserve prior A6 oracle and qualify actual stale-snapshot refusal.
 const stale=await oracle(guardPython+`
from fastapi import HTTPException
from backend.routers.team import _write_unarchived_member
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 member=db.get(models.User,p['admin'])
 owner=db.get(models.User,p['owner'])
 assert member.permissions.get('bilan_read') is False
 before=db.query(models.AuditLog).filter_by(user_id=owner.id,action='TEAM_PERMISSIONS_UPDATED',resource_id=str(member.id)).count()
 old=dict(member.permissions)
 db.expunge(member)
 member.permissions={**old,'bilan_read':True}
 rejected=False
 try:
  _write_unarchived_member(db,member,{'permissions':member.permissions},action='update',permission_actor=owner)
 except HTTPException as e:
  rejected=e.status_code==409
 current=db.get(models.User,p['admin'])
 after=db.query(models.AuditLog).filter_by(user_id=owner.id,action='TEAM_PERMISSIONS_UPDATED',resource_id=str(current.id)).count()
 print(json.dumps({'staleRejected':rejected,'unchanged':current.permissions==old,'auditUnchanged':before==after}))
`,{admin:bilan['admin-read'],owner:pb.employer_id});
 mark('stale ADMIN grant snapshot cannot restore revoked right',stale.staleRejected&&stale.unchanged&&stale.auditUnchanged);
 const P='/api/admin/station-print-config';
 const cfg=await get('owner print settings baseline',P,B,200);
 const otherCfg=await get('other cabinet own print settings baseline',P,A,200);
 mark('both cabinet settings default disabled and no-store',cfg.body?.mode==='disabled'&&cfg.body?.revision===0&&cfg.body?.printingAvailable===false&&cfg.body?.configurationEnableSupported===false&&cfg.cache?.includes('no-store')&&otherCfg.body?.mode==='disabled'&&otherCfg.body?.revision===0);
 const body={mode:'disabled',expectedRevision:0,ownerPin:pin,stationIds:[],printerIds:[]};
 await get('anonymous print settings denied',P,{},401);
 await get('secretary print settings denied',P,S,403);
 await get('employee dentist print settings denied',P,T,403);
 await get('employee ADMIN print settings denied',P,H['admin-read'],403);
 await get('Pocket generic print settings denied',P,mobileSecretary,401);
 await put('secretary cannot change print settings',P,S,body,403);
 await put('employee ADMIN cannot change print settings',P,H['admin-read'],body,403);
 await put('owner cannot enable printing',P,B,{...body,mode:'both'},422);
 await put('owner cannot add printer selector',P,B,{...body,printerIds:['ci-synthetic-printer']},422);
 await put('owner cannot inject tenant selector',P,B,{...body,tenantId:pb.employer_id},422);
 const cross=await put('cross origin mutation rejected',P,{...B,Origin:'https://invalid.example','Sec-Fetch-Site':'cross-site'},body,403);
 mark('exact cross origin rejection',cross.body?.detail==='CROSS_SITE_FORBIDDEN');
 const wrongPin=pin==='000000'?'111111':'000000';
 const wrong=await put('incorrect owner PIN denied',P,B,{...body,ownerPin:wrongPin},403);
 mark('exact wrong PIN refusal',wrong.body?.detail==='Invalid owner PIN');
 const applied=await put('owner disables printing with correct PIN',P,B,body,200);
 mark('disable only revision one no-store',applied.body?.mode==='disabled'&&applied.body?.revision===1&&applied.body?.printingAvailable===false&&applied.body?.configurationEnableSupported===false&&applied.cache?.includes('no-store'));
 const conflict=await put('stale print settings revision denied',P,B,body,409);
 mark('exact stale revision refusal',conflict.body?.detail==='STALE_REVISION');
 const second=await put('owner disables at current revision',P,B,{...body,expectedRevision:1},200);
 mark('disable revision two',second.body?.revision===2&&second.body?.mode==='disabled');
 const finalCfg=await get('owner reads persisted disable policy',P,B,200);
 const isolatedCfg=await get('other cabinet configuration unchanged',P,A,200);
 mark('owner revision two and other cabinet unchanged',finalCfg.body?.revision===2&&finalCfg.body?.mode==='disabled'&&isolatedCfg.body?.revision===0&&isolatedCfg.body?.mode==='disabled');
 const settingProof=await oracle(guardPython+`
from sqlalchemy import text
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 rows=db.execute(text("SELECT tenant_id,mode,revision,updated_by_user_id FROM station_print_configurations")).all()
 audits=db.execute(text("SELECT tenant_id,revision,actor_user_id,mode FROM station_print_config_audit ORDER BY revision")).all()
 stations=db.execute(text("SELECT COUNT(*) FROM station_print_config_stations")).scalar_one()
 printers=db.execute(text("SELECT COUNT(*) FROM station_print_config_printers")).scalar_one()
 claims=db.execute(text("SELECT COUNT(*) FROM station_print_held_claims")).scalar_one()
 print(json.dumps({'configExact':[tuple(x) for x in rows]==[(p['owner'],'disabled',2,p['owner'])],'auditExact':[tuple(x) for x in audits]==[(p['owner'],1,p['owner'],'disabled'),(p['owner'],2,p['owner'],'disabled')],'noStations':stations==0,'noPrinters':printers==0,'noClaims':claims==0}))
`,{owner:pb.employer_id});
 mark('SQLCipher exact settings revision audit and no printer or claim',Object.values(settingProof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a7-db.json',JSON.stringify({stale,settings:settingProof}));

 // A8a: real Cabinet and Station HTTP authority. No print driver or clinical activation.
 const CC=P+'/clinical-check', BJ=P+'/blocked-jobs';
 const fakeSession='00000000-0000-4000-8000-000000000001';
 const clinical={sessionId:fakeSession,documentId:docs.b.devis,archiveSha256:createHash('sha256').update('CI-SYNTHETIC-NOT-AN-ARCHIVE').digest('hex'),ownerPin:pin};
 const unavailable=x=>x.cache?.includes('no-store')&&JSON.stringify(x.body)===JSON.stringify({status:'printing_unavailable',printingAvailable:false,claimCreated:false,archiveVerified:false});
 const review=x=>x.cache?.includes('no-store')&&x.body?.status==='review_only'&&x.body?.printingAvailable===false&&x.body?.retrySupported===false&&x.body?.total===0&&Array.isArray(x.body?.jobs)&&x.body.jobs.length===0&&Object.keys(x.body).sort().join(',')==='jobs,printingAvailable,retrySupported,status,total';
 await post('hub owner clinical preflight denied',CC,B,clinical,403);
 await get('hub owner blocked jobs denied',BJ,B,403);
 const cabinet=await post('owner chooses Cabinet mode',W+'/mode',B,{mode:'cabinet',ownerPin:pin},200);
 mark('real Cabinet workstation mode',cabinet.body?.defaultExperience==='cabinet'&&cabinet.body?.stationLocked===false);
 await post('anonymous clinical preflight denied',CC,{},clinical,401);
 await get('anonymous blocked jobs denied',BJ,{},401);
 for(const [name,headers,status] of [['secretary',S,403],['employee dentist',T,403],['delegated ADMIN',H['admin-read'],403],['Pocket secretary',mobileSecretary,401],['revoked Pocket owner',mobileOwner,401],['owner without workstation',bearer(ownerBToken),423],['owner with foreign workstation',{...bearer(ownerBToken),Cookie:A.Cookie},423]]){
  await post(name+' clinical preflight denied',CC,headers,clinical,status);
  await get(name+' blocked jobs denied',BJ,headers,status);
 }
 await post('clinical wrong PIN denied',CC,B,{...clinical,ownerPin:wrongPin},403);
 await post('clinical cross-origin denied',CC,{...B,Origin:'https://invalid.example','Sec-Fetch-Site':'cross-site'},clinical,403);
 await post('clinical client-controlled authority rejected',CC,B,{...clinical,archiveVerified:true},422);
 const absent=await post('clinical missing session yields opaque no-print response',CC,B,clinical,200);
 mark('missing session opaque and fail closed',unavailable(absent));
 const foreignDoc=await post('clinical foreign archive selector opaque',CC,B,{...clinical,documentId:foreignId},200);
 mark('foreign archive response indistinguishable',unavailable(foreignDoc)&&JSON.stringify(foreignDoc.body)===JSON.stringify(absent.body));
 const emptyJobs=await get('Cabinet owner blocked jobs review-only',BJ,B,200);
 mark('Cabinet review-only empty and minimized',review(emptyJobs));
 await post('other cabinet owner configures synthetic PIN',W+'/owner-pin',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin},200);
 await post('other cabinet owner selects Cabinet mode',W+'/mode',A,{mode:'cabinet',ownerPin:pin},200);
 mark('other Cabinet own review only',review(await get('other cabinet own blocked jobs',BJ,A,200)));
 const enrolled=await post('second real workstation enrollment',W+'/enroll',bearer(ownerBToken),{accountPassword:process.env.DC_SYNTH_PASSWORD},200);
 const stationCookie=enrolled.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));
 assert(stationCookie&&enrolled.body?.workstationId&&enrolled.body.workstationId!==cabinet.body.workstationId);
 const station={...bearer(ownerBToken),Cookie:stationCookie.split(';')[0]};
 const locked=await post('second workstation selects Station mode',W+'/mode',station,{mode:'station',ownerPin:pin},200);
 mark('Station locked on real separate workstation',locked.body?.stationLocked===true&&locked.body?.stationEscapeAuthorized===false);
 await post('locked Station clinical preflight denied',CC,station,clinical,423);
 await get('locked Station blocked jobs denied',BJ,station,423);
 await get('locked Station generic document denied',D+'/?patient_id='+pb.id,station,423);
 const pending=await post('real Station patient session pending',W+'/patient-session',station,undefined,201);
 assert(typeof pending.body?.sessionId==='string'&&pending.body.sessionId.length===36);
 const stationPath=W+'/patient-session/'+pending.body.sessionId;
 await get('unidentified Station document list refused',stationPath+'/documents',station,409);
 await get('unidentified Station PDF refused',stationPath+'/documents/care-sheet/'+docs.b.devis,station,409);
 const pendingCheck=await post('Cabinet preflight on pending Station session unavailable',CC,B,{...clinical,sessionId:pending.body.sessionId},200);
 mark('pending session opaque no-print response',unavailable(pendingCheck));
 await post('purge own pending Station session',stationPath+'/purge',station,undefined,204);
 await post('Cabinet owner revokes second workstation',W+'/'+enrolled.body.workstationId+'/revoke',B,{ownerPin:pin},200);
 await post('revoked Station clinical preflight denied',CC,station,clinical,423);
 await get('revoked Station blocked jobs denied',BJ,station,423);
 await get('revoked Station document list denied',stationPath+'/documents',station,423);
 mark('Cabinet remains available after Station revocation',review(await get('Cabinet owner blocked jobs still review-only',BJ,B,200)));
 const a8proof=await oracle(guardPython+`
from sqlalchemy import text
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 row=db.get(models.WorkstationMode,p['station'])
 session=db.get(models.WorkstationPatientSession,p['session'])
 rows=db.execute(text("SELECT tenant_id,mode,revision,updated_by_user_id FROM station_print_configurations")).all()
 audits=db.execute(text("SELECT tenant_id,revision,actor_user_id,mode FROM station_print_config_audit ORDER BY revision")).all()
 counts={name:db.execute(text("SELECT COUNT(*) FROM "+name)).scalar_one() for name in ['station_print_config_stations','station_print_config_printers','station_print_held_claims','station_print_uncertain_reviews','station_print_device_evidence']}
 print(json.dumps({'stationRevoked':row is not None and row.revoked_at is not None and row.employer_id==p['owner'],'sessionPurged':session is not None and session.purged_at is not None and session.patient_id is None and session.patient_access_id is None,'configUnchanged':[tuple(x) for x in rows]==[(p['owner'],'disabled',2,p['owner'])],'auditUnchanged':[tuple(x) for x in audits]==[(p['owner'],1,p['owner'],'disabled'),(p['owner'],2,p['owner'],'disabled')],'noPrintRecords':all(v==0 for v in counts.values())}))
`,{owner:pb.employer_id,station:enrolled.body.workstationId,session:pending.body.sessionId});
 mark('A8a durable revocation purge and no printing mutation',Object.values(a8proof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a8a-db.json',JSON.stringify(a8proof));

 // A8b1: synthetic blocked-job review registry, through real durable LAB services.
 // No physical printer, no claim through an HTTP route, no authorization to dispatch.
 const blockedFixtures=await oracle(guardPython+`
from hashlib import sha256
from backend.services.station_print_held_claims_lab import reserve_held_claim,mark_uncertain
from backend.services.station_print_attestation_recovery_v15 import record_uncertain_investigation
from sqlalchemy import text
p=json.load(sys.stdin)
engine=database.engine
def digest(s): return sha256(s.encode()).hexdigest()
def fixture(tenant,idx,uncertain):
 claim=reserve_held_claim(engine,tenant_id=tenant,session_id='CI-FIXTURE-SESSION-'+str(idx),document_kind='care_sheet',document_id='CI-FIXTURE-DOC-'+str(idx),document_sha256=digest('CI-FIXTURE-PDF-'+str(idx)),printer_id='CI-FIXTURE-NO-HARDWARE')
 if uncertain:
  claim=mark_uncertain(engine,tenant_id=tenant,delivery_key=claim.delivery_key,expected_revision=1)
 return claim
for i in range(26):
 c=fixture(p['b'],i,True)
 if i==25:
  record_uncertain_investigation(engine,tenant_id=p['b'],actor_user_id=p['b'],actor_employer_id=None,delivery_key=c.delivery_key,finding='investigating',evidence_sha256=digest('CI-FIXTURE-EVIDENCE'))
fixture(p['b'],26,False)
fixture(p['a'],0,True)
with engine.connect() as conn:
 def expected(tenant):
  return [{'reference':r[0][:12],'investigations':r[1]} for r in conn.execute(text("SELECT c.delivery_key,(SELECT count(*) FROM station_print_uncertain_reviews r WHERE r.tenant_id=c.tenant_id AND r.delivery_key=c.delivery_key) FROM station_print_held_claims c WHERE c.tenant_id=:t AND c.state='uncertain' ORDER BY c.updated_at DESC,c.delivery_key ASC LIMIT 25"),{'t':tenant}).all()]
 def snapshot():
  tables=['station_print_held_claims','station_print_claim_events','station_print_uncertain_reviews','station_print_device_evidence','station_print_configurations','station_print_config_audit','station_print_config_stations','station_print_config_printers']
  return {t:digest(json.dumps([list(x) for x in conn.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str)) for t in tables}
 print(json.dumps({'a':expected(p['a']),'b':expected(p['b']),'snapshot':snapshot()}))
`,{a:pa.employer_id,b:pb.employer_id});
 const populated=(response,expected,total)=>response.cache?.includes('no-store')&&response.body?.status==='review_only'&&response.body?.printingAvailable===false&&response.body?.retrySupported===false&&response.body?.total===total&&Object.keys(response.body).sort().join(',')==='jobs,printingAvailable,retrySupported,status,total'&&Array.isArray(response.body.jobs)&&response.body.jobs.length===expected.length&&response.body.jobs.every((j,i)=>Object.keys(j).sort().join(',')==='investigations,reference,status,updatedAt'&&j.reference===expected[i].reference&&/^[a-f0-9]{12}$/.test(j.reference)&&j.investigations===expected[i].investigations&&j.status==='uncertain'&&Number.isFinite(Date.parse(j.updatedAt)));
 const listB=await get('populated Cabinet B blocked jobs',BJ,B,200);
 mark('bounded 25 of 26 uncertain jobs with exact independent DB ordering and fields',blockedFixtures.b.length===25&&blockedFixtures.b.some(j=>j.investigations===1)&&populated(listB,blockedFixtures.b,26));
 const listA=await get('populated Cabinet A blocked jobs',BJ,A,200);
 mark('foreign tenant sees only its own uncertain claim',blockedFixtures.a.length===1&&populated(listA,blockedFixtures.a,1)&&!blockedFixtures.b.some(j=>j.reference===blockedFixtures.a[0].reference));
 const injected=await get('untrusted query tenant and limit cannot change scope',BJ+'?tenantId='+pa.employer_id+'&limit=100',B,200);
 mark('query selectors cannot expand or cross tenant scope',populated(injected,blockedFixtures.b,26));
 for(const [name,headers,status] of [['anonymous',{},401],['secretary',S,403],['delegated ADMIN',H['admin-read'],403],['Pocket secretary',mobileSecretary,401],['revoked station',station,423]])await get(name+' populated registry denied',BJ,headers,status);
 mark('review reads stable after forbidden requests',populated(await get('Cabinet B review repeated',BJ,B,200),blockedFixtures.b,26));
 const blockedProof=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
p=json.load(sys.stdin)
with database.engine.connect() as conn:
 current={t:sha256(json.dumps([list(x) for x in conn.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in p}
 counts={t:conn.execute(text('SELECT count(*) FROM '+t)).scalar_one() for t in p}
 print(json.dumps({'unchanged':current==p,'claimsExact':counts['station_print_held_claims']==28,'eventsExact':counts['station_print_claim_events']==55,'reviewExact':counts['station_print_uncertain_reviews']==1,'noDeviceOrPrinter':counts['station_print_device_evidence']==0 and counts['station_print_config_printers']==0 and counts['station_print_config_stations']==0,'disabledConfigExact':counts['station_print_configurations']==1 and counts['station_print_config_audit']==2}))
`,blockedFixtures.snapshot);
 mark('populated registry reads leave exact claims events reviews and config unchanged',Object.values(blockedProof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a8b1-db.json',JSON.stringify(blockedProof));

 // A8b2a: real local Companion identity and presence-receipt authorization.
 // Appointment is a synthetic waiting-state fixture, never a manufactured presence audit.
 const CP='/api/patient-companion';
 const pairCompanion=async(h,p)=>{
  const inv=await post('owner issues local Companion invitation',CP+'/admin/patients/'+p.id+'/local-invitation',h,{relationship_type:'SELF',expires_in_minutes:15},201);
  assert(inv.body?.manual_code&&inv.cache?.includes('no-store'));
  const pair=await post('local Companion pairs using genuine single-use invitation',CP+'/pair',{}, {manual_code:inv.body.manual_code},201);
  mark('local encrypted Companion with no remote enrollment',Boolean(pair.body?.access_token&&pair.body?.context?.access_id&&pair.body.storage_policy==='local_encrypted_device'&&pair.body.remote_transport?.status==='not_enrolled'&&pair.cache?.includes('no-store')));
  return {headers:bearer(pair.body.access_token),accessId:pair.body.context.access_id};
 };
 const cb=await pairCompanion(B,pb), otherDevice=await pairCompanion(B,pb), secondPatient=await pairCompanion(B,pc), foreignPatient=await pairCompanion(A,pa);
 mark('distinct real access contexts',[cb,otherDevice,secondPatient,foreignPatient].map(x=>x.accessId).every((x,i,a)=>x.length===36&&a.indexOf(x)===i));
 const appointmentIds=await oracle(guardPython+`
from datetime import datetime
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 out={}
 for key in ['b','c','a']:
  patient=db.get(models.Patient,p[key])
  assert patient.nom=='CI-SYNTHETIC'
  ap=models.Appointment(patient_id=patient.id,employer_id=patient.employer_id,praticien_id=patient.employer_id,datetime_start=datetime.now().replace(hour=9,minute=0,second=0,microsecond=0),duration_minutes=30,motif='CI-SYNTHETIC',status=models.AppointmentStatus.EN_SALLE_ATTENTE)
  db.add(ap);db.flush();out[key]=ap.id
 db.commit()
 print(json.dumps(out))
`,{a:pa.id,b:pb.id,c:pc.id});
 const en2=await post('new isolated workstation enrollment',W+'/enroll',bearer(ownerBToken),{accountPassword:process.env.DC_SYNTH_PASSWORD},200);
 const cookie2=en2.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(cookie2&&en2.body.workstationId!==enrolled.body.workstationId);
 const st2={...bearer(ownerBToken),Cookie:cookie2.split(';')[0]};
 await post('new Station mode',W+'/mode',st2,{mode:'station',ownerPin:pin},200);
 const newSession=async()=>{const q=await post('create real local Station QR',W+'/patient-session',st2,undefined,201);const raw=new URL(q.body.handoffUrl).searchParams.get('stationSession');assert(raw&&raw.length>=32);return {id:q.body.sessionId,token:raw}};
 const ss=await newSession();
 const claim2=(label,s,c,status)=>post(label,W+'/patient-session/claim',c.headers,{token:s.token,accessId:c.accessId},status);
 await claim2('foreign paired Companion cannot identify Station',ss,foreignPatient,404);
 await claim2('correct Companion identifies Station',ss,cb,200);
 await claim2('QR replay denied',ss,cb,409);
 const stp=W+'/patient-session/'+ss.id, cpp=CP+'/station-session/'+ss.id;
 const qaccess=(path,c)=>path+'?accessId='+encodeURIComponent(c.accessId);
 const cpList=(label,c,status)=>get(label,qaccess(cpp+'/documents',c),c.headers,status);
 const empty2=x=>x.cache?.includes('no-store')&&Array.isArray(x.body?.documents)&&x.body.documents.length===0;
 const identified=await get('Station identified status',stp,st2,200);
 mark('paired Station session is genuine',identified.body?.status==='identified'&&identified.body?.companionPaired===true&&identified.body?.sessionId===ss.id);
 mark('waiting status alone cannot expose receipt or non-care archives on Station',empty2(await get('Station documents before trusted staff proof',stp+'/documents',st2,200)));
 mark('waiting status alone cannot expose receipt on personal Companion',empty2(await cpList('Companion document list before proof',cb,200)));
 await cpList('different patient same cabinet denied',secondPatient,404);
 await cpList('different device same patient denied',otherDevice,404);
 await cpList('foreign paired patient denied',foreignPatient,404);
 await get('anonymous personal document list denied',qaccess(cpp+'/documents',cb),{},401);
 await get('desktop JWT is not patient audience',qaccess(cpp+'/documents',cb),B,401);
 await get('different access selector denied',qaccess(cpp+'/documents',otherDevice),cb.headers,404);
 const ownReceipt=cpp+'/documents/presence-receipt/'+appointmentIds.b;
 await get('unproven presence receipt refused',qaccess(ownReceipt,cb),cb.headers,409);
 await get('non-care own archive refused',qaccess(cpp+'/documents/care-sheet/'+docs.b.devis,cb),cb.headers,409);
 await get('foreign care archive refused',qaccess(cpp+'/documents/care-sheet/'+foreignId,cb),cb.headers,404);
 const confirmPath='/api/appointments/'+appointmentIds.b+'/presence-confirmation';
 await post('foreign Cabinet cannot confirm presence',confirmPath,A,undefined,404);
 await post('Station cannot confirm staff presence',confirmPath,st2,undefined,423);
 const staffProof=await post('real Cabinet staff presence confirmation',confirmPath,B,undefined,200);
 const repeatProof=await post('staff confirmation is idempotent',confirmPath,B,undefined,200);
 mark('one authoritative staff proof',staffProof.body?.status==='CONFIRMED'&&Number.isInteger(staffProof.body?.proofId)&&staffProof.body.proofId===repeatProof.body?.proofId);
 const onlyReceipt=x=>x.cache?.includes('no-store')&&JSON.stringify(x.body)===JSON.stringify({documents:[{documentId:appointmentIds.b,kind:'presence_receipt'}]});
 mark('Station gets minimal own receipt metadata only',onlyReceipt(await get('Station documents after proof',stp+'/documents',st2,200)));
 mark('authorized Companion sees exact own receipt',onlyReceipt(await cpList('personal Companion documents after proof',cb,200)));
 await get('shared Station receipt PDF always denied',stp+'/documents/presence-receipt/'+appointmentIds.b,st2,423);
 await get('shared Station care-sheet PDF always denied',stp+'/documents/care-sheet/'+docs.b.devis,st2,423);
 for(const id of [appointmentIds.a,appointmentIds.c])await get('other patient receipt refused',qaccess(cpp+'/documents/presence-receipt/'+id,cb),cb.headers,404);
 await get('same patient other device receipt refused',qaccess(ownReceipt,otherDevice),otherDevice.headers,404);
 const pdf=await fetch(base+qaccess(ownReceipt,cb),{headers:cb.headers,signal:AbortSignal.timeout(15000)});
 const pdfBytes=Buffer.from(await pdf.arrayBuffer());
 const code=pdf.headers.get('X-Digital-Crown-Verification');
 mark('authorized personal receipt actual PDF, safe response headers',pdf.status===200&&pdfBytes.subarray(0,4).toString()==='%PDF'&&pdfBytes.length>1000&&pdf.headers.get('content-type')?.includes('application/pdf')&&pdf.headers.get('cache-control')?.includes('no-store')&&pdf.headers.get('cache-control')?.includes('private')&&pdf.headers.get('x-content-type-options')==='nosniff'&&/^[A-F0-9]{24}$/.test(code??''));
 const independent=await oracle(guardPython+`
from backend.services.station_presence_receipt import reliable_presence_proof,verify_presence_receipt_code
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 ap=db.get(models.Appointment,p['appointment'])
 proof=reliable_presence_proof(db,employer_id=p['owner'],patient_id=p['patient'],appointment=ap)
 events=db.query(models.AuditLog).filter_by(employer_id=p['owner'],resource_type='Appointment',resource_id=str(ap.id),action='APPOINTMENT_PRESENCE_CONFIRMED_STAFF').all()
 downloads=db.query(models.AuditLog).filter_by(employer_id=p['owner'],resource_type='Appointment',resource_id=str(ap.id),action='STATION_PRESENCE_RECEIPT_WITHDRAWN_PHONE').all()
 print(json.dumps({'staffProof':proof is not None and proof.source=='staff' and proof.audit_id==p['proof'],'oneConfirmation':len(events)==1 and events[0].user_id==p['owner'],'onePhoneDownload':len(downloads)==1 and downloads[0].user_id is None and downloads[0].details=='Authenticated Patient Companion;proof='+str(p['proof']),'verificationValid':proof is not None and verify_presence_receipt_code(p['code'],employer_id=p['owner'],patient_id=p['patient'],appointment_id=ap.id,appointment_start=ap.datetime_start,proof=proof)}))
`,{owner:pb.employer_id,patient:pb.id,appointment:appointmentIds.b,proof:staffProof.body.proofId,code});
 mark('persisted trusted presence and exactly one legitimate receipt audit',Object.values(independent).every(v=>v===true));
 await post('other device cannot purge claimed session',qaccess(cpp+'/purge',otherDevice),otherDevice.headers,undefined,404);
 await post('exact claiming Companion purges session',qaccess(cpp+'/purge',cb),cb.headers,undefined,204);
 await cpList('purged Companion session denied',cb,404);
 await get('purged Station list denied',stp+'/documents',st2,404);
 const ss2=await newSession();
 await claim2('Companion claims fresh session before access revocation',ss2,cb,200);
 await post('foreign owner cannot revoke Companion access',CP+'/admin/accesses/'+cb.accessId+'/revoke',A,undefined,404);
 await post('owner revokes real paired Companion access',CP+'/admin/accesses/'+cb.accessId+'/revoke',B,undefined,200);
 await get('revoked Companion access cannot read session',qaccess(CP+'/station-session/'+ss2.id+'/documents',cb),cb.headers,401);
 await post('Cabinet owner revokes third workstation',W+'/'+en2.body.workstationId+'/revoke',B,{ownerPin:pin},200);
 await get('revoked Station cannot read identified session',W+'/patient-session/'+ss2.id+'/documents',st2,423);
 const companionProof=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.models_patient_companion import PatientCompanionAccess
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 session=db.get(models.WorkstationPatientSession,p['session'])
 access=db.query(PatientCompanionAccess).filter_by(public_id=p['access']).one()
 station=db.get(models.WorkstationMode,p['station'])
 events=db.query(models.AuditLog).filter_by(employer_id=p['owner'],action='STATION_DOCUMENT_SESSION_PURGED_PHONE',resource_id=p['session']).all()
 current={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in p['printSnapshot']}
 print(json.dumps({'purged':session.purged_at is not None and session.patient_id is None and session.patient_access_id is None,'onePurgeAudit':len(events)==1,'accessRevoked':access.revoked_at is not None and access.employer_id==p['owner'],'stationRevoked':station.revoked_at is not None,'printRegistryUnchanged':current==p['printSnapshot']}))
`,{owner:pb.employer_id,session:ss.id,access:cb.accessId,station:en2.body.workstationId,printSnapshot:blockedFixtures.snapshot});
 mark('Companion purge revocation durable and print tables unchanged',Object.values(companionProof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a8b2a-db.json',JSON.stringify({presence:independent,companion:companionProof}));

 // A8b2b: consumer authority with explicit synthetic producer-state fixture.
 // This is NOT insurer rendering, NGAP validation, or a production finalization.
 // Never substitute this fixture for the real insurance finalization route.
 const sheetFixture=await oracle(guardPython+`
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from reportlab.pdfgen import canvas
from backend.services.archive_service import ArchiveService
from backend.services.insurance_submission import INSURANCE_ARCHIVE_KIND
from backend.services.station_care_sheet import care_sheet_state
from backend.services.ngap_reference import DENTAL_NGAP_PRIMARY_PENDING
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 patient=db.get(models.Patient,p['patient'])
 assert patient.nom=='CI-SYNTHETIC' and patient.employer_id==p['owner']
 buf=BytesIO()
 pdf=canvas.Canvas(buf,invariant=1,pageCompression=0)
 pdf.drawString(50,700,'CI SYNTHETIC AUTHORITY FIXTURE - NOT A VALID CARE SHEET')
 pdf.showPage();pdf.save()
 contents=buf.getvalue();digest=sha256(contents).hexdigest()
 # Deliberately no legal template, NGAP mapping, insurance claim or clinical signature.
 # Model the post-render storage boundary, but do not mint provenance at creation.
 metadata={'kind':INSURANCE_ARCHIVE_KIND,'draft':{'status':'VALIDATED','fixture_only':True},'validated_by_practitioner_id':p['owner'],'validated_at':datetime.utcnow().isoformat(),'render_evidence':{'renderer':'PDF_OVERLAY_V1','rendered_pdf_sha256':digest},'ci_fixture_only':True}
 doc,_=ArchiveService(db).archive_document(patient_id=patient.id,file_content=contents,filename='CI_AUTHORITY_FIXTURE_NOT_CLINICAL.pdf',doc_type=models.DocumentType.AUTRE,uploaded_by_id=p['owner'],clinical_data=metadata,is_accounted=False)
 state=care_sheet_state(db,doc,employer_id=p['owner'])
 print(json.dumps({'id':doc.id,'sha':digest,'size':len(contents),'metadataInsufficient':not state.finalized and not state.withdrawal_authorized,'ngapDefaultLocked':not DENTAL_NGAP_PRIMARY_PENDING.is_locked_for_automatic_mapping()}))
`,{patient:pb.id,owner:pb.employer_id});
 mark('synthetic metadata without trusted event cannot finalize; NGAP default fail closed',sheetFixture.metadataInsufficient&&sheetFixture.ngapDefaultLocked);
 const en3=await post('new separate workstation for care-sheet fixture',W+'/enroll',bearer(ownerBToken),{accountPassword:process.env.DC_SYNTH_PASSWORD},200);
 const cookie3=en3.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(cookie3&&en3.body.workstationId!==en2.body.workstationId);
 const st3={...bearer(ownerBToken),Cookie:cookie3.split(';')[0]};
 await post('separate care-sheet Station mode',W+'/mode',st3,{mode:'station',ownerPin:pin},200);
 const session3=await post('real care-sheet Station QR',W+'/patient-session',st3,undefined,201);
 const s3={id:session3.body.sessionId,token:new URL(session3.body.handoffUrl).searchParams.get('stationSession')};
 await claim2('previously paired active same patient Companion claims new Station',s3,otherDevice,200);
 const st3path=W+'/patient-session/'+s3.id, cp3path=CP+'/station-session/'+s3.id;
 const sheetPath=cp3path+'/documents/care-sheet/'+sheetFixture.id;
 const authorize=W+'/documents/care-sheet/'+sheetFixture.id+'/authorize-withdrawal';
 const checkSheet={sessionId:s3.id,documentId:sheetFixture.id,archiveSha256:sheetFixture.sha,ownerPin:pin};
 const fixtureList=(x,eligible)=>x.cache?.includes('no-store')&&Array.isArray(x.body?.documents)&&x.body.documents.length===(eligible?2:1)&&x.body.documents.some(d=>d.kind==='presence_receipt'&&d.documentId===appointmentIds.b)&&x.body.documents.some(d=>d.kind==='care_sheet'&&d.documentId===sheetFixture.id)===eligible&&x.body.documents.every(d=>Object.keys(d).sort().join(',')==='documentId,kind');
 const clist=()=>get('care-sheet Companion list',qaccess(cp3path+'/documents',otherDevice),otherDevice.headers,200);
 const internalGate=async(expected)=>oracle(guardPython+`
from backend.services.station_print_cabinet_clinical_gate_v15 import clinically_recheck_cabinet_print
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 gate=clinically_recheck_cabinet_print(db,authenticated_user=db.get(models.User,p['owner']),authenticated_workstation=db.get(models.WorkstationMode,p['cabinet']),session_id=p['session'],document_id=p['doc'],expected_sha256=p['sha'])
 print(json.dumps({'exact':not gate.allowed and gate.reason==p['reason'] and gate.archive_verified==p['verified']}))
`,{owner:pb.employer_id,cabinet:cabinet.body.workstationId,session:s3.id,doc:sheetFixture.id,sha:sheetFixture.sha,reason:expected,verified:expected==='TRUSTED_PRINTER_CERTIFICATION_REQUIRED'});
 mark('metadata-only care sheet excluded on Companion',fixtureList(await clist(),false));
 await get('metadata-only care sheet PDF denied',qaccess(sheetPath,otherDevice),otherDevice.headers,409);
 await post('owner cannot authorize metadata-only care sheet',authorize,B,undefined,409);
 mark('internal clinical gate rejects metadata without finalization audit',(await internalGate('CARE_SHEET_NOT_FINALIZED')).exact);
 mark('HTTP preflight opaque before trusted fixture event',unavailable(await post('preflight before finalization',CC,B,checkSheet,200)));
 // Synthetic producer boundary ONLY: call the existing trusted event service
 // on the guarded fresh encrypted LAB. No fabricated clinical/NGAP approval.
 const producerFixture=await oracle(guardPython+`
from backend.services.station_care_sheet import record_trusted_finalization,care_sheet_state
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.get(models.DocumentArchive,p['doc'])
 assert doc.clinical_data.get('ci_fixture_only') is True and doc.patient_id==p['patient']
 record_trusted_finalization(db,doc,employer_id=p['owner'],practitioner_id=p['owner'],expected_patient_id=p['patient'])
 state=care_sheet_state(db,doc,employer_id=p['owner'])
 print(json.dumps({'finalizedFixture':state.finalized,'notAuthorized':not state.withdrawal_authorized}))
`,{doc:sheetFixture.id,patient:pb.id,owner:pb.employer_id});
 mark('trusted fixture event alone does not authorize withdrawal',producerFixture.finalizedFixture&&producerFixture.notAuthorized);
 mark('internal gate rejects missing withdrawal event',(await internalGate('WITHDRAWAL_NOT_AUTHORIZED')).exact);
 mark('finalized fixture still excluded without explicit withdrawal',fixtureList(await clist(),false));
 await get('finalized but not authorized fixture PDF denied',qaccess(sheetPath,otherDevice),otherDevice.headers,409);
 await post('foreign Cabinet cannot authorize care sheet',authorize,A,undefined,404);
 await post('Station cannot authorize care sheet',authorize,st3,undefined,423);
 const authorized=await post('real Cabinet owner explicitly authorizes synthetic fixture',authorize,B,undefined,200);
 const repeat=await post('withdrawal authorization replay idempotent',authorize,B,undefined,200);
 mark('authorization creates exactly one event',authorized.body?.created===true&&repeat.body?.created===false&&authorized.body?.status==='AUTHORIZED'&&repeat.body?.status==='AUTHORIZED');
 mark('authorized fixture and presence only on personal Companion',fixtureList(await clist(),true));
 mark('Station exposes metadata only after explicit authorization',fixtureList(await get('Station eligible metadata',st3path+'/documents',st3,200),true));
 await get('shared Station cannot download authorized care sheet',st3path+'/documents/care-sheet/'+sheetFixture.id,st3,423);
 await get('other patient cannot download authorized care sheet',qaccess(sheetPath,secondPatient),secondPatient.headers,404);
 await get('foreign patient cannot download authorized care sheet',qaccess(sheetPath,foreignPatient),foreignPatient.headers,404);
 await get('revoked prior patient device cannot download authorized care sheet',qaccess(sheetPath,cb),cb.headers,401);
 mark('internal clinical gate verifies exact fixture bytes yet denies printing',(await internalGate('TRUSTED_PRINTER_CERTIFICATION_REQUIRED')).exact);
 mark('HTTP preflight remains opaque despite verified fixture',unavailable(await post('preflight after authorization',CC,B,checkSheet,200)));
 mark('HTTP wrong hash remains indistinguishable',unavailable(await post('preflight wrong digest',CC,B,{...checkSheet,archiveSha256:clinical.archiveSha256},200)));
 mark('HTTP wrong tenant remains indistinguishable',unavailable(await post('foreign Cabinet preflight',CC,A,checkSheet,200)));
 const sheetPdf=await fetch(base+qaccess(sheetPath,otherDevice),{headers:otherDevice.headers,signal:AbortSignal.timeout(15000)});
 const sheetBytes=Buffer.from(await sheetPdf.arrayBuffer());
 mark('authorized Companion receives exact fixture bytes only',sheetPdf.status===200&&sheetBytes.length===sheetFixture.size&&createHash('sha256').update(sheetBytes).digest('hex')===sheetFixture.sha&&sheetPdf.headers.get('content-type')?.includes('application/pdf')&&sheetPdf.headers.get('cache-control')?.includes('no-store')&&sheetPdf.headers.get('cache-control')?.includes('private')&&sheetPdf.headers.get('x-content-type-options')==='nosniff');
 // Corruption is confined to this one synthetic fixture, restored in finally.
 const changeFixture=async(corrupt)=>oracle(guardPython+`
from hashlib import sha256
from backend.core.media_paths import get_media_root
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.get(models.DocumentArchive,p['doc'])
 assert doc.clinical_data.get('ci_fixture_only') is True and doc.file_path.startswith('static/archives/')
 root=(get_media_root()/'archives').resolve()
 target=(get_media_root()/doc.file_path.removeprefix('static/')).resolve()
 assert target.is_relative_to(root) and target.is_file()
 data=target.read_bytes()
 flipped=data[:-1]+bytes([data[-1]^1])
 assert (sha256(data).hexdigest()==doc.file_hash)==p['corrupt']
 target.write_bytes(flipped)
 print(json.dumps({'changed':sha256(flipped).hexdigest()!=doc.file_hash if p['corrupt'] else sha256(flipped).hexdigest()==doc.file_hash}))
`,{doc:sheetFixture.id,corrupt});
 mark('same-size fixture corruption staged', (await changeFixture(true)).changed);
 try{
  const refused=await get('corrupted fixture download refused',qaccess(sheetPath,otherDevice),otherDevice.headers,409);
  mark('exact untrusted file refusal',refused.body?.detail==='STATION_CARE_SHEET_FILE_UNTRUSTED');
  mark('A10a corrupt archive internal preflight fails closed without verified flag',(await internalGate('ARCHIVE_FILE_UNTRUSTED')).exact);
  mark('A10a corrupt PDF Cabinet preflight returns same opaque denial',unavailable(await post('corrupted PDF clinical-check',CC,B,checkSheet,200)));
  mark('A10a corrupt PDF wrong tenant remains indistinguishable',unavailable(await post('foreign corrupted PDF clinical-check',CC,A,checkSheet,200)));
  mark('A10a corrupt PDF wrong selector remains indistinguishable',unavailable(await post('corrupted PDF wrong hash clinical-check',CC,B,{...checkSheet,archiveSha256:clinical.archiveSha256},200)));

 }finally{mark('fixture exact original bytes restored',(await changeFixture(false)).changed)}
 // A10a: missing-file path in isolated synthetic archive only; always restore.
 const moveFixture=async(missing)=>oracle(guardPython+`
from backend.core.media_paths import get_media_root
from hashlib import sha256
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.get(models.DocumentArchive,p['doc'])
 assert doc.clinical_data.get('ci_fixture_only') is True and doc.file_path.startswith('static/archives/')
 root=(get_media_root()/'archives').resolve()
 target=get_media_root()/doc.file_path.removeprefix('static/')
 parked=target.with_name(target.name+'.ci-a10a-missing')
 assert target.resolve().is_relative_to(root) and parked.resolve().is_relative_to(root)
 assert not target.is_symlink() and not parked.is_symlink()
 if p['missing']:
  assert target.is_file() and not parked.exists() and sha256(target.read_bytes()).hexdigest()==doc.file_hash
  target.rename(parked)
  ok=not target.exists() and parked.is_file()
 else:
  assert not target.exists() and parked.is_file() and sha256(parked.read_bytes()).hexdigest()==doc.file_hash
  parked.rename(target)
  ok=not parked.exists() and sha256(target.read_bytes()).hexdigest()==doc.file_hash
 print(json.dumps({'exact':ok}))
`,{doc:sheetFixture.id,missing});
 mark('A10a missing file staged in isolated synthetic fixture',(await moveFixture(true)).exact);
 try{
  const refusedMissing=await get('A10a missing file Companion download refused',qaccess(sheetPath,otherDevice),otherDevice.headers,409);
  mark('A10a missing file exact Companion refusal',refusedMissing.body?.detail==='STATION_CARE_SHEET_FILE_UNTRUSTED');
  mark('A10a missing file internal gate denies',(await internalGate('ARCHIVE_FILE_UNTRUSTED')).exact);
  mark('A10a missing file HTTP preflight returns opaque denial',unavailable(await post('missing PDF clinical-check',CC,B,checkSheet,200)));
 }finally{mark('A10a original file restored exactly',(await moveFixture(false)).exact)}
 mark('A10a restored fixture again verifies internally without print permission',(await internalGate('TRUSTED_PRINTER_CERTIFICATION_REQUIRED')).exact);
 mark('A10a restored fixture preflight remains opaque',unavailable(await post('restored PDF clinical-check',CC,B,checkSheet,200)));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a10a-boundary.json',JSON.stringify({corruptDenied:true,missingDenied:true,restoredExact:true,opaqueResponse:true,physicalPrintingQualified:false}));

 await post('claiming Companion purges care-sheet session',qaccess(cp3path+'/purge',otherDevice),otherDevice.headers,undefined,204);
 await get('care-sheet retrieval after purge refused',qaccess(sheetPath,otherDevice),otherDevice.headers,404);
 await post('revoke care-sheet Station',W+'/'+en3.body.workstationId+'/revoke',B,{ownerPin:pin},200);
 const sheetProof=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.services.station_care_sheet import FINALIZED_ACTION,AUTHORIZE_ACTION,WITHDRAW_ACTION,care_sheet_state,verified_care_sheet_bytes
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.get(models.DocumentArchive,p['doc'])
 state=care_sheet_state(db,doc,employer_id=p['owner'])
 events={action:db.query(models.AuditLog).filter_by(employer_id=p['owner'],resource_type='DocumentArchive',resource_id=str(doc.id),action=action).all() for action in [FINALIZED_ACTION,AUTHORIZE_ACTION,WITHDRAW_ACTION]}
 session=db.get(models.WorkstationPatientSession,p['session'])
 current={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in p['printSnapshot']}
 print(json.dumps({'fixtureOnly':doc.clinical_data.get('ci_fixture_only') is True,'archiveExact':state.finalized and state.withdrawal_authorized and sha256(verified_care_sheet_bytes(doc)).hexdigest()==p['sha'],'oneEach':all(len(x)==1 for x in events.values()),'actorsExact':all(len(events[a])==1 and events[a][0].user_id==p['owner'] for a in [FINALIZED_ACTION,AUTHORIZE_ACTION]) and len(events[WITHDRAW_ACTION])==1 and events[WITHDRAW_ACTION][0].user_id is None,'purged':session.purged_at is not None and session.patient_id is None and session.patient_access_id is None,'printRegistryUnchanged':current==p['printSnapshot']}))
`,{owner:pb.employer_id,doc:sheetFixture.id,session:s3.id,sha:sheetFixture.sha,printSnapshot:blockedFixtures.snapshot});
 mark('synthetic fixture exact bytes and three audit transitions, no print mutation',Object.values(sheetProof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a8b2b-db.json',JSON.stringify({...sheetProof,producerRouteQualified:false,ngapDefaultLocked:sheetFixture.ngapDefaultLocked}));

 // A9/A12: neither platform nor unverified historical root ADMIN is a clinical practitioner.
 const roleProof=await oracle(guardPython+`
from backend.routers.auth import is_superadmin_user,has_permission
from backend.services.practitioner_policy import is_assignable_practitioner,is_reserved_platform_identity,resolve_document_author
from backend.services.certificate_signer_policy import is_authorized_certificate_signer
from fastapi import HTTPException
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 platform=db.query(models.User).filter_by(email='ci-platform-admin@example.com').one()
 root=db.get(models.User,p['owner'])
 employee=db.get(models.User,p['employee'])
 legacy=models.User(email='ci-j2-legacy-root-admin@example.com',hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),role=models.UserRole.ADMIN,employer_id=None,is_active=True,is_licensed=True,approval_status='approved',nom_complet='CI Synthetic Legacy Root',permissions={})
 db.add(legacy);db.commit();db.refresh(legacy)
 def denied(user,requested,code):
  try:
   resolve_document_author(db,user,requested)
   return False
  except HTTPException as e:
   return e.status_code==code
 print(json.dumps({'platformId':platform.id,'platformIdentity':is_superadmin_user(platform) and is_reserved_platform_identity(platform),'platformNonclinicalPermissionPreserved':has_permission(platform,'patients'),'platformAuthorDenied':not is_assignable_practitioner(platform,platform.id) and denied(platform,None,422) and denied(platform,platform.id,403),'platformCertificateDenied':not is_authorized_certificate_signer(platform),'employeeAdminDenied':not is_assignable_practitioner(employee,p['owner']) and not is_authorized_certificate_signer(employee),'ownerPreserved':is_assignable_practitioner(root,root.id) and is_authorized_certificate_signer(root) and resolve_document_author(db,root,None).id==root.id,'legacyRootNonclinicalPreserved':not is_reserved_platform_identity(legacy) and has_permission(legacy,'patients'),'legacyRootClinicalDenied':not is_assignable_practitioner(legacy,legacy.id) and not is_authorized_certificate_signer(legacy) and denied(legacy,None,422) and denied(legacy,legacy.id,403),'legacyCannotActInOtherCabinet':not is_assignable_practitioner(legacy,root.id),'legacyId':legacy.id}))
`,{owner:pb.employer_id,employee:bilan['admin-read']});
 mark('platform and unverified historical root ADMIN denied clinical attribution; administrative rights retained',Object.entries(roleProof).filter(([k])=>!k.endsWith('Id')).every(([,v])=>v===true));
 // Use genuine platform desktop login, never mint or mock credentials.
 const platformToken=(await login('ci-platform-admin@example.com')).access_token;
 const platformHeaders=await register(platformToken);
 const pp=await patient(platformHeaders,'PlatformBoundary','0600000091');
 mark('isolated synthetic platform patient for negative testing',pp.employer_id===roleProof.platformId);
 await generate('platform clinical preview without author refused',platformHeaders,pp,'certificat',422);
 await generate('platform clinical archive without author refused',platformHeaders,pp,'ordonnance',422,true);
 const explicitPlatform={patient_id:pp.id,type:'certificat',data:data.certificat,author_practitioner_id:roleProof.platformId,is_accounted:false,payment_status:'EN_ATTENTE'};
 await post('platform explicit self attribution refused',D+'/generate?archive=false&preview=true',platformHeaders,explicitPlatform,403);
 await post('platform cannot borrow author from another cabinet',D+'/generate?archive=false&preview=true',platformHeaders,{...explicitPlatform,author_practitioner_id:pb.employer_id},403);
 await get('platform cannot download other cabinet archive',download(docs.b.devis),platformHeaders,403);
 await generate('nonreserved owner clinical preview remains available',B,pb,'certificat',200);
 // Create a synthetic legacy P3 provenance fixture, never execute a signature.
 const oldPlatformArchive=await oracle(guardPython+`
from io import BytesIO
from reportlab.pdfgen import canvas
from backend.services.archive_service import ArchiveService
from sqlalchemy import text
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 patient=db.get(models.Patient,p['patient'])
 assert patient.nom=='CI-SYNTHETIC' and patient.employer_id==p['platform']
 assert db.query(models.DocumentArchive).filter_by(patient_id=patient.id).count()==0
 buf=BytesIO();c=canvas.Canvas(buf,invariant=1);c.drawString(20,700,'CI SYNTHETIC P3 NEGATIVE FIXTURE - NOT A CERTIFICATE');c.showPage();c.save()
 doc,_=ArchiveService(db).archive_document(patient_id=patient.id,file_content=buf.getvalue(),filename='CI_PLATFORM_UNSIGNED_FIXTURE.pdf',doc_type=models.DocumentType.CERTIFICAT,uploaded_by_id=p['platform'],is_accounted=False)
 db.execute(text('UPDATE document_archives SET author_practitioner_id=:u WHERE id=:d'),{'u':p['platform'],'d':doc.id})
 db.commit()
 print(json.dumps({'id':doc.id,'sha':doc.file_hash}))
`,{patient:pp.id,platform:roleProof.platformId});
 const refusedSign=await post('platform cannot sign own historic provenance fixture',D+'/'+oldPlatformArchive.id+'/sign',platformHeaders,undefined,403);
 mark('exact clinical signer refusal',refusedSign.body?.detail==='Seul un praticien actif et approuvé peut signer');
 const adminProof=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.core.media_paths import get_media_root
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 doc=db.get(models.DocumentArchive,p['doc'])
 row=db.execute(text('SELECT author_practitioner_id,signed_by_practitioner_id,signed_at FROM document_archives WHERE id=:d'),{'d':doc.id}).one()
 signed=db.execute(text('SELECT count(*) FROM document_archives WHERE signed_at IS NOT NULL OR signed_by_practitioner_id IS NOT NULL')).scalar_one()
 logs=db.query(models.AuditLog).filter_by(action='DOCUMENT_SIGNED',resource_id=str(doc.id)).count()
 current={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in p['printSnapshot']}
 print(json.dumps({'oneFixtureOnly':db.query(models.DocumentArchive).filter_by(patient_id=p['patient']).count()==1,'unchangedProvenance':tuple(row)==(p['platform'],None,None),'unchangedBytes':sha256((get_media_root()/doc.file_path.removeprefix('static/')).read_bytes()).hexdigest()==p['sha'],'noSignature':signed==0 and logs==0,'printRegistryUnchanged':current==p['printSnapshot']}))
`,{patient:pp.id,platform:roleProof.platformId,doc:oldPlatformArchive.id,sha:oldPlatformArchive.sha,printSnapshot:blockedFixtures.snapshot});
 mark('negative platform operations leave fixture unsigned and byte-exact',Object.values(adminProof).every(v=>v===true));
 const {platformId,legacyId,...safeRoles}=roleProof;
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a9-db.json',JSON.stringify({roles:safeRoles,invariants:adminProof,legacyClinicalCredentialsVerified:false,producerRouteQualified:false}));

 // A10b: clinical insurance validation/finalization authorization is independent
 // of accounting privileges and client-claimed practitioner identity.
 // No actual insurer template or NGAP mapping is provisioned in this LAB.
 const INS=D+'/insurance-submissions';
 const invalidDraft=(p,actor)=>({patient_id:p.id,organization:'CNSS',honoraires_document_id:2147483647,lines:[{source:{honoraires_document_id:2147483647,honoraires_line_index:0},service_date:'2026-01-01',label:'CI-SYNTHETIC NEGATIVE REQUEST',amount_mad:1,mapping_status:'NOT_EVALUATED'}],status:'INCOMPLETE',template:{template_version:'CI-INVALID-NOT-AN-INSURER-TEMPLATE'},validated_by_practitioner_id:actor});
 const insBefore=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.core.media_paths import get_media_root
from backend.services.ngap_reference import DENTAL_NGAP_PRIMARY_PENDING
from backend.routers.auth import has_permission
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 platform=db.get(models.User,p['platform'])
 employee=db.get(models.User,p['employee'])
 # Both accounts have accounting permission, which alone must not validate.
 assert has_permission(platform,'accounting') and has_permission(employee,'accounting')
 tables=['document_archives','actes','station_print_held_claims','station_print_claim_events','station_print_uncertain_reviews','station_print_device_evidence','station_print_configurations','station_print_config_audit','station_print_config_stations','station_print_config_printers']
 fingerprints={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in tables}
 finalizations=db.query(models.AuditLog).filter_by(action='STATION_CARE_SHEET_TRUSTED_FINALIZATION_V1').count()
 source_root=get_media_root()/'insurance_sources'
 print(json.dumps({'fingerprints':fingerprints,'finalizations':finalizations,'ngapPending':not DENTAL_NGAP_PRIMARY_PENDING.is_locked_for_automatic_mapping(),'sourceStoreUnprovisioned':not source_root.exists() or not any(source_root.rglob('source.pdf'))}))
`,{platform:roleProof.platformId,employee:bilan['admin-read']});
 mark('A10b LAB lacks trusted insurer binaries and default NGAP is pending',insBefore.ngapPending&&insBefore.sourceStoreUnprovisioned);
 for(const action of ['validate','finalize']){
  const plat=await post('A10b platform accounting cannot '+action,INS+'/'+action,platformHeaders,invalidDraft(pp,roleProof.platformId),403);
  mark('A10b platform clinical guard '+action,plat.body?.detail==='INSURANCE_PRACTITIONER_REQUIRED');
  const employee=await post('A10b employee ADMIN accounting cannot '+action,INS+'/'+action,H['admin-read'],invalidDraft(pb,bilan['admin-read']),403);
  mark('A10b employee clinical guard '+action,employee.body?.detail==='INSURANCE_PRACTITIONER_REQUIRED');
  await post('A10b anonymous '+action+' denied',INS+'/'+action,{},invalidDraft(pb,pb.employer_id),401);
  await post('A10b foreign owner '+action+' denied',INS+'/'+action,A,invalidDraft(pb,pa.employer_id),403);
  await post('A10b Pocket audience '+action+' denied',INS+'/'+action,mobileSecretary,invalidDraft(pb,pb.employer_id),401);
 }
 const ownerValidate=await post('A10b real owner still requires authoritative Honoraires',INS+'/validate',B,invalidDraft(pb,pb.employer_id),422);
 mark('A10b owner reaches canonical source check not role bypass',ownerValidate.body?.detail==='Honoraires source document not found');
 const ownerFinalize=await post('A10b owner invalid template rejected',INS+'/finalize',B,invalidDraft(pb,pb.employer_id),422);
 mark('A10b owner cannot bypass template lock',ownerFinalize.body?.detail==='Insurance template version does not match organization profile');
 await post('A10b owner cannot finalize under another practitioner identity',INS+'/finalize',B,invalidDraft(pb,pa.employer_id),403);
 // Direct real validation service must independently deny actors; no mock.
 const insuranceProof=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.core.media_paths import get_media_root
from backend.schemas.insurance_submission import InsuranceSubmissionDraft
from backend.services.insurance_validation import validate_insurance_draft_by_practitioner
from backend.services.ngap_reference import DENTAL_NGAP_PRIMARY_PENDING
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 def refused(actor,draft,expected):
  try:
   validate_insurance_draft_by_practitioner(db,draft=InsuranceSubmissionDraft.model_validate(draft),practitioner_id=actor,source_store_root=get_media_root()/'insurance_sources')
   return False
  except ValueError as exc:
   return str(exc)==expected
 results={'platformDenied':refused(p['platform'],p['platformDraft'],'INSURANCE_PRACTITIONER_REQUIRED'),'employeeAdminDenied':refused(p['employee'],p['ownerDraft'],'INSURANCE_PRACTITIONER_REQUIRED'),'foreignPractitionerDenied':refused(p['foreign'],p['ownerDraft'],'INSURANCE_PRACTITIONER_REQUIRED'),'ownerRequiresCanonicalSource':refused(p['owner'],p['ownerDraft'],'Honoraires source document not found')}
 current={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in p['before']['fingerprints']}
 results.update({'archiveActeAndPrintTablesUnchanged':current==p['before']['fingerprints'],'noNewFinalization':db.query(models.AuditLog).filter_by(action='STATION_CARE_SHEET_TRUSTED_FINALIZATION_V1').count()==p['before']['finalizations'],'ngapStillPending':not DENTAL_NGAP_PRIMARY_PENDING.is_locked_for_automatic_mapping()})
 print(json.dumps(results))
`,{platform:roleProof.platformId,employee:bilan['admin-read'],foreign:pa.employer_id,owner:pb.employer_id,platformDraft:invalidDraft(pp,roleProof.platformId),ownerDraft:invalidDraft(pb,pb.employer_id),before:insBefore});
 mark('A10b independent service denies clinical escalation and preserves archives and audits',Object.values(insuranceProof).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a10b-db.json',JSON.stringify({...insuranceProof,producerRouteQualified:false,legacyClinicalCredentialsVerified:false}));

 // A12: historical root ADMIN authenticates normally but cannot act as a practitioner.
 const legacyToken=(await login('ci-j2-legacy-root-admin@example.com')).access_token;
 const legacyHeaders=await register(legacyToken);
 const legacyPatient=await patient(legacyHeaders,'LegacyAdminBoundary','0600000092');
 mark('A12 historical ADMIN retains patient administration in own cabinet',legacyPatient.employer_id===roleProof.legacyId);
 const legacyBefore=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 u=db.get(models.User,p['legacy'])
 assert u.role==models.UserRole.ADMIN and u.employer_id is None and u.is_active and u.approval_status=='approved'
 tables=['document_archives','actes','station_print_held_claims','station_print_claim_events']
 fingerprints={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in tables}
 print(json.dumps({'fingerprints':fingerprints,'role':u.role.value,'active':u.is_active,'approval':u.approval_status,'permissions':u.permissions,'tenant':u.employer_id,'audit':db.query(models.AuditLog).filter_by(action='DOCUMENT_SIGNED').count()}))
`,{legacy:roleProof.legacyId});
 const legacyPreview=await generate('A12 historical ADMIN certificate preview without practitioner denied',legacyHeaders,legacyPatient,'certificat',422);
 mark('A12 historical ADMIN exact missing practitioner refusal',legacyPreview.body?.detail==='Auteur praticien requis pour générer ce document');
 await generate('A12 historical ADMIN prescription archive without practitioner denied',legacyHeaders,legacyPatient,'ordonnance',422,true);
 await withAuthor('A12 historical ADMIN cannot assign self as clinical author',legacyHeaders,legacyPatient,roleProof.legacyId,403);
 await withAuthor('A12 historical ADMIN cannot borrow foreign clinical author',legacyHeaders,legacyPatient,pb.employer_id,403);
 for(const action of ['validate','finalize']){
  const refusal=await post('A12 historical ADMIN insurance '+action+' denied',INS+'/'+action,legacyHeaders,invalidDraft(legacyPatient,roleProof.legacyId),403);
  mark('A12 historical ADMIN exact insurance clinical refusal '+action,refusal.body?.detail==='INSURANCE_PRACTITIONER_REQUIRED');
 }
 const legacyAfter=await oracle(guardPython+`
from hashlib import sha256
from sqlalchemy import text
from backend.services.practitioner_policy import is_assignable_practitioner
from backend.services.certificate_signer_policy import is_authorized_certificate_signer
from backend.routers.auth import has_permission
p=json.load(sys.stdin)
with database.SessionLocal() as db:
 u=db.get(models.User,p['legacy'])
 before=p['before']
 now={t:sha256(json.dumps([list(x) for x in db.execute(text('SELECT * FROM '+t+' ORDER BY rowid')).all()],default=str).encode()).hexdigest() for t in before['fingerprints']}
 print(json.dumps({'accountUnchanged':u is not None and u.role.value==before['role'] and u.is_active==before['active'] and u.approval_status==before['approval'] and u.permissions==before['permissions'] and u.employer_id==before['tenant'],'administrativeAccessPreserved':has_permission(u,'patients'),'clinicalEligibilityDenied':not is_assignable_practitioner(u,u.id) and not is_authorized_certificate_signer(u),'noArchiveActePrintMutation':now==before['fingerprints'],'noSignature':db.query(models.AuditLog).filter_by(action='DOCUMENT_SIGNED').count()==before['audit']}))
`,{legacy:roleProof.legacyId,before:legacyBefore});
 mark('A12 independent DB oracle preserves account, rights, archives, acts and print state',Object.values(legacyAfter).every(v=>v===true));
 fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-a12-db.json',JSON.stringify({...legacyAfter,legacyClinicalCredentialsVerified:false,producerRouteQualified:false}));
 await checkSignedArchiveBoundary(B,H['admin-read'],pb.employer_id,patient);
 assert.equal(deferred.length,0,'unresolved deferred authority proofs');
}finally{fs.writeFileSync(process.env.DC_EVIDENCE+'/j2-authority-results.json',JSON.stringify(evidence,null,2))}

}
