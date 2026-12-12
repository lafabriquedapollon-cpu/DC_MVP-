import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {FileText,X,Plus,Trash2} from 'lucide-react';
import {MobileStorage,resolveMobileApiBaseUrl} from '../../../../services/zka/MobileStorage';
import {DELIVERY_KINDS,type DeliveryKind} from '../../../documents/FinalizedDeliveryLab';

const enabled=import.meta.env.DEV && import.meta.env.VITE_CPV2_DOCUMENTS_LAB==='true';
type Session={token:string;base:string};
type Props={patientId:number;patientName:string;medicalAlert?:string};
type Proof={proof_id:string;revision:number;preview_sha256:string;preview_size:number;expires_at:number};
type Page={url:string;sha256:string};
type Receipt={receipt_id:string;revision:number;sha256:string;size:number};
type Line={id:number;label:string;detail:string;amount:string;form:string;directions:string};
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const sha=/^[0-9a-f]{64}$/;
const good='VERIFIED_COMPLETED_SNAPSHOT';
const field='mt-1 min-h-11 w-full min-w-0 rounded-xl border border-border-main bg-background px-3 py-2 text-sm text-text-main';
const button='min-h-11 rounded-xl border border-border-main px-3 py-2 text-sm font-bold text-text-main disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary';
const primary='min-h-11 rounded-xl border border-transparent bg-primary px-3 py-2 text-sm font-bold text-on-primary disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary';
const blank=(id:number):Line=>({id,label:'',detail:'',amount:'',form:'',directions:''});
const canonical=(value:unknown):string=>JSON.stringify(value,(_key,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const record=(value:unknown):value is Record<string,unknown>=>!!value&&typeof value==='object'&&!Array.isArray(value);
const exact=(value:Record<string,unknown>,keys:string[])=>Object.keys(value).length===keys.length&&keys.every(k=>Object.prototype.hasOwnProperty.call(value,k));
const text=(v:unknown):v is string=>typeof v==='string';
type Simple={date:string;title:string;content:string;nature:string;days:string;lines:Line[]};
// Only restore drafts whose complete contract is representable by the mobile
// editor. A richer Desktop draft is never reconstructed from a lossy subset.
function restoreSimple(k:DeliveryKind,value:unknown):Simple|null{
  if(!record(value)||value.editor_schema!==k+'-v1'||!text(value.doc_date)||!/^\d{4}-\d{2}-\d{2}$/.test(value.doc_date))return null;
  const out:Simple={date:value.doc_date,title:'',content:'',nature:'Certificat de Présence',days:'1',lines:[blank(1)]};
  const base=['editor_schema','doc_date'];
  if(k==='libre'){
    if(!exact(value,[...base,'title','content','custom_patient','custom_date','hide_patient_header','page_size','alignment'])||
      !text(value.title)||!text(value.content)||value.custom_patient!==''||value.custom_date!==''||value.hide_patient_header!==false||value.page_size!=='A4'||value.alignment!=='left')return null;
    return {...out,title:value.title,content:value.content};
  }
  if(k==='certificat'){
    if(!exact(value,[...base,'certif_type','days','start_date','custom_content'])||!text(value.certif_type)||!['Certificat de Présence','Arrêt de travail','Certificat médical'].includes(value.certif_type)||!text(value.custom_content)||typeof value.days!=='number'||!Number.isSafeInteger(value.days)||value.days<0||value.days>365)return null;
    if(value.certif_type==='Arrêt de travail'?(value.days<1||value.start_date!==value.doc_date||value.custom_content!==''):(value.days!==0||value.start_date!==''||(value.certif_type!=='Certificat médical'&&value.custom_content!=='')))return null;
    return {...out,nature:value.certif_type,days:String(value.days||1),content:value.custom_content};
  }
  const prescription=k==='ordonnance';
  if(prescription){
    if(!exact(value,[...base,'drugs','indication','show_legal_annotations'])||value.indication!==''||value.show_legal_annotations!==true)return null;
  }else if(k==='honoraires'){
    if(!exact(value,[...base,'items','payment_status','payment_mode','is_accounted','is_global_note','installments'])||
      value.payment_status!=='EN_ATTENTE'||value.payment_mode!==''||value.is_accounted!==false||value.is_global_note!==false||!Array.isArray(value.installments)||value.installments.length)return null;
  }else if(!exact(value,[...base,'items']))return null;
  const rows=prescription?value.drugs:value.items;
  if(!Array.isArray(rows)||rows.length<1||rows.length>(prescription?100:200))return null;
  const ids=new Set<number>();const lines:Line[]=[];
  for(const row of rows){
    if(!record(row)||typeof row.id!=='number'||!Number.isSafeInteger(row.id)||row.id<1||ids.has(row.id))return null;
    ids.add(row.id);
    if(prescription){
      if(!exact(row,['id','name','dosage','forme','posologie','type'])||row.type!=='MEDICAMENT'||!text(row.name)||!text(row.dosage)||!text(row.forme)||!text(row.posologie))return null;
      lines.push({...blank(row.id),label:row.name,detail:row.dosage,form:row.forme,directions:row.posologie});
    }else{
      if(!exact(row,['id','description','dent','price'])||!text(row.description)||!text(row.dent)||typeof row.price!=='number'||!Number.isFinite(row.price))return null;
      lines.push({...blank(row.id),label:row.description,detail:row.dent,amount:String(row.price)});
    }
  }
  return {...out,lines};
}
const digest=async(bytes:Uint8Array)=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new Uint8Array(bytes).buffer)),b=>b.toString(16).padStart(2,'0')).join('');
async function session():Promise<Session>{
  if(!enabled||!navigator.onLine)throw Error('session');
  const creds=await MobileStorage.getCredentials();
  if(!creds)throw Error('session');
  const base=new URL(resolveMobileApiBaseUrl(creds.api_base_url),location.origin);
  if(base.origin!==location.origin||base.username||base.password||base.pathname!=='/'||base.search||base.hash)throw Error('origin');
  return {base:base.origin,token:MobileStorage.getBiometricAccessToken()||creds.access_token};
}
async function request(s:Session,path:string,init:RequestInit={},signal?:AbortSignal){
  const current=await session();
  if(current.token!==s.token||current.base!==s.base||signal?.aborted)throw Error('session changed');
  const res=await fetch(s.base+path,{...init,headers:{Authorization:'Bearer '+s.token,'Content-Type':'application/json',...init.headers},credentials:'omit',cache:'no-store',redirect:'error',signal});
  const after=await session();
  if(after.token!==s.token||after.base!==s.base||signal?.aborted||!res.ok||!res.headers.get('cache-control')?.includes('no-store'))throw Error('request refused');
  return res;
}
export function PocketDocumentEntry(props:Props){
  if(!enabled)return null;
  return <Entry {...props}/>;
}
function Entry(props:Props){
  const [kinds,setKinds]=useState<DeliveryKind[]>([]);
  const [open,setOpen]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    const invalidate=()=>{controller.abort();setKinds([]);setOpen(false);};
    void (async()=>{try{const s=await session();const result=await (await request(s,'/api/mobile/documents-v15/'+props.patientId+'/availability',{},controller.signal)).json();
      if(!controller.signal.aborted&&Array.isArray(result.kinds))setKinds(DELIVERY_KINDS.filter(k=>result.kinds.includes(k.kind)).map(k=>k.kind));
    }catch{if(!controller.signal.aborted)setKinds([]);}})();
    window.addEventListener('offline',invalidate);window.addEventListener('digitalcrown:mobile-biometric-locked',invalidate);window.addEventListener('storage',invalidate);
    return ()=>{controller.abort();window.removeEventListener('offline',invalidate);window.removeEventListener('digitalcrown:mobile-biometric-locked',invalidate);window.removeEventListener('storage',invalidate);};
  },[props.patientId]);
  if(!kinds.length)return null;
  return <><button type="button" className={primary+' mt-3 w-full flex items-center justify-center gap-2'} onClick={()=>setOpen(true)}><FileText size={17}/> Nouveau document</button>
    {open&&<Sheet {...props} kinds={kinds} onClose={()=>setOpen(false)}/>}</>;
}
function Sheet({patientId,patientName,medicalAlert,kinds,onClose}:Props&{kinds:DeliveryKind[];onClose:()=>void}){
  const [kind,setKind]=useState<DeliveryKind|null>(null);
  const [title,setTitle]=useState('');const [content,setContent]=useState('');
  const [nature,setNature]=useState('Certificat de Présence');const [days,setDays]=useState('1');
  const [lines,setLines]=useState<Line[]>([blank(1)]);
  const [proof,setProof]=useState<Proof|null>(null);const [pages,setPages]=useState<Page[]>([]);
  const [reviewed,setReviewed]=useState(false);const [confirmed,setConfirmed]=useState(false);
  const [issued,setIssued]=useState<Receipt|null>(null);const [receipts,setReceipts]=useState<Receipt[]>([]);const [hold,setHold]=useState(false);
  const [busy,setBusy]=useState(false);const [message,setMessage]=useState('');const [error,setError]=useState(false);
  const [existing,setExisting]=useState<{revision:number;payload:{data:unknown}}|null>(null);
  const [revision,setRevision]=useState<number|null>(null);const [editable,setEditable]=useState(false);const [documentDate,setDocumentDate]=useState('');const [reserved,setReserved]=useState(false);
  const sessionRef=useRef<Session|null>(null);const active=useRef<AbortController|null>(null);
  const urls=useRef<string[]>([]);const alive=useRef(true);const closeRef=useRef<HTMLButtonElement>(null);const dialogRef=useRef<HTMLElement>(null);
  const prefix='/api/mobile/documents-v15/'+patientId;
  const clear=()=>{for(const u of urls.current)URL.revokeObjectURL(u);urls.current=[];};
  useEffect(()=>{
    alive.current=true;
    const previous=document.activeElement instanceof HTMLElement?document.activeElement:null;
    const overlay=dialogRef.current?.parentElement;
    const siblings=Array.from(document.body.children).filter((e):e is HTMLElement=>e instanceof HTMLElement&&e!==overlay);
    const oldInert=siblings.map(e=>[e,e.inert] as const);
    const oldOverflow=document.body.style.overflow;
    siblings.forEach(e=>e.inert=true);document.body.style.overflow='hidden';
    closeRef.current?.focus();
    const invalidate=()=>{alive.current=false;active.current?.abort();clear();sessionRef.current=null;onClose();};
    window.addEventListener('offline',invalidate);window.addEventListener('digitalcrown:mobile-biometric-locked',invalidate);window.addEventListener('storage',invalidate);
    return ()=>{alive.current=false;active.current?.abort();clear();sessionRef.current=null;window.removeEventListener('offline',invalidate);window.removeEventListener('digitalcrown:mobile-biometric-locked',invalidate);window.removeEventListener('storage',invalidate);
      oldInert.forEach(([e,old])=>e.inert=old);document.body.style.overflow=oldOverflow;
      if(previous?.isConnected)previous.focus();
    };
  },[]);
  async function run(fn:(s:Session,signal:AbortSignal)=>Promise<void>){
    if(active.current||!alive.current)return;
    const controller=new AbortController();active.current=controller;setBusy(true);setError(false);setMessage('');
    try{const s=await session();if(sessionRef.current&&(s.token!==sessionRef.current.token||s.base!==sessionRef.current.base))throw Error('session changed');
      sessionRef.current=s;await fn(s,controller.signal);
    }catch{if(alive.current&&!controller.signal.aborted){setError(true);setMessage('Action non confirmée. Aucun nouvel envoi automatique.');}}
    finally{if(active.current===controller){active.current=null;if(alive.current)setBusy(false);}}
  }
  const api=async(s:Session,signal:AbortSignal,k:DeliveryKind,suffix:string,method='GET',data?:unknown,extra:Record<string,string>={})=>
    (await request(s,prefix+'/'+k+suffix,{method,headers:extra,...(data===undefined?{}:{body:JSON.stringify(data)})},signal)).json();
  const reset=()=>{clear();setProof(null);setPages([]);setReviewed(false);setConfirmed(false);setIssued(null);setReceipts([]);setHold(false);setExisting(null);setRevision(null);setEditable(false);setDocumentDate('');setReserved(false);setTitle('');setContent('');setNature('Certificat de Présence');setDays('1');setLines([blank(1)]);setMessage('');setError(false);};
  const select=(k:DeliveryKind)=>{reset();setKind(k);void run(async(s,signal)=>{
    const result=await api(s,signal,k,'/draft');
    if(signal.aborted)return;
    if(result.draft===null){setRevision(0);setEditable(true);}
    else if(Number.isSafeInteger(result.draft?.revision)&&result.draft.revision>0&&result.draft.payload?.data){
      const gate=await api(s,signal,k,'/issue-state/'+result.draft.revision);
      if(typeof gate.reserved!=='boolean')throw Error('state');
      if(signal.aborted)return;
      setExisting(result.draft);setRevision(result.draft.revision);setReserved(gate.reserved);
      const restored=record(result.draft.payload)&&exact(result.draft.payload,['data'])?restoreSimple(k,result.draft.payload.data):null;
      if(restored&&!gate.reserved){
        setDocumentDate(restored.date);setTitle(restored.title);setContent(restored.content);setNature(restored.nature);setDays(restored.days);setLines(restored.lines);setEditable(true);
      }
    }else throw Error('draft');
    const resultRefs=await api(s,signal,k,'/receipts');
    if(!Array.isArray(resultRefs.receipts))throw Error('receipts');
    if(!signal.aborted)setReceipts(resultRefs.receipts.filter((r:Receipt)=>uuid.test(r.receipt_id)&&Number.isSafeInteger(r.revision)&&r.revision>0&&sha.test(r.sha256)&&Number.isSafeInteger(r.size)&&r.size>0&&r.size<=20*1024*1024));
  });};
  function data(k:DeliveryKind){
    const doc_date=new Date().toLocaleDateString('en-CA');
    const date=documentDate||(/^\d{4}-\d{2}-\d{2}$/.test(doc_date)?doc_date:new Date().toISOString().slice(0,10));
    if(k==='libre'){if(!title.trim()||!content.trim())throw Error('required');return {editor_schema:'libre-v1',title:title.trim(),content:content.trim(),custom_patient:'',custom_date:'',doc_date:date,hide_patient_header:false,page_size:'A4',alignment:'left'};}
    if(k==='certificat')return {editor_schema:'certificat-v1',certif_type:nature,days:nature==='Arrêt de travail'?Number(days):0,start_date:nature==='Arrêt de travail'?date:'',custom_content:nature==='Certificat médical'?content.trim():'',doc_date:date};
    if(lines.some(l=>!l.label.trim()))throw Error('required');
    if(k==='ordonnance')return {editor_schema:'ordonnance-v1',drugs:lines.map(l=>({id:l.id,name:l.label.trim(),dosage:l.detail.trim(),forme:l.form.trim(),posologie:l.directions.trim(),type:'MEDICAMENT'})),indication:'',show_legal_annotations:true,doc_date:date};
    if(lines.some(l=>!l.amount.trim()||!Number.isFinite(Number(l.amount.replace(',','.')))))throw Error('amount');
    const items=lines.map(l=>({id:l.id,description:l.label.trim(),dent:l.detail.trim(),price:Number(l.amount.replace(',','.'))}));
    return {editor_schema:k+'-v1',items,doc_date:date,...(k==='honoraires'?{payment_status:'EN_ATTENTE',payment_mode:'',is_accounted:false,is_global_note:false,installments:[]}:{})};
  }
  const preview=()=>{if(!kind||revision===null||hold||reserved)return;void run(async(s,signal)=>{
    let rev=revision;
    if(editable){const payload=data(kind);
      if(!existing||canonical(payload)!==canonical(existing.payload.data)){
        if(revision>0){const gate=await api(s,signal,kind,'/issue-state/'+revision);if(gate.reserved!==false){setHold(true);return;}}
        const row=await api(s,signal,kind,'/draft','PUT',{expected_revision:revision,payload:{data:payload}});
        if(row.draft?.revision!==revision+1||canonical(row.draft.payload?.data)!==canonical(payload))throw Error('revision');
        rev=row.draft.revision;setRevision(rev);setExisting(row.draft);setDocumentDate(payload.doc_date);
      }
    }
    const state=await api(s,signal,kind,'/issue-state/'+rev);
    if(state.reserved!==false){setHold(true);setMessage('Version déjà réservée. Contrôle manuel requis.');return;}
    const p=await api(s,signal,kind,'/preview','POST',{expected_revision:rev}) as Proof;
    if(!uuid.test(p.proof_id)||p.revision!==rev||!sha.test(p.preview_sha256)||!Number.isSafeInteger(p.preview_size)||p.preview_size<=0||p.preview_size>20*1024*1024||p.expires_at<=Date.now()/1000)throw Error('proof');
    const review=await api(s,signal,kind,'/review/'+p.proof_id);
    if(review.proof_id!==p.proof_id||review.revision!==rev||review.preview_sha256!==p.preview_sha256||review.preview_size!==p.preview_size||review.issuance_authorized!==false||!Array.isArray(review.pages)||review.pages.length<1||review.pages.length>20)throw Error('manifest');
    clear();const next:Page[]=[];let total=0;
    try{for(const [i,page] of review.pages.entries()){
      if(page.page!==i+1||!sha.test(page.sha256)||typeof page.png!=='string'||page.png.length>16*1024*1024)throw Error('page');
      const bytes=Uint8Array.from(atob(page.png),x=>x.charCodeAt(0));total+=bytes.length;
      if(total>12*1024*1024||bytes[0]!==137||await digest(bytes)!==page.sha256)throw Error('integrity');
      if(signal.aborted||!alive.current)throw Error('session');const url=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));urls.current.push(url);next.push({url,sha256:page.sha256});
    }
    const now=await session();if(signal.aborted||now.token!==s.token||now.base!==s.base)throw Error('session');
    setPages(next);setProof(p);setReviewed(false);setConfirmed(false);setMessage('Relisez toutes les pages du document avant confirmation.');
    }catch(e){clear();throw e;}
  });};
  const confirm=()=>{if(!kind||!proof||!reviewed||confirmed||hold)return;void run(async(s,signal)=>{
    const x=await api(s,signal,kind,'/confirm','POST',{proof_id:proof.proof_id,expected_revision:proof.revision,preview_sha256:proof.preview_sha256,confirm:true});
    if(x.proof_id!==proof.proof_id||x.revision!==proof.revision||x.preview_sha256!==proof.preview_sha256||x.issuance_authorized!==false||!x.confirmed_at)throw Error('confirmation');
    setConfirmed(true);setMessage('Contenu confirmé. Aucune émission à ce stade.');
  });};
  const issue=()=>{if(!kind||!proof||!confirmed||hold||issued)return;void run(async(s,signal)=>{
    // Set HOLD before transmission. An uncertain request is never automatically retried.
    setHold(true);
    const x=await api(s,signal,kind,'/issue','POST',{proof_id:proof.proof_id,revision:proof.revision,intent_id:crypto.randomUUID(),confirm:true},{'Idempotency-Key':crypto.randomUUID()});
    if(x.outcome!==good||!uuid.test(x.receipt_id))throw Error('hold');
    const refs=await api(s,signal,kind,'/receipts');
    const ref=Array.isArray(refs.receipts)?refs.receipts.find((r:Receipt)=>r.receipt_id===x.receipt_id):null;
    if(!ref||ref.revision!==proof.revision||ref.sha256!==proof.preview_sha256||ref.size!==proof.preview_size)throw Error('receipt');
    setIssued(ref);setMessage('Archive synthétique vérifiée. PDF disponible.');
  });};
  const download=(receipt:Receipt|null=issued)=>{if(!kind||!receipt)return;void run(async(s,signal)=>{
    const res=await request(s,prefix+'/'+kind+'/receipts/'+receipt.receipt_id+'/pdf',{},signal);
    if(res.headers.get('content-type')!=='application/pdf')throw Error('mime');
    const bytes=new Uint8Array(await res.arrayBuffer());
    if(bytes.length!==receipt.size||new TextDecoder().decode(bytes.slice(0,5))!=='%PDF-'||await digest(bytes)!==receipt.sha256)throw Error('hash');
    const now=await session();if(signal.aborted||now.token!==s.token||now.base!==s.base)throw Error('session');
    const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));urls.current.push(url);
    const a=document.createElement('a');a.href=url;a.download='document-synthetique.pdf';document.body.appendChild(a);a.click();a.remove();
    setMessage('PDF exact vérifié. Téléchargement demandé.');
  });};
  const patch=(id:number,x:Partial<Line>)=>setLines(old=>old.map(l=>l.id===id?{...l,...x}:l));
  return createPortal(<div className="fixed inset-0 z-[10000] flex items-end justify-center bg-black/60 sm:items-center" data-cpv2-document-sheet>
    <section ref={dialogRef} role="dialog" aria-modal="true" aria-label="Document Pocket synthétique" onKeyDown={e=>{
      if(e.key==='Escape'&&!busy){e.preventDefault();onClose();}
      if(e.key==='Tab'){
        const items=Array.from(e.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]')).filter(el=>el.getClientRects().length>0&&!el.closest('fieldset:disabled'));
        const first=items[0],last=items[items.length-1];
        if(first&&last&&((e.shiftKey&&document.activeElement===first)||(!e.shiftKey&&document.activeElement===last))){e.preventDefault();(e.shiftKey?last:first).focus();}
      }
    }} style={{background:'var(--card-bg)',color:'var(--text-main)'}} className="max-h-[92dvh] w-full max-w-2xl overflow-y-auto overscroll-contain rounded-t-3xl p-[16px] pb-[max(16px,env(safe-area-inset-bottom))] sm:rounded-3xl space-y-3">
      <header style={{background:'var(--card-bg)'}} className="sticky top-0 z-10 grid grid-cols-[minmax(0,1fr)_44px] items-start gap-[8px] py-[8px]"><div className="min-w-0"><p className="text-xs font-bold text-text-main">Documents · test synthétique</p><h2 className="break-words text-base font-bold text-text-main">{patientName}</h2></div><button ref={closeRef} className="flex h-[44px] w-[44px] items-center justify-center rounded-xl border border-border-main text-text-main focus-visible:ring-2 focus-visible:ring-primary" aria-label="Fermer" onClick={onClose}><X size={18}/></button></header>
      {!kind?<div className="space-y-2">{DELIVERY_KINDS.filter(x=>kinds.includes(x.kind)).map(x=><button key={x.kind} className={button+' w-full text-left'} onClick={()=>select(x.kind)}>{x.label}</button>)}</div>:<>
        <h3 className="text-base font-bold text-text-main">{DELIVERY_KINDS.find(x=>x.kind===kind)?.label}</h3>
        {!issued&&receipts.length>0&&<section className="rounded-xl border border-border-main p-3 space-y-2" aria-label="Versions archivées"><h4 className="text-sm font-bold">Versions archivées</h4>{receipts.map(r=><button key={r.receipt_id} className={button+' w-full'} disabled={busy} onClick={()=>download(r)}>Vérifier et télécharger la version {r.revision}</button>)}</section>}
        {!proof&&!hold&&!reserved&&revision!==null&&<>{editable&&<fieldset disabled={busy||revision===null} className="space-y-3 min-w-0">
          {kind==='ordonnance'&&medicalAlert&&<p role="alert" className="rounded-xl border border-amber-500 p-3 text-sm text-text-main">{medicalAlert}</p>}
          {kind==='libre'&&<><label className="block text-sm">Titre<input className={field} value={title} onChange={e=>setTitle(e.target.value)}/></label><label className="block text-sm">Contenu<textarea aria-label="Contenu" className={field} rows={4} value={content} onChange={e=>setContent(e.target.value)}/></label></>}
          {kind==='certificat'&&<><label className="block text-sm">Nature<select className={field} value={nature} onChange={e=>setNature(e.target.value)}><option>Certificat de Présence</option><option>Arrêt de travail</option><option>Certificat médical</option></select></label>{nature==='Arrêt de travail'&&<label className="block text-sm">Durée (jours)<input className={field} type="number" min="1" max="365" value={days} onChange={e=>setDays(e.target.value)}/></label>}{nature==='Certificat médical'&&<label className="block text-sm">Contenu<textarea aria-label="Contenu" className={field} value={content} onChange={e=>setContent(e.target.value)}/></label>}</>}
          {['ordonnance','devis','honoraires'].includes(kind)&&<>{lines.map((line,i)=><div key={line.id} className="space-y-2 rounded-xl border border-border-main p-3">
            <label className="block text-sm">{kind==='ordonnance'?'Médicament':'Acte'} {i+1}<input className={field} value={line.label} onChange={e=>patch(line.id,{label:e.target.value})}/></label>
            <label className="block text-sm">{kind==='ordonnance'?'Dosage':'Dent (optionnel)'}<input className={field} value={line.detail} onChange={e=>patch(line.id,{detail:e.target.value})}/></label>
            {kind==='ordonnance'?<><label className="block text-sm">Forme<input className={field} value={line.form} onChange={e=>patch(line.id,{form:e.target.value})}/></label><label className="block text-sm">Posologie<textarea aria-label="Posologie" className={field} value={line.directions} onChange={e=>patch(line.id,{directions:e.target.value})}/></label></>:<label className="block text-sm">Montant MAD<input className={field} inputMode="decimal" value={line.amount} onChange={e=>patch(line.id,{amount:e.target.value})}/></label>}
            {lines.length>1&&<button className={button} onClick={()=>setLines(old=>old.filter(l=>l.id!==line.id))}><Trash2 size={14}/> Supprimer la ligne</button>}
          </div>)}<button className={button+' w-full'} onClick={()=>setLines(old=>[...old,blank(Math.max(...old.map(l=>l.id))+1)])}><Plus size={15}/> Ajouter une ligne</button></>}
        </fieldset>}{existing&&<p className="text-sm text-text-main">{editable?'Brouillon existant v'+existing.revision+' · modification versionnée.':'Brouillon Desktop avancé v'+existing.revision+' · lecture seule sur Pocket, champs conservés.'}</p>}
        <button className={primary+' w-full'} disabled={busy||revision===null} onClick={preview}>{editable?'Enregistrer et prévisualiser':'Relire le brouillon existant'}</button></>}
        {reserved&&<p className="text-sm text-text-muted">Version déjà réservée ou émise. Aucun nouvel envoi autorisé ; consultez les versions archivées.</p>}
        {proof&&<div className="space-y-3" data-cpv2-preview-hash={proof.preview_sha256}>
          <p className="text-sm font-bold">{issued?'Document archivé':'Aperçu exact'} · version {proof.revision}</p>
          {pages.map((p,i)=><figure key={p.url} className="min-w-0"><figcaption className="text-xs">Page {i+1}/{pages.length} — {issued?'archive vérifiée':hold?'émission à vérifier':'aperçu non émis'}</figcaption><img className="w-full h-auto" src={p.url} alt={'Page '+(i+1)+' du PDF'} data-page-sha256={p.sha256}/></figure>)}
          {!confirmed&&!hold&&<><label className="flex gap-2 text-sm"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/> J’ai relu toutes les pages pour ce patient.</label><button className={primary+' w-full'} disabled={!reviewed||busy} onClick={confirm}>Confirmer le contenu</button></>}
          {confirmed&&!hold&&<button className={primary+' w-full'} disabled={busy} onClick={issue}>Émettre et archiver (LAB)</button>}
        </div>}
        {issued&&<button className={primary+' w-full'} disabled={busy} onClick={()=>download()}>Vérifier et télécharger le PDF</button>}
        {hold&&!issued&&<p role="alert" className="text-sm">Émission réservée ou incertaine. Ne pas relancer ; contrôle manuel requis.</p>}
        <button className={button+' w-full'} disabled={busy} onClick={()=>{reset();setKind(null);}}>Retour aux types</button>
      </>}
      {busy&&<p role="status" className="text-sm">Opération sécurisée en cours…</p>}
      {message&&<p role={error?'alert':'status'} className="text-sm break-words text-text-main">{message}</p>}
    </section></div>,document.body);
}
