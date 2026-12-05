import React, { useMemo } from 'react';
import { cn } from '../../utils/cn';
import type { OdontogramType } from './types';
import { getAnatomicalReference } from './anatomicalReference.mjs';
import './premiumAnatomical.css';

export type BridgePreviewRole = 'pillar' | 'pontic';

interface PremiumOdontogramSVGProps {
  /** Explicit roles for ONE preview group, not a clinical or financial record. */
  bridgePreviewRoles?: Readonly<Partial<Record<number, BridgePreviewRole>>>;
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
  type='ADULT', selectedTooth=null, multiSelectedTeeth=[], bridgePreviewRoles, onToothClick,
  readOnly=false, className, showNumbers=true,
}) => {
  const kind=type==='ADULT'?'adult':'child';
  const reference=useMemo(()=>{
    try { return getAnatomicalReference(kind); }
    catch { return null; }
  },[kind]);
  // No role inferred from normal single/multi-selection. Refuse the whole
  // overlay if the caller supplies an unknown FDI or an unsupported role.
  const explicitEntries = Object.entries(bridgePreviewRoles ?? {});
  const invalidPreview = explicitEntries.some(([id, role]) =>
    !reference?.zones.some(z => String(z.fdi) === id) || (role !== 'pillar' && role !== 'pontic'));
  const roles = invalidPreview ? new Map<number, BridgePreviewRole>() :
    new Map<number, BridgePreviewRole>(explicitEntries.map(([id, role]) => [Number(id), role as BridgePreviewRole]));
  const selected=reference?.zones.filter(z=>bridgePreviewRoles !== undefined ? roles.has(z.fdi) :
    z.fdi===selectedTooth||multiSelectedTeeth.includes(z.fdi)).map(z=>z.fdi)??[];
  // Reference zones are validated in anatomical row order. Never link across
  // a missing selected tooth or the upper/lower arch boundary.
  const zones=reference?.zones??[];
  const archLength=zones.length/2;
  const links=zones.flatMap((zone,i)=>i>0&&i!==archLength&&roles.has(zones[i-1].fdi)&&roles.has(zone.fdi)
    ? [{a:zones[i-1],b:zone}] : []);
  const canSelect=!readOnly&&typeof onToothClick==='function';
  return (
    <div className={cn('dc-premium-anatomy w-full min-w-0 rounded-2xl border border-border-main bg-card/80 p-1 sm:p-2',className)}
      data-premium-odontogram={kind==='adult'?'adult':'pediatric'}
      data-odontogram-asset={kind==='adult'?'user-reference-adult-v3':'user-reference-child-v3'}>
      {!reference ? <p role="alert">Référence anatomique indisponible ou invalide. Sélection dentaire bloquée.</p> : <>
        <div className="dc-premium-anatomy-summary" aria-live="polite" data-odontogram-summary>
          {invalidPreview ? <span role="alert">Aperçu bridge invalide.</span> :
            selected.length ? <>Dents sélectionnées : {selected.map(id=>roles.has(id)?id+' · '+(roles.get(id)==='pillar'?'Pilier':'Intermédiaire'):String(id)).join(' · ')}</> : 'Aucune dent sélectionnée'}
        </div>
        {/* Source coordinates remain unchanged; display-only crop includes both dentitions and FDI labels. */}
        <svg viewBox="0 180 1000 440" className="dc-premium-anatomy-chart" role="group"
          aria-label={kind==='adult'?'Odontogramme adulte':'Odontogramme enfant'} preserveAspectRatio="xMidYMid meet">
          {reference.paths.map((d,i)=><path key={i} d={d} fillRule="evenodd"
            className={i===0?'dc-premium-anatomy-fill':'dc-premium-anatomy-line'} pointerEvents="none"/>)}
          {showNumbers&&reference.labels.map(t=><text key={t.fdi} x={t.x} y={t.y}
            textAnchor="middle" className="dc-premium-anatomy-fdi" pointerEvents="none">{t.fdi}</text>)}
          {links.map(({a,b})=><line key={a.fdi+'-'+b.fdi} data-bridge-link={a.fdi+'-'+b.fdi}
            x1={a.center[0]} y1={a.center[1]} x2={b.center[0]} y2={b.center[1]}
            className="dc-premium-bridge-link" pointerEvents="none" aria-hidden="true"/>)}
          {reference.zones.map(z=>{
            const pressed=selected.includes(z.fdi);
            const role=roles.get(z.fdi);
            return <polygon key={z.fdi} data-fdi={z.fdi} data-bridge-role={role} data-selection={role??(pressed?'single':'none')}
              points={z.points.map(p=>p.join(',')).join(' ')}
              className="dc-premium-anatomy-zone" data-interactive={canSelect?'true':'false'}
              role={canSelect?'button':undefined} tabIndex={canSelect?0:undefined}
              aria-label={canSelect?'Dent '+z.fdi+(role?' · '+(role==='pillar'?'Pilier':'Intermédiaire'):''):undefined} aria-pressed={canSelect?pressed:undefined}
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
