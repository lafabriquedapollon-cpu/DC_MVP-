import React, { useState } from 'react';
import { PremiumOdontogramSVG } from './PremiumOdontogramSVG';
import type { OdontogramType, SurfaceState, ToothSurfaceState } from './types';

type Face = keyof ToothSurfaceState;
const faces: readonly Face[] = ['M','D','O','V','P'];
const labels: Record<Face,string> = {M:'Mésiale',D:'Distale',O:'Occlusale / incisale',V:'Vestibulaire',P:'Palatine / linguale'};
const localStates: readonly SurfaceState[] = ['HEALTHY','CARIES','FILLING_COMPOSITE'];
const wholeStates: readonly SurfaceState[] = ['CROWN','ROOT_CANAL','ABSENT'];
const stateLabels: Partial<Record<SurfaceState,string>> = {HEALTHY:'Saine',CARIES:'Carie',FILLING_COMPOSITE:'Composite',CROWN:'Couronne',ROOT_CANAL:'Traitement canalaire',ABSENT:'Absente'};
const label = (s: SurfaceState) => stateLabels[s] ?? s;
type Props = {
 type: OdontogramType;
 state: Record<number,ToothSurfaceState>;
 disabled?: boolean;
 canChooseDentition: boolean;
 readableChart?: boolean;
 onTypeChange: (type:OdontogramType)=>void;
 onChange: (state:Record<number,ToothSurfaceState>)=>void;
 onPendingChange: (pending:boolean)=>void;
};

// A tooth is a selection, never a diagnosis. Existing five-face records are
// preserved verbatim. A previously unrecorded tooth has no implicit healthy faces.
export const ClinicalAnatomicalEditor: React.FC<Props> = ({type,state,disabled=false,canChooseDentition,readableChart=false,onTypeChange,onChange,onPendingChange})=>{
 const [selected,setSelected]=useState<number|null>(null);
 const [pending,setPending]=useState<Partial<ToothSurfaceState>|null>(null);
 const recorded=selected===null?undefined:state[selected];
 const displayed=pending??recorded??{};
 const complete=faces.every(f=>displayed[f]!==undefined);
 const blocked=disabled||pending!==null;
 const edit=(face:Face,value:SurfaceState)=>{
  if(disabled||selected===null||!localStates.includes(value))return;
  const next={...displayed,[face]:value};
  setPending(next);onPendingChange(true);
 };
 const cancel=()=>{setPending(null);onPendingChange(false)};
 const apply=(next:ToothSurfaceState)=>{
  if(disabled||selected===null)return;
  if(!recorded||faces.some(f=>recorded[f]!==next[f]))onChange({...state,[selected]:next});
  cancel();
 };
 const changeType=(next:OdontogramType)=>{
  if(blocked||!canChooseDentition||Object.keys(state).length||type===next)return;
  setSelected(null);onTypeChange(next);
 };
 const chart=<PremiumOdontogramSVG type={type} selectedTooth={selected} readOnly={blocked} onToothClick={n=>{if(!blocked)setSelected(n)}}/>;
 return <div data-clinical-anatomical-editor className="min-w-0 space-y-3">
  <div className="flex flex-wrap gap-2">
   {(['ADULT','PEDIATRIC'] as const).map(t=><button key={t} type="button" aria-pressed={type===t}
    disabled={blocked||!canChooseDentition||Object.keys(state).length>0}
    className="min-h-10 rounded-xl border border-border-main px-3 text-sm font-semibold disabled:opacity-60"
    onClick={()=>changeType(t)}>{t==='ADULT'?'Adulte':'Enfant'}</button>)}
  </div>
  <p className="text-xs text-text-muted">Les dents non renseignées ne sont pas déclarées saines. Choisir une dent, puis renseigner explicitement ses cinq faces.</p>
  {readableChart?<><div className="dc-clinical-chart-scroll" role="region" aria-label="Odontogramme clinique cinq faces défilable" tabIndex={0}>{chart}</div><p className="text-xs text-text-muted">Faites défiler le schéma si nécessaire pour lire les numéros FDI.</p></>:chart}
  <p className="text-xs text-text-muted" data-clinical-recorded-teeth>Dents renseignées : {Object.keys(state).length?Object.keys(state).map(Number).sort((a,b)=>a-b).join(', '):'Aucune'}</p>
  {selected!==null&&<section aria-label={'Faces de la dent '+selected} className="min-w-0 space-y-3 rounded-xl border border-border-main p-3">
   <h5 className="font-semibold text-text-main">Dent {selected} · {recorded?'État renseigné':'Non renseignée'}</h5>
   <div className="grid gap-2 sm:grid-cols-2">
    {faces.map(f=><label key={f} className="min-w-0 text-xs font-semibold text-text-main">{f} · {labels[f]}
     <select aria-label={'Face '+f} value={displayed[f]??''} disabled={disabled}
      className="mt-1 block min-h-11 w-full rounded-lg border border-border-main bg-card px-2 text-sm"
      onChange={e=>edit(f,e.target.value as SurfaceState)}>
      <option value="" disabled>Non renseignée</option>
      {displayed[f]&&!localStates.includes(displayed[f]!)&&<option value={displayed[f]} disabled>{label(displayed[f]!)}</option>}
      {localStates.map(s=><option key={s} value={s}>{label(s)}</option>)}
     </select></label>)}
   </div>
   <div className="flex flex-wrap gap-2">
    {wholeStates.map(s=><button key={s} type="button" disabled={disabled||pending!==null}
     className="min-h-11 rounded-lg border border-border-main px-3 text-xs font-semibold"
     onClick={()=>{setPending({M:s,D:s,O:s,V:s,P:s});onPendingChange(true)}}>{label(s)} · cinq faces</button>)}
   </div>
   {pending!==null&&<div className="flex flex-wrap items-center gap-2">
    <button type="button" disabled={disabled||!complete} className="min-h-11 rounded-lg bg-primary px-3 text-sm font-semibold text-white disabled:opacity-40"
     onClick={()=>{if(complete)apply(displayed as ToothSurfaceState)}}>Appliquer à la dent</button>
    <button type="button" disabled={disabled} className="min-h-11 rounded-lg border border-border-main px-3 text-sm" onClick={cancel}>Annuler la modification</button>
    <p role="status" className="w-full text-xs text-text-muted">{complete?'Valider les faces avant enregistrement.':'Toutes les faces doivent être renseignées explicitement.'}</p>
   </div>}
  </section>}
 </div>;
};
