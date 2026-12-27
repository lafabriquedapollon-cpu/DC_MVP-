import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity, AlertTriangle, Archive, Camera, CheckCircle2, ChevronDown,
  ChevronUp, Eye, FileText, Loader2, Shield, XCircle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { api } from '../../../services/api';
import { REQUIRED_LANDMARKS } from '../cephaloShared';
import { cephaloRepository } from '../cephaloRepository';
import { prepareBoundCephaloDocumentSource } from '../cephaloDocumentSource';
import { canArchiveCephaloValidation, cephaloArchiveErrorMessage, cephaloDraftErrorMessage, type CephaloArchiveValidation } from '../cephaloArchiveGate';
import { useOrthoStore, snapshotCephaloPdfClinicalInputs } from '../stores/useOrthoStore';
import {Step4TreatmentNotes} from './Step4TreatmentNotes';
import {planningNoteHasContent} from '../cephaloManualPlanning';
import {readComSummary} from '../cephaloComSummary';

interface Step4DocumentsProps {
  P: any;
}

const ANGLE_CARDS = [
  { key: 'SNA', label: 'SNA', unit: '°' },
  { key: 'SNB', label: 'SNB', unit: '°' },
  { key: 'ANB', label: 'ANB', unit: '°' },
  { key: 'I_Francfort', label: '1 / Francfort', unit: '°' },
  { key: 'IMPA', label: 'IMPA', unit: '°' },
  { key: 'Inter_Incisif', label: 'Inter-Inc.', unit: '°' },
] as const;

const MM_KEYWORDS = ['ligne', 'surplomb', 'recouvrement', 'decalage', 'décalage', 'situation', 'profondeur', 'i_na_mm', 'i_nb_mm', 'wits', 'longueur', 'differentiel', 'etage'];
function isMmMetric(name: string): boolean {
  const n = name.toLowerCase();
  return MM_KEYWORDS.some(kw => n.includes(kw));
}

type ValidationResult = CephaloArchiveValidation;

const AngleCard: React.FC<{
  card: {label: string; unit: string};
  value: number | undefined;
  P: any;
}> = ({ card, value, P }) => {
  const fmtVal = value !== undefined && !isNaN(value) ? value.toFixed(1) : '--';
  return (
    <div className="rounded-xl p-3 flex flex-col gap-1 border" style={{ background: P.bgCard, borderColor: P.border }}>
      <span className="text-[9px] font-black uppercase tracking-widest" style={{ color: P.textMuted }}>{card.label}</span>
      <div className="flex items-end gap-1">
        <span className="text-xl font-black" style={{ color: P.text }}>{fmtVal}</span>
        <span className="text-xs font-bold mb-0.5" style={{ color: P.textMuted }}>{card.unit}</span>
      </div>
      <span className="text-[8px]" style={{ color: P.textDim }}>Valeur brute · aucune norme locale</span>
    </div>
  );
};

const CheckItem: React.FC<{
  label: string;
  status: 'ok' | 'warning' | 'fail' | 'loading';
  detail?: string;
}> = ({ label, status, detail }) => {
  const iconMap = {
    ok: <CheckCircle2 size={15} className="text-success shrink-0" />,
    warning: <AlertTriangle size={15} className="text-warning shrink-0" />,
    fail: <XCircle size={15} className="text-danger shrink-0" />,
    loading: <Loader2 size={15} className="animate-spin shrink-0" style={{color:'var(--text-muted)'}} />,
  };
  const textColor = { ok: 'var(--status-success)', warning: 'var(--status-warning)', fail: 'var(--status-danger)', loading: 'var(--text-muted)' }[status];
  return (
    <div className="flex items-start gap-2 py-1.5" data-check-status={status}>
      <span aria-hidden="true">{iconMap[status]}</span>
      <div>
        <span className="text-xs font-semibold" style={{ color: 'var(--text-main)' }}>{label}<span className="sr-only"> — {{ok:'Renseigné',warning:'À vérifier',fail:'Bloquant',loading:'Vérification en cours'}[status]}</span></span>
        {detail && <p className="text-[10px] mt-0.5" style={{ color: textColor }}>{detail}</p>}
      </div>
    </div>
  );
};

export const Step4Documents: React.FC<Step4DocumentsProps> = ({ P }) => {
  const store = useOrthoStore();
  const {
    photos,
    handlePhotoUpload: onUpload,
    handlePrint: onGeneratePDF,
    handlePreview: onPreviewPDF,
    isPrinting: isGenerating,
    isPreviewLoading,
    diag,
    anglesData,
    patientId,
    patientName,
    analysisId,
    imageSrc,
    isCalibrated,
    local,
  } = store;

  const [showDetails, setShowDetails] = useState(false);
  const [validationSnapshot, setValidation] = useState<{patientId: number; analysisId: number; result: ValidationResult} | null>(null);
  const validation = validationSnapshot?.patientId === patientId && validationSnapshot?.analysisId === analysisId ? validationSnapshot?.result ?? null : null;
  const [isValidating, setIsValidating] = useState(false);
  const [isArchiving, setIsArchiving] = useState(false);
  const archiveInFlight = useRef(false); // React state alone cannot block two clicks in one tick.
  const draftInFlight = useRef(false);
  const validationGeneration = useRef(0);
  const [isBrouillon, setIsBrouillon] = useState(false);
  const [draftError, setDraftError] = useState<{patientId: number; analysisId: number; message: string} | null>(null);
  const activeDraftError = draftError?.patientId === patientId && draftError?.analysisId === analysisId ? draftError?.message : null;
  useEffect(() => { setDraftError(null); }, [patientId, analysisId]);

  const isCOM = store.etape3Data.selectedAnalysis === 'COM';
  const comSummary = readComSummary(anglesData, analysisId);
  const hasImage = Boolean(imageSrc);
  const hasCalibration = isCalibrated;
  const reqSet = new Set<string>(REQUIRED_LANDMARKS as readonly string[]);
  const landmarkCount = local.landmarks.filter(l => reqSet.has(l.id)).length;
  const landmarkPct = Math.round((landmarkCount / REQUIRED_LANDMARKS.length) * 100);
  const landmarksOk = landmarkPct === 100;
  const diagOk = planningNoteHasContent('diagnostic',diag.synthese_diagnostique || '');

  const fetchValidation = useCallback(async () => {
    const requestVersion = ++validationGeneration.current;
    if (!patientId || !analysisId) {
      setValidation(null);
      setIsValidating(false);
      return;
    }
    const stillSelected = () => requestVersion === validationGeneration.current
      && useOrthoStore.getState().patientId === patientId
      && useOrthoStore.getState().analysisId === analysisId;
    setValidation(null);
    setIsValidating(true);
    try {
      const selected = await cephaloRepository.getAnalysis(analysisId);
      if (!stillSelected() || selected?.id !== analysisId) return;
      const revision = selected.angles_data?.scientific_read_path?.revision;
      if (!Number.isSafeInteger(revision) || revision <= 0) throw Error("Révision non vérifiée");
      const { data } = await api.get(`/patients/${patientId}/cephalo-validation`, {
        params: { analysis_id: analysisId, expected_revision: revision },
      });
      if (stillSelected() && data.analysis_id === analysisId && data.analysis_revision === revision) setValidation({patientId,analysisId,result:data});
    } catch {
      if (stillSelected()) setValidation(null);
    } finally {
      if (stillSelected()) setIsValidating(false);
    }
  }, [patientId, analysisId]);

  useEffect(() => {
    void fetchValidation();
    return () => { validationGeneration.current += 1; };
  }, [fetchValidation]);

  const getAngleVal = (key: string): number | undefined => {
    const m = anglesData?.metrics;
    if (m) {
      for (const section of [m.analyse_osseuse, m.analyse_dentaire, m.analyse_esthetique]) {
        if (section && section[key] !== undefined) {
          const raw = section[key]?.valeur ?? section[key];
          if (raw === undefined || raw === null) return undefined;
          const n = parseFloat(raw);
          return isNaN(n) ? undefined : n;
        }
      }
    }
    const v = anglesData?.[key];
    if (v === undefined || v === null || v === '') return undefined;
    const n = parseFloat(v);
    return isNaN(n) ? undefined : n;
  };

  const hasFatals = (validation?.fatals?.length ?? 0) > 0;
  const hasWarnings = (validation?.warnings?.length ?? 0) > 0;

  const handlePreviewBilan = async () => {
    if (archiveInFlight.current || draftInFlight.current) {
      toast.error('Une opération PDF est déjà en cours.');
      return;
    }
    await onPreviewPDF();
  };

  const handleBrouillon = async (format: "DETAILED" | "COM_COMPACT" = "DETAILED") => {
    if (!patientId || !analysisId || draftInFlight.current) return;
    if (archiveInFlight.current || useOrthoStore.getState().isPrinting
        || useOrthoStore.getState().isPreviewLoading) {
      toast.error('Une opération PDF est déjà en cours.');
      return;
    }
    draftInFlight.current = true;
    // Capture the exact pre-save clinical snapshot. Reading live form data
    // after an awaited save could mix a newer edit with an older revision.
    const clinicalSnapshot = snapshotCephaloPdfClinicalInputs(useOrthoStore.getState());
    const stillSelected = () => useOrthoStore.getState().patientId === patientId
      && useOrthoStore.getState().analysisId === analysisId;
    setDraftError(null);
    setIsBrouillon(true);
    try {
      const source = await prepareBoundCephaloDocumentSource(
        patientId, analysisId, stillSelected, () => store.silentSave(analysisId, true),
      );
      // All PDF entrypoints must verify the response's study/revision headers.
      const data = await cephaloRepository.generatePDF(patientId, {
        ...source, ...clinicalSnapshot, archive: false,
        ...(format === "COM_COMPACT" ? { preview_format: format } : {}),
      });
      if (!stillSelected()) throw Error("L'étude a changé pendant la génération du brouillon");
      const blob = new Blob([data], { type: 'application/pdf' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${format === "COM_COMPACT" ? "pre-bilan-com" : "brouillon-bilan"}-${(patientName || 'patient').replace(/\s+/g, '-')}.pdf`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(format === "COM_COMPACT" ? "Pré-bilan COM téléchargé." : "Brouillon téléchargé.");
    } catch (e: any) {
      if (!stillSelected()) return; // stale study A must not display errors on study B
      const message = await cephaloDraftErrorMessage(e);
      if (!stillSelected()) return;
      setDraftError({patientId, analysisId, message});
      toast.error(message);
    } finally {
      draftInFlight.current = false;
      setIsBrouillon(false);
    }
  };

  const handleArchiveBilan = async () => {
    if (!patientId || !analysisId || archiveInFlight.current) return;
    if (draftInFlight.current || useOrthoStore.getState().isPreviewLoading
        || useOrthoStore.getState().isPrinting) {
      toast.error('Une autre opération PDF est déjà en cours.');
      return;
    }
    archiveInFlight.current = true;
    setIsArchiving(true);
    const stillSelected = () => useOrthoStore.getState().patientId === patientId
      && useOrthoStore.getState().analysisId === analysisId;
    try {
      const source = await prepareBoundCephaloDocumentSource(
        patientId, analysisId, stillSelected, () => store.silentSave(analysisId, true),
      );
      const { data: vResult } = await api.get<ValidationResult & { analysis_id: number; analysis_revision: number }>(
        `/patients/${patientId}/cephalo-validation`, { params: source },
      );
      if (!stillSelected() || vResult.analysis_id !== analysisId || vResult.analysis_revision !== source.expected_revision) {
        throw Error("Prévalidation liée à une autre étude");
      }
      setValidation({patientId,analysisId,result:vResult});
      if (!canArchiveCephaloValidation(vResult)) {
        toast.error(`Impossible d'archiver : ${vResult.fatals?.[0] || 'prévalidation non autorisée'}`);
        return;
      }
      if ((vResult.warnings?.length ?? 0) > 0) {
        toast(`Attention : ${vResult.warnings.length} avertissement(s). Archivage en cours...`, { icon: '⚠️' });
      }
      if (!stillSelected()) throw Error("L'étude a changé avant l'archivage");
      // Archive the *same* exact revision which just passed prevalidation;
      // another silent save here could silently invalidate that gate.
      await onGeneratePDF(source);
    } catch (e: any) {
      if (stillSelected()) toast.error(await cephaloArchiveErrorMessage(e));
    } finally {
      archiveInFlight.current = false;
      setIsArchiving(false);
    }
  };

  const canArchive = canArchiveCephaloValidation(validation) && !isValidating && !hasFatals && hasImage && landmarksOk;

  return (
    <div className="space-y-6 animate-in fade-in slide-in-from-bottom-4 duration-500">
      {hasFatals && (
        <div className="flex items-start gap-3 px-4 py-3 rounded-xl border" role="status" style={{ background: 'var(--status-danger-surface)', borderColor: 'var(--status-danger-border)' }}>
          <XCircle size={18} className="text-danger shrink-0 mt-0.5" />
          <div>
            <p className="text-xs font-black text-danger uppercase tracking-wider">Erreurs bloquantes de validation de cohérence</p>
            <ul className="mt-1 space-y-0.5">{validation!.fatals.map((f, i) => <li key={i} className="text-xs text-danger">{f}</li>)}</ul>
          </div>
        </div>
      )}

      <Step4TreatmentNotes />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-5 space-y-6">
          <div className="rounded-2xl p-5 border" style={{ background: P.bgPanel, borderColor: P.border }}>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <Activity size={16} style={{ color: P.accent }} />
                <h3 className="text-xs font-black uppercase tracking-widest" style={{ color: P.text }}>Mesures Céphalométriques</h3>
              </div>
              <button aria-expanded={showDetails} onClick={() => setShowDetails(v => !v)} className="flex items-center gap-1 text-[9px] font-black uppercase tracking-wider px-2 py-1 rounded-lg" style={{ color: P.textMuted, background: `${P.border}60` }}>
                {showDetails ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                {showDetails ? 'Masquer détails' : 'Voir détails'}
              </button>
            </div>

            {isCOM ? (
              <div className="space-y-3" aria-label="Mesures descriptives COM">
                {!comSummary.verified && <p className="text-xs" style={{color:P.textMuted}}>Mesures canoniques indisponibles — enregistrez et vérifiez l’étude.</p>}
                {(['dental','skeletal'] as const).map(group=>(
                  <section key={group} aria-label={group==='dental' ? 'Analyse dento-alvéolaire COM' : 'Analyse osseuse COM'}>
                    <h4 className="text-xs font-semibold mb-2" style={{color:P.text}}>{group==='dental' ? 'Analyse dento-alvéolaire' : 'Analyse osseuse'}</h4>
                    <div className="grid grid-cols-2 gap-2 xl:grid-cols-3">
                      {comSummary.rows.filter(row=>row.group===group).map(row=>(
                        <AngleCard key={row.id} card={{label:row.label,unit:row.unit==='deg'?'°':'mm'}} value={row.value} P={P} />
                      ))}
                    </div>
                  </section>
                ))}
              </div>
            ) : (
              <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
                {ANGLE_CARDS.map(card => <AngleCard key={card.key} card={card} value={getAngleVal(card.key)} P={P} />)}
              </div>
            )}
            <p className="mt-3 text-[10px] leading-relaxed" style={{ color: P.textMuted }}>
              Mesures brutes à contrôler. L’interprétation clinique requiert un référentiel applicable et la validation du praticien.
            </p>

            {showDetails && (
              <div className="mt-4 pt-4 border-t" style={{ borderColor: P.border }}>
                {anglesData?.calibration_status === 'unverified' && (
                  <p className="text-[9px] font-black uppercase tracking-wider mb-2 px-2 py-1 rounded-lg" style={{ color: 'var(--status-warning)', background: 'var(--status-warning-surface)' }}>
                    ⚠ Calibration non vérifiée — mesures en mm non fiables
                  </p>
                )}
                {isCOM ? (
                  <p className="text-xs" style={{color:P.textMuted}}>
                    {comSummary.verified ? `Révision scientifique ${comSummary.revision} · ${comSummary.rows.filter(row=>row.value!==undefined).length}/10 mesures disponibles. Les valeurs absentes restent non renseignées.` : 'Aucune mesure canonique vérifiée pour cette étude.'}
                  </p>
                ) : <div className="space-y-1">
                  {(() => {
                    const m = anglesData?.metrics;
                    if (!m) return null;
                    const uncalibrated = anglesData?.calibration_status === 'unverified';
                    const entries: [string, number | null][] = [];
                    for (const section of [m.analyse_osseuse, m.analyse_dentaire, m.analyse_esthetique]) {
                      if (!section) continue;
                      for (const [k, v] of Object.entries(section as Record<string, any>)) {
                        const val = v?.valeur ?? null;
                        entries.push([k, typeof val === 'number' ? val : null]);
                      }
                    }
                    return entries.map(([k, val]) => {
                      const flagged = uncalibrated && val !== null && isMmMetric(k);
                      return (
                        <div key={k} className="flex justify-between items-center py-1 border-b" style={{ borderColor: `${P.border}50` }}>
                          <span className="text-[10px] font-semibold" style={{ color: P.textMuted }}>{k}{flagged && ' ⚠'}</span>
                          <span className="text-[10px] font-black" style={{ color: flagged ? 'var(--status-warning)' : P.text }}>{val !== null ? val.toFixed(1) : '--'}</span>
                        </div>
                      );
                    });
                  })()}
                </div>}
              </div>
            )}
          </div>

          <div className="rounded-2xl p-5 border" style={{ background: P.bgPanel, borderColor: P.border }}>
            <h3 className="text-xs font-black uppercase tracking-widest mb-4" style={{ color: P.text }}>Dossier Photographique</h3>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {photos.map(photo => (
                <div key={photo.id} className="group relative aspect-square rounded-xl overflow-hidden border-2 border-dashed" style={{ background: P.bgCard, borderColor: photo.preview ? 'var(--status-success-border)' : P.border, borderStyle: photo.preview ? 'solid' : 'dashed' }}>
                  {photo.preview ? (
                    <>
                      <img src={photo.preview} alt={photo.label} className="w-full h-full object-cover" />
                      <label className="absolute inset-0 cursor-pointer flex items-center justify-center opacity-0 group-hover:opacity-100 bg-black/30 text-white">
                        <Camera size={16} />
                        <input type="file" className="hidden" accept="image/*" onChange={e => e.target.files?.[0] && onUpload(photo.id, e.target.files[0])} />
                      </label>
                      <CheckCircle2 size={12} className="absolute top-1 right-1 text-success" />
                    </>
                  ) : (
                    <label className="flex flex-col items-center justify-center w-full h-full cursor-pointer p-2 text-center gap-1">
                      <Camera size={18} style={{ color: P.textDim }} />
                      <span className="text-[8px] font-black uppercase tracking-wider" style={{ color: P.textMuted }}>{photo.label}</span>
                      <input type="file" className="hidden" accept="image/*" onChange={e => e.target.files?.[0] && onUpload(photo.id, e.target.files[0])} />
                    </label>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="lg:col-span-7 space-y-6">
          <div className="rounded-2xl p-5 border" style={{ background: P.bgPanel, borderColor: P.border }}>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2"><Shield size={16} style={{ color: P.accent }} /><h3 className="text-xs font-black uppercase tracking-widest" style={{ color: P.text }}>Checklist de cohérence documentaire</h3></div>
              <button onClick={fetchValidation} disabled={isValidating} className="text-[9px] font-black uppercase tracking-wider px-2 py-1 rounded-lg disabled:opacity-40" style={{ color: P.accent, background: `${P.accent}15` }}>{isValidating ? 'Vérification…' : 'Actualiser'}</button>
            </div>
            <div className="space-y-0.5 divide-y">
              <CheckItem label="Image céphalométrique chargée" status={hasImage ? 'ok' : 'fail'} detail={hasImage ? undefined : 'Aucune image uploadée'} />
              <CheckItem label="Calibration effectuée" status={hasCalibration ? 'ok' : 'warning'} detail={hasCalibration ? undefined : 'Mesures mm non fiables sans calibration'} />
              <CheckItem label={`Landmarks complets (${landmarkCount}/${REQUIRED_LANDMARKS.length})`} status={landmarksOk ? 'ok' : landmarkCount > 0 ? 'warning' : 'fail'} detail={landmarksOk ? undefined : `${landmarkPct}% des points requis placés`} />
              <CheckItem label="Cohérence des mesures" status={isValidating ? 'loading' : !validation ? 'warning' : hasFatals ? 'fail' : hasWarnings ? 'warning' : 'ok'} detail={!validation ? 'Non vérifiée' : hasFatals ? `${validation.fatals.length} erreur(s)` : hasWarnings ? `${validation.warnings.length} avertissement(s)` : 'Sans erreur bloquante'} />
              <CheckItem label="Note diagnostique libre renseignée" status={diagOk ? 'ok' : 'warning'} detail={diagOk ? 'Contenu à confirmer par le praticien' : 'Trame vide ou note non renseignée'} />
            </div>
          </div>


          <div className="rounded-2xl p-5 border" style={{ background: P.bgPanel, borderColor: P.border }}>
            <p className="text-[9px] font-black text-center uppercase tracking-widest mb-1" style={{ color: P.textMuted }}>Actions documentaires</p>
            <p className="mb-4 text-center text-[9px]" style={{ color: P.textDim }}>Prévisualiser ou archiver un PDF ne constitue pas une validation clinique.</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <button onClick={handlePreviewBilan} disabled={isPreviewLoading || isArchiving || isBrouillon || isGenerating || !analysisId} className="flex flex-col items-center justify-center gap-1.5 px-3 py-4 rounded-2xl font-black text-[10px] uppercase tracking-widest disabled:opacity-40 border" style={{ background: P.bgCard, borderColor: P.border, color: P.textMuted }}>{isPreviewLoading ? <Loader2 size={20} className="animate-spin" /> : <Eye size={20} />}Prévisualiser</button>
              <button onClick={() => handleBrouillon()} disabled={isBrouillon || isArchiving || isPreviewLoading || isGenerating || !analysisId} className="flex flex-col items-center justify-center gap-1.5 px-3 py-4 rounded-2xl font-black text-[10px] uppercase tracking-widest disabled:opacity-40 border" style={{ background: P.bgCard, borderColor: P.border, color: P.text }}>{isBrouillon ? <Loader2 size={20} className="animate-spin" /> : <FileText size={20} />}Brouillon PDF</button>
              <button onClick={handleArchiveBilan} disabled={isArchiving || isBrouillon || isPreviewLoading || isGenerating || !analysisId || !canArchive} className="flex flex-col items-center justify-center gap-1.5 px-3 py-4 rounded-2xl font-black text-[10px] uppercase tracking-widest text-white disabled:opacity-40" style={{ background: 'var(--primary)', color:'var(--text-on-primary)' }}>{isArchiving || isGenerating ? <Loader2 size={20} className="animate-spin" /> : <Archive size={20} />}Archiver le bilan</button>
            </div>
            {activeDraftError && (
              <p role="alert" className="mt-3 rounded-xl border px-3 py-2 text-xs"
                style={{ background: 'var(--status-danger-surface)', borderColor: 'var(--status-danger-border)', color: 'var(--status-danger)' }}>
                {activeDraftError}
              </p>
            )}
            {store.etape3Data.selectedAnalysis === "COM" && (
              <div className="mt-3">
                <button type="button" onClick={() => handleBrouillon("COM_COMPACT")} disabled={isBrouillon || isArchiving || isPreviewLoading || isGenerating || !analysisId}
                  className="w-full flex items-center justify-center gap-2 px-3 py-3 rounded-xl font-semibold text-xs disabled:opacity-40 border"
                  style={{ background: P.bgCard, borderColor: P.border, color: P.text }}>
                  <FileText size={16} aria-hidden="true" />Pré-bilan COM compact
                </button>
                <p className="mt-1 text-center text-[10px]" style={{ color: P.textMuted }}>Document descriptif non archivé, sans validation clinique.</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};