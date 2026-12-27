/** Blank documentation structure only. No clinical rule or diagnostic/treatment content. */
export type ManualPlanningKind='diagnostic'|'treatment';
const originalSections:Record<ManualPlanningKind,readonly string[]>={
 diagnostic:[
  'Motif de consultation et priorités exprimées',
  'Constats cliniques et dossier disponible (sources / limites)',
  'Problèmes à examiner : squelettique, dento-alvéolaire, occlusion, fonction, esthétique, parodonte',
  'Discordances / informations à compléter',
  'Diagnostic retenu par le praticien (ou différé)'
 ],
 treatment:[
  'Objectifs associés aux problèmes retenus',
  'Options envisagées par le praticien',
  'Bénéfices attendus, limites et risques discutés',
  'Préférences et contraintes du patient',
  'Décision du praticien (ou décision différée)',
  'Étapes, suivi, critères de réévaluation'
 ]
};
/** CE-3b: separate observation domains; clinician authors all text. */
export const diagnosticDraftSections = [
  'Motif de consultation et priorités exprimées',
  'Données et sources examinées (méthode, qualité et limites)',
  'Synthèse squelettique',
  'Synthèse dento-alvéolaire',
  'Synthèse occlusale et moulages',
  'Synthèse esthétique et faciale',
  'Synthèse fonctionnelle',
  'État parodontal et autres éléments cliniques',
  'Discordances / informations à compléter',
  'Diagnostic retenu par le praticien (ou différé)',
] as const;
/** CE-4: documentation of clinician-selected options; no prescription. */
export const treatmentDraftSections = [
  'Objectifs associés aux problèmes retenus',
  'Options envisagées par le praticien',
  'Alternative(s) et motif du choix ou du report',
  'Bénéfices attendus, limites et risques discutés',
  'Préférences et contraintes du patient',
  'Décision du praticien (ou décision différée)',
  'Séquence proposée et points de réévaluation',
  'Suivi et critères de réévaluation',
  'Contention et suivi après traitement (si applicable)',
  'Discussion du consentement (note, pas signature)',
] as const;
const sections={diagnostic:diagnosticDraftSections,treatment:treatmentDraftSections};
type DraftField<K extends ManualPlanningKind>=(typeof sections)[K][number];
type DraftValues<K extends ManualPlanningKind>=Record<DraftField<K>,string>;
export type DiagnosticDraftField=DraftField<'diagnostic'>;
export type DiagnosticDraftValues=DraftValues<'diagnostic'>;
export type TreatmentDraftField=DraftField<'treatment'>;
export type TreatmentDraftValues=DraftValues<'treatment'>;
function parseDraft<K extends ManualPlanningKind>(kind:K,note:string):DraftValues<K>|null{
  // Only interpret the precise generated structure. Arbitrary/legacy notes stay free text.
  const fieldsList=sections[kind] as readonly DraftField<K>[];
  const headings=fieldsList.map(s=>s+' :');
  const lines=note.split('\n');
  const found=lines.flatMap((line,index)=>headings.includes(line)?[{line,index}]:[]);
  if(found.length!==headings.length||found[0]?.index!==0||found.some((v,i)=>v.line!==headings[i]))return null;
  const fields={} as DraftValues<K>;
  fieldsList.forEach((section,i)=>{
    const end=found[i+1]?.index??lines.length;
    fields[section]=lines.slice(found[i].index+1,end).join('\n');
  });
  return fields;
}
function replaceDraftField<K extends ManualPlanningKind>(kind:K,note:string,field:DraftField<K>,value:string):string{
  const parsed=parseDraft(kind,note);
  const fieldsList=sections[kind] as readonly DraftField<K>[];
  if(!parsed||!fieldsList.includes(field))return note;
  // Duplicate headings make the new note ambiguous; the text editor then
  // preserves the entire contents rather than treating them as structured fields.
  return fieldsList.map(s=>s+' :\n'+(s===field?value:parsed[s])).join('\n');
}
export const parseDiagnosticDraft=(note:string)=>parseDraft('diagnostic',note);
export const replaceDiagnosticDraftField=(note:string,field:DiagnosticDraftField,value:string)=>replaceDraftField('diagnostic',note,field,value);
export const parseTreatmentDraft=(note:string)=>parseDraft('treatment',note);
export const replaceTreatmentDraftField=(note:string,field:TreatmentDraftField,value:string)=>replaceDraftField('treatment',note,field,value);

export function fillBlankPlanningNote(kind:ManualPlanningKind,current:string):string{
 // Preserve all existing content, including legacy clinician text.
 if(current.trim()!=='')return current;
 return sections[kind].map(s=>s+' :\n').join('\n');
}
/** UI-only completeness, never an approval or clinical authority. */
export function planningNoteHasContent(kind:ManualPlanningKind,note:string):boolean{
 const headings=new Set([...sections[kind],...originalSections[kind]].map(s=>s+' :'));
 return note.split(/\r?\n/).some(line=>{const v=line.trim();return v!==''&&!headings.has(v)});
}
