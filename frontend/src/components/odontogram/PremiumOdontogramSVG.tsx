import React, { useMemo } from 'react';
import { cn } from '../../utils/cn';
import type { OdontogramType } from './types';
import { getAnatomicalReference } from './anatomicalReference.mjs';
import './premiumAnatomical.css';

interface PremiumOdontogramSVGProps {
  type?: OdontogramType;
  selectedTooth?: number | null;
  multiSelectedTeeth?: number[];
  onToothClick?: (toothNumber: number) => void;
  readOnly?: boolean;
  className?: string;
  showNumbers?: boolean;
}

// Controlled presentation only: no clinical state, role inference, network or persistence.
export const PremiumOdontogramSVG: React.FC<PremiumOdontogramSVGProps> = ({
  type='ADULT', selectedTooth=null, multiSelectedTeeth=[], onToothClick,
  readOnly=false, className, showNumbers=true,
}) => {
  const kind=type==='ADULT'?'adult':'child';
  const reference=useMemo(()=>{
    try { return getAnatomicalReference(kind); }
    catch { return null; }
  },[kind]);
  const selected=reference?.zones.filter(z=>z.fdi===selectedTooth||multiSelectedTeeth.includes(z.fdi)).map(z=>z.fdi)??[];
  const canSelect=!readOnly&&typeof onToothClick==='function';
  return (
    <div className={cn('dc-premium-anatomy w-full min-w-0 rounded-2xl border border-border-main bg-card/80 p-1 sm:p-2',className)}
      data-premium-odontogram={kind==='adult'?'adult':'pediatric'}
      data-odontogram-asset={kind==='adult'?'user-reference-adult-v3':'user-reference-child-v3'}>
      {!reference ? <p role="alert">Référence anatomique indisponible ou invalide. Sélection dentaire bloquée.</p> : <>
        <div className="dc-premium-anatomy-summary" aria-live="polite" data-odontogram-summary>
          {selected.length ? <>Dents sélectionnées : {selected.join(' · ')}</> : 'Aucune dent sélectionnée'}
        </div>
        {/* Source coordinates remain unchanged; display-only crop includes both dentitions and FDI labels. */}
        <svg viewBox="0 180 1000 440" className="dc-premium-anatomy-chart" role="group"
          aria-label={kind==='adult'?'Odontogramme adulte':'Odontogramme enfant'} preserveAspectRatio="xMidYMid meet">
          {reference.paths.map((d,i)=><path key={i} d={d} fillRule="evenodd"
            className={i===0?'dc-premium-anatomy-fill':'dc-premium-anatomy-line'} pointerEvents="none"/>)}
          {showNumbers&&reference.labels.map(t=><text key={t.fdi} x={t.x} y={t.y}
            textAnchor="middle" className="dc-premium-anatomy-fdi" pointerEvents="none">{t.fdi}</text>)}
          {reference.zones.map(z=>{
            const pressed=selected.includes(z.fdi);
            return <polygon key={z.fdi} data-fdi={z.fdi} data-selection={pressed?'single':'none'}
              points={z.points.map(p=>p.join(',')).join(' ')}
              className="dc-premium-anatomy-zone" data-interactive={canSelect?'true':'false'}
              role={canSelect?'button':undefined} tabIndex={canSelect?0:undefined}
              aria-label={canSelect?'Dent '+z.fdi:undefined} aria-pressed={canSelect?pressed:undefined}
              onClick={()=>{if(canSelect)onToothClick?.(z.fdi)}}
              onKeyDown={event=>{if(canSelect&&(event.key==='Enter'||event.key===' ')){
                event.preventDefault();onToothClick?.(z.fdi);
              }}}/>;
          })}
        </svg>
      </>}
    </div>
  );
};
export default PremiumOdontogramSVG;
