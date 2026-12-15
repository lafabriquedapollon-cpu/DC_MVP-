import type { CSSProperties } from 'react';
import { authorizeLayout, moduleMinimumWidth, type Geometry, type Layout, type WorkspaceContext } from './studioLayouts';

/** Pure 07.1.B geometries. Module authority and min widths are checked elsewhere. */
export function geometryGridStyle(geometry: Geometry, ratio = 50): CSSProperties {
  const value = Number.isFinite(ratio) ? Math.max(37,Math.min(63,ratio)) : 50;
  const common: CSSProperties = {display:'grid',gap:'0.75rem',width:'100%',minWidth:0};
  switch (geometry) {
    case 'single': return {...common,gridTemplateColumns:'minmax(0,1fr)'};
    case 'two-columns': return {...common,gridTemplateColumns:'minmax(0,' + value + 'fr) minmax(0,' + (100-value) + 'fr)'};
    case 'two-rows': return {...common,gridTemplateColumns:'minmax(0,1fr)',gridTemplateRows:'repeat(2,minmax(0,1fr))'};
    case 'three-columns': return {...common,gridTemplateColumns:'repeat(3,minmax(0,1fr))'};
    case 'hero-two': return {...common,gridTemplateColumns:'minmax(0,' + value + 'fr) minmax(0,' + (100-value) + 'fr)',gridTemplateRows:'repeat(2,minmax(0,1fr))'};
    case 'grid-2x2': return {...common,gridTemplateColumns:'repeat(2,minmax(0,1fr))',gridTemplateRows:'repeat(2,minmax(0,1fr))'};
    case 'focus-rail': return {...common,gridTemplateColumns:'minmax(0,3fr) minmax(0,1fr)',gridTemplateRows:'repeat(2,minmax(0,1fr))'};
  }
}

export function geometrySlotStyle(geometry: Geometry, index: number): CSSProperties {
  if ((geometry === 'hero-two' || geometry === 'focus-rail') && index === 0) {
    return {gridRow:'1 / span 2',minWidth:0,minHeight:0};
  }
  return {minWidth:0,minHeight:0};
}

/** J3-a: volatile integer CSS-pixel sizing; no persistence or clinical I/O. */
export type ThreeWidths = readonly [number, number, number];
export type ThreeSplit = Readonly<{ available: number; minima: ThreeWidths; widths: ThreeWidths }>;
const THREE_GUTTERS = 24;

function safeWidths(values: ThreeWidths): boolean {
  return Array.isArray(values) && values.length === 3 &&
    values.every(v => Number.isSafeInteger(v) && v >= 0);
}

/** Reuse the existing conservative three-column admission gate. */
export function threeSplit(layout: Layout, context: WorkspaceContext, previous?: ThreeWidths): ThreeSplit | null {
  if (layout.geometry !== 'three-columns' || !authorizeLayout(layout, context).ok) return null;
  const available = Math.floor(context.cssViewportWidth) - THREE_GUTTERS;
  if (!Number.isSafeInteger(available)) return null;
  const minima: ThreeWidths = [moduleMinimumWidth(layout.slots[0].module),moduleMinimumWidth(layout.slots[1].module),moduleMinimumWidth(layout.slots[2].module)];
  const free = available - minima.reduce((a,b)=>a+b,0);
  if (free < 0) return null;
  if (previous !== undefined && !safeWidths(previous)) return null;
  const weights = previous ? previous.map((w,i)=>Math.max(0,w-minima[i])) : [1,1,1];
  const total = weights.reduce((a,b)=>a+b,0);
  if (!Number.isSafeInteger(total)) return null;
  const first = total ? Math.floor(free*(weights[0]/total)) : Math.floor(free/3);
  const second = total ? Math.min(free-first,Math.floor(free*(weights[1]/total))) : Math.floor(free/3);
  return {available,minima,widths:[minima[0]+first,minima[1]+second,minima[2]+free-first-second]};
}

/** Adjacent panes exchange pixels only; the untouched pane never moves. */
export function moveThreeSeparator(split: ThreeSplit, separator: 0 | 1, delta: number): ThreeSplit | null {
  if (!safeWidths(split.widths) || !safeWidths(split.minima) ||
      !Number.isSafeInteger(split.available) || split.available !== split.widths.reduce((a,b)=>a+b,0) ||
      split.widths.some((w,i)=>w<split.minima[i]) ||
      (separator!==0 && separator!==1) || !Number.isFinite(delta)) return null;
  const widths: [number,number,number] = [...split.widths];
  const left = separator, right = separator+1;
  const shift = Math.max(split.minima[left]-widths[left],Math.min(widths[right]-split.minima[right],Math.round(delta)));
  widths[left]+=shift; widths[right]-=shift;
  return {...split,widths};
}

/** Scope comparison only: never persist or serialize these ephemeral identifiers. */
export type FocusScope = Readonly<{tenantId:string;userId:string;workstationId:string;patientId:number}>;
export type FocusControl = 'separator-1' | 'separator-2' | 'layout-control';
function validFocusScope(s: FocusScope): boolean {
  return Boolean(s && [s.tenantId,s.userId,s.workstationId].every(v=>typeof v==='string'&&v.trim()) &&
    Number.isSafeInteger(s.patientId)&&s.patientId>0);
}
export function restoreThreeFocus(previous: FocusScope, current: FocusScope, control: FocusControl, available: readonly FocusControl[]): FocusControl | null {
  if (!validFocusScope(previous)||!validFocusScope(current)||
      previous.tenantId!==current.tenantId||previous.userId!==current.userId||
      previous.workstationId!==current.workstationId||previous.patientId!==current.patientId) return null;
  const permitted = ['separator-1','separator-2','layout-control'];
  if (!permitted.includes(control)) return null;
  return available.includes(control) ? control : available.includes('layout-control') ? 'layout-control' : null;
}
