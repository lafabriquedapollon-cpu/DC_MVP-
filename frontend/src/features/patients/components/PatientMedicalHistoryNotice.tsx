import {useId, useState} from 'react';
import {AlertTriangle} from 'lucide-react';
import {cn} from '../../../utils/cn';

/** Display already-provided dossier context; never copy it into an analysis. */
export function PatientMedicalHistoryNotice({text,compact}:{text:string;compact:boolean}) {
  const [expanded,setExpanded]=useState(false);
  const contentId=useId();
  return <div className={cn('bg-danger-surface border border-danger-border flex items-start text-danger shadow-sm',compact?'p-2.5 rounded-xl gap-2':'p-4 rounded-2xl gap-3')}>
    <AlertTriangle className={cn('shrink-0 mt-0.5',compact?'w-4 h-4':'w-5 h-5')} aria-hidden="true"/>
    <div className="min-w-0 flex-1">
      <h4 className={cn('font-black uppercase tracking-widest',compact?'text-[10px] mb-0.5':'text-sm mb-1')}>Antécédents Médicaux</h4>
      <p id={contentId} className={cn('font-medium whitespace-pre-wrap break-words',compact?'text-xs':'text-sm',compact&&!expanded&&'line-clamp-2')}>{text}</p>
      {compact&&<button type="button" aria-expanded={expanded} aria-controls={contentId} onClick={()=>setExpanded(v=>!v)}
        className="mt-1 min-h-8 rounded text-xs font-semibold underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2"
        style={{outlineColor:'var(--control-focus)'}}>{expanded?'Réduire les antécédents':'Lire tous les antécédents'}</button>}
    </div>
  </div>;
}
