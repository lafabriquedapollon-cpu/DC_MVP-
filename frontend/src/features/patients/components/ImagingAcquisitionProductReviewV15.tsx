import { useEffect, useId, useRef, useState } from 'react';
import { api } from '../../../services/api';

type Review = {
  capture: string; sha256: string; status: 'PENDING' | 'SYNTHETIC_REVIEWED';
  clinical_enabled: false; server_confirmed: false; challenge?: string; byte_size?: number;
};
type TransferReceipt = {asset_id: number; capture: string; sha256: string; status: 'SYNTHETIC_MEDIA_STORED'; clinical_enabled: false; server_confirmed: false};
const valid = (r: Review) => r.clinical_enabled === false && r.server_confirmed === false &&
  /^[0-9a-f]{32}$/.test(r.capture) && /^[0-9a-f]{64}$/.test(r.sha256);
const dateISO = (v: string) => {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(v);
  if (!m) return '';
  const iso = m[3] + '-' + m[2] + '-' + m[1];
  const d = new Date(iso + 'T00:00:00Z');
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0,10) === iso ? iso : '';
};

type SelectedPatient = {id: number; numero_dossier: string; date_naissance: string; nom: string; prenom: string};
export function ImagingAcquisitionProductReviewV15({ patient }: {patient: SelectedPatient}) {
  const patientId = patient.id;
  const expectedDate = patient.date_naissance.slice(0,10);
  const displayDate = expectedDate.split('-').reverse().join('/');
  const route = '/imaging/acquisition/synthetic-review/' + patientId;
  const [row, setRow] = useState<Review | null>(null);
  const [preview, setPreview] = useState('');
  const [visible, setVisible] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [number, setNumber] = useState('');
  const [birth, setBirth] = useState('');
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [generation, setGeneration] = useState(0);
  const [receipt, setReceipt] = useState<TransferReceipt | null>(null);
  const errorId = useId();
  const transferRef = useRef<HTMLButtonElement>(null);
  const refreshRef = useRef<HTMLButtonElement>(null);
  const receiptRef = useRef<HTMLParagraphElement>(null);
  const pendingFocus = useRef<{ target: 'transfer' | 'refresh' | 'receipt'; origin: Element | null } | null>(null);

  // Restore logical focus after a user-triggered request removes or disables its control.
  // Do not steal focus if the user has moved to another control while waiting.
  useEffect(() => {
    if (busy || !pendingFocus.current) return;
    const { target, origin } = pendingFocus.current;
    pendingFocus.current = null;
    const active = document.activeElement;
    if (active !== origin && active !== document.body && active !== document.documentElement) return;
    const next = target === 'transfer' ? transferRef.current : target === 'refresh' ? refreshRef.current : receiptRef.current;
    if (next) {
      next.focus({preventScroll: true});
      // The sticky patient header must not obscure the new logical focus.
      next.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
    }
  }, [busy, row, receipt, error]);

  useEffect(() => {
    const controller = new AbortController();
    let url = '';
    let current = true;
    setRow(null); setReceipt(null); setPreview(''); setLoaded(false); setChecked(false); setNumber(''); setBirth(''); setError('');
    void (async () => {
      try {
        const {data} = await api.get<Review>(route, {signal: controller.signal});
        if (!current || !valid(data)) return;
        setVisible(true); setRow(data);
        if (data.status === 'SYNTHETIC_REVIEWED') return;
        if (data.status !== 'PENDING' || !data.challenge || !data.byte_size) throw Error('review');
        const result = await api.get<Blob>(route + '/preview', {signal: controller.signal,
          responseType: 'blob', headers: {'X-DC-Review-Challenge': data.challenge}});
        if (result.data.type !== 'image/png' || result.data.size !== data.byte_size) throw Error('preview');
        const hash = await crypto.subtle.digest('SHA-256', await result.data.arrayBuffer());
        const hex = Array.from(new Uint8Array(hash), v => v.toString(16).padStart(2,'0')).join('');
        if (hex !== data.sha256) throw Error('integrity');
        if (!current) return;
        url = URL.createObjectURL(result.data); setPreview(url);
      } catch {
        if (current) setError('Revue indisponible. Aucun rattachement confirmé.');
      }
    })();
    return () => {current = false; controller.abort(); if (url) URL.revokeObjectURL(url);};
  }, [route, generation]);

  if (!visible) return null;
  const ready = row?.status === 'PENDING' && !!preview && loaded && number === patient.numero_dossier && dateISO(birth) === expectedDate && checked && !busy && !error;
  const confirm = async () => {
    if (!ready || !row?.challenge) return;
    const origin = document.activeElement;
    setBusy(true); setError('');
    try {
      const {data} = await api.post<Review>(route, {challenge: row.challenge, capture: row.capture,
        sha256: row.sha256, numero_dossier: number, date_naissance: dateISO(birth), confirmed: true});
      if (!valid(data) || data.status !== 'SYNTHETIC_REVIEWED' || data.capture !== row.capture || data.sha256 !== row.sha256) throw Error('receipt');
      if (preview) URL.revokeObjectURL(preview);
      pendingFocus.current = {target: 'transfer', origin};
      setPreview(''); setLoaded(false); setChecked(false); setNumber(''); setBirth(''); setRow(data);
    } catch {pendingFocus.current = {target: 'refresh', origin}; setError('Confirmation non obtenue. Actualisez avant toute nouvelle tentative.');}
    finally {setBusy(false);}
  };
  const transfer = async () => {
    if (busy || row?.status !== 'SYNTHETIC_REVIEWED' || receipt) return;
    const origin = document.activeElement;
    setBusy(true); setError('');
    try {
      // A known 503 is handled in this panel, not by the generic server-error toast.
      // Keep every other status, including authentication and licence failures, on the normal API path.
      const response = await api.post<TransferReceipt>(route + '/transfer', {capture: row.capture, sha256: row.sha256},
        {validateStatus: status => (status >= 200 && status < 300) || status === 503});
      if (response.status !== 200) throw Error('transfer-unavailable');
      const {data} = response;
      if (data.status !== 'SYNTHETIC_MEDIA_STORED' || data.clinical_enabled !== false || data.server_confirmed !== false ||
          !Number.isSafeInteger(data.asset_id) || data.asset_id <= 0 || data.capture !== row.capture || data.sha256 !== row.sha256) throw Error('receipt');
      pendingFocus.current = {target: 'receipt', origin};
      setReceipt(data);
    } catch {pendingFocus.current = {target: 'transfer', origin}; setError('Stockage synthétique non confirmé. Vous pouvez réessayer dans cette session.');}
    finally {setBusy(false);}
  };
  return <section data-b06-review aria-label="Revue acquisition synthétique" className="min-w-0 space-y-3 rounded-xl border border-border-main bg-card p-3 text-text-main">
    <h2 className="text-lg font-bold">{row?.status === 'SYNTHETIC_REVIEWED' ? 'Revue synthétique terminée' : 'Capture en attente de vérification'}</h2>
    <p className="text-sm text-text-muted">Démonstration isolée. Aucun rattachement clinique ni accusé serveur clinique.</p>
    {row?.status === 'SYNTHETIC_REVIEWED' ? <>
      <p role="status" className="text-sm font-semibold text-success">Revue synthétique enregistrée. Acquisition clinique non autorisée.</p>
      {receipt ? <p ref={receiptRef} data-b06-transfer-receipt role="status" tabIndex={-1} className="text-sm font-semibold text-success focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">Stockage de test Media Core vérifié. Aucun rattachement clinique autorisé.</p> :
      <button ref={transferRef} type="button" aria-describedby={error ? errorId : undefined} disabled={busy} onClick={()=>void transfer()} className="min-h-11 rounded-lg px-4 py-2 font-semibold disabled:opacity-50" style={{backgroundColor: 'var(--primary)', color: 'var(--text-on-primary)', transition: 'none'}}>Stocker dans Media Core (test)</button>}
    </> :
    <>
      <div data-b06-review-grid className="grid min-w-0 gap-4 xl:grid-cols-2">
      <div className="min-w-0 space-y-2">
      <h3 className="font-semibold">1. Contrôler l’image</h3>
      {preview && <div className="rounded-xl border border-border-main bg-background p-3"><img src={preview} alt="Capture de test non attribuée" onLoad={()=>setLoaded(true)} onError={()=>{setLoaded(false);setError('Aperçu invalide.');}} className="mx-auto max-h-48 w-full rounded-lg object-contain sm:max-h-56"/></div>}
      <p className="text-sm text-text-muted">Vérifiez l’image avant toute revue.</p>
      </div>
      <div className="min-w-0 space-y-3">
      <h3 className="font-semibold">2. Vérifier l’identité du patient sélectionné</h3>
      <div className="rounded-xl border border-border-main bg-background p-3"><p className="break-words font-semibold">{patient.prenom} {patient.nom}</p><p className="break-words text-sm text-text-muted">Dossier : {patient.numero_dossier} — Naissance : {displayDate}</p></div>
      <p className="text-sm text-text-muted">Ressaisissez les deux identifiants pour éviter une erreur d’attribution.</p>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <label className="text-sm">Numéro de dossier<input className="mt-1 w-full min-h-11 rounded-lg border border-border-main bg-background p-2" value={number} maxLength={20} onChange={e=>setNumber(e.target.value)} /></label>
        <label className="text-sm">Date de naissance (JJ/MM/AAAA)<input className="mt-1 w-full min-h-11 rounded-lg border border-border-main bg-background p-2" value={birth} maxLength={10} placeholder="JJ/MM/AAAA" inputMode="numeric" onChange={e=>{const v=e.target.value.replace(/\D/g,'').slice(0,8);setBirth(v.replace(/^(\d{2})(\d)/,'$1/$2').replace(/^(\d{2}\/\d{2})(\d)/,'$1/$2'));}} /></label>
      </div>
      <label className="flex items-start gap-2 rounded-xl border border-border-main bg-background p-3 text-sm"><input type="checkbox" checked={checked} onChange={e=>setChecked(e.target.checked)}/>Je confirme les deux identifiants et la capture synthétique affichée.</label>
      <button type="button" disabled={!ready} onClick={()=>void confirm()} className="min-h-11 w-full rounded-lg px-4 py-2 font-semibold disabled:opacity-50" style={{backgroundColor: 'var(--primary)', color: 'var(--text-on-primary)', transition: 'none'}}>Confirmer la revue synthétique</button>
      </div>
      </div>
    </>}
    {error && <p id={errorId} role="alert" className="rounded-lg border border-border-main bg-background p-3 text-sm font-medium text-danger">{error}</p>}
    <button ref={refreshRef} type="button" aria-describedby={error ? errorId : undefined} disabled={busy} onClick={()=>setGeneration(v=>v+1)} className="min-h-11 rounded-lg border border-border-main px-3 text-sm">Actualiser la revue</button>
  </section>;
}
