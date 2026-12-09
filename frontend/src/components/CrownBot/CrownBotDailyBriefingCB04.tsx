import { useEffect, useRef, useState } from 'react';
import { api, DESKTOP_SESSION_EXIT_EVENT } from '../../services/api';
import { useAuthStore } from '../../stores/useAuthStore';

const SOURCES = ['agenda', 'finance', 'lab'] as const;
type Source = typeof SOURCES[number];
const PATHS: Record<Source,string> = {
  agenda: '/intelligence/briefing-cb04',
  finance: '/intelligence/briefing-cb04-debts',
  lab: '/intelligence/briefing-cb04-lab',
};
const TITLES: Record<Source,string> = { agenda:'Agenda', finance:'Impayés du jour', lab:'Laboratoire' };
const AGENDA: Record<string,string> = {
  'PRÉVU':'Prévus', EN_S_ATTENTE:'En salle d’attente', EN_FAUTEUIL:'Au fauteuil',
  'TERMINÉ':'Terminés', 'ANNULÉ':'Annulés', EN_ATTENTE_DEMANDE:'Demandes en attente',
  EN_ATTENTE_CONFIRM:'Confirmations en attente', 'CONFIRMÉ':'Confirmés',
  'REFUSÉ':'Refusés', 'EXPIRÉ':'Expirés', ABSENT:'Absents',
};
const LAB: Record<string,string> = {
  PRESCRIPTION:'Prescrits', SENT:'Envoyés', IN_PROGRESS:'En cours', TRY_IN:'Essayage', READY:'Prêts',
};
type Snapshot = { date:string; asOf:string; rows: [string,string][] };
type Result = { kind:'ready'; snapshot:Snapshot } | { kind:'unavailable'|'denied'|'disabled' };
type Results = Partial<Record<Source,Result>>;
const object = (v:unknown): v is Record<string,unknown> => !!v && typeof v==='object' && !Array.isArray(v);
const count = (v:unknown): v is number => typeof v==='number' && Number.isSafeInteger(v) && v>=0;
const exact = (v:Record<string,unknown>,keys:string[]) => Object.keys(v).length===keys.length && keys.every(k=>Object.hasOwn(v,k));
const money = new Intl.NumberFormat('fr-MA',{style:'currency',currency:'MAD',maximumFractionDigits:2});
const statusRows = (v:unknown,labels:Record<string,string>,total:unknown): [string,string][] | null => {
  if (!object(v) || !count(total)) return null;
  let sum=0;
  const rows: [string,string][]=[];
  for (const [key,n] of Object.entries(v)) {
    if (!Object.hasOwn(labels,key) || !count(n) || n===0) return null;
    sum+=n; rows.push([labels[key],String(n)]);
  }
  return sum===total ? rows : null;
};
export function parseBriefingCB04(source:Source,raw:unknown):Snapshot|null {
  if (!object(raw)) return null;
  const {date,as_of:asOf}=raw;
  if (typeof date!=='string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)
      || typeof asOf!=='string'
      || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(asOf)
      || !asOf.startsWith(date+'T') || !Number.isFinite(Date.parse(asOf))
      || !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0,10)!==date) return null;
  const common=['date','as_of','source'];
  let rows: [string,string][];
  if (source==='agenda') {
    if (raw.source!=='appointments' || !exact(raw,[...common,'total_appointments','status_counts'])) return null;
    const statuses=statusRows(raw.status_counts,AGENDA,raw.total_appointments);
    if (!statuses) return null;
    rows=[['Rendez-vous (tous statuts)',String(raw.total_appointments)],...statuses];
  } else if (source==='finance') {
    if (raw.source!=='active_acts_visible_payments' || !exact(raw,[...common,'eligible_patients','patients_with_debt','patients_without_billing_basis','total_known_due'])) return null;
    const {eligible_patients:e,patients_with_debt:d,patients_without_billing_basis:u,total_known_due:m}=raw;
    if (!count(e)||!count(d)||!count(u)||d+u>e||typeof m!=='number'||!Number.isFinite(m)||m<0||(d===0)!==(m===0)) return null;
    rows=[['Patients concernés',String(e)],['Patients avec impayé',String(d)],['Sans base de facturation',String(u)],['Solde connu',money.format(m)]];
  } else {
    if (raw.source!=='lab_jobs'||!exact(raw,[...common,'total_open_jobs','status_counts','unassigned_open_jobs','remake_open_jobs'])) return null;
    const {total_open_jobs:t,unassigned_open_jobs:u,remake_open_jobs:r}=raw;
    if (!count(t)||!count(u)||!count(r)||u>t||r>t) return null;
    const statuses=statusRows(raw.status_counts,LAB,t);
    if (!statuses) return null;
    rows=[['Travaux ouverts',String(t)],...statuses,['Sans laboratoire affecté',String(u)],['Reprises',String(r)]];
  }
  return {date,asOf,rows};
}
const liveScope=()=>{
  const {user,isAuthenticated}=useAuthStore.getState();
  return user&&isAuthenticated?JSON.stringify([user.id,user.employer_id,user.role,user.permissions]):null;
};
const ERRORS: Record<Exclude<Result['kind'],'ready'>,string>={
  denied:'Accès non autorisé.', disabled:'Source désactivée ou indisponible.', unavailable:'Source indisponible. Réessayez manuellement.',
};
const codeOf=(e:unknown)=>(e as {response?:{status?:number}})?.response?.status;

export function CrownBotDailyBriefingCB04({onExpandedChange}: {onExpandedChange?: (expanded:boolean)=>void} = {}) {
  const [open,setOpen]=useState(false);
  const [busy,setBusy]=useState(false);
  const [results,setResults]=useState<Results>({});
  const [message,setMessage]=useState('');
  const [sessionEnded,setSessionEnded]=useState(false);
  const active=useRef<AbortController|null>(null);
  const loadButton=useRef<HTMLButtonElement>(null);
  useEffect(()=>{
    let scope=liveScope();
    const reset=()=>{
      active.current?.abort(); active.current=null;
      setResults({});setBusy(false);setOpen(false);setMessage('');onExpandedChange?.(false);
    };
    const unsubscribe=useAuthStore.subscribe(()=>{
      const next=liveScope();
      if(next!==scope){scope=next;reset();}
    });
    const exit=()=>{reset();setSessionEnded(true);};
    window.addEventListener(DESKTOP_SESSION_EXIT_EVENT,exit);
    return ()=>{active.current?.abort();active.current=null;unsubscribe();window.removeEventListener(DESKTOP_SESSION_EXIT_EVENT,exit);onExpandedChange?.(false);};
  },[onExpandedChange]);
  const load=async()=>{
    const scope=liveScope();
    if(!scope||sessionEnded||active.current)return;
    const controller=new AbortController();
    active.current=controller;
    setResults({});setMessage('');setOpen(true);setBusy(true);onExpandedChange?.(true);
    try {
      const entries=await Promise.all(SOURCES.map(async(source):Promise<[Source,Result| 'locked']>=>{
        try {
          const response=await api.get<unknown>(PATHS[source],{
            signal:controller.signal,
            validateStatus:status=>status===200||status===403||status===404||status===503,
          });
          if(response.status===403)return [source,{kind:'denied'}];
          if(response.status===404)return [source,{kind:'disabled'}];
          if(response.status!==200)return [source,{kind:'unavailable'}];
          const snapshot=parseBriefingCB04(source,response.data);
          return [source,snapshot?{kind:'ready',snapshot}:{kind:'unavailable'}];
        } catch(e) {
          const code=codeOf(e);
          return [source,code===401||code===402||code===423?'locked':{kind:'unavailable'}];
        }
      }));
      if(active.current!==controller||controller.signal.aborted||liveScope()!==scope)return;
      if(entries.some(([,r])=>r==='locked')){
        setResults({});setMessage('Session ou poste verrouillé. Aucune donnée affichée.');return;
      }
      const next:Results={};
      for(const [source,r] of entries)if(r!=='locked')next[source]=r;
      setResults(next);
    } finally {
      if(active.current===controller){active.current=null;setBusy(false);}
    }
  };
  const announcement=busy?'Chargement du briefing…':open&&!message&&Object.keys(results).length
    ? ['Briefing chargé.',...SOURCES.flatMap(source=>{
      const result=results[source];
      return result&&result.kind!=='ready'?[TITLES[source]+': '+ERRORS[result.kind]]:[];
    })].join(' '):'';
  const close=()=>{
    active.current?.abort();active.current=null;
    setBusy(false);setResults({});setMessage('');setOpen(false);onExpandedChange?.(false);loadButton.current?.focus();
  };
  return <section aria-label="Briefing du jour" className={`${open ? "flex min-h-0 flex-1 flex-col" : "shrink-0"} min-w-0 border-b border-border-main bg-card px-3 ${open ? "py-1" : "py-2"}`}>
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
      <div className="min-w-0"><h4 className="text-sm font-bold text-slate-900 dark:text-slate-100">Briefing du jour</h4>
        <p className="text-xs text-slate-600 dark:text-slate-300">Lecture seule · données du cabinet</p></div>
      <div className="flex flex-wrap gap-2">
        <button type="button" ref={loadButton} disabled={sessionEnded} aria-disabled={busy||sessionEnded} onClick={()=>void load()} className="min-h-11 rounded-lg bg-primary px-3 text-xs font-semibold text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-60 aria-disabled:opacity-60">{open?'Actualiser':'Charger le briefing'}</button>
        {open&&<button type="button" onClick={close} className="min-h-11 rounded-lg border border-border-main px-3 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">Fermer le briefing</button>}
      </div>
    </div>
    <p role="status" aria-live="polite" aria-atomic="true" className="sr-only">{announcement}</p>
    {open&&<div className="mt-1 min-h-0 flex-1 overflow-y-auto space-y-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary" tabIndex={0} role="region" aria-label="Résultats du briefing" aria-busy={busy}>
      {busy&&<p className="text-sm">Chargement du briefing…</p>}
      {message&&<p role="alert" className="text-sm">{message}</p>}
      <div data-cb04-source-grid className="grid items-start gap-2" style={{gridTemplateColumns:'repeat(auto-fit, minmax(min(100%, 15rem), 1fr))'}}>
      {SOURCES.map(source=>{
        const result=results[source];
        if(!result)return null;
        return <section key={source} aria-label={TITLES[source]} className="min-w-0 rounded-lg border border-border-main p-2">
          <h5 className="text-sm font-semibold">{TITLES[source]}</h5>
          {result.kind==='ready'?<>
            <p className="break-words text-xs text-slate-600 dark:text-slate-300">Source : {TITLES[source]} · <time dateTime={result.snapshot.asOf}>{result.snapshot.asOf.slice(0,16).replace('T',' ')} ({result.snapshot.asOf.slice(-6)==='Z'?'UTC':result.snapshot.asOf.endsWith('Z')?'UTC':result.snapshot.asOf.slice(-6)})</time></p>
            <dl className="mt-1">{result.snapshot.rows.map(([label,value])=><div key={label} className="flex flex-wrap justify-between gap-x-2 leading-4"><dt className="min-w-0 break-words text-xs leading-4">{label}</dt><dd className="text-sm leading-4 font-semibold tabular-nums break-all">{value}</dd></div>)}</dl>
          </>:<p className="text-xs">{ERRORS[result.kind]}</p>}
        </section>;
      })}
      </div>
      <p className="text-xs text-slate-600 dark:text-slate-300">Les échéances laboratoire ne sont pas évaluées.</p>
    </div>}
  </section>;
}
