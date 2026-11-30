// Real Windows Companion browser, TLS-pinned loopback, no credential artifacts.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import https from 'node:https';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {randomInt,createHash} from 'node:crypto';
import {setTimeout as sleep} from 'node:timers/promises';
assert(process.platform==='win32'&&process.env.GITHUB_ACTIONS==='true'&&process.env.ENVIRONMENT==='e2e_install_rehearsal');
const lab=process.env.DC_LAB_ROOT, evidence=process.env.DC_EVIDENCE, api='http://127.0.0.1:8008', origin='https://digitalcrown.local:8005';
const req=createRequire(path.join(process.env.DC_BROWSER_TOOLS,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const rows=[];let stage='startup',browser,context;
const mark=(label,ok=true,extra={})=>{rows.push({label,pass:!!ok,...extra});fs.writeFileSync(path.join(evidence,'companion-browser.json'),JSON.stringify(rows,null,2));assert(ok,label)};
const call=async(label,p,status,method='GET',headers={},body)=>{
 const r=await fetch(api+p,{method,headers:{...headers,...(body===undefined?{}:{'Content-Type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(20000)});
 mark(label,r.status===status,{status:r.status,expected:status});
 return {body:await r.json().catch(()=>null),cookies:r.headers.getSetCookie()};
};
// Independent wire oracle for the same actual browser GET; no PDF bytes in evidence.
const wireReceipts=[];
const byteFacts=b=>({length:b.length,pdfMagic:b.subarray(0,5).equals(Buffer.from('%PDF-')),gzip:b.length>=2&&b[0]===31&&b[1]===139,sha256:createHash('sha256').update(b).digest('hex')});
const proxy=https.createServer({key:fs.readFileSync(path.join(lab,'tls.key')),cert:fs.readFileSync(path.join(lab,'tls.crt'))},(incoming,out)=>{
 if(incoming.headers.host!=='digitalcrown.local:8005'||!incoming.url?.startsWith('/')||incoming.url.startsWith('//')){out.writeHead(400).end();return}
 const p=new URL(incoming.url,origin).pathname;const backend=p.startsWith('/api/')||p==='/health'||p.startsWith('/media/');
 if(!backend){
   const root=path.resolve('frontend/dist-rehearsal');
   let target;try{target=path.resolve(root,'.'+decodeURIComponent(p));}catch{out.writeHead(400).end();return}
   if(target!==root&&!target.startsWith(root+path.sep)){out.writeHead(400).end();return}
   if(!fs.existsSync(target)||!fs.statSync(target).isFile()){if(path.extname(p)){out.writeHead(404).end();return}target=path.join(root,'index.html')}
   const types={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css','.json':'application/json','.png':'image/png','.svg':'image/svg+xml','.woff2':'font/woff2','.webmanifest':'application/manifest+json','.ico':'image/x-icon','.jpg':'image/jpeg','.webp':'image/webp'};
   out.writeHead(200,{'Content-Type':types[path.extname(target).toLowerCase()]||'application/octet-stream','Cache-Control':'no-store'});
   fs.createReadStream(target).on('error',()=>out.destroy()).pipe(out);return;
 }
 const upstream=http.request({hostname:'127.0.0.1',port:8008,path:incoming.url,method:incoming.method,headers:{...incoming.headers,'x-forwarded-proto':'https','x-forwarded-host':'digitalcrown.local:8005'}},res=>{
   if(incoming.method==='GET'&&/^\/api\/patient-companion\/station-session\/[^/]+\/documents\/(?:presence-receipt|care-sheet)\/\d+$/.test(p)&&res.statusCode===200){
     let chunks=[],size=0,overflow=false;
     res.on('data',chunk=>{size+=chunk.length;if(size>2*1024*1024){overflow=true;chunks=[]}else if(!overflow)chunks.push(Buffer.from(chunk))});
     res.on('end',()=>{wireReceipts.push({pathname:p,overflow,facts:overflow?null:byteFacts(Buffer.concat(chunks)),encodingPresent:!!res.headers['content-encoding']});chunks=[]});
   }
   out.writeHead(res.statusCode,res.headers);res.pipe(out)
 });
 upstream.on('error',()=>{if(!out.headersSent)out.writeHead(502);out.end()});incoming.on('aborted',()=>upstream.destroy());incoming.pipe(upstream);
});
try{
 stage='fixtures';
 const login=await fetch(api+'/api/auth/login',{method:'POST',body:new URLSearchParams({username:'ci-owner@example.com',password:process.env.DC_SYNTH_PASSWORD})});
 mark('real owner login',login.status===200);const h={Authorization:'Bearer '+(await login.json()).access_token};
 const a=await call('first workstation registration','/api/workstation/state',200,'GET',h);
 const cookie=a.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(cookie);
 const A={...h,Cookie:cookie.split(';')[0]};
 const staff=await call('separate explicit owner enrollment','/api/workstation/enroll',200,'POST',h,{accountPassword:process.env.DC_SYNTH_PASSWORD});
 const sc=staff.cookies.find(c=>c.startsWith('dc_workstation=')&&/httponly/i.test(c));assert(sc&&sc!==cookie&&staff.body.workstationId!==a.body.workstationId);
 const B={...h,Cookie:sc.split(';')[0]};
 const p=await call('synthetic patient','/api/patients/',200,'POST',A,{nom:'CI-SYNTHETIC',prenom:'Companion',date_naissance:'2001-04-05',sexe:'M',telephone:'0600000002'});
 const patient=p.body;assert(Number.isInteger(patient.id));
 const fixture=execFileSync(process.env.DC_PYTHON,['-B','-c',`import os,sys,json
dll=os.add_dll_directory(os.environ['DC_NATIVE_MINGW_BIN'])
from datetime import datetime
from backend import database,models
assert database.engine.dialect.driver=='pysqlcipher' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
pid=json.load(sys.stdin)
with database.SessionLocal() as db:
 p=db.query(models.Patient).filter_by(id=pid).one();assert p.nom=='CI-SYNTHETIC'
 a=models.Appointment(patient_id=p.id,employer_id=p.employer_id,praticien_id=p.employer_id,datetime_start=datetime.now().replace(hour=9,minute=0,second=0,microsecond=0),duration_minutes=30,motif='CI-SYNTHETIC',status=models.AppointmentStatus.PREVU)
 db.add(a);db.flush();aid=a.id;db.commit()
print(aid)
`],{input:JSON.stringify(patient.id),encoding:'utf8',timeout:30000}).trim().split('\n').at(-1);
 const appointment=Number(fixture);assert(Number.isInteger(appointment)&&appointment>0);
 const pin=String(randomInt(100000,1000000));
 await call('owner PIN','/api/workstation/owner-pin',200,'POST',A,{accountPassword:process.env.DC_SYNTH_PASSWORD,newPin:pin});
 const mode=await call('staff cabinet mode','/api/workstation/mode',200,'POST',B,{mode:'cabinet',ownerPin:pin});mark('staff mode verified',mode.body.defaultExperience==='cabinet');
 await call('station mode','/api/workstation/mode',200,'POST',A,{mode:'station',ownerPin:pin});
 const inv=await call('local patient invitation','/api/patient-companion/admin/patients/'+patient.id+'/local-invitation',201,'POST',B,{relationship_type:'SELF'});
 assert(inv.body.manual_code);
 stage='browser-pair';
 await new Promise((resolve,reject)=>{proxy.once('error',reject);proxy.listen(8005,'127.0.0.1',resolve)});
 const benv=Object.fromEntries(Object.entries(process.env).filter(([k])=>['SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS','SYSTEMDRIVE','PATH','HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMDATA','PUBLIC','HOMEDRIVE','HOMEPATH'].includes(k.toUpperCase())));
 browser=await chromium.launch({headless:true,executablePath:process.env.DC_CHROME,env:benv,args:['--disable-background-networking','--disable-sync','--disable-quic','--no-proxy-server','--host-resolver-rules=MAP digitalcrown.local 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--ignore-certificate-errors-spki-list='+process.env.DC_TLS_SPKI]});
 context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1,serviceWorkers:'block',acceptDownloads:true});
 await context.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
 const phone=await context.newPage();await phone.goto(origin+'/companion');
 const code=phone.getByLabel('Code manuel');await code.waitFor({timeout:30000});await code.fill(inv.body.manual_code);
 const paired=phone.waitForResponse(r=>new URL(r.url()).pathname==='/api/patient-companion/pair'&&r.request().method()==='POST',{timeout:30000});
 await phone.locator('[data-pc00-pair-manual]').click();const reply=await paired;const body=await reply.json();
 mark('real browser remote key pairing',reply.status()===201&&!!reply.request().postDataJSON()?.remote_keys,{status:reply.status(),remoteKeysRequested:!!reply.request().postDataJSON()?.remote_keys});
 assert(body.access_token&&body.context.access_id);
 mark('remote keys enrolled without relay',body.remote_transport.status==='enrolled'&&!('relay' in body.remote_transport));
 await phone.locator('[data-pc00-pair-manual]').waitFor({state:'hidden',timeout:30000});await sleep(1500);
 stage='station-handoff';
 const S='/api/workstation/patient-session';
 const session=(await call('real Station session',S,201,'POST',A)).body;
 const url=new URL(session.handoffUrl);assert.equal(url.origin,origin);assert.equal(url.pathname,'/companion');
 const claim=phone.waitForResponse(r=>new URL(r.url()).pathname===S+'/claim'&&r.request().method()==='POST',{timeout:30000});
 await phone.goto(session.handoffUrl);mark('real browser Station claim',(await claim).status()===200);
 const panel=phone.locator('[data-pc-station-documents]');await panel.waitFor({timeout:30000});
 const arrival=await call('Station arrival',S+'/'+session.sessionId+'/appointments/'+appointment+'/arrive',200,'POST',A);mark('arrival declared',arrival.body.status==='ARRIVED');
 const route=S+'/'+session.sessionId+'/documents/presence-receipt/'+appointment;
 await call('Station cannot receive PDF',route,423,'GET',A);
 const pcRoute='/api/patient-companion/station-session/'+session.sessionId+'/documents/presence-receipt/'+appointment+'?accessId='+body.context.access_id;
 await call('unconfirmed receipt denied',pcRoute,409,'GET',{Authorization:'Bearer '+body.access_token});
 const proof=await call('staff presence confirmation','/api/appointments/'+appointment+'/presence-confirmation',200,'POST',B);mark('proof recorded',proof.body.status==='CONFIRMED');
 // A fresh Station session after purge reopens the real browser document list.
 await call('purge first Station session',S+'/'+session.sessionId+'/purge',204,'POST',A);
 stage='care-sheet-fixtures';
 const other=(await call('care-sheet separate synthetic patient','/api/patients/',200,'POST',B,{nom:'CI-SYNTHETIC-OTHER',prenom:'Companion',date_naissance:'2002-05-06',sexe:'F',telephone:'0600000003'})).body;
 const fixtureCare=execFileSync(process.env.DC_PYTHON,['-B','-c',`import os,sys,json,hashlib,io
dll=os.add_dll_directory(os.environ['DC_NATIVE_MINGW_BIN'])
from datetime import datetime
from reportlab.pdfgen import canvas
from backend import database,models
from backend.services.archive_service import ArchiveService
from backend.services.station_care_sheet import record_trusted_finalization
from backend.core.media_paths import get_media_root
assert database.engine.dialect.driver=='pysqlcipher' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
ids=json.load(sys.stdin); result={}
with database.SessionLocal() as db:
 for label,pid,finalized in [('allowed',ids[0],True),('pending',ids[0],True),('untrusted',ids[0],False),('other',ids[1],True),('corrupt',ids[0],True)]:
  p=db.query(models.Patient).filter_by(id=pid).one(); assert p.nom.startswith('CI-SYNTHETIC')
  out=io.BytesIO(); c=canvas.Canvas(out,invariant=1); c.drawString(50,750,'CI-SYNTHETIC LAB CARE SHEET - '+label); c.showPage(); c.save(); data=out.getvalue()
  sha=hashlib.sha256(data).hexdigest()
  doc,_=ArchiveService(db).archive_document(patient_id=pid,file_content=data,filename='lab-care-'+label+'.pdf',doc_type=models.DocumentType.AUTRE,uploaded_by_id=p.employer_id,clinical_data={'kind':'INSURANCE_SUBMISSION','draft':{'status':'VALIDATED'},'validated_at':datetime.utcnow().isoformat(),'validated_by_practitioner_id':p.employer_id,'render_evidence':{'renderer':'PDF_OVERLAY_V1','rendered_pdf_sha256':sha}},is_accounted=False)
  assert doc.is_latest_version and doc.file_hash==sha
  if finalized: record_trusted_finalization(db,doc,employer_id=p.employer_id,practitioner_id=p.employer_id,expected_patient_id=pid)
  result[label]={'id':doc.id,'sha':sha}
print(json.dumps(result))
`],{input:JSON.stringify([patient.id,other.id]),encoding:'utf8',timeout:60000}).trim().split('\n').at(-1);
 const care=JSON.parse(fixtureCare);assert(Object.keys(care).length===5&&new Set(Object.values(care).map(x=>x.id)).size===5);
 mark('synthetic archive fixtures persisted through actual ArchiveService');
 const authorize=id=>'/api/workstation/documents/care-sheet/'+id+'/authorize-withdrawal';
 await call('Station cannot authorize care sheet',authorize(care.allowed.id),423,'POST',A);
 await call('untrusted archive cannot be authorized',authorize(care.untrusted.id),409,'POST',B);
 for(const key of ['allowed','other','corrupt']){
   const v=await call('staff authorizes '+key+' care sheet',authorize(care[key].id),200,'POST',B);
   mark('authorization created '+key,v.body.status==='AUTHORIZED'&&v.body.created===true);
 }
 const repeated=await call('repeat authorization',authorize(care.allowed.id),200,'POST',B);mark('authorization idempotent',repeated.body.created===false);
 execFileSync(process.env.DC_PYTHON,['-B','-c',`import os,sys,json
dll=os.add_dll_directory(os.environ['DC_NATIVE_MINGW_BIN'])
from backend import database,models
from backend.core.media_paths import get_media_root
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
with database.SessionLocal() as db:
 doc=db.query(models.DocumentArchive).filter_by(id=json.load(sys.stdin)).one()
 p=(get_media_root()/doc.file_path.removeprefix('static/')).resolve(); assert p.is_relative_to(get_media_root().resolve())
 data=bytearray(p.read_bytes()); data[-10]^=1; p.write_bytes(data)
`],{input:JSON.stringify(care.corrupt.id),timeout:30000});
 const second=(await call('new Station document session',S,201,'POST',A)).body;
 const claim2=phone.waitForResponse(r=>new URL(r.url()).pathname===S+'/claim'&&r.request().method()==='POST',{timeout:30000});
 await phone.goto(second.handoffUrl);mark('second real browser Station claim',(await claim2).status()===200);
 const download=phone.locator('[data-pc-presence-receipt-download="'+appointment+'"]');await download.waitFor({timeout:30000});
 await phone.screenshot({path:path.join(evidence,'before-companion-documents-390.png'),animations:'disabled',mask:[phone.locator('input,textarea'),phone.locator('img[src^="data:image/png;base64,"]')]});
 stage='download';
 const exactPath='/api/patient-companion/station-session/'+second.sessionId+'/documents/presence-receipt/'+appointment;
 const fetched=phone.waitForResponse(r=>new URL(r.url()).pathname===exactPath&&r.request().method()==='GET',{timeout:30000});
 const saved=phone.waitForEvent('download',{timeout:20000}).catch(()=>null);
 await download.click();const pdf=await fetched;
 const status=pdf.status(), noStore=String(pdf.headers()['cache-control']).includes('no-store');
 let bodyFacts=null,bodyReadFailed=false,bodyIsBuffer=false;
 try{const raw=await pdf.body();bodyIsBuffer=Buffer.isBuffer(raw);bodyFacts=byteFacts(Buffer.from(raw))}catch{bodyReadFailed=true}
 const downloadEvent=await saved;
 let fileFacts=null,parsePass=false,saveFailed=false;
 const file=path.join(lab,'receipt-r6-synthetic.pdf');
 if(downloadEvent){
   try{
     await downloadEvent.saveAs(file);
     assert(fs.statSync(file).size<=2*1024*1024,'SYNTHETIC_PDF_TOO_LARGE');
     fileFacts=byteFacts(fs.readFileSync(file));
     const parsed=execFileSync(process.env.DC_PYTHON,['-B','-c',"import sys; from PyPDF2 import PdfReader; r=PdfReader(sys.argv[1]); assert len(r.pages)==1; text=r.pages[0].extract_text(); assert 'JUSTIFICATIF DE PRESENCE' in text and 'CI-SYNTHETIC' in text; print('PDF_PARSE_PASS')",file],{encoding:'utf8',timeout:20000});
     parsePass=parsed.trim()==='PDF_PARSE_PASS';
   }catch{saveFailed=true}
   finally{if(fs.existsSync(file))fs.unlinkSync(file);await downloadEvent.delete()}
 }
 const matches=wireReceipts.filter(x=>x.pathname===exactPath),wire=matches.length===1?matches[0]:null;
 const sameWireAndFile=!!(wire?.facts&&fileFacts&&wire.facts.sha256===fileFacts.sha256);
 const sameWireAndBody=!!(wire?.facts&&bodyFacts&&wire.facts.sha256===bodyFacts.sha256);
 const diagnostics={status,noStore,mediaPdf:String(pdf.headers()['content-type']).split(';')[0].trim().toLowerCase()==='application/pdf',methodGet:pdf.request().method()==='GET',sessionMatch:new URL(pdf.url()).pathname===exactPath,bodyReadFailed,bodyIsBuffer,bodyLength:bodyFacts?.length??null,bodyPdfMagic:bodyFacts?.pdfMagic??false,bodyGzip:bodyFacts?.gzip??false,wireCount:matches.length,wireOverflow:wire?.overflow??null,wireLength:wire?.facts?.length??null,wirePdfMagic:wire?.facts?.pdfMagic??false,wireEncodingPresent:wire?.encodingPresent??null,downloadEvent:!!downloadEvent,downloadLength:fileFacts?.length??null,downloadPdfMagic:fileFacts?.pdfMagic??false,sameWireAndFile,sameWireAndBody,parsePass,saveFailed};
 // R5 proved Chromium downloads the exact valid wire PDF even though Playwright
 // response.body() returns a zero-length Buffer. Empty is an observation limitation,
 // not proof of delivery: require the independent real download and wire oracles.
 const bodyObservationOk=!bodyReadFailed&&bodyIsBuffer&&!!bodyFacts&&(bodyFacts.length===0||(bodyFacts.pdfMagic&&sameWireAndBody));
 diagnostics.bodyObservation=bodyObservationOk?(bodyFacts.length===0?'EMPTY_DOWNLOAD_OBSERVER':'MATCHES_WIRE'):'INCONSISTENT';
 const proofOk=status===200&&noStore&&diagnostics.mediaPdf&&diagnostics.methodGet&&diagnostics.sessionMatch&&diagnostics.wireCount===1&&wire?.overflow===false&&wire?.encodingPresent===false&&diagnostics.wirePdfMagic&&diagnostics.downloadEvent&&!saveFailed&&diagnostics.downloadPdfMagic&&sameWireAndFile&&wire.facts.length===fileFacts.length&&parsePass&&bodyObservationOk;
 fs.writeFileSync(path.join(evidence,'download-diagnostics.json'),JSON.stringify(diagnostics));
 mark('authorized personal PDF bytes no-store',proofOk,diagnostics);
 await call('Station direct PDF still denied',S+'/'+second.sessionId+'/documents/presence-receipt/'+appointment,423,'GET',A);
 stage='care-sheet-download';
 const baseCare='/api/patient-companion/station-session/'+second.sessionId+'/documents', accessQuery='?accessId='+body.context.access_id, ch={Authorization:'Bearer '+body.access_token};
 const carePath=id=>baseCare+'/care-sheet/'+id;
 const list=(await call('care sheet eligible list',baseCare+accessQuery,200,'GET',ch)).body.documents.filter(x=>x.kind==='care_sheet').map(x=>x.documentId);
 mark('only authorized own care sheet candidates listed',list.includes(care.allowed.id)&&!list.includes(care.pending.id)&&!list.includes(care.untrusted.id)&&!list.includes(care.other.id));
 await call('Station cannot receive care sheet',S+'/'+second.sessionId+'/documents/care-sheet/'+care.allowed.id,423,'GET',A);
 await call('other patient care sheet denied',carePath(care.other.id)+accessQuery,404,'GET',ch);
 await call('unapproved care sheet denied',carePath(care.pending.id)+accessQuery,409,'GET',ch);
 await call('untrusted care sheet denied',carePath(care.untrusted.id)+accessQuery,409,'GET',ch);
 await call('tampered care sheet denied',carePath(care.corrupt.id)+accessQuery,409,'GET',ch);
 const button=phone.locator('[data-pc-care-sheet-download="'+care.allowed.id+'"]');await button.waitFor({timeout:30000});
 mark('ineligible and other care sheet buttons absent',await phone.locator('[data-pc-care-sheet-download="'+care.pending.id+'"],[data-pc-care-sheet-download="'+care.untrusted.id+'"],[data-pc-care-sheet-download="'+care.other.id+'"]').count()===0);
 await phone.screenshot({path:path.join(evidence,'before-companion-care-sheet-390.png'),animations:'disabled',mask:[phone.locator('input,textarea'),phone.locator('img[src^="data:image/png;base64,"]')]});
 const careResp=phone.waitForResponse(r=>new URL(r.url()).pathname===carePath(care.allowed.id)&&r.request().method()==='GET',{timeout:30000});
 const careDownload=phone.waitForEvent('download',{timeout:30000});
 await button.click();const cr=await careResp, cd=await careDownload;
 const careFile=path.join(lab,'care-sheet-lab.pdf');let fileInfo,careParse=false;
 try{
   await cd.saveAs(careFile);assert(fs.statSync(careFile).size<=2*1024*1024);fileInfo=byteFacts(fs.readFileSync(careFile));
   const parsed=execFileSync(process.env.DC_PYTHON,['-B','-c',"import sys; from PyPDF2 import PdfReader; r=PdfReader(sys.argv[1]); assert len(r.pages)==1 and 'CI-SYNTHETIC LAB CARE SHEET - allowed' in r.pages[0].extract_text(); print('CARE_PARSE_PASS')",careFile],{encoding:'utf8',timeout:20000});
   careParse=parsed.trim()==='CARE_PARSE_PASS';
 }finally{if(fs.existsSync(careFile))fs.unlinkSync(careFile);await cd.delete()}
 const cw=wireReceipts.filter(x=>x.pathname===carePath(care.allowed.id));
 const careEvidence={status:cr.status(),noStore:String(cr.headers()['cache-control']).includes('no-store'),mediaPdf:String(cr.headers()['content-type']).startsWith('application/pdf'),wireCount:cw.length,wirePdf:cw.length===1&&cw[0].facts?.pdfMagic===true,downloadPdf:fileInfo.pdfMagic,archiveWireFileMatch:cw.length===1&&cw[0].facts?.sha256===fileInfo.sha256&&fileInfo.sha256===care.allowed.sha,parse:careParse};
 mark('real care sheet browser download equals archived and wire SHA',careEvidence.status===200&&careEvidence.noStore&&careEvidence.mediaPdf&&careEvidence.wirePdf&&careEvidence.downloadPdf&&careEvidence.archiveWireFileMatch&&careParse,careEvidence);
 fs.writeFileSync(path.join(evidence,'care-sheet-diagnostics.json'),JSON.stringify(careEvidence));
 await call('purge final Station session',S+'/'+second.sessionId+'/purge',204,'POST',A);
 await call('care sheet revoked after purge',carePath(care.allowed.id)+accessQuery,404,'GET',ch);
 const auditCare=execFileSync(process.env.DC_PYTHON,['-B','-c',`import os,sys,json
dll=os.add_dll_directory(os.environ['DC_NATIVE_MINGW_BIN'])
from backend import database,models
from backend.services.station_care_sheet import AUTHORIZE_ACTION,WITHDRAW_ACTION
assert database.engine.dialect.driver=='pysqlcipher' and os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
ids=json.load(sys.stdin)
with database.SessionLocal() as db:
 for label,id in ids.items():
  q=db.query(models.AuditLog).filter_by(resource_type='DocumentArchive',resource_id=str(id))
  assert q.filter_by(action=AUTHORIZE_ACTION).count()==(1 if label in ('allowed','other','corrupt') else 0)
  assert q.filter_by(action=WITHDRAW_ACTION).count()==(1 if label=='allowed' else 0)
print('CARE_AUDIT_PASS')
`],{input:JSON.stringify(Object.fromEntries(Object.entries(care).map(([k,v])=>[k,v.id]))),encoding:'utf8',timeout:30000});
 mark('independent encrypted DB audit only permitted withdrawal',auditCare.trim().split('\n').at(-1)==='CARE_AUDIT_PASS');
 await call('personal PDF revoked after purge','/api/patient-companion/station-session/'+second.sessionId+'/documents/presence-receipt/'+appointment+'?accessId='+body.context.access_id,404,'GET',{Authorization:'Bearer '+body.access_token});
 stage='complete';mark('browser journey complete');
}catch(e){fs.writeFileSync(path.join(evidence,'browser-failure.json'),JSON.stringify({stage,errorType:e?.name||'Error'}));process.exitCode=1}
finally{if(context)await context.close();if(browser)await browser.close();await new Promise(r=>proxy.close(()=>r()));}
