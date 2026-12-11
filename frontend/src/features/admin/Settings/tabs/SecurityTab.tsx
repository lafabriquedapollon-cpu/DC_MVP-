import React, { useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  FileSearch,
  Loader2,
  RotateCcw,
  Shield,
  X,
} from 'lucide-react';
import { SettingsSection } from '../components/SharedUI';
import { MobileSecurity } from '../../Security/MobileSecurity';
import { AuditLogViewer } from '../../Security/AuditLogViewer';
import { api } from '../../../../services/api';
import toast from 'react-hot-toast';
import { BlockedPrintJobsReadOnly } from './BlockedPrintJobsReadOnly';

const backupFilename = (contentDisposition?: string): string => {
  const match = contentDisposition?.match(/filename\*?=(?:UTF-8''|\")?([^\";]+)/i);
  return match?.[1]?.replace(/\"/g, '').trim() || 'digital-crown-backup.enc';
};

type RestoreState = {
  restore_id: string;
  status: string;
  original_name: string;
  size_bytes: number;
  archive_type: string;
  backup_created_at?: string | null;
  compatible: boolean;
  restore_database: boolean;
  restore_media: boolean;
  media_file_count?: number;
  preserved: string[];
  warnings: string[];
  errors: string[];
  prepared_at?: string;
  smoke_check?: string;
  rollback?: string;
  message?: string;
};

const terminalRestoreStates = new Set(['success', 'rolled_back', 'rollback_failed', 'blocked']);

const formatBytes = (value = 0): string => {
  if (value < 1024) return `${value} o`;
  const units = ['Ko', 'Mo', 'Go', 'To'];
  let current = value / 1024;
  let unit = units[0];
  for (let index = 1; index < units.length && current >= 1024; index += 1) {
    current /= 1024;
    unit = units[index];
  }
  return `${current.toFixed(current >= 10 ? 1 : 2)} ${unit}`;
};

const apiErrorMessage = (error: unknown, fallback: string): string => {
  const response = error as { response?: { data?: { detail?: string } } };
  return response.response?.data?.detail || fallback;
};

export const SecurityTab: React.FC<{ ownerVerified?: boolean }> = ({ ownerVerified = false }) => {
  const mayViewBlockedPrints = ownerVerified;
  const [isExporting, setIsExporting] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isPreparing, setIsPreparing] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);
  const [cancelFailed, setCancelFailed] = useState(false);
  const restoreBusy = useRef(false);
  const [restore, setRestore] = useState<RestoreState | null>(null);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const restoreInputRef = useRef<HTMLInputElement>(null);

  const handleExportDB = async () => {
    setIsExporting(true);
    try {
      const response = await api.get('/admin/export-db', { responseType: 'blob' });
      const filename = backupFilename(response.headers['content-disposition']);
      const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/octet-stream' }));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', filename);
      document.body.appendChild(link);
      link.click();
      link.parentNode?.removeChild(link);
      window.URL.revokeObjectURL(url);
      toast.success('Sauvegarde chiffrée créée et téléchargée');
    } catch (error) {
      toast.error('Impossible de créer une sauvegarde chiffrée vérifiée');
      console.error('Verified backup export error:', error);
    } finally {
      setIsExporting(false);
    }
  };

  const handleRestoreFile = async (file?: File) => {
    if (!file || restore || restoreBusy.current) return;
    restoreBusy.current = true;
    setIsAnalyzing(true);
    setRestoreError(null);
    setCancelFailed(false);
    try {
      const body = new FormData();
      body.append('backup', file);
      const response = await api.post<RestoreState>('/admin/restore/preflight', body, { timeout: 120_000 });
      setRestore(response.data);
      if (response.data.compatible) {
        toast.success('Préflight validé, aucune donnée active modifiée');
      } else {
        toast.error('Sauvegarde analysée mais incompatible');
      }
    } catch (error) {
      const message = apiErrorMessage(error, 'Impossible d’analyser cette sauvegarde.');
      setRestoreError(message);
      toast.error(message);
    } finally {
      restoreBusy.current = false;
      setIsAnalyzing(false);
      if (restoreInputRef.current) restoreInputRef.current.value = '';
    }
  };

  const handlePrepareRestore = async () => {
    if (!restore || !restore.compatible || restore.status !== 'preflight_ready' || cancelFailed || restoreBusy.current) return;
    restoreBusy.current = true;
    setIsPreparing(true);
    setRestoreError(null);
    try {
      const response = await api.post<RestoreState>(`/admin/restore/${restore.restore_id}/prepare`, {}, { timeout: 600_000 });
      setRestore(response.data);
      toast.success('Préparation sécurisée validée');
    } catch (error) {
      const message = apiErrorMessage(error, 'Impossible de préparer le point de secours.');
      setRestoreError(message);
      toast.error(message);
    } finally {
      restoreBusy.current = false;
      setIsPreparing(false);
    }
  };

  // Apply is intentionally unavailable in this release.
  const handleCancelRestore = async () => {
    if (!restore || restoreBusy.current || !['preflight_ready', 'blocked', 'prepared'].includes(restore.status)) return;
    restoreBusy.current = true;
    setIsCancelling(true);
    setRestoreError(null);
    try {
      const response = await api.delete<{ status: string }>(`/admin/restore/${restore.restore_id}`);
      if (response.data?.status !== 'cancelled') throw new Error('CANCEL_UNCONFIRMED');
      setRestore(null);
      setCancelFailed(false);
    } catch (error) {
      const message = apiErrorMessage(error, 'Impossible de confirmer l’annulation.');
      setCancelFailed(true);
      setRestoreError(`Annulation non confirmée. Le préflight reste affiché. ${message}`);
      toast.error(message);
    } finally {
      restoreBusy.current = false;
      setIsCancelling(false);
    }
  };

  const restoreInFlight = Boolean(restore && ['scheduled', 'applying', 'restarting', 'rolling_back'].includes(restore.status));
  const restoreBusyUi = isAnalyzing || isPreparing || isCancelling || restoreInFlight;
  const canPrepare = Boolean(restore?.compatible && restore.status === 'preflight_ready' && !cancelFailed && !restoreBusyUi);
  const canCancel = Boolean(restore && ['preflight_ready', 'blocked', 'prepared'].includes(restore.status) && !restoreBusyUi);

  return (
    <div className="space-y-12">
      <SettingsSection
        title="Sécurité & Souveraineté"
        subtitle="Contrôlez vos données cliniques et vos accès mobiles."
        icon={<Shield size={32} />}
      >
        <div className="bg-background border border-border-main rounded-[2.5rem] p-[12px] sm:p-10 flex flex-col items-center justify-center text-center gap-6">
          <div className="w-20 h-20 sm:w-24 sm:h-24 bg-card rounded-full flex items-center justify-center shadow-xl text-text-main border border-border-main">
            <Database size={40} />
          </div>
          <div className="max-w-md">
            <h4 className="font-black text-xl text-text-main">Sauvegarde chiffrée vérifiée</h4>
            <p className="text-sm text-text-muted mt-2 font-medium">Crée une sauvegarde chiffrée du moteur de données actif, vérifie sa création puis télécharge le fichier avec son format réel.</p>
          </div>
          <button
            onClick={handleExportDB}
            disabled={isExporting}
            className="w-full min-w-0 sm:w-auto px-[12px] sm:px-10 py-4 sm:py-5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-2xl font-black transition-all shadow-2xl shadow-emerald-600/20 flex flex-wrap items-center justify-center gap-2 sm:gap-4 group hover:scale-[1.02] disabled:opacity-70 disabled:hover:scale-100 disabled:cursor-not-allowed"
          >
            {isExporting ? <Loader2 size={24} className="animate-spin shrink-0" /> : <Download size={24} className="group-hover:translate-y-1 transition-transform shrink-0" />}
            {isExporting ? 'Création et vérification...' : 'Créer et télécharger la sauvegarde'}
          </button>
        </div>

        <div className="mt-8 rounded-[2.25rem] border border-warning-border bg-gradient-to-br from-amber-50 via-white to-white p-[12px] sm:p-8 shadow-sm">
          <div className="flex min-w-0 flex-col items-stretch gap-5">
            <div className="flex min-w-0 flex-col items-start gap-3 lg:flex-row lg:gap-4">
              <div className="w-12 h-12 rounded-2xl bg-warning-surface text-warning flex items-center justify-center shrink-0">
                <RotateCcw size={24} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h4 className="break-words text-xl font-black text-text-main">Restauration guidée</h4>
                  <span className="px-2.5 py-1 rounded-full text-[11px] font-black tracking-wide uppercase bg-warning-surface text-warning">Action sensible</span>
                </div>
                <p data-testid="guided-restore-description" className="mt-2 max-w-2xl break-words text-sm font-medium text-text-muted">
                  Analyse la sauvegarde et prépare un point de secours vérifié. La restauration effective est suspendue : aucune bascule ni aucun redémarrage ne sont autorisés dans cette version.
                </p>
              </div>
            </div>

            <div className="mt-8 w-full min-w-0 sm:mt-0 sm:w-auto sm:self-end">
              <input
                ref={restoreInputRef}
                type="file"
                className="hidden"
                accept=".enc,.zip,.dcbackup,application/zip,application/octet-stream"
                onChange={(event) => void handleRestoreFile(event.target.files?.[0])}
                disabled={restoreBusyUi || Boolean(restore)}
              />
              <button
                type="button"
                onClick={() => restoreInputRef.current?.click()}
                disabled={restoreBusyUi || Boolean(restore)}
                data-testid="guided-restore-action"
                className="w-full min-w-0 sm:w-auto px-[12px] sm:px-5 py-3.5 rounded-2xl bg-slate-900 hover:bg-slate-800 text-white font-black flex flex-wrap items-center justify-center gap-2 sm:gap-3 break-words text-center transition disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {isAnalyzing ? <Loader2 size={20} className="animate-spin" /> : <FileSearch size={20} />}
                {isAnalyzing ? 'Analyse en cours...' : 'Analyser une sauvegarde'}
              </button>
            </div>
          </div>

          {restoreError && (
            <div role="alert" className="mt-6 rounded-2xl border border-danger-border bg-danger-surface px-4 py-3 text-sm font-bold text-danger flex items-start gap-3">
              <AlertTriangle size={18} className="mt-0.5 shrink-0" />
              <span>{restoreError}</span>
            </div>
          )}

          {restore && (
            <div className="mt-6 rounded-3xl border border-border-main bg-card p-4 sm:p-6 shadow-sm">
              <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    {restore.compatible ? <CheckCircle2 size={20} className="text-success shrink-0" /> : <AlertTriangle size={20} className="text-danger shrink-0" />}
                    <h5 className="font-black text-text-main">{restore.compatible ? 'Préflight validé' : 'Préflight bloqué'}</h5>
                  </div>
                  <p className="text-xs text-text-muted mt-1 truncate max-w-xl" title={restore.original_name}>{restore.original_name}</p>
                </div>
                <span className={`self-start px-3 py-1.5 rounded-full text-xs font-black ${restore.compatible ? 'bg-success-surface text-success' : 'bg-danger-surface text-danger'}`}>
                  {restore.archive_type}
                </span>
              </div>

              <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
                <div className="rounded-2xl bg-background p-4">
                  <p className="text-[11px] uppercase tracking-wide font-black text-text-muted">Taille</p>
                  <p className="font-black text-text-main mt-1">{formatBytes(restore.size_bytes)}</p>
                </div>
                <div className="rounded-2xl bg-background p-4">
                  <p className="text-[11px] uppercase tracking-wide font-black text-text-muted">Base de données</p>
                  <p className="font-black text-text-main mt-1">{restore.restore_database ? 'À restaurer (non appliqué)' : 'Préservée'}</p>
                </div>
                <div className="rounded-2xl bg-background p-4">
                  <p className="text-[11px] uppercase tracking-wide font-black text-text-muted">Médias</p>
                  <p className="font-black text-text-main mt-1">{restore.restore_media ? `À restaurer (non appliqué)${restore.media_file_count ? ` · ${restore.media_file_count}` : ''}` : 'Préservés'}</p>
                </div>
                <div className="rounded-2xl bg-background p-4">
                  <p className="text-[11px] uppercase tracking-wide font-black text-text-muted">Date backup</p>
                  <p className="font-black text-text-main mt-1 break-words">{restore.backup_created_at || 'Non renseignée'}</p>
                </div>
              </div>

              {(restore.warnings.length > 0 || restore.errors.length > 0) && (
                <div className="mt-4 space-y-2">
                  {restore.warnings.map((warning) => (
                    <div key={warning} className="rounded-xl bg-warning-surface border border-warning-border px-3 py-2 text-xs font-bold text-warning flex gap-2">
                      <AlertTriangle size={15} className="shrink-0" /> {warning}
                    </div>
                  ))}
                  {restore.errors.map((error) => (
                    <div key={error} className="rounded-xl bg-danger-surface border border-danger-border px-3 py-2 text-xs font-bold text-danger flex gap-2">
                      <X size={15} className="shrink-0" /> {error}
                    </div>
                  ))}
                </div>
              )}

              {restore.compatible && restore.status === 'preflight_ready' && (
                <div className="mt-6 pt-5 border-t border-border-main">
                  <div className="rounded-2xl border border-border-main bg-background p-4 sm:p-5">
                    <p className="font-black text-sm text-text-main">Étape 2 · Préparer la restauration</p>
                    <p className="text-xs text-text-muted mt-1">
                      Revalide le package, crée et vérifie un secours DB, puis fige l’empreinte des médias actuels si le package remplace des médias. Aucune bascule destructive à cette étape.
                    </p>
                    <button
                      type="button"
                      onClick={() => void handlePrepareRestore()}
                      disabled={!canPrepare}
                      className="mt-4 w-full sm:w-auto rounded-xl bg-slate-900 hover:bg-slate-800 px-5 py-3 text-sm font-black text-white transition disabled:opacity-40 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                    >
                      {isPreparing ? <Loader2 size={18} className="animate-spin" /> : <CheckCircle2 size={18} />}
                      {isPreparing ? 'Préparation et vérification...' : 'Préparer la restauration'}
                    </button>
                  </div>
                </div>
              )}

              {restore.compatible && restore.status === 'prepared' && !cancelFailed && (
                <div className="mt-6 pt-5 border-t border-border-main">
                  <div className="rounded-2xl border border-success-border bg-success-surface px-4 py-3 text-sm font-bold text-success flex items-start gap-3">
                    <CheckCircle2 size={18} className="mt-0.5 shrink-0" />
                    <span>Préparation sécurisée validée. Le package et le point de secours DB ont été vérifiés. Aucune bascule effectuée.</span>
                  </div>
                  <div role="status" className="mt-4 rounded-2xl border border-warning-border bg-warning-surface p-4 sm:p-5 text-warning">
                    <p className="font-black text-sm">Restauration suspendue</p>
                    <p className="text-sm mt-1">Le point de secours est prêt. La bascule reste interdite jusqu’à une autorisation de release distincte.</p>
                  </div>
                </div>
              )}

              {terminalRestoreStates.has(restore.status) && restore.status !== 'blocked' && (
                <div className={`mt-5 rounded-2xl px-4 py-4 border ${restore.status === 'success' ? 'bg-success-surface border-success-border text-success' : restore.status === 'rolled_back' ? 'bg-warning-surface border-warning-border text-warning' : 'bg-danger-surface border-danger-border text-danger'}`}>
                  <p className="font-black text-sm">{restore.message || restore.status}</p>
                  <p className="text-xs font-bold mt-1">Smoke check : {restore.smoke_check || '—'} · Rollback : {restore.rollback || '—'}</p>
                </div>
              )}

              {restore && ['preflight_ready', 'blocked', 'prepared'].includes(restore.status) && (
                <div className="mt-4 flex justify-end">
                  <button type="button" onClick={() => void handleCancelRestore()} disabled={!canCancel} className="px-4 py-2 text-sm font-black text-text-muted hover:text-text-main flex items-center gap-2">
                    <X size={16} /> {isCancelling ? 'Annulation en cours…' : 'Fermer ce préflight'}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        {mayViewBlockedPrints && (
          <div className="min-w-0 border-t border-border-main pt-10">
            <BlockedPrintJobsReadOnly ownerVerified />
          </div>
        )}

        <div className="pt-10 border-t border-border-main">
          <MobileSecurity />
        </div>

        <div className="pt-10 border-t border-border-main">
          <AuditLogViewer />
        </div>
      </SettingsSection>
    </div>
  );
};
