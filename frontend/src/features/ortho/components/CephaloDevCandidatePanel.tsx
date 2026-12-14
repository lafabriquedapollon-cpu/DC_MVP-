import React from 'react';
import { cephaloRepository } from '../cephaloRepository';
import { useOrthoStore } from '../stores/useOrthoStore';

const NOTICE = 'NON CLINIQUE - DONNEES SYNTHETIQUES - NON ARCHIVABLE';
const LABELS: Record<string, string[]> = {
  STEINER_RAW: ['ANB', 'SNA', 'SNB'],
  TWEED_TANGENT_ME: ['FMA', 'FMIA', 'IMPA'],
  TWEED_GO_ME: ['FMA', 'FMIA', 'IMPA'],
};
const hash = (s: unknown): s is string => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s);
type Row = { candidate_method_id: string; label: string; display: string; value: number; unit: string };
type Candidate = { variant: string; presentation_sha256: string; rows: Row[]; graph_sha256: string; source_sha256: string; scope: { patient: string; study: string; revision: number } };
function validate(input: unknown, patient: number, study: number, revision: number): Candidate {
  if (typeof input !== 'object' || input === null) throw Error('V2 absent');
  const d = input as Record<string, any>;
  const labels = typeof d.variant === 'string' ? LABELS[d.variant] : undefined;
  if (d.presentation_contract !== 'DC_DEV_DESKTOP_V2_1' || d.status !== 'LAB_ONLY'
      || d.synthetic_fixture_only !== true || d.notice !== NOTICE || d.final_gate !== 'OPEN'
      || d.clinical_authority !== false || d.clinical_release !== false
      || d.classification_authority !== false || d.archive_permitted !== false
      || d.scope?.patient !== String(patient) || d.scope?.study !== String(study)
      || d.scope?.revision !== revision || !hash(d.presentation_sha256)
      || !hash(d.graph_sha256) || !hash(d.source_sha256) || !labels
      || !Array.isArray(d.rows) || d.rows.length !== 3
      || d.rows.some((r: any) => !r || !labels.includes(r.label)
        || r.candidate_method_id !== 'DC_DEV_' + d.variant + '_' + r.label + '_V2'
        || r.classification_authority !== false || !Number.isFinite(r.value)
        || r.unit !== 'deg' || typeof r.display !== 'string'
        || !/^-?[0-9]+(?:\.[0-9]+)? deg$/.test(r.display)
        || !Array.isArray(r.landmark_refs) || r.landmark_refs.length === 0)
      || new Set(d.rows.map((r: any) => r.label)).size !== 3) throw Error('V2 non concordant');
  return d as Candidate;
}
type Bound = { candidate: Candidate; patient: number; study: number; revision: number; source: unknown; image: string | undefined; localVersion: number };

export const CephaloDevCandidatePanel = ({ patientId }: { patientId: number }) => {
  const currentPatient = useOrthoStore(s => s.patientId);
  const study = useOrthoStore(s => s.analysisId);
  const angles = useOrthoStore(s => s.anglesData);
  const image = useOrthoStore(s => s.imageSrc);
  const localVersion = useOrthoStore(s => s.local.version);
  const sync = useOrthoStore(s => s.syncState);
  // Require the canonical GET's verified projection AND its persisted graph.
  // DEV V2 still has its own server-side source/digest/receipt validation.
  const graph = angles?._evidence_graph_v1;
  const graphRevision = graph?.revision;
  const scientific = angles?.scientific_read_path;
  const revision = graph?.schema_version === 'CEPHALO_EVIDENCE_V1'
    && Number.isSafeInteger(graphRevision) && graphRevision > 0
    && scientific?.authority === 'EVIDENCE_GRAPH_V1'
    && scientific?.active_chain === 'VERIFIED'
    && scientific?.revision === graphRevision
    ? graphRevision : undefined;
  const [loaded, setLoaded] = React.useState<Bound | null>(null);
  const [state, setState] = React.useState<'idle' | 'loading' | 'error'>('idle');
  const [pdf, setPdf] = React.useState<{ bound: Bound; url: string } | null>(null);
  const [pdfState, setPdfState] = React.useState<'idle' | 'loading' | 'error'>('idle');
  const pdfAbort = React.useRef<AbortController | null>(null);

  React.useEffect(() => {
    setLoaded(null);
    setState('idle');
    if (currentPatient !== patientId || !study || !image
        || !Number.isSafeInteger(revision) || revision <= 0) return;
    const abort = new AbortController();
    setState('loading');
    cephaloRepository.getDevCandidate(study, patientId, revision, abort.signal)
      .then(data => {
        if (abort.signal.aborted) return;
        setLoaded({ candidate: validate(data, patientId, study, revision),
          patient: patientId, study, revision, source: angles, image, localVersion });
        setState('idle');
      }).catch(() => { if (!abort.signal.aborted) { setLoaded(null); setState('error'); } });
    return () => abort.abort();
    // Like R23-G4, local landmark edits must invalidate the proof rather than
    // trigger a new read of the old persisted snapshot.
  }, [patientId, currentPatient, study, revision, angles, image]);

  const bound = loaded && loaded.patient === currentPatient && loaded.patient === patientId
    && loaded.study === study && loaded.revision === revision
    && loaded.source === angles && loaded.image === image && loaded.localVersion === localVersion
    && sync !== 'syncing' && sync !== 'error' ? loaded : null;

  React.useEffect(() => {
    setPdf(null);
    setPdfState('idle');
    return () => { pdfAbort.current?.abort(); };
  }, [bound]);
  React.useEffect(() => () => { if (pdf) URL.revokeObjectURL(pdf.url); }, [pdf]);

  const prepare = async () => {
    if (!bound || pdfState === 'loading') return;
    pdfAbort.current?.abort();
    const abort = new AbortController();
    pdfAbort.current = abort;
    setPdf(null);
    setPdfState('loading');
    try {
      const blob = await cephaloRepository.getDevCandidatePDF(bound.study, bound.patient,
        bound.revision, bound.candidate.variant, bound.candidate.presentation_sha256, abort.signal);
      if (abort.signal.aborted) return;
      setPdf({ bound, url: URL.createObjectURL(blob) });
      setPdfState('idle');
    } catch { if (!abort.signal.aborted) setPdfState('error'); }
  };

  return <section data-lot07-dev-candidate aria-label="Candidat V2 non clinique"
      className="mb-4 min-w-0 rounded-xl border border-border-main bg-card p-4 text-text-main">
    <h3 className="text-base font-bold">Candidat céphalométrique V2 — prévisualisation DEV</h3>
    <p className="mt-1 text-sm font-semibold">{NOTICE}</p>
    <p className="mt-1 text-sm text-text-muted">Calculs candidats uniquement. Aucune norme, classification, décision clinique ni archivage.</p>
    {!bound && <p role="status" className="mt-3 text-sm">{state === 'loading' ? 'Lecture de la preuve…'
      : state === 'error' ? 'Lecture V2 refusée ou indisponible.'
      : 'Sélectionner une étude synthétique avec une révision persistée vérifiée. Toute modification locale invalide la prévisualisation.'}</p>}
    {bound && <>
      <p className="mt-3 break-words text-sm font-semibold" data-lot07-variant={bound.candidate.variant}>
        {bound.candidate.variant} · Révision {bound.revision}
      </p>
      <dl className="mt-2 divide-y divide-border-main">
        {bound.candidate.rows.map(r => <div key={r.candidate_method_id}
            data-lot07-v2-row={r.candidate_method_id}
            className="flex min-w-0 flex-wrap items-baseline justify-between gap-2 py-2">
          <dt className="min-w-0 break-words text-sm">{r.label}<span className="ml-2 break-all text-xs text-text-muted">{r.candidate_method_id}</span></dt>
          <dd className="text-sm font-semibold tabular-nums" data-lot07-v2-value>{r.display}</dd>
        </div>)}
      </dl>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="button" onClick={prepare} disabled={pdfState === 'loading'}
            className="min-h-11 rounded-lg border border-border-main px-3 py-2 text-sm font-semibold focus-visible:outline focus-visible:outline-2 disabled:opacity-50">
          {pdfState === 'loading' ? 'Préparation…' : 'Préparer l’aperçu PDF'}
        </button>
        {pdf?.bound === bound && <a href={pdf.url} target="_blank" rel="noopener noreferrer"
            className="min-h-11 rounded-lg px-3 py-2 text-sm font-semibold underline focus-visible:outline focus-visible:outline-2">
          Ouvrir l’aperçu PDF
        </a>}
        {pdfState === 'error' && <span role="alert" className="text-sm">Aperçu PDF refusé.</span>}
      </div>
    </>}
  </section>;
};
