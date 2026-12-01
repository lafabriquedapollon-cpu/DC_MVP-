import { useEffect, useRef, useState } from 'react';
import { api } from '../../../services/api';
import { CERTIFICATE_TYPES } from './CertificatePolicy';
import type { DrugItem } from './Forms/prescriptionTypes';
import type { PriceItem, PaymentMode, InstallmentItem } from '../store/useAccountingStore';
import { normalizeStructuredAccountingItems } from './AccountingOdontogramSourcePolicy';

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
    operation.current=true;setBusy(true);setProblem(false);setConfirm(false);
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
        setRevision(row.revision);setExisting(true);setSaved(atStart);setMessage('Brouillon enregistré sur le serveur local.');
      }else{
        if(latest.current!==atStart){
          setProblem(true);setMessage('La saisie a changé pendant la reprise. Aucun remplacement effectué.');return;
        }
        restore.current(parsed);
        setRevision(row.revision);setSaved(canonical(parsed));setExisting(true);
        setMessage('Brouillon repris. Vérifiez l’auteur et le contenu avant toute émission.');
      }
    }catch{
      if(!controller.signal.aborted){setProblem(true);setMessage('Opération non confirmée. Votre saisie est conservée.');}
    }finally{
      if(!controller.signal.aborted){operation.current=false;setBusy(false);}
    }
  };
  return (
    <section data-testid={kind+"-draft-controls-v15"} className="mb-3 shrink-0 rounded-2xl border border-border-main bg-card p-3 space-y-2" aria-label="Brouillon privé">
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
