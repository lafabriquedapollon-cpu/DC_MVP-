import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { api, API_BASE, getRuntimeAuthToken } from '../../../services/api';
import { useAuthStore } from '../../../stores/useAuthStore';
import { getDocumentAuthorPractitionerId, subscribeDocumentAuthor } from './DocumentAuthorSelection';
import { CERTIFICATE_TYPES } from './CertificatePolicy';
import type { DrugItem } from './Forms/prescriptionTypes';
import type { PriceItem, PaymentMode, InstallmentItem } from '../store/useAccountingStore';
import { normalizeStructuredAccountingItems } from './AccountingOdontogramSourcePolicy';
import { OfflineQueueReviewSlot } from '../../../components/mobile/OfflineQueueViewer';
import { FinalizedDeliveryLab, deliveryLabEnabled, type DeliveryKind } from '../../documents/FinalizedDeliveryLab';

export type LibreDraftV15 = {
  editor_schema: 'libre-v1'; title: string; content: string; custom_patient: string;
  custom_date: string; doc_date: string; hide_patient_header: boolean;
  page_size: 'A4' | 'A5'; alignment: 'left' | 'center' | 'right' | 'justify';
};

const keys = ['editor_schema','title','content','custom_patient','custom_date','doc_date','hide_patient_header','page_size','alignment'];
function parseDraft(value: unknown): LibreDraftV15 | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const d = value as Record<string, unknown>;
  if (Object.keys(d).length !== keys.length || keys.some(k => !Object.prototype.hasOwnProperty.call(d,k))) return null;
  if (d.editor_schema !== 'libre-v1' || !['title','content','custom_patient','custom_date','doc_date'].every(k => typeof d[k] === 'string')) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date as string) || typeof d.hide_patient_header !== 'boolean') return null;
  if (!['A4','A5'].includes(d.page_size as string) || !['left','center','right','justify'].includes(d.alignment as string)) return null;
  return {editor_schema:'libre-v1',title:d.title as string,content:d.content as string,custom_patient:d.custom_patient as string,custom_date:d.custom_date as string,doc_date:d.doc_date as string,hide_patient_header:d.hide_patient_header,page_size:d.page_size as LibreDraftV15['page_size'],alignment:d.alignment as LibreDraftV15['alignment']};
}
export type CertificateDraftV15 = {
  editor_schema: 'certificat-v1'; certif_type: string; days: number;
  start_date: string; custom_content: string; doc_date: string;
};

function parseCertificate(value: unknown): CertificateDraftV15 | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const d = value as Record<string, unknown>;
  const fields = ['editor_schema','certif_type','days','start_date','custom_content','doc_date'];
  if (Object.keys(d).length !== fields.length || fields.some(k => !Object.prototype.hasOwnProperty.call(d,k))) return null;
  if (d.editor_schema !== 'certificat-v1' || typeof d.certif_type !== 'string' || (d.certif_type !== '' && !CERTIFICATE_TYPES.some(t=>t===d.certif_type))) return null;
  if (typeof d.days !== 'number' || !Number.isSafeInteger(d.days) || d.days < 0 || d.days > 365) return null;
  if (typeof d.start_date !== 'string' || (d.start_date !== '' && !/^\d{4}-\d{2}-\d{2}$/.test(d.start_date))) return null;
  if (typeof d.doc_date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date) || typeof d.custom_content !== 'string') return null;
  return {editor_schema:'certificat-v1',certif_type:d.certif_type,days:d.days,start_date:d.start_date,custom_content:d.custom_content,doc_date:d.doc_date};
}
export type PrescriptionDraftV15 = {
  editor_schema: 'ordonnance-v1'; drugs: DrugItem[]; indication:string;
  show_legal_annotations:boolean; doc_date:string;
};
const requiredDrugStrings=['name','dosage','forme','posologie'];
const optionalDrugStrings=['catalogPresentationId','catalogDci','catalogSourceId','catalogSourceLabel','catalogSnapshotDate'];
const optionalDrugBooleans=['quantiteExplicit','non_substituable','catalogMarketingStatusVerified'];
const drugKeys=new Set(['id','type','quantite',...requiredDrugStrings,...optionalDrugStrings,...optionalDrugBooleans]);
function parsePrescription(value:unknown): PrescriptionDraftV15|null {
  if(!value||typeof value!=='object'||Array.isArray(value))return null;
  const d=value as Record<string,unknown>;
  const fields=['editor_schema','drugs','indication','show_legal_annotations','doc_date'];
  if(Object.keys(d).length!==fields.length||fields.some(k=>!Object.prototype.hasOwnProperty.call(d,k)))return null;
  if(d.editor_schema!=='ordonnance-v1'||!Array.isArray(d.drugs)||typeof d.indication!=='string'||typeof d.show_legal_annotations!=='boolean'||typeof d.doc_date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date))return null;
  const ids=new Set<number>();
  for(const line of d.drugs){
    if(!line||typeof line!=='object'||Array.isArray(line)||Object.keys(line).some(k=>!drugKeys.has(k)))return null;
    if(!Number.isSafeInteger(line.id)||line.id<1||ids.has(line.id)||requiredDrugStrings.some(k=>typeof line[k]!=='string'))return null;
    ids.add(line.id);
    if(line.type!==undefined&&line.type!=='MEDICAMENT'&&line.type!=='EXAMEN')return null;
    if(line.quantite!==undefined&&(!Number.isSafeInteger(line.quantite)||line.quantite<1))return null;
    if(optionalDrugStrings.some(k=>line[k]!==undefined&&typeof line[k]!=='string')||optionalDrugBooleans.some(k=>line[k]!==undefined&&typeof line[k]!=='boolean'))return null;
  }
  return {editor_schema:'ordonnance-v1',drugs:d.drugs as DrugItem[],indication:d.indication,show_legal_annotations:d.show_legal_annotations,doc_date:d.doc_date};
}
// DB canonical JSON sorts keys; preserve array order and compare all serializable fields.
function canonical(value:unknown):string {
  return JSON.stringify(value,(_key,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
}
export type QuoteDraftV15 = {editor_schema:'devis-v1'; items:PriceItem[]; doc_date:string};
const quoteStrings=['description','dent'];
const quoteOptionalStrings=['_odontogramKey','category','odontogramNotes','odontogramTreatmentCode'];
const quoteKeys=new Set(['id','price','toothNumbers','catalogActId','odontogramSurfaces',...quoteStrings,...quoteOptionalStrings]);
function parseQuote(value:unknown):QuoteDraftV15|null {
  if(!value||typeof value!=='object'||Array.isArray(value))return null;
  const d=value as Record<string,unknown>;
  const fields=['editor_schema','items','doc_date'];
  if(Object.keys(d).length!==fields.length||fields.some(k=>!Object.hasOwn(d,k)))return null;
  if(d.editor_schema!=='devis-v1'||!Array.isArray(d.items)||typeof d.doc_date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(d.doc_date))return null;
  const ids=new Set<number>();
  for(const line of d.items){
    if(!line||typeof line!=='object'||Array.isArray(line)||Object.keys(line).some(k=>!quoteKeys.has(k)))return null;
    if(typeof line.id!=='number'||!Number.isFinite(line.id)||line.id<1||line.id>Number.MAX_SAFE_INTEGER||ids.has(line.id)||quoteStrings.some(k=>typeof line[k]!=='string'))return null;
    ids.add(line.id);
    if(typeof line.price!=='number'||!Number.isFinite(line.price)||line.price<0)return null;
    if(quoteOptionalStrings.some(k=>line[k]!==undefined&&typeof line[k]!=='string'))return null;
    if(line.catalogActId!==undefined&&(!Number.isSafeInteger(line.catalogActId)||line.catalogActId<1))return null;
    if(line.toothNumbers!==undefined&&(!Array.isArray(line.toothNumbers)||line.toothNumbers.some((n:unknown)=>typeof n!=='number'||!Number.isSafeInteger(n)||n<1)))return null;
    if(line.odontogramSurfaces!==undefined&&(!Array.isArray(line.odontogramSurfaces)||line.odontogramSurfaces.some((s:unknown)=>typeof s!=='string')))return null;
  }
  const items=d.items as PriceItem[];
  if(canonical(normalizeStructuredAccountingItems(items))!==canonical(items))return null;
  return {editor_schema:'devis-v1',items,doc_date:d.doc_date};
}
export type FeesDraftV15 = {
  editor_schema:'honoraires-v1'; items:PriceItem[]; doc_date:string;
  payment_status:string; payment_mode:PaymentMode; is_accounted:boolean;
  is_global_note:boolean; installments:InstallmentItem[];
};
function parseFees(value:unknown):FeesDraftV15|null {
  if(!value||typeof value!=='object'||Array.isArray(value))return null;
  const d=value as Record<string,unknown>;
  const fields=['editor_schema','items','doc_date','payment_status','payment_mode','is_accounted','is_global_note','installments'];
  if(Object.keys(d).length!==fields.length||fields.some(k=>!Object.hasOwn(d,k))||d.editor_schema!=='honoraires-v1')return null;
  const quote=parseQuote({editor_schema:'devis-v1',items:d.items,doc_date:d.doc_date});
  if(!quote||!['EN_ATTENTE','PAYE'].includes(d.payment_status as string)||!['','Espèces','Chèque','TPE','Virement'].includes(d.payment_mode as string))return null;
  // A draft does not authorize an encashment. Invalid paid/partial configurations must not be restored.
  if(d.payment_status==='PAYE'&&d.payment_mode==='')return null;
  if(typeof d.is_accounted!=='boolean'||typeof d.is_global_note!=='boolean'||!Array.isArray(d.installments))return null;
  const ids=new Set<number>();
  for(const row of d.installments){
    if(!row||typeof row!=='object'||Array.isArray(row)||Object.keys(row).length!==4||['id','date','amount','label'].some(k=>!Object.hasOwn(row,k)))return null;
    if(!Number.isSafeInteger(row.id)||row.id<1||ids.has(row.id)||typeof row.date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(row.date)||typeof row.label!=='string'||typeof row.amount!=='number'||!Number.isFinite(row.amount)||row.amount<0)return null;
    ids.add(row.id);
  }
  return {editor_schema:'honoraires-v1',items:quote.items,doc_date:quote.doc_date,payment_status:d.payment_status as string,payment_mode:d.payment_mode as PaymentMode,is_accounted:d.is_accounted,is_global_note:d.is_global_note,installments:d.installments as InstallmentItem[]};
}
type EditorDraft = LibreDraftV15 | CertificateDraftV15 | PrescriptionDraftV15 | QuoteDraftV15 | FeesDraftV15;
type DraftRecord = {id: string; revision: number; payload: {data: unknown}; payload_sha256: string};
function validRecord<T extends EditorDraft>(row: unknown, parse: (value:unknown)=>T|null): row is DraftRecord {
  if (!row || typeof row !== 'object') return false;
  const d = row as DraftRecord;
  return typeof d.id === 'string' && Number.isSafeInteger(d.revision) && d.revision > 0 &&
    typeof d.payload_sha256 === 'string' && /^[a-f0-9]{64}$/.test(d.payload_sha256) && !!parse(d.payload?.data) &&
    (!['devis-v1','honoraires-v1'].includes((d.payload.data as {editor_schema:string}).editor_schema)||(Object.keys(d.payload).length===1&&Object.hasOwn(d.payload,'data')));
}


type ValidationProof = {
  proof_id: string; revision: number; draft_sha256: string; preview_sha256: string;
  preview_size: number; pdf_url: string; expires_at: number; issuance_authorized: false;
};
type ReviewPage = {url:string; text:string; sha256:string};
const shaPattern = /^[a-f0-9]{64}$/;
// Disabled outside Vite DEV and the isolated, explicitly enabled loopback LAB.
const issueLabEnabled = deliveryLabEnabled && import.meta.env.DEV &&
  import.meta.env.VITE_DOCUMENT_ISSUE_LAB === 'true' &&
  typeof window !== 'undefined' && window.location.origin === 'http://127.0.0.1:5173' &&
  API_BASE === 'http://127.0.0.1:8008';
// Memory-only fence across component remounts; the server is authoritative after reload.
const labAttemptedIssues=new Set<string>();
const proofPattern = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const previewPathPattern = /^static\/documents\/cycle-previews-v1\/preview-[a-z0-9_]+\/[0-9]{4}\/(?:0[1-9]|1[0-2])\/[^\/\\:?#%\x00-\x1f]+\.pdf\?preview_token=[0-9]+\.[a-f0-9]{64}$/;
const validProof = (x: unknown, revision: number, hash: string): x is ValidationProof => {
  if (!x || typeof x !== 'object') return false;
  const p = x as ValidationProof;
  return typeof p.proof_id === 'string' && proofPattern.test(p.proof_id) && p.revision === revision &&
    p.draft_sha256 === hash && typeof p.preview_sha256 === 'string' && shaPattern.test(p.preview_sha256) &&
    Number.isSafeInteger(p.preview_size) && p.preview_size > 0 && p.preview_size <= 20*1024*1024 &&
    typeof p.pdf_url === 'string' && previewPathPattern.test(p.pdf_url) &&
    Number.isSafeInteger(p.expires_at) && p.expires_at > Date.now()/1000 && p.issuance_authorized === false;
};

function ValidationPanelV15({patientId,kind,record}: {patientId:string;kind:string;record:{revision:number;hash:string}}) {
  const user = useAuthStore(s=>s.user);
  const authenticated = useAuthStore(s=>s.isAuthenticated);
  const author = useSyncExternalStore(subscribeDocumentAuthor,getDocumentAuthorPractitionerId);
  const actor = Number(user?.id);
  const endpoint = '/documents/validation-v15/'+encodeURIComponent(patientId)+'/'+kind;
  const eligible = authenticated && Number.isSafeInteger(actor) && actor > 0 && author === actor;
  const current = useRef({eligible,actor,author});
  current.current = {eligible,actor,author};
  const request = useRef<AbortController|null>(null);
  const blobRef = useRef<string|null>(null);
  const reviewPagesRef = useRef<ReviewPage[]>([]);
  const proofRef = useRef<ValidationProof|null>(null);
  const tokenRef = useRef<string|null>(null);
  const [proof,setProof] = useState<ValidationProof|null>(null);
  const [blob,setBlob] = useState<string|null>(null);
  const [reviewPages,setReviewPages] = useState<ReviewPage[]>([]);
  const [loaded,setLoaded] = useState(false);
  const [reviewed,setReviewed] = useState(false);
  const [confirmed,setConfirmed] = useState(false);
  const [issueReview,setIssueReview]=useState(false);
  const [issueState,setIssueState]=useState<'checking'|'idle'|'pending'|'verified'|'hold'>('checking');
  const issueScope=actor+':'+patientId+':'+kind+':'+record.revision;
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('Générez le PDF de cette version enregistrée.');
  const [error,setError] = useState(false);

  const readerRef=useRef<HTMLDivElement|null>(null);
  const readerButton=useRef<HTMLButtonElement|null>(null);
  const [expanded,setExpanded]=useState(false);
  const [readerError,setReaderError]=useState('');
  useEffect(()=>{
    const changed=()=>{
      const active=readerRef.current!==null&&document.fullscreenElement===readerRef.current;
      setExpanded(active);
      if(!active&&proofRef.current)readerButton.current?.focus({preventScroll:true});
    };
    document.addEventListener('fullscreenchange',changed);
    return ()=>document.removeEventListener('fullscreenchange',changed);
  },[]);
  const toggleReader=async()=>{
    const target=readerRef.current,expected=blobRef.current;
    if(!target||!expected||!proofRef.current)return;
    setReaderError('');
    try{
      if(document.fullscreenElement===target)await document.exitFullscreen();
      else{
        if(!document.fullscreenEnabled||!target.requestFullscreen)throw Error('fullscreen unavailable');
        await target.requestFullscreen();
        if((!target.isConnected||blobRef.current!==expected)&&document.fullscreenElement===target)
          await document.exitFullscreen();
      }
    }catch{
      if(blobRef.current===expected)setReaderError('Agrandissement indisponible. Utilisez le zoom du navigateur si nécessaire.');
    }
  };
  function release() {
    if(readerRef.current&&document.fullscreenElement===readerRef.current)
      void document.exitFullscreen().catch(()=>{});
    request.current?.abort(); request.current=null;
    for(const page of reviewPagesRef.current) URL.revokeObjectURL(page.url);
    reviewPagesRef.current=[];
    blobRef.current=null; proofRef.current=null; tokenRef.current=null;
  }
  function reset(reason:string,problem=false) {
    release();setProof(null);setBlob(null);setReviewPages([]);setLoaded(false);setReviewed(false);
    setConfirmed(false);setIssueReview(false);
    setIssueState(labAttemptedIssues.has(issueScope)?'hold':'checking');
    setBusy(false);setMessage(reason);setError(problem);setExpanded(false);setReaderError('');
  }
  useEffect(()=>{
    // Any author or session change drops the local proof. No browser persistence.
    reset('Générez le PDF de cette version enregistrée.');
    return release;
  },[endpoint,record.revision,record.hash,actor,author,authenticated]);
  useEffect(()=>{
    const guard=()=>{
      const p=proofRef.current;
      if((p||request.current)&&(!current.current.eligible||
        getRuntimeAuthToken()!==tokenRef.current||(p&&p.expires_at<=Date.now()/1000))) {
        reset('Aperçu invalidé. Recommencez la validation.',true);
      }
    };
    const timer=window.setInterval(guard,500);
    window.addEventListener('storage',guard);
    // A connectivity transition invalidates in-flight evidence. navigator.onLine
    // itself is not authoritative for a local-first loopback/LAN server.
    const disconnected=()=>{if(proofRef.current||request.current)reset('Connexion modifiée. Recommencez la validation.',true);};
    window.addEventListener('offline',disconnected);
    window.addEventListener('focus',guard);
    const blockPrint=(event:KeyboardEvent)=>{
      if(proofRef.current&&reviewPagesRef.current.length&&(event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='p'){
        event.preventDefault();event.stopPropagation();
      }
    };
    window.addEventListener('keydown',blockPrint,true);
    return ()=>{window.clearInterval(timer);window.removeEventListener('storage',guard);window.removeEventListener('offline',disconnected);window.removeEventListener('focus',guard);window.removeEventListener('keydown',blockPrint,true);};
  },[]);

  const stillCurrent=(controller:AbortController)=>request.current===controller&&!controller.signal.aborted&&
    current.current.eligible&&current.current.actor===actor&&getDocumentAuthorPractitionerId()===actor&&
    getRuntimeAuthToken()===tokenRef.current;
  const statusText=(status:number)=>status===409?'Version ou contexte obsolète. Reprenez le brouillon serveur si nécessaire.':
    status===422?'Brouillon incomplet ou non représentable dans le PDF.':
    status===401||status===403||status===404?'Validation non autorisée ou brouillon inaccessible.':
    'Validation indisponible. Aucun résultat confirmé.';
  const generate=async()=>{
    // Always consult the authenticated local API. No offline queue or fallback.
    if(!eligible||request.current)return;
    reset('Génération du PDF serveur…');
    const controller=new AbortController();request.current=controller;tokenRef.current=getRuntimeAuthToken();setBusy(true);
    try {
      const options={signal:controller.signal,validateStatus:()=>true};
      const res=await api.post(endpoint+'/preview',{expected_revision:record.revision,author_practitioner_id:actor},options);
      if(!stillCurrent(controller))return;
      if(res.status!==200){reset(statusText(res.status),true);return;}
      if(!validProof(res.data,record.revision,record.hash)){reset('Preuve serveur incohérente. Aucun PDF validable.',true);return;}
      const p=res.data;
      const pdf=await api.get('/'+p.pdf_url,{...options,responseType:'arraybuffer'});
      if(!stillCurrent(controller))return;
      const bytes=pdf.data;
      if(pdf.status!==200||!(bytes instanceof ArrayBuffer)||bytes.byteLength!==p.preview_size||
        new TextDecoder().decode(new Uint8Array(bytes,0,Math.min(5,bytes.byteLength)))!=='%PDF-'){
        reset('PDF indisponible ou incompatible. Aucun résultat confirmé.',true);return;
      }
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
      if(!stillCurrent(controller))return;
      if(hash!==p.preview_sha256||p.expires_at<=Date.now()/1000){reset('Octets du PDF ou délai incompatibles. Recommencez.',true);return;}
      // The original PDF is verified in memory but never mounted as a PDF blob,
      // iframe, object, embed or native viewer. Read-only raster is bound to the same proof.
      const review=await api.get(endpoint+'/review/'+p.proof_id,options);
      if(!stillCurrent(controller))return;
      const manifest=review.data;
      if(review.status!==200||manifest?.proof_id!==p.proof_id||manifest.revision!==p.revision||
        manifest.preview_sha256!==hash||manifest.preview_size!==bytes.byteLength||manifest.issuance_authorized!==false||
        !Array.isArray(manifest.pages)||manifest.pages.length<1||manifest.pages.length>20){
        reset('Lecture sécurisée indisponible. Aucun PDF validable.',true);return;
      }
      const local:ReviewPage[]=[];
      let byteCount=0,textCount=0,committed=false;
      try{
        for(const [index,page] of manifest.pages.entries()){
          if(!page||page.page!==index+1||typeof page.png!=='string'||page.png.length>16*1024*1024||
             typeof page.text!=='string'||typeof page.sha256!=='string'||!shaPattern.test(page.sha256))throw Error('page');
          const png=Uint8Array.from(atob(page.png),c=>c.charCodeAt(0));
          byteCount+=png.byteLength;textCount+=page.text.length;
          if(byteCount>12*1024*1024||textCount>200000||png.byteLength<8||
             ![137,80,78,71,13,10,26,10].every((b,i)=>png[i]===b))throw Error('page limits');
          const pageHash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',png)),b=>b.toString(16).padStart(2,'0')).join('');
          if(pageHash!==page.sha256||!stillCurrent(controller))throw Error('page hash');
          const url=URL.createObjectURL(new Blob([png],{type:'image/png'}));
          local.push({url,text:page.text,sha256:pageHash});
          const image=new Image();image.src=url;await image.decode();
          if(!image.naturalWidth||!image.naturalHeight||!stillCurrent(controller))throw Error('decode');
        }
        if(!stillCurrent(controller)||p.expires_at<=Date.now()/1000)throw Error('expired');
        reviewPagesRef.current=local;blobRef.current=local[0].url;proofRef.current=p;
        setReviewPages(local);setBlob(local[0].url);setProof(p);setLoaded(true);committed=true;
      }finally{if(!committed)for(const page of local)URL.revokeObjectURL(page.url);}
      setMessage('PDF de la version exacte vérifié. Relisez-le intégralement avant de confirmer.');
    }catch{if(stillCurrent(controller))reset('Impossible de vérifier le PDF. Aucun résultat confirmé.',true);}
    finally{if(request.current===controller){request.current=null;setBusy(false);}}
  };
  const confirmProof=async()=>{
    const p=proofRef.current;
    if(!eligible||!p||!loaded||!reviewed||confirmed||request.current||expanded||(readerRef.current&&document.fullscreenElement===readerRef.current))return;
    if(getRuntimeAuthToken()!==tokenRef.current||p.expires_at<=Date.now()/1000||
      getDocumentAuthorPractitionerId()!==actor){reset('Aperçu invalidé. Recommencez la validation.',true);return;}
    const controller=new AbortController();request.current=controller;setBusy(true);setReviewed(false);
    try{
      const res=await api.post(endpoint+'/confirm',{proof_id:p.proof_id,expected_revision:p.revision,preview_sha256:p.preview_sha256,confirm:true},
        {signal:controller.signal,validateStatus:()=>true});
      if(!stillCurrent(controller))return;
      if(res.status!==200){reset(statusText(res.status),true);return;}
      const x=res.data;
      if(x?.proof_id!==p.proof_id||x.revision!==p.revision||x.preview_sha256!==p.preview_sha256||
        !Number.isSafeInteger(x.confirmed_at)||x.confirmed_at<=0||x.issuance_authorized!==false){
        reset('Réponse non confirmée. Aucune émission.',true);return;
      }
      setConfirmed(true);setMessage('Version validée par le serveur. Document non émis.');setError(false);
      if(issueLabEnabled){
        if(labAttemptedIssues.has(issueScope)){setIssueState('hold');return;}
        setIssueState('checking');
        try{
          const token=getRuntimeAuthToken();
          if(!token||token!==tokenRef.current)throw Error('session');
          const state=await fetch(API_BASE+'/api/documents/j4-lab/'+encodeURIComponent(patientId)+'/'+kind+'/issue-state/'+p.revision,{
            headers:{Authorization:'Bearer '+token},credentials:'include',cache:'no-store',redirect:'error',signal:controller.signal
          });
          const gate=await state.json();
          if(!stillCurrent(controller))return;
          if(state.status!==200||!state.headers.get('cache-control')?.includes('no-store')||gate?.revision!==p.revision||typeof gate.reserved!=='boolean')throw Error('gate');
          setIssueState(gate.reserved||labAttemptedIssues.has(issueScope)?'hold':'idle');
        }catch{if(stillCurrent(controller))setIssueState('hold');}
      }
    }catch{if(stillCurrent(controller))reset('Confirmation incertaine. Ne présumez pas de sa réussite. Aucune émission.',true);}
    finally{if(request.current===controller){request.current=null;setBusy(false);}}
  };
  const issueConfirmedLab=async()=>{
    const p=proofRef.current,token=getRuntimeAuthToken();
    if(!issueLabEnabled||!eligible||!p||!confirmed||!issueReview||issueState!=='idle'||busy||request.current||expanded||
      labAttemptedIssues.has(issueScope)||!token||token!==tokenRef.current||
      p.expires_at<=Date.now()/1000||getDocumentAuthorPractitionerId()!==actor||
      p.revision!==record.revision||p.draft_sha256!==record.hash||
      !['libre','certificat','ordonnance','devis','honoraires'].includes(kind)||!/^\d+$/.test(patientId))return;
    const controller=new AbortController();request.current=controller;
    // Synchronous fence before awaiting network, including double click.
    labAttemptedIssues.add(issueScope);setIssueState('pending');setIssueReview(false);setBusy(true);
    const key=crypto.randomUUID(),intent=crypto.randomUUID();
    try{
      const response=await fetch(API_BASE+'/api/documents/j4-lab/'+encodeURIComponent(patientId)+'/'+kind+'/issue',{
        method:'POST',credentials:'include',cache:'no-store',redirect:'error',signal:controller.signal,
        headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Idempotency-Key':key},
        body:JSON.stringify({proof_id:p.proof_id,revision:p.revision,intent_id:intent,confirm:true})
      });
      const result=await response.json();
      if(!stillCurrent(controller))return;
      if(response.status!==200||!response.headers.get('cache-control')?.includes('no-store')||
         result?.outcome!=='VERIFIED_COMPLETED_SNAPSHOT'||typeof result.receipt_id!=='string'||!proofPattern.test(result.receipt_id))throw Error('unverified');
      setIssueState('verified');setMessage('Version validée par le serveur. Émission LAB vérifiée.');setError(false);
    }catch{
      if(stillCurrent(controller)){setIssueState('hold');setMessage('Émission LAB refusée ou incertaine. Ne relancez pas ; vérifiez les références archivées.');setError(true);}
    }finally{if(request.current===controller){request.current=null;setBusy(false);}}
  };
  return <section data-testid={kind+'-validation-v15'} data-validation-busy={busy} data-validation-eligible={eligible} data-validation-error={error} aria-label="Validation de la version" className="rounded-xl border border-border-main bg-background p-3 space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="font-bold text-sm text-text-main">Validation du document</span>
      <span className="text-xs text-text-muted">Version {record.revision} · {issueLabEnabled?'Validation LAB':'Non émis'}</span>
    </div>
    <p className="text-xs text-text-main" role={error?'alert':'status'} aria-live="polite">{eligible?message:'Validation réservée au praticien connecté, sélectionné comme auteur.'}</p>
    <button type="button" disabled={!eligible||busy} onClick={()=>void generate()} className="min-h-11 rounded-xl border border-border-main px-3 py-2 text-sm font-bold text-text-main disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary">Vérifier le PDF enregistré</button>
    {proof&&blob&&eligible&&<div className="space-y-3 min-w-0">
      <OfflineQueueReviewSlot />
      <p className="text-xs text-text-muted break-all">SHA-256 du PDF : {proof.preview_sha256}</p>
      <p className="text-xs text-text-main">Aperçu ajusté à la largeur, sans commande d’impression. Agrandissez le lecteur si nécessaire et vérifiez toutes ses pages avant de confirmer.</p>
      <div ref={readerRef} data-pdf-review-reader className={expanded?'flex h-full w-full flex-col gap-2 bg-background p-2':'space-y-2 min-w-0'}>
        <div className="flex flex-wrap items-center gap-2">
          <button ref={readerButton} type="button" aria-expanded={expanded} disabled={busy} onClick={()=>void toggleReader()} className="min-h-11 rounded-xl border border-border-main px-3 py-2 text-sm font-bold text-text-main focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-40">
            {expanded?'Revenir à la validation':'Agrandir le PDF'}
          </button>
          {readerError&&<span role="status" className="text-xs text-text-main">{readerError}</span>}
        </div>
      <style>{'@media print { body:has([data-dc-preview-review]), body:has([data-dc-preview-review]) * { visibility: hidden !important; } }'}</style>
      <div data-dc-preview-review data-pdf-source-sha256={proof.preview_sha256} data-pdf-source-size={proof.preview_size}
        aria-label="Lecteur du PDF exact, sans impression" tabIndex={0}
        className={expanded?'w-full min-h-0 flex-1 overflow-auto rounded-lg border border-border-main bg-white p-1':'w-full h-[420px] overflow-auto rounded-lg border border-border-main bg-white p-1'}>
        {reviewPages.map((page,index)=><figure key={page.url} className="mx-auto max-w-[1000px] pb-3">
          <figcaption className="bg-white text-slate-700 text-xs p-2">Page {index+1} / {reviewPages.length} · Aperçu non émis</figcaption>
          <img src={page.url} alt={'Page '+(index+1)+' du PDF à relire'} data-review-page={index+1} data-page-sha256={page.sha256}
            className="block w-full h-auto" draggable={false} onError={()=>reset('Lecteur PDF indisponible.',true)}/>
          <details className="bg-white text-slate-900 text-sm p-2">
            <summary className="min-h-11 cursor-pointer">Texte extrait de la page (sans mise en page)</summary>
            <p className="whitespace-pre-wrap break-words">{page.text||'Aucun texte extractible. Consulter le rendu visuel.'}</p>
          </details>
        </figure>)}
      </div>
      </div>
      {!confirmed&&<label className="flex items-start gap-2 text-sm text-text-main min-h-11">
        <input type="checkbox" checked={reviewed} disabled={!loaded||busy} onChange={e=>setReviewed(e.target.checked)} className="mt-1 h-5 w-5 shrink-0"/>
        <span>J’ai relu le PDF exact et je confirme son contenu pour ce patient.</span>
      </label>}
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!loaded||!reviewed||busy||confirmed||expanded} onClick={()=>void confirmProof()} className="min-h-11 rounded-xl bg-primary px-3 py-2 text-sm font-bold text-white disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary">Confirmer la validation</button>
        <button type="button" onClick={()=>reset('Aperçu fermé. Recommencez pour valider.')} className="min-h-11 rounded-xl border border-border-main px-3 py-2 text-sm text-text-main focus-visible:ring-2 focus-visible:ring-primary">Fermer le PDF</button>
      </div>
      <p className="text-xs text-text-muted">Cette étape n’archive, n’imprime et n’encaisse rien.</p>
    </div>}
    {issueLabEnabled&&eligible&&confirmed&&proof&&<section aria-label="Émission synthétique LAB" data-issue-lab="true" className="rounded-xl border border-border-main p-3 space-y-2">
      <h3 className="text-sm font-bold text-text-main">Émission distincte · LAB uniquement</h3>
      <p className="text-xs text-text-muted">Archive synthétique de la version validée. Aucun encaissement ni impression.</p>
      {issueState==='idle'&&!labAttemptedIssues.has(issueScope)&&<>
        <label className="flex gap-2 items-start min-h-11 text-sm text-text-main"><input type="checkbox" checked={issueReview} disabled={busy} onChange={e=>setIssueReview(e.target.checked)}/><span>Je confirme l’émission synthétique de ce PDF exact.</span></label>
        <button type="button" disabled={!issueReview||busy||expanded} onClick={()=>void issueConfirmedLab()} className="min-h-11 rounded-xl bg-primary px-3 py-2 text-sm font-bold text-white disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary">Émettre le document LAB</button>
      </>}
      {issueState==='checking'&&<p role="status">Vérification du registre LAB…</p>}
      {issueState==='pending'&&<p role="status">Émission en cours…</p>}
      {issueState==='verified'&&<p role="status">Archive LAB vérifiée par le serveur.</p>}
      {(issueState==='hold'||(issueState==='idle'&&labAttemptedIssues.has(issueScope)))&&<p role="status">Émission non disponible ou déjà réservée. Contrôle manuel des références requis.</p>}
    </section>}
    {deliveryLabEnabled&&eligible&&<FinalizedDeliveryLab key={patientId+kind+actor} patientId={patientId} kind={kind as DeliveryKind} audience="desktop"/>}
  </section>;
}

function DraftControlsV15<T extends EditorDraft>({patientId, kind, value, parse, onRestore}: {
  patientId: string; kind: 'libre'|'certificat'|'ordonnance'|'devis'|'honoraires'; value: T; parse:(value:unknown)=>T|null; onRestore: (value: T) => void;
}) {
  const url = '/documents/drafts-v15/' + encodeURIComponent(patientId) + '/' + kind;
  const fingerprint = canonical(value);
  const latest = useRef(fingerprint);
  latest.current = fingerprint;
  const restore = useRef(onRestore);
  restore.current = onRestore;
  const life = useRef<AbortController | null>(null);
  const operation = useRef(false);
  const [revision,setRevision] = useState<number | null>(null);
  const [available,setAvailable] = useState(false);
  const [existing,setExisting] = useState(false);
  const [busy,setBusy] = useState(true);
  const [saved,setSaved] = useState<string | null>(null);
  const [savedHash,setSavedHash] = useState<string | null>(null);
  const [message,setMessage] = useState('Vérification du brouillon…');
  const [problem,setProblem] = useState(false);
  const [confirm,setConfirm] = useState(false);

  // Real authenticated API only: no localStorage, queue, draft cache or implicit issuance.
  useEffect(() => {
    const controller = new AbortController();
    life.current = controller;
    operation.current = true;
    void (async () => {
      try {
        const res = await api.get(url,{signal:controller.signal,validateStatus:()=>true});
        if (controller.signal.aborted) return;
        if (res.status !== 200 || (res.data?.draft !== null && !validRecord(res.data?.draft,parse))) {
          setProblem(true); setMessage('Brouillon indisponible ou incompatible. Aucun changement local.'); return;
        }
        setAvailable(true);
        const row = res.data.draft as DraftRecord | null;
        setExisting(!!row);
        setRevision(row ? null : 0);
        setMessage(row ? 'Un brouillon existe. Reprenez-le avant toute modification enregistrée.' : 'Aucun brouillon enregistré.');
      } catch {
        if (!controller.signal.aborted) {setProblem(true);setMessage('Serveur indisponible. Aucun brouillon confirmé.');}
      } finally {
        if (!controller.signal.aborted) {operation.current=false;setBusy(false);}
      }
    })();
    return () => {controller.abort();life.current=null;operation.current=false;};
  },[url,parse]);

  const run = async (action: 'save'|'restore') => {
    const controller = life.current;
    if (!controller || controller.signal.aborted || operation.current || !available) return;
    if (action==='save' && revision===null) return;
    if(action==='save' && !parse(value)){
      setProblem(true);setMessage('Saisie incompatible avec le brouillon. Corrigez les champs avant de sauvegarder.');return;
    }
    operation.current=true;setBusy(true);setProblem(false);setConfirm(false);setSavedHash(null);
    const atStart=latest.current;
    try {
      const options={signal:controller.signal,validateStatus:()=>true};
      const res=action==='save'
        ? await api.put(url,{expected_revision:revision,payload:{data:value}},options)
        : await api.get(url,options);
      if(controller.signal.aborted)return;
      if(res.status===409){
        setRevision(null);setSaved(null);setExisting(true);setProblem(true);
        setMessage('Conflit de révision. Votre saisie est conservée. Reprenez le brouillon serveur avant de réessayer.');return;
      }
      if(res.status!==200 || !validRecord(res.data?.draft,parse)){
        setProblem(true);setMessage('Opération non confirmée. Votre saisie est conservée.');return;
      }
      const row=res.data.draft as DraftRecord, parsed=parse(row.payload.data)!;
      if(action==='save'){
        if(row.revision!==(revision!+1)||canonical(parsed)!==atStart){
          setRevision(null);setSaved(null);setExisting(true);setProblem(true);setMessage('Réponse incohérente. Reprenez le brouillon serveur.');return;
        }
        setRevision(row.revision);setExisting(true);setSaved(atStart);setSavedHash(row.payload_sha256);setMessage('Brouillon enregistré sur le serveur local.');
      }else{
        if(latest.current!==atStart){
          setProblem(true);setMessage('La saisie a changé pendant la reprise. Aucun remplacement effectué.');return;
        }
        restore.current(parsed);
        setRevision(row.revision);setSaved(canonical(parsed));setSavedHash(row.payload_sha256);setExisting(true);
        setMessage('Brouillon repris. Vérifiez l’auteur et le contenu avant toute émission.');
      }
    }catch{
      if(!controller.signal.aborted){setProblem(true);setMessage('Opération non confirmée. Votre saisie est conservée.');}
    }finally{
      if(!controller.signal.aborted){operation.current=false;setBusy(false);}
    }
  };
  const validationReady = !busy&&!problem&&!confirm&&revision!==null&&revision>0&&saved===fingerprint&&!!savedHash;
  // LAB-only diagnostics: field names/booleans, never document text or hashes.
  const differentFields = saved!==null&&saved!==fingerprint
    ? Object.keys(value).filter(k=>canonical((JSON.parse(saved) as Record<string,unknown>)[k])!==canonical((value as unknown as Record<string,unknown>)[k])).join(',')
    : '';
  return (
    <section data-testid={kind+"-draft-controls-v15"} data-validation-ready={validationReady} data-draft-match={saved===fingerprint} data-draft-hash-ready={!!savedHash} data-draft-revision-ready={revision!==null&&revision>0} data-draft-busy={busy} data-draft-problem={problem} data-draft-restore-open={confirm} data-draft-different-fields={differentFields} className="mb-3 shrink-0 rounded-2xl border border-border-main bg-card p-3 space-y-2" aria-label="Brouillon privé">
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <span className="font-bold text-sm text-text-main">Brouillon privé</span>
        <span className="text-xs text-text-muted">Non émis · laboratoire</span>
      </div>
      {kind==='honoraires'&&<p className="text-xs text-text-muted">Options de règlement non validées : sauvegarder ou reprendre ne crée ni encaissement, ni échéancier, ni note émise.</p>}
      <p role={problem?'alert':'status'} aria-live="polite" className="text-xs text-text-main" data-testid={kind+"-draft-status"}>{message}{saved!==null&&saved!==fingerprint?' Modifications non enregistrées.':''}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy||!available||revision===null||saved===fingerprint} onClick={()=>void run('save')} className="min-h-11 rounded-xl bg-primary px-3 py-2 text-sm font-bold text-white disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary">Enregistrer le brouillon</button>
        <button type="button" disabled={busy||!available||!existing} onClick={()=>setConfirm(true)} className="min-h-11 rounded-xl border border-border-main px-3 py-2 text-sm font-bold text-text-main disabled:opacity-40 focus-visible:ring-2 focus-visible:ring-primary">Reprendre le brouillon</button>
      </div>
      {validationReady&&revision!==null&&savedHash?
        <ValidationPanelV15 key={url+':'+revision+':'+savedHash} patientId={patientId} kind={kind} record={{revision,hash:savedHash}}/>:
        <p className="text-xs text-text-muted">Enregistrez ou reprenez la version exacte avant de la valider.</p>}
      {confirm&&<div className="rounded-xl border border-border-main p-3 space-y-2" role="group" aria-label="Confirmer la reprise">
        <p className="text-sm text-text-main">La reprise remplacera la saisie actuelle par le brouillon du serveur. Continuer ?</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="min-h-11 rounded-lg border border-border-main px-3" onClick={()=>setConfirm(false)}>Annuler</button>
          <button type="button" className="min-h-11 rounded-lg bg-primary px-3 text-white" onClick={()=>void run('restore')}>Confirmer la reprise</button>
        </div>
      </div>}
    </section>
  );
}

export function LibreDraftControlsV15(props:{patientId:string;value:LibreDraftV15;onRestore:(value:LibreDraftV15)=>void}) {
  return <DraftControlsV15 {...props} kind="libre" parse={parseDraft}/>;
}
export function CertificateDraftControlsV15(props:{patientId:string;value:CertificateDraftV15;onRestore:(value:CertificateDraftV15)=>void}) {
  return <DraftControlsV15 {...props} kind="certificat" parse={parseCertificate}/>;
}

export function PrescriptionDraftControlsV15(props:{patientId:string;value:PrescriptionDraftV15;onRestore:(value:PrescriptionDraftV15)=>void}) {
  return <DraftControlsV15 {...props} kind="ordonnance" parse={parsePrescription}/>;
}

export function QuoteDraftControlsV15(props:{patientId:string;value:QuoteDraftV15;onRestore:(value:QuoteDraftV15)=>void}) {
  return <DraftControlsV15 {...props} kind="devis" parse={parseQuote}/>;
}

export function FeesDraftControlsV15(props:{patientId:string;value:FeesDraftV15;onRestore:(value:FeesDraftV15)=>void}) {
  return <DraftControlsV15 {...props} kind="honoraires" parse={parseFees}/>;
}
