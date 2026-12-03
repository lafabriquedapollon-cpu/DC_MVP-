import { useEffect, useRef, useState } from 'react';
import { API_BASE, getRuntimeAuthToken } from '../../services/api';
import { MobileStorage, resolveMobileApiBaseUrl } from '../../services/zka/MobileStorage';

export type DeliveryKind = 'libre' | 'certificat' | 'ordonnance' | 'devis' | 'honoraires';
export const DELIVERY_KINDS: {kind: DeliveryKind; label: string}[] = [
  {kind:'libre',label:'Document libre'}, {kind:'certificat',label:'Certificat'},
  {kind:'ordonnance',label:'Ordonnance'}, {kind:'devis',label:'Devis'},
  {kind:'honoraires',label:'Note d’honoraires'},
];
export const deliveryLabEnabled = import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DELIVERY_LAB === 'true';
type Ref = {receipt_id:string;revision:number;sha256:string;size:number};
type Session = {token:string;base:string};
const MAX_BYTES = 20*1024*1024;
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const sha = /^[a-f0-9]{64}$/;
function isRef(value:unknown):value is Ref {
  if(!value || typeof value!=='object') return false;
  const r=value as Ref;
  return typeof r.receipt_id==='string'&&uuid.test(r.receipt_id)&&
    Number.isSafeInteger(r.revision)&&r.revision>0&&typeof r.sha256==='string'&&sha.test(r.sha256)&&
    Number.isSafeInteger(r.size)&&r.size>0&&r.size<=MAX_BYTES;
}
function localBase(base:string):string|null{
  try{
    const url=new URL(base,window.location.origin);
    if(!['127.0.0.1','localhost'].includes(window.location.hostname)||!['127.0.0.1','localhost'].includes(url.hostname)||
       !['http:','https:'].includes(url.protocol)||url.username||url.password||url.pathname!=='/'||url.search||url.hash)return null;
    return url.origin;
  }catch{return null;}
}
async function session(audience:'desktop'|'pocket'):Promise<Session|null>{
  if(!deliveryLabEnabled)return null;
  if(audience==='desktop'){
    const token=getRuntimeAuthToken();
    const base=localBase(API_BASE);
    return token&&base?{token,base}:null;
  }
  const credentials=await MobileStorage.getCredentials();
  const token=MobileStorage.getBiometricAccessToken()||credentials?.access_token;
  const base=credentials?localBase(resolveMobileApiBaseUrl(credentials.api_base_url)):null;
  return token&&base?{token,base}:null;
}
export function FinalizedDeliveryLab({patientId,kind,audience}:{
  patientId:string;kind:DeliveryKind;audience:'desktop'|'pocket';
}){
  const [refs,setRefs]=useState<Ref[]>([]);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState('Consultez les versions archivées autorisées.');
  const [error,setError]=useState(false);
  const active=useRef<AbortController|null>(null);
  const urls=useRef(new Set<string>());
  const bound=useRef<Session|null>(null);
  const generation=useRef(0);
  const clear=()=>{
    generation.current++;
    active.current?.abort();active.current=null;
    bound.current=null;
    for(const url of urls.current)URL.revokeObjectURL(url);
    urls.current.clear();
  };
  useEffect(()=>{
    clear();setRefs([]);setBusy(false);setError(false);setMessage('Consultez les versions archivées autorisées.');
    const invalidate=()=>{clear();setRefs([]);setBusy(false);setError(true);setMessage('Session modifiée. Rechargez les références.');};
    window.addEventListener('offline',invalidate);
    window.addEventListener('digitalcrown:mobile-biometric-locked',invalidate);
    window.addEventListener('storage',invalidate);
    return ()=>{clear();window.removeEventListener('offline',invalidate);window.removeEventListener('digitalcrown:mobile-biometric-locked',invalidate);window.removeEventListener('storage',invalidate);};
  },[patientId,kind,audience]);
  const same=async(s:Session,c:AbortController,g:number)=>{
    const current=await session(audience);
    return active.current===c&&!c.signal.aborted&&generation.current===g&&current?.token===s.token&&current.base===s.base;
  };
  const run=async(ref?:Ref)=>{
    if(!deliveryLabEnabled||active.current||!/^\d+$/.test(patientId))return;
    const c=new AbortController();active.current=c;
    const g=generation.current;
    setBusy(true);setError(false);
    setMessage(ref?'Vérification du PDF définitif…':'Recherche des références archivées…');
    try{
      const s=await session(audience);
      if(!s||!await same(s,c,g))throw Error('session');
      if(ref&&(bound.current?.token!==s.token||bound.current?.base!==s.base))throw Error('session changed');
      const prefix=audience==='desktop'?'/api/documents/j4-lab':'/api/mobile/j5-lab';
      const endpoint=s.base.replace(/\/$/,'')+prefix+'/'+encodeURIComponent(patientId)+'/'+kind+'/receipts';
      const response=await fetch(endpoint+(ref?'/'+encodeURIComponent(ref.receipt_id)+'/pdf':''),{
        headers:{Authorization:'Bearer '+s.token},credentials:audience==='desktop'?'include':'omit',
        cache:'no-store',redirect:'error',signal:c.signal,
      });
      if(!await same(s,c,g))throw Error('session changed');
      if(!response.ok||!response.headers.get('cache-control')?.includes('no-store'))throw Error('refused');
      if(!ref){
        const value=await response.json();
        if(!Array.isArray(value?.receipts)||value.receipts.length>20||!value.receipts.every(isRef))throw Error('metadata');
        if(!await same(s,c,g))throw Error('session changed');
        bound.current=s;setRefs(value.receipts);
        setMessage(value.receipts.length?'Choisissez une version à vérifier et télécharger.':'Aucune référence autorisée.');
      }else{
        if(response.headers.get('content-type')!=='application/pdf')throw Error('mime');
        const bytes=await response.arrayBuffer();
        if(bytes.byteLength!==ref.size||new TextDecoder().decode(bytes.slice(0,5))!=='%PDF-')throw Error('size');
        const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
        if(digest!==ref.sha256||!await same(s,c,g))throw Error('integrity');
        const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));urls.current.add(url);
        const link=document.createElement('a');link.href=url;link.download='document-v'+ref.revision+'.pdf';
        document.body.appendChild(link);
        try{link.click();}finally{link.remove();window.setTimeout(()=>{URL.revokeObjectURL(url);urls.current.delete(url);},1000);}
        setMessage('PDF exact vérifié. Téléchargement demandé au navigateur.');
      }
    }catch{
      if(active.current===c&&!c.signal.aborted){bound.current=null;setRefs([]);setError(true);setMessage('Remise refusée ou indisponible. Rechargez les références. Aucun PDF non vérifié remis.');}
    }finally{
      if(active.current===c){active.current=null;setBusy(false);}
    }
  };
  if(!deliveryLabEnabled)return null;
  return <section aria-label="Remise du document définitif" data-delivery-lab={audience} className="min-w-0 rounded-xl border border-border-main bg-background p-3 space-y-3">
    <h3 className="text-sm font-bold text-text-main">Versions archivées · LAB</h3>
    <p className="text-sm text-text-muted">Remise en lecture seule. Ni régénération ni impression.</p>
    <button type="button" disabled={busy} onClick={()=>void run()} className="min-h-11 w-full rounded-xl border border-border-main px-3 py-2 text-sm font-bold text-text-main focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50">Charger les versions archivées</button>
    <p role={error?'alert':'status'} className="text-sm text-text-main break-words">{message}</p>
    {refs.map(ref=><div key={ref.receipt_id} className="min-w-0 rounded-xl border border-border-main p-3 space-y-2">
      <p className="text-sm font-bold text-text-main">Version {ref.revision}</p>
      <p className="text-xs text-text-muted">{ref.size.toLocaleString('fr-FR')} octets · vérification à la remise</p>
      <button type="button" disabled={busy} onClick={()=>void run(ref)} className="min-h-11 w-full rounded-xl bg-primary px-3 py-2 text-sm font-bold text-white focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50">Vérifier et télécharger</button>
    </div>)}
  </section>;
}
