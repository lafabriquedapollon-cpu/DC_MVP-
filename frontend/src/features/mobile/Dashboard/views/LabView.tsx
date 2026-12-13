import { LabJobStatus } from '../../../../types/labJob';
import type { LabJob } from '../../../../types/labJob';

export type PocketLabJob = LabJob & {
  patient_name: string;
  practitioner_id: number;
  practitioner_name: string;
};

const STATUS_LABELS: Record<LabJobStatus, string> = {
  [LabJobStatus.PRESCRIPTION]: 'Brouillon',
  [LabJobStatus.SENT]: 'Transmis',
  [LabJobStatus.IN_PROGRESS]: 'En fabrication',
  [LabJobStatus.TRY_IN]: 'Essayage',
  [LabJobStatus.READY]: 'Prêt',
  [LabJobStatus.DELIVERED]: 'Livré',
};

export function LabView({
  labJobs,
  handleWhatsAppSend,
  isOnline = true,
}: {
  labJobs: PocketLabJob[];
  handleWhatsAppSend: (job: LabJob) => void;
  isOnline?: boolean;
}) {
  const sorted = isOnline ? labJobs.slice().sort((a, b) => (a.deadline ?? '').localeCompare(b.deadline ?? '') || a.id - b.id) : [];
  const pending = sorted.filter(job => job.status !== LabJobStatus.DELIVERED).length;
  return (
    <section data-mobile-lab className="mx-auto w-full min-w-0 max-w-[720px] space-y-3 pb-8">
      <div className="rounded-[22px] border border-border-main bg-card p-4 shadow-sm">
        <p className="text-xs font-bold uppercase tracking-[0.14em] text-primary">Laboratoire</p>
        <h2 className="mt-1 text-xl font-bold text-text-main">Suivi des envois</h2>
        <p className="mt-2 text-sm font-medium text-text-muted">{pending} travail{pending > 1 ? 'x' : ''} en cours · statut confirmé par le cabinet</p>
        <p className="mt-1 text-sm font-medium text-text-muted">La préparation d’un message ne confirme jamais sa réception par le laboratoire.</p>
      </div>
      {sorted.length === 0 && <div role="status" className="rounded-[20px] border border-glass-border bg-card p-6 text-center text-sm font-semibold text-text-muted">{isOnline ? 'Aucun travail Labo à afficher.' : 'Connexion cabinet requise pour consulter les travaux Labo.'}</div>}
      {sorted.map(job => (
        <article key={job.id} className="rounded-[24px] border border-glass-border bg-card p-4 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1 basis-[12rem] [overflow-wrap:anywhere]">
              <p className="text-base font-semibold text-text-main">{job.type} {job.tooth_number ? `· dent ${job.tooth_number}` : ''}</p>
              <p data-lab-patient className="mt-1 break-words text-sm font-semibold text-text-main">{job.patient_name}</p>
              <p data-lab-practitioner className="mt-1 break-words text-sm font-medium text-text-muted">Praticien : {job.practitioner_name}</p>
              <p className="mt-1 text-sm font-medium text-text-muted">Échéance : {job.deadline ? new Date(job.deadline).toLocaleDateString('fr-FR') : 'Non renseignée'}</p>
            </div>
            <span className="max-w-full shrink-0 break-words rounded-full border border-primary/20 bg-primary/5 px-3 py-1 text-xs font-semibold text-primary">
              {STATUS_LABELS[job.status] ?? 'Statut à vérifier'}
            </span>
          </div>
          {job.status === LabJobStatus.PRESCRIPTION && (
            <button
              type="button"
              disabled={!isOnline}
              onClick={() => handleWhatsAppSend(job)}
              className="mt-3 min-h-11 w-full whitespace-normal rounded-[14px] border border-primary/20 bg-primary/10 px-4 py-2 text-sm font-semibold text-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-40 sm:w-auto sm:min-w-48"
            >
              Copier le brouillon
            </button>
          )}
        </article>
      ))}
    </section>
  );
}
