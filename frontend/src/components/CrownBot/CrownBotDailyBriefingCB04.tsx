import { useEffect, useRef, useState } from 'react';
import { OfflineQueueBriefingSlot } from '../mobile/OfflineQueueViewer';
import { api, DESKTOP_SESSION_EXIT_EVENT } from '../../services/api';
import { useAuthStore } from '../../stores/useAuthStore';
import { parseBriefingCB04, type Snapshot, type Source } from './cb04BriefingProjection';
import { createCB04Notifications, type CB04Notification } from './cb04Notifications';
export { parseBriefingCB04 } from './cb04BriefingProjection';

const BASE_SOURCES:Source[] = ['agenda', 'finance', 'lab'];
const deadlineFlag=()=>import.meta.env.VITE_CROWN_BOT_CB04_LAB_DEADLINES_ENABLED==='true';
const PATHS: Record<Source,string> = {
  agenda: '/intelligence/briefing-cb04',
  finance: '/intelligence/briefing-cb04-debts',
  lab: '/intelligence/briefing-cb04-lab',
  deadlines: '/intelligence/briefing-cb04-lab-deadlines',
};
const TITLES: Record<Source,string> = { agenda:'Agenda', finance:'Impayés du jour', lab:'Laboratoire', deadlines:'Échéances laboratoire' };
type Result = { kind:'ready'; snapshot:Snapshot } | { kind:'unavailable'|'denied'|'disabled' };
type Results = Partial<Record<Source,Result>>;
const liveScope=()=>{
  const {user,isAuthenticated}=useAuthStore.getState();
  return user&&isAuthenticated?JSON.stringify([user.id,user.employer_id,user.role,user.permissions]):null;
};
const ERRORS: Record<Exclude<Result['kind'],'ready'>,string>={
  denied:'Accès non autorisé.', disabled:'Source désactivée ou indisponible.', unavailable:'Source indisponible. Réessayez manuellement.',
};
const notificationFlag=()=>import.meta.env.VITE_CROWN_BOT_CB04_NOTIFICATIONS_ENABLED==='true';
const NOTICE_LABELS: Record<CB04Notification['kind'],string>={
  waiting:'Rendez-vous en salle d’attente',debts:'Patients avec impayé',unassigned:'Travaux sans laboratoire affecté',overdue:'Travaux labo en retard vérifié',due_today:'Travaux labo à échéance aujourd’hui',
};
const NOTICE_SOURCES: Record<CB04Notification['kind'],Source>={waiting:'agenda',debts:'finance',unassigned:'lab',overdue:'deadlines',due_today:'deadlines'};
const codeOf=(e:unknown)=>(e as {response?:{status?:number}})?.response?.status;

export function CrownBotDailyBriefingCB04({onExpandedChange}: {onExpandedChange?: (expanded:boolean)=>void} = {}) {
  const [open,setOpen]=useState(false);
  const [busy,setBusy]=useState(false);
  const [results,setResults]=useState<Results>({});
  const [message,setMessage]=useState('');
  const [sessionEnded,setSessionEnded]=useState(false);
  const active=useRef<AbortController|null>(null);
  const loadButton=useRef<HTMLButtonElement>(null);
  const notificationToggle=useRef<HTMLInputElement>(null);
  const [notificationEngine]=useState(createCB04Notifications);
  const [notificationOptIn,setNotificationOptIn]=useState(false);
  const [notifications,setNotifications]=useState<CB04Notification[]>([]);
  const enabled=notificationFlag();
  const deadlinesEnabled=deadlineFlag();
  const SOURCES:Source[]=deadlinesEnabled?[...BASE_SOURCES,'deadlines']:BASE_SOURCES;
  const resetNotifications=()=>{
    notificationEngine.endSession();
    setNotificationOptIn(false);
    setNotifications([]);
  };
  const toggleNotifications=(value:boolean)=>{
    const scope=liveScope();
    if(!enabled||!scope||sessionEnded||busy||message)return;
    notificationEngine.setContext(scope);
    notificationEngine.setOptIn(value);
    setNotificationOptIn(value);
    setNotifications([]);
  };
  useEffect(()=>{
    let scope=liveScope();
    const reset=()=>{
      active.current?.abort(); active.current=null;
      notificationEngine.endSession();setNotificationOptIn(false);setNotifications([]);
      setResults({});setBusy(false);setOpen(false);setMessage('');onExpandedChange?.(false);
    };
    const unsubscribe=useAuthStore.subscribe(()=>{
      const next=liveScope();
      if(next!==scope){scope=next;reset();}
    });
    const exit=()=>{reset();setSessionEnded(true);};
    window.addEventListener(DESKTOP_SESSION_EXIT_EVENT,exit);
    return ()=>{active.current?.abort();active.current=null;notificationEngine.endSession();unsubscribe();window.removeEventListener(DESKTOP_SESSION_EXIT_EVENT,exit);onExpandedChange?.(false);};
  },[onExpandedChange,notificationEngine]);
  const load=async()=>{
    const scope=liveScope();
    if(!scope||sessionEnded||active.current)return;
    const controller=new AbortController();
    active.current=controller;
    notificationEngine.setContext(scope);
    const ticket=enabled?notificationEngine.begin():null;
    setNotifications([]);
    // Keep only current, authorized, validated responses in this request's local closure.
    const payload:Partial<Record<Source,unknown>>={};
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
          if(ticket&&snapshot)payload[source]=response.data;
          return [source,snapshot?{kind:'ready',snapshot}:{kind:'unavailable'}];
        } catch(e) {
          const code=codeOf(e);
          return [source,code===401||code===402||code===423?'locked':{kind:'unavailable'}];
        }
      }));
      if(active.current!==controller||controller.signal.aborted||liveScope()!==scope)return;
      if(entries.some(([,r])=>r==='locked')){
        resetNotifications();setResults({});setMessage('Session ou poste verrouillé. Aucune donnée affichée.');return;
      }
      const next:Results={};
      for(const [source,r] of entries)if(r!=='locked')next[source]=r;
      setResults(next);
      if(ticket)setNotifications(notificationEngine.complete(ticket,payload));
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
    resetNotifications();
    setBusy(false);setResults({});setMessage('');setOpen(false);onExpandedChange?.(false);loadButton.current?.focus();
  };
  return <section aria-label="Briefing du jour" className={`${open ? "flex min-h-0 flex-1 flex-col" : "shrink-0"} min-w-0 border-b border-border-main bg-card px-3 ${open ? "py-1" : "py-2"}`}>
    <OfflineQueueBriefingSlot />
    <div data-cb04-briefing-header className={`flex shrink-0 flex-wrap items-center justify-between ${open ? "gap-1" : "gap-2"}`}>
      <div className={open ? "min-w-0 flex-[1_1_9rem]" : "min-w-0"}><h4 className="text-sm font-bold text-slate-900 dark:text-slate-100">Briefing du jour</h4>
        <p className="text-xs text-slate-600 dark:text-slate-300">Lecture seule · données du cabinet</p></div>
      <div className={open ? "flex max-w-full shrink-0 flex-wrap gap-1" : "flex flex-wrap gap-2"}>
        <button type="button" ref={loadButton} disabled={sessionEnded} aria-disabled={busy||sessionEnded} onClick={()=>void load()} className="min-h-11 rounded-lg bg-primary px-3 text-xs font-semibold text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-60 aria-disabled:opacity-60">{open?'Actualiser':'Charger le briefing'}</button>
        {open&&<button type="button" aria-label="Fermer le briefing" onClick={close} className="min-h-11 min-w-11 rounded-lg border border-border-main px-3 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">Fermer</button>}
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
      {enabled&&!message&&!sessionEnded&&<section aria-label="Notifications du briefing" className="rounded-lg border border-border-main p-2 space-y-1">
        <label className="flex min-h-11 items-center gap-2 text-xs font-semibold">
          <input ref={notificationToggle} type="checkbox" checked={notificationOptIn} disabled={busy}
            onChange={event=>toggleNotifications(event.target.checked)} className="h-5 w-5 shrink-0"/>
          Notifications de cette consultation
        </label>
        <p className="text-xs text-slate-600 dark:text-slate-300">Sur actualisation manuelle uniquement. Préférences et marqueurs effacés à la fermeture.</p>
        {notificationOptIn&&!busy&&notifications.length===0&&<p className="text-xs">Aucune notification affichée. Actualisez pour consulter les données autorisées.</p>}
        {notificationOptIn&&!busy&&notifications.length>0&&<div data-cb04-notice-grid className="grid items-start gap-2" style={{gridTemplateColumns:'repeat(auto-fit, minmax(min(100%, 15rem), 1fr))'}}>
        {notifications.map(notice=><div key={notice.kind} role="group" aria-label={NOTICE_LABELS[notice.kind]} className="min-w-0 rounded-md border border-border-main p-2 flex flex-wrap items-center gap-x-2 gap-y-1">
          <div data-cb04-notice-copy className="min-w-0 flex-[1_1_10rem] space-y-1">
          <p className="text-sm font-semibold break-words">{NOTICE_LABELS[notice.kind]} : {notice.count}</p>
          <p className="text-xs text-slate-600 dark:text-slate-300 break-words">Source : {TITLES[NOTICE_SOURCES[notice.kind]]} · <time dateTime={notice.asOf}>{notice.asOf}</time> · {notice.marker==='seen'?'Vu':'Nouveau'}</p>
          </div>
          <div data-cb04-notice-actions className="flex max-w-full shrink-0 flex-wrap gap-2">
            <button type="button" aria-label={'Marquer vu : '+NOTICE_LABELS[notice.kind]} aria-pressed={notice.marker==='seen'}
              onClick={()=>setNotifications(notificationEngine.mark(notice.kind,'seen'))}
              className="min-h-11 min-w-11 rounded-lg border border-border-main px-3 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">Vu</button>
            <button type="button" aria-label={'Masquer : '+NOTICE_LABELS[notice.kind]}
              onClick={()=>{setNotifications(notificationEngine.mark(notice.kind,'hidden'));notificationToggle.current?.focus();}}
              className="min-h-11 min-w-11 rounded-lg border border-border-main px-3 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">Masquer</button>
          </div>
        </div>)}
        </div>}
      </section>}
      <p className="text-xs text-slate-600 dark:text-slate-300">{deadlinesEnabled?"Les échéances non vérifiées ne déclenchent aucune alerte.":"Les échéances laboratoire ne sont pas évaluées."}</p>
    </div>}
  </section>;
}
