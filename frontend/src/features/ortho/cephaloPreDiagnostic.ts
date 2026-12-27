/** Manual observations only. Never a clinical conclusion or verification. */
type Arc = { available_mm?:number|null; required_mm?:number|null; cephalo_estimate_mm?:number|null; cephalo_method?:string|null; form?:'U_OVAL'|'V_TAPERED'|'SQUARE'|'BAYONET_ATYPICAL'|'ASYMMETRIC'|'NC'|null; intercanine_mm?:number|null; intermolar_mm?:number|null; spee_mm?:number|null; source_note?:string|null };
type Class='I'|'II'|'III'|'NC'|null;
type Occlusion={molar_right?:Class;molar_left?:Class;canine_right?:Class;canine_left?:Class;division?:'1'|'2'|'NC'|null;overjet_mm?:number|null;overbite_mm?:number|null;midline_max_mm?:number|null;midline_mand_mm?:number|null;crossbite?:'NONE_OBSERVED'|'RIGHT'|'LEFT'|'BILATERAL'|'ANTERIOR'|'NC'|null;note?:string|null};
type Photo={observation?:string|null;quality?:'EVALUABLE'|'RETAKE'|'ABSENT'|'NC'|null;source_ref?:string|null};
export type PreDiagnosticV1={schema_version:1;source_kind:'MANUAL_OBSERVATION_UNVALIDATED';maxillary?:Arc|null;mandibular?:Arc|null;occlusion?:Occlusion|null;face?:Photo|null;profile?:Photo|null;smile?:Photo|null;dentition?:'TEMPORAIRE'|'MIXTE'|'PERMANENTE'|'NC'|null;bolton_anterior_max_mm?:number|null;bolton_anterior_mand_mm?:number|null;bolton_total_max_mm?:number|null;bolton_total_mand_mm?:number|null;gingival_display_mm?:number|null;incisal_display_mm?:number|null;functional_note?:string|null;notes?:string|null};
type Rule=(v:unknown)=>boolean;
const nullable=(r:Rule):Rule=>v=>v===null||r(v);
const enumOf=(...xs:string[]):Rule=>nullable(v=>typeof v==='string'&&xs.includes(v));
const number=(signed=false):Rule=>nullable(v=>typeof v==='number'&&Number.isFinite(v)&&(signed||v>=0));
const note:Rule=nullable(v=>typeof v==='string'&&v.length<=1000);
const ref:Rule=nullable(v=>typeof v==='string'&&v.length>0&&v.length<=160);
const object=(rules:Record<string,Rule>):Rule=>nullable(v=>!!v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).every(k=>Object.hasOwn(rules,k)&&rules[k]((v as Record<string,unknown>)[k])));
const arc=object({available_mm:number(),required_mm:number(),cephalo_estimate_mm:number(true),cephalo_method:note,form:enumOf('U_OVAL','V_TAPERED','SQUARE','BAYONET_ATYPICAL','ASYMMETRIC','NC'),intercanine_mm:number(),intermolar_mm:number(),spee_mm:number(),source_note:note});
const cls=enumOf('I','II','III','NC');
const occlusion=object({molar_right:cls,molar_left:cls,canine_right:cls,canine_left:cls,division:enumOf('1','2','NC'),overjet_mm:number(true),overbite_mm:number(true),midline_max_mm:number(true),midline_mand_mm:number(true),crossbite:enumOf('NONE_OBSERVED','RIGHT','LEFT','BILATERAL','ANTERIOR','NC'),note});
const photo=object({observation:note,quality:enumOf('EVALUABLE','RETAKE','ABSENT','NC'),source_ref:ref});
const root=object({schema_version:v=>v===1,source_kind:v=>v==='MANUAL_OBSERVATION_UNVALIDATED',maxillary:arc,mandibular:arc,occlusion,face:photo,profile:photo,smile:photo,dentition:enumOf('TEMPORAIRE','MIXTE','PERMANENTE','NC'),bolton_anterior_max_mm:number(),bolton_anterior_mand_mm:number(),bolton_total_max_mm:number(),bolton_total_mand_mm:number(),gingival_display_mm:number(),incisal_display_mm:number(),functional_note:note,notes:note});
export function parsePreDiagnostic(v:unknown):PreDiagnosticV1|null {
 if(v===null||v===undefined)return null;
 if(!root(v)||(v as PreDiagnosticV1).schema_version!==1||(v as PreDiagnosticV1).source_kind!=='MANUAL_OBSERVATION_UNVALIDATED')throw Error('Bilan prédiagnostique incompatible : aucune donnée ne sera remplacée.');
 return structuredClone(v) as PreDiagnosticV1;
}
