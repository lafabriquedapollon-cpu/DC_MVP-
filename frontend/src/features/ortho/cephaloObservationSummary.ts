import {parsePreDiagnostic} from './cephaloPreDiagnostic';

export type ObservationGroup={title:string;rows:Array<{label:string;value:string}>};
const unknown='Non renseigné';
const mm=(v:number|null|undefined)=>typeof v==='number'?v.toLocaleString('fr-FR',{maximumFractionDigits:3})+' mm':unknown;
const difference=(a:number|null|undefined,b:number|null|undefined)=>typeof a==='number'&&typeof b==='number'?mm(Math.round((a-b)*1000)/1000):unknown;
const labels:Record<string,string>={U_OVAL:'U / ovale',V_TAPERED:'V / triangulaire',SQUARE:'Carrée',BAYONET_ATYPICAL:'Baïonnette / atypique',ASYMMETRIC:'Asymétrique',NC:'Non évaluable',TEMPORAIRE:'Temporaire',MIXTE:'Mixte',PERMANENTE:'Permanente',EVALUABLE:'Évaluable',RETAKE:'À reprendre',ABSENT:'Absente',NONE_OBSERVED:'Non observée',RIGHT:'Droite',LEFT:'Gauche',BILATERAL:'Bilatérale',ANTERIOR:'Antérieure'};
const label=(v:string|null|undefined)=>v==null||v.trim()===''?unknown:labels[v]??v;
const plain=(v:string|null|undefined)=>v==null||v.trim()===''?unknown:v;
const cls=(v:string|null|undefined)=>v==='I'||v==='II'||v==='III'?'Classe '+v:label(v);
const row=(label:string,value:string)=>({label,value});
export function observationSummary(input:unknown):ObservationGroup[]|null{
 const s=parsePreDiagnostic(input); if(!s)return null;
 const groups:ObservationGroup[]=[];
 for(const [title,a] of [['Arcade maxillaire',s.maxillary],['Arcade mandibulaire',s.mandibular]] as const){
  groups.push({title,rows:[
   row('Espace disponible',mm(a?.available_mm)),row('Espace nécessaire',mm(a?.required_mm)),
   row('DDM mesurée (disponible − nécessaire)',difference(a?.available_mm,a?.required_mm)),
   row('Estimation céphalométrique manuelle',mm(a?.cephalo_estimate_mm)),row('Méthode / justification',plain(a?.cephalo_method)),row('Provenance de la mesure',plain(a?.source_note)),
   row('Forme',label(a?.form)),row('Largeur intercanine',mm(a?.intercanine_mm)),row('Largeur intermolaire',mm(a?.intermolar_mm)),row('Courbe de Spee',mm(a?.spee_mm))
  ]});
 }
 const o=s.occlusion;
 const mR=o?.molar_right,mL=o?.molar_left;
 const subdivision=mR==='II'&&mL==='I'?'Droite : II / gauche : I':mL==='II'&&mR==='I'?'Gauche : II / droite : I':mR==='II'&&mL==='II'?'Classe II bilatérale':mR&&mL&&mR!=='NC'&&mL!=='NC'?(mR==='II'||mL==='II'?'Discordance : consulter les côtés':'Aucune classe II molaire saisie'):unknown;
 groups.push({title:'Occlusion · côtés du patient',rows:[
  row('Molaire droite',cls(o?.molar_right)),row('Molaire gauche',cls(o?.molar_left)),row('Canine droite',cls(o?.canine_right)),row('Canine gauche',cls(o?.canine_left)),row('Relation de classe II',subdivision),row('Division incisive saisie',label(o?.division)),
  row('Surplomb signé',mm(o?.overjet_mm)),row('Recouvrement signé',mm(o?.overbite_mm)),row('Médiane maxillaire (+ droite patient)',mm(o?.midline_max_mm)),row('Médiane mandibulaire (+ droite patient)',mm(o?.midline_mand_mm)),row('Occlusion croisée',label(o?.crossbite)),row('Observations occlusales',plain(o?.note))
 ]});
 const ratio=(max:number|null|undefined,mand:number|null|undefined)=>s.dentition!=='PERMANENTE'?'Non calculé (denture permanente requise)':typeof max==='number'&&max>0&&typeof mand==='number'&&mand>0?(mand/max*100).toFixed(2)+' %':unknown;
 groups.push({title:'Denture et Bolton',rows:[row('Denture',label(s.dentition)),row('Somme antérieure maxillaire',mm(s.bolton_anterior_max_mm)),row('Somme antérieure mandibulaire',mm(s.bolton_anterior_mand_mm)),row('Rapport antérieur',ratio(s.bolton_anterior_max_mm,s.bolton_anterior_mand_mm)),row('Somme globale maxillaire',mm(s.bolton_total_max_mm)),row('Somme globale mandibulaire',mm(s.bolton_total_mand_mm)),row('Rapport global',ratio(s.bolton_total_max_mm,s.bolton_total_mand_mm))]});
 for(const [title,p] of [['Face au repos',s.face],['Profil',s.profile],['Sourire',s.smile]] as const){
  groups.push({title,rows:[row('Qualité saisie',label(p?.quality)),row('Observation',plain(p?.observation))]});
 }
 groups.push({title:'Autres observations manuelles',rows:[row('Exposition gingivale',mm(s.gingival_display_mm)),row('Exposition incisive',mm(s.incisal_display_mm)),row('Examen fonctionnel / ATM / habitudes',plain(s.functional_note)),row('Limites / notes',plain(s.notes))]});
 return groups;
}
