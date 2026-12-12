import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Bot, CalendarDays, Search, ShieldCheck, WifiOff, ArrowUpRight, Loader2, X, LockKeyhole } from 'lucide-react';
import { mobileApiFetch } from '../../../../services/zka/mobileApi';
import { MobileStorage } from '../../../../services/zka/MobileStorage';
import { CryptoService } from '../../../../services/zka/CryptoService';

type Props = { isOnline: boolean; agenda: boolean; patients: boolean; ready: boolean };
type Agenda = { date: string; as_of: string; total_appointments: number; status_counts: Record<string, number> };
type Patient = { id: number; nom: string; prenom: string; numero_dossier: string | null };
type Result = { status: 'read' | 'clarification' | 'refused'; intent: string | null; executable: false; agenda?: Agenda; patient?: Patient };
const labels: Record<string, string> = {
  'PRÉVU': 'Prévus', 'CONFIRMÉ': 'Confirmés', 'EN_S_ATTENTE': 'En attente',
  'EN_FAUTEUIL': 'En cours', 'TERMINÉ': 'Terminés', 'ANNULÉ': 'Annulés',
  'EN_ATTENTE_DEMANDE': 'Demandes en attente', 'EN_ATTENTE_CONFIRM': 'À confirmer',
  'REFUSÉ': 'Refusés', 'EXPIRÉ': 'Expirés', 'ABSENT': 'Absents',
};
const dateLabel = (day: string) => new Intl.DateTimeFormat('fr-FR', {
  dateStyle: 'full', timeZone: 'UTC',
}).format(new Date(day + 'T12:00:00Z'));
const countValid = (v: unknown): v is number => Number.isSafeInteger(v) && Number(v) >= 0;

function decodeResult(raw: unknown): Result {
  if (!raw || typeof raw !== 'object') throw Error('invalid');
  const p = raw as Result;
  if (p.executable !== false || !['read', 'clarification', 'refused'].includes(p.status)
      || Object.keys(p).some(k => !['status', 'intent', 'executable', 'agenda', 'patient'].includes(k))) throw Error('invalid');
  if (p.status !== 'read') {
    if (p.agenda || p.patient) throw Error('invalid');
    return p;
  }
  if (p.intent === 'AGENDA_READ' && p.agenda && !p.patient) {
    const a = p.agenda;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(a.date) || !Number.isFinite(Date.parse(a.date))
        || typeof a.as_of !== 'string' || !Number.isFinite(Date.parse(a.as_of))
        || !countValid(a.total_appointments) || !a.status_counts || typeof a.status_counts !== 'object'
        || Object.entries(a.status_counts).some(([key,n]) => !Object.hasOwn(labels,key) || !countValid(n))
        || Object.values(a.status_counts).reduce((sum,n) => sum+n,0) !== a.total_appointments) throw Error('invalid');
    return p;
  }
  if (p.intent === 'PATIENT_LOOKUP' && p.patient && !p.agenda) {
    const x = p.patient;
    if (!countValid(x.id) || x.id === 0 || typeof x.nom !== 'string' || typeof x.prenom !== 'string'
        || (x.numero_dossier !== null && typeof x.numero_dossier !== 'string')) throw Error('invalid');
    return p;
  }
  throw Error('invalid');
}

const actionClass = 'box-border w-full max-w-full min-h-[48px] min-w-[44px] rounded-xl border border-glass-border bg-background px-3 py-3 text-left text-sm font-semibold text-text-main focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-ink disabled:opacity-50';
export function BotView({ isOnline, agenda, patients, ready }: Props) {
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<Result | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(document.visibilityState !== 'visible');
  const [locked, setLocked] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const generation = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const expiry = useRef<number | undefined>(undefined);
  const inputRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLElement>(null);
  const blockReason = !isOnline ? 'offline' : hidden ? 'hidden' : locked ? 'locked' : unavailable ? 'inactive' : !ready ? 'rights-pending' : !agenda && !patients ? 'no-grants' : null;
  const usable = blockReason === null;

  function clear() {
    generation.current += 1;
    controller.current?.abort();
    window.clearTimeout(expiry.current);
    setResult(null); setQuery(''); setMessage(''); setBusy(false);
  }
  useEffect(() => {
    clear();
    // Every authorization/connection transition invalidates previous results.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, isOnline, agenda, patients]);
  useEffect(() => {
    const visibility = () => { setHidden(document.visibilityState !== 'visible'); clear(); };
    const offline = () => clear();
    const lock = () => { clear(); setLocked(true); };
    document.addEventListener('visibilitychange', visibility);
    window.addEventListener('offline', offline);
    window.addEventListener('pagehide', offline);
    window.addEventListener('digitalcrown:mobile-biometric-locked', lock);
    return () => {
      generation.current += 1; controller.current?.abort(); window.clearTimeout(expiry.current);
      document.removeEventListener('visibilitychange', visibility);
      window.removeEventListener('offline', offline);
      window.removeEventListener('pagehide', offline);
      window.removeEventListener('digitalcrown:mobile-biometric-locked', lock);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit(text: string) {
    if (!usable || busy || !navigator.onLine || !text.trim()) return;
    clear();
    const id = generation.current;
    const abort = new AbortController(); controller.current = abort;
    const timeout = window.setTimeout(() => abort.abort(), 10000);
    setBusy(true);
    try {
      const creds = await MobileStorage.getCredentials();
      if (!creds || !creds.masterKey || abort.signal.aborted) throw Error('session');
      const response = await mobileApiFetch('/bot/workflows/preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ utterance: text.trim() }), cache: 'no-store', signal: abort.signal,
      });
      if (id !== generation.current) return;
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        if (id !== generation.current) return;
        if (response.status === 401 || response.status === 423) {
          setLocked(true); setMessage('Session indisponible. Réouvrez Pocket pour vérifier votre accès.');
        } else if (response.status === 404 && body?.detail === 'Not found') {
          setUnavailable(true); setMessage('Assistant non activé dans ce cabinet.');
        } else if (response.status === 404) setMessage('Aucun dossier accessible ne correspond.');
        else if (response.status === 403) setMessage('Vous ne disposez pas de cette autorisation.');
        else setMessage('Consultation indisponible. Réessayez manuellement.');
        return;
      }
      const raw = await response.json();
      if (!raw || typeof raw.payload !== 'string' || Object.keys(raw).length !== 1) throw Error('invalid');
      const next = decodeResult(await CryptoService.decryptPayload(raw.payload, creds.masterKey));
      if (id !== generation.current || abort.signal.aborted || !navigator.onLine || document.visibilityState !== 'visible') return;
      setResult(next);
      expiry.current = window.setTimeout(() => {
        if (id === generation.current) {
          clear(); setMessage('Consultation expirée. Lancez une nouvelle recherche.');
        }
      }, 30000);
    } catch {
      if (id === generation.current) setMessage('Consultation interrompue. Réessayez manuellement.');
    } finally {
      window.clearTimeout(timeout);
      if (id === generation.current) setBusy(false);
    }
  }
  const onSubmit = (e: FormEvent) => { e.preventDefault(); void submit(query); };
  const visible = usable && result && ((result.intent === 'AGENDA_READ' && agenda) || (result.intent === 'PATIENT_LOOKUP' && patients) || result.status === 'refused') ? result : null;
  useEffect(() => {
    if (!visible) return;
    // Bring the fresh consultation into view without moving focus on unrelated renders.
    const target = resultRef.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: 'start', behavior: 'auto' });
  }, [visible]);
  return (
    <section data-mobile-assistant data-cb06-state={busy ? 'loading' : !usable ? 'blocked' : visible?.status ?? 'ready'} data-cb06-block-reason={blockReason ?? undefined} aria-labelledby="cb06-title" className="box-border w-full max-w-full min-w-0 space-y-4 pb-8 pt-2 [overflow-wrap:anywhere]">
      <header className="box-border min-w-0 max-w-full rounded-[22px] border border-glass-border bg-card p-[12px] shadow-sm">
        <div className="flex min-w-0 items-center gap-[8px]">
          <div className="grid h-[36px] w-[36px] shrink-0 place-items-center rounded-xl bg-primary/10 text-primary-ink"><Bot size={23} aria-hidden="true" /></div>
          <div className="min-w-0 flex-1">
            <h1 id="cb06-title" className="text-lg font-black tracking-tight text-text-main">Crown Bot</h1>
            <span className="inline-flex max-w-full items-center gap-[6px] text-xs font-semibold text-text-muted"><ShieldCheck size={15} className="shrink-0" aria-hidden="true" /> Lecture seule</span>
          </div>
        </div>
        <p className="mt-[6px] text-sm leading-snug text-text-main">Agenda et dossiers, sans modification.</p>
      </header>
      {!usable && <div className="flex items-start gap-3 rounded-2xl border border-glass-border bg-card p-4 text-sm text-text-main" role="status">{isOnline ? <LockKeyhole size={20} className="shrink-0" aria-hidden="true" /> : <WifiOff size={20} className="shrink-0" aria-hidden="true" />}<span>{!isOnline ? 'Hors ligne. Aucun résultat conservé ni demande mise en attente.' : hidden ? 'Consultation suspendue tant que Pocket est en arrière-plan.' : locked ? 'Session verrouillée ou expirée. Réouvrez Pocket.' : unavailable ? 'Assistant non activé dans ce cabinet.' : !ready ? 'Vérification des droits en cours ou indisponible.' : 'Aucune consultation autorisée.'}</span></div>}
      <div aria-live="polite" aria-atomic="true" className={!message && !busy && !visible ? 'hidden' : undefined}>
        {message && <p className="rounded-2xl border border-glass-border bg-card p-4 text-sm text-text-main">{message}</p>}
        {busy && <p className="rounded-2xl border border-glass-border bg-card p-4 text-sm text-text-main">Lecture sécurisée en cours…</p>}
        {visible && <article ref={resultRef} tabIndex={-1} aria-labelledby="cb06-result-title" data-cb06-result className="scroll-mt-4 rounded-[22px] border border-glass-border bg-card p-4 shadow-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-ink">
          <div className="flex min-w-0 items-center justify-between gap-3"><h2 id="cb06-result-title" className="min-w-0 text-base font-bold text-text-main">{visible.agenda ? 'Résumé de l’agenda' : visible.patient ? 'Dossier identifié' : visible.status === 'refused' ? 'Demande non prise en charge' : 'Demande à préciser'}</h2><button type="button" aria-label="Effacer le résultat" onClick={clear} className="grid min-h-[48px] min-w-[48px] shrink-0 place-items-center rounded-xl border border-glass-border text-text-main focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-ink"><X size={18} aria-hidden="true" /></button></div>
          {visible.agenda && <div className="mt-3 space-y-3"><p className="text-sm capitalize text-text-main">{dateLabel(visible.agenda.date)}</p><p className="text-3xl font-black tabular-nums text-text-main">{visible.agenda.total_appointments} <span className="text-base font-semibold">rendez-vous</span></p><dl className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,8rem),1fr))] gap-2">{Object.entries(visible.agenda.status_counts).map(([key, n]) => <div key={key} className="flex min-w-0 justify-between gap-2 rounded-xl bg-background p-3 text-sm text-text-main"><dt className="break-words">{labels[key]}</dt><dd className="font-bold tabular-nums">{n}</dd></div>)}</dl></div>}
          {visible.patient && <div className="mt-3 space-y-2 break-words text-text-main"><p className="text-xl font-bold">{visible.patient.prenom} {visible.patient.nom}</p><p className="text-sm">Dossier : {visible.patient.numero_dossier ?? 'Non renseigné'}</p></div>}
          {visible.status === 'clarification' && <p className="mt-3 text-sm text-text-main">{visible.intent === 'AGENDA_READ' ? 'Précisez aujourd’hui, demain ou une date AAAA-MM-JJ.' : 'Précisez un numéro de dossier unique.'}</p>}
          {visible.status === 'refused' && <p className="mt-3 text-sm text-text-main">Cette demande sort du périmètre de consultation. Aucun changement effectué.</p>}
          <p className="mt-4 border-t border-glass-border pt-3 text-xs text-text-muted">Résultat temporaire · Effacé après 30 secondes ou à la perte de connexion.</p>
        </article>}
      </div>
      <div className="box-border min-w-0 max-w-full rounded-[22px] border border-glass-border bg-card p-4 shadow-sm">
        <h2 className="text-base font-bold text-text-main">Consultation rapide</h2>
        <div className="mt-3 grid grid-cols-[repeat(auto-fit,minmax(min(100%,8rem),1fr))] gap-2">
          {agenda && <button type="button" disabled={!usable || busy} onClick={() => void submit("agenda aujourd'hui")} className={actionClass}><span className="flex min-w-0 items-center gap-2"><CalendarDays size={18} className="shrink-0 text-primary-ink" aria-hidden="true" /> Agenda du jour</span></button>}
          {agenda && <button type="button" disabled={!usable || busy} onClick={() => void submit('agenda demain')} className={actionClass}><span className="flex min-w-0 items-center gap-2"><CalendarDays size={18} className="shrink-0 text-primary-ink" aria-hidden="true" /> Agenda de demain</span></button>}
          {patients && <button type="button" disabled={!usable || busy} onClick={() => { clear(); setQuery('dossier '); inputRef.current?.focus(); }} className={actionClass + ' col-span-full'}><span className="flex min-w-0 items-center gap-2"><Search size={18} className="shrink-0 text-primary-ink" aria-hidden="true" /> Rechercher un dossier</span></button>}
        </div>
        <form onSubmit={onSubmit} className="mt-4 space-y-2">
          <label htmlFor="cb06-query" className="text-sm font-semibold text-text-main">Votre demande</label>
          <input ref={inputRef} id="cb06-query" value={query} onChange={e => { const value = e.target.value; clear(); setQuery(value); }} maxLength={160} disabled={!usable || busy} autoComplete="off" spellCheck={false} aria-describedby="cb06-help" placeholder={agenda ? 'Ex. : agenda demain' : 'Ex. : dossier 123'} className="box-border block w-full max-w-full min-w-0 min-h-[48px] rounded-xl border border-text-muted bg-background p-3 text-base placeholder:text-text-muted text-text-main focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-ink disabled:opacity-50" />
          <p id="cb06-help" className="text-xs leading-relaxed text-text-muted">Demandes guidées · Aucun historique</p>
          <button type="submit" disabled={!usable || busy || !query.trim()} className="box-border flex min-h-[48px] min-w-[44px] w-full max-w-full scroll-mb-[calc(32px+4rem+env(safe-area-inset-bottom))] items-center justify-center gap-2 rounded-xl bg-primary px-4 py-3 text-sm font-bold text-on-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-ink disabled:opacity-50">{busy ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <ArrowUpRight size={18} aria-hidden="true" />} {busy ? 'Consultation…' : 'Consulter'}</button>
        </form>
      </div>
    </section>
  );
}
