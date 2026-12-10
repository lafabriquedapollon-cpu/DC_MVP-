export type Source = 'agenda'|'finance'|'lab'|'deadlines';
const AGENDA: Record<string,string> = {
  'PRÉVU':'Prévus', EN_S_ATTENTE:'En salle d’attente', EN_FAUTEUIL:'Au fauteuil',
  'TERMINÉ':'Terminés', 'ANNULÉ':'Annulés', EN_ATTENTE_DEMANDE:'Demandes en attente',
  EN_ATTENTE_CONFIRM:'Confirmations en attente', 'CONFIRMÉ':'Confirmés',
  'REFUSÉ':'Refusés', 'EXPIRÉ':'Expirés', ABSENT:'Absents',
};
const LAB: Record<string,string> = {
  PRESCRIPTION:'Prescrits', SENT:'Envoyés', IN_PROGRESS:'En cours', TRY_IN:'Essayage', READY:'Prêts',
};
export type Snapshot = { date:string; asOf:string; rows: [string,string][] };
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
  } else if (source==='lab') {
    if (raw.source!=='lab_jobs'||!exact(raw,[...common,'total_open_jobs','status_counts','unassigned_open_jobs','remake_open_jobs'])) return null;
    const {total_open_jobs:t,unassigned_open_jobs:u,remake_open_jobs:r}=raw;
    if (!count(t)||!count(u)||!count(r)||u>t||r>t) return null;
    const statuses=statusRows(raw.status_counts,LAB,t);
    if (!statuses) return null;
    rows=[['Travaux ouverts',String(t)],...statuses,['Sans laboratoire affecté',String(u)],['Reprises',String(r)]];
  } else {
    if (raw.source!=='lab_deadlines_verified_v1'||!exact(raw,[...common,'total_open_jobs','deadline_counts'])) return null;
    const labels={overdue:'En retard (vérifiées)',due_today:'Aujourd’hui (vérifiées)',upcoming:'À venir (vérifiées)',unverified:'Échéances non vérifiées',not_applicable:'Prêts — hors retard'};
    const counts=raw.deadline_counts;
    if(!count(raw.total_open_jobs)||!object(counts)||!exact(counts,Object.keys(labels)))return null;
    let sum=0;
    rows=[];
    for(const [key,label] of Object.entries(labels)){
      const value=counts[key];
      if(!count(value))return null;
      sum+=value;rows.push([label,String(value)]);
    }
    if(!Number.isSafeInteger(sum)||sum!==raw.total_open_jobs)return null;
  }
  return {date,asOf,rows};
}
