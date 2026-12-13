import { useId, useRef, useState, useLayoutEffect, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import { threeSplit, moveThreeSeparator, restoreThreeFocus, type ThreeSplit, type FocusScope, type FocusControl } from './studioGeometry';
import { authorizeLayout, type Layout, type Slot, type WorkspaceContext } from './studioLayouts';

/**
 * LOT07 R3-1: opt-in two-pane splitter, isolated from the certified R2 frame.
 * Clinical modules are rendered only after the existing exact-context R-only gate.
 * This component is presentation, NEVER a substitute for server RBAC or patient-fetch guards.
 */
export type SplitSizing = 'strict' | 'content-fit';
const MIN_RATIO = 37;
const MAX_RATIO = 63;
const GUTTER_PX = 12;

export function clampSplitRatio(value: number): number {
  return Number.isFinite(value) ? Math.max(MIN_RATIO, Math.min(MAX_RATIO, Math.round(value))) : 50;
}

export function splitTracks(geometry: Layout['geometry'], ratio: number, mode: SplitSizing): string {
  const r = clampSplitRatio(ratio);
  if (geometry === 'two-columns') return 'minmax(0,' + r + 'fr) ' + GUTTER_PX + 'px minmax(0,' + (100-r) + 'fr)';
  if (geometry === 'two-rows' && mode === 'content-fit') return 'max-content ' + GUTTER_PX + 'px minmax(360px,auto)';
  if (geometry === 'two-rows') return 'minmax(0,' + r + 'fr) ' + GUTTER_PX + 'px minmax(0,' + (100-r) + 'fr)';
  throw new Error('R3-1 only supports two-pane geometries');
}

export function R3SplitWorkspace({ layout, context, renderSlot, initialRatio = 50 }: {
  layout: Layout;
  context: WorkspaceContext;
  renderSlot: (slot: Slot) => ReactNode;
  initialRatio?: number;
}) {
  const isColumns = layout.geometry === 'two-columns';
  const isRows = layout.geometry === 'two-rows';
  const [ratio, setRatio] = useState(() => clampSplitRatio(initialRatio));
  const [mode, setMode] = useState<SplitSizing>('strict');
  const gridRef = useRef<HTMLDivElement>(null);
  const pointerId = useRef<number | null>(null);
  const uid = useId();
  const panelA = uid + '-pane-a';
  const panelB = uid + '-pane-b';
  // Critically, a denied context must never invoke renderSlot or mount cached patient data.
  const permitted = (isColumns || isRows) && authorizeLayout(layout, context, ratio).ok;

  const updateRatio = (value: number) => {
    const next = clampSplitRatio(value);
    if ((isColumns || isRows) && authorizeLayout(layout, context, next).ok) setRatio(next);
  };

  const onSeparatorKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!permitted || mode !== 'strict') return;
    let next: number | null = null;
    if (event.key === 'Home') next = MIN_RATIO;
    if (event.key === 'End') next = MAX_RATIO;
    if ((isColumns && event.key === 'ArrowLeft') || (isRows && event.key === 'ArrowUp')) next = ratio - 5;
    if ((isColumns && event.key === 'ArrowRight') || (isRows && event.key === 'ArrowDown')) next = ratio + 5;
    if (next !== null) {
      event.preventDefault();
      updateRatio(next);
    }
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (!permitted || mode !== 'strict' || event.button !== 0) return;
    pointerId.current = event.pointerId;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (pointerId.current !== event.pointerId || !permitted || mode !== 'strict') return;
    const bounds = gridRef.current?.getBoundingClientRect();
    if (!bounds) return;
    const length = isColumns ? bounds.width : bounds.height;
    if (!Number.isFinite(length) || length <= GUTTER_PX) return;
    const offset = (isColumns ? event.clientX - bounds.left : event.clientY - bounds.top) - GUTTER_PX / 2;
    updateRatio(offset / (length - GUTTER_PX) * 100);
  };
  const finishPointer = () => { pointerId.current = null; };
  if (!permitted) {
    return <p role="alert" data-testid="r3-1-split-denied">
      Vues partagées indisponibles : session, droits, modules ou lisibilité non vérifiés.
    </p>;
  }

  const strict = mode === 'strict';
  const gridStyle: CSSProperties = {
    display: 'grid', width: '100%', minWidth: 0, gap: 0,
    gridTemplateColumns: isColumns ? splitTracks(layout.geometry, ratio, mode) : 'minmax(0,1fr)',
    gridTemplateRows: isRows ? splitTracks(layout.geometry, ratio, mode) : undefined,
    // Two-row previews should show BOTH independent read-only panes inside 1080p.
    // Content-fit never allocates the entire height to an unbounded dossier.
    height: strict ? (isRows ? 'min(54vh,560px)' : 'min(70vh,760px)') : 'auto',
    minHeight: strict ? (isRows ? 460 : 520) : 0,
  };
  const paneClass = 'min-w-0 min-h-0 overflow-auto overscroll-contain rounded-lg border border-border-main bg-card';
  return <section aria-label={'R3-1 — ' + layout.label}
    data-r3-1-split={layout.geometry} data-r3-1-mode={mode}
    className="relative isolate min-w-0 rounded-xl border border-border-main bg-medical-pearl p-2.5 text-text-main sm:p-3">
    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-sm font-semibold">{layout.label} · R3-1</h2>
      <div className="flex items-center gap-2">
        {isRows && <button type="button" onClick={() => { finishPointer(); setMode(strict ? 'content-fit' : 'strict'); }}
          aria-pressed={!strict} className="rounded-md border border-border-main bg-card px-3 py-2 text-xs text-text-main focus-visible:outline-2 focus-visible:outline-primary">
          {strict ? 'Ajuster au contenu' : 'Revenir au partage strict'}
        </button>}
        <button type="button" onClick={() => { finishPointer(); setMode('strict'); updateRatio(50); }}
          className="rounded-md border border-border-main bg-card px-3 py-2 text-xs text-text-main focus-visible:outline-2 focus-visible:outline-primary">
          Égaliser 50/50
        </button>
      </div>
    </div>
    <div ref={gridRef} data-testid="r3-1-grid" style={gridStyle}>
      <section id={panelA} aria-label="Panneau 1" data-v15-071-viewslot={layout.slots[0].module}
        style={isRows && !strict ? {maxHeight:'min(32vh,340px)'} : undefined}
        className={paneClass}>{renderSlot(layout.slots[0])}</section>
      {strict
        ? <div role="separator" tabIndex={0}
            aria-label={isColumns ? 'Séparateur vertical des panneaux' : 'Séparateur horizontal des panneaux'}
            aria-orientation={isColumns ? 'vertical' : 'horizontal'}
            aria-valuemin={MIN_RATIO} aria-valuemax={MAX_RATIO} aria-valuenow={ratio}
            aria-valuetext={ratio + ' % pour le premier panneau'} aria-controls={panelA + ' ' + panelB}
            data-testid="r3-1-separator" onKeyDown={onSeparatorKey}
            onPointerDown={onPointerDown} onPointerMove={onPointerMove}
            onPointerUp={finishPointer} onPointerCancel={finishPointer}
            onLostPointerCapture={finishPointer}
            style={{touchAction:'none',cursor:isColumns?'col-resize':'row-resize'}}
            className="group relative flex items-center justify-center rounded-sm bg-border-hover transition-colors hover:bg-primary/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">
            <span aria-hidden="true" className={
              'pointer-events-none flex items-center justify-center rounded-full border border-border-hover bg-card shadow-sm transition-colors group-hover:border-primary group-focus-visible:border-primary ' +
              (isColumns ? 'h-14 w-2.5' : 'h-2.5 w-14')
            }>
              <span className={'rounded-full bg-primary/70 ' + (isColumns ? 'h-7 w-1' : 'h-1 w-7')} />
            </span>
          </div>
        : <div aria-hidden="true" className="bg-border-main" />}
      <section id={panelB} aria-label="Panneau 2" data-v15-071-viewslot={layout.slots[1].module}
        style={isRows && !strict ? {minHeight:220} : undefined}
        className={paneClass}>{renderSlot(layout.slots[1])}</section>
    </div>
    <p className="mt-2 text-xs text-text-muted">
      {strict ? 'Partage ajustable : flèches, Début/Fin ou glisser le séparateur.' : 'Hauteur du premier panneau adaptée à son contenu.'}
      {' '}Lecture seule · sans enregistrement.
    </p>
  </section>;
}

/** J3-b DEV three-column candidate. No storage, no clinical request, no authority grant. */
export function R3ThreeWorkspace({layout,context,renderSlot}:{
  layout:Layout;context:WorkspaceContext;renderSlot:(slot:Slot)=>ReactNode;
}) {
  const uid=useId();
  const admitted=threeSplit(layout,context);
  if (!admitted) return <p role="alert" data-testid="r3-three-denied">Vues partagées indisponibles.</p>;
  // Unmount all clinical children and volatile UI state on any identity or slot change.
  const scope:FocusScope={tenantId:context.tenantId!,userId:context.userId!,workstationId:context.workstationId!,patientId:context.patientId!};
  if (!Number.isSafeInteger(scope.patientId)||scope.patientId<=0) return <p role="alert">Patient non vérifié.</p>;
  const key=JSON.stringify([scope.tenantId,scope.userId,scope.workstationId,scope.patientId,layout.id,layout.slots.map(s=>[s.id,s.module])]);
  return <ThreeWorkspaceInner key={key} uid={uid} layout={layout} context={context} scope={scope} initial={admitted} renderSlot={renderSlot}/>;
}

function ThreeWorkspaceInner({uid,layout,context,scope,initial,renderSlot}:{
  uid:string;layout:Layout;context:WorkspaceContext;scope:FocusScope;initial:ThreeSplit;renderSlot:(slot:Slot)=>ReactNode;
}) {
  const [saved,setSaved]=useState(initial);
  const split=saved.available===initial.available?saved:threeSplit(layout,context,saved.widths)??initial;
  const drag=useRef<{id:number;separator:0|1;x:number;start:ThreeSplit}|null>(null);
  const grid=useRef<HTMLDivElement>(null);
  const reset=useRef<HTMLButtonElement>(null);
  const separators=useRef<Array<HTMLDivElement|null>>([null,null]);
  const focus=useRef<{scope:FocusScope;control:FocusControl}|null>(null);
  const ids=[uid+'-a',uid+'-b',uid+'-c'];
  useLayoutEffect(()=>{
    drag.current=null;
    if(saved.available!==split.available)setSaved(split);
    const prior=focus.current;
    // Do not steal focus from an unrelated control. Restore only a lost local focus.
    if(prior && document.activeElement===document.body){
      const target=restoreThreeFocus(prior.scope,scope,prior.control,['separator-1','separator-2','layout-control']);
      (target==='separator-1'?separators.current[0]:target==='separator-2'?separators.current[1]:target==='layout-control'?reset.current:null)?.focus();
    }
  },[initial.available]);
  const move=(separator:0|1,delta:number)=>{
    setSaved(current=>{
      const base=current.available===initial.available?current:threeSplit(layout,context,current.widths)??initial;
      return moveThreeSeparator(base,separator,delta)??base;
    });
  };
  const clearDrag=()=>{drag.current=null;};
  const pane=(index:number)=><section key={layout.slots[index].id} id={ids[index]} aria-label={'Panneau '+(index+1)}
    data-v15-071-viewslot={layout.slots[index].module} data-testid={'r3-three-pane-'+index}
    className="min-w-0 min-h-0 overflow-auto overscroll-contain rounded-lg border border-border-main bg-card">{renderSlot(layout.slots[index])}</section>;
  const separator=(index:0|1)=>{
    const min=split.minima[index],max=split.widths[index]+split.widths[index+1]-split.minima[index+1];
    const control:FocusControl=index===0?'separator-1':'separator-2';
    return <div ref={el=>{separators.current[index]=el;}} role="separator" tabIndex={0}
      aria-label={'Séparateur '+(index+1)} aria-orientation="vertical" aria-controls={ids[index]+' '+ids[index+1]}
      aria-valuemin={min} aria-valuemax={max} aria-valuenow={split.widths[index]} aria-valuetext={split.widths[index]+' pixels'}
      data-testid={'r3-three-separator-'+index}
      onFocus={()=>{focus.current={scope,control};}}
      onKeyDown={event=>{
        const delta=event.key==='ArrowLeft'?-12:event.key==='ArrowRight'?12:event.key==='Home'?-split.available:event.key==='End'?split.available:null;
        if(delta!==null){event.preventDefault();move(index,delta);}
      }}
      onPointerDown={event=>{
        if(event.button!==0)return;
        event.currentTarget.focus();
        drag.current={id:event.pointerId,separator:index,x:event.clientX,start:split};
        event.currentTarget.setPointerCapture?.(event.pointerId);event.preventDefault();
      }}
      onPointerMove={event=>{
        const d=drag.current;
        if(!d||d.id!==event.pointerId||d.separator!==index||d.start.available!==split.available)return;
        const next=moveThreeSeparator(d.start,index,event.clientX-d.x);
        if(next)setSaved(next);
      }}
      onPointerUp={clearDrag} onPointerCancel={clearDrag} onLostPointerCapture={clearDrag}
      style={{touchAction:'none',cursor:'col-resize',background:'var(--color-border-hover, #a3a3a3)',outlineOffset:2}}
      className="relative rounded-sm focus-visible:outline-2 focus-visible:outline-primary"/>;
  };
  return <section aria-label="R3 — trois volets" data-testid="r3-three-workspace"
    onFocusCapture={event=>{if(event.target!==reset.current&&!separators.current.includes(event.target as HTMLDivElement))focus.current=null;}}
    onBlur={event=>{if(event.relatedTarget instanceof Node&&!event.currentTarget.contains(event.relatedTarget))focus.current=null;}}
    className="min-w-0 text-text-main">
    <div className="mb-2 flex items-center justify-between gap-2">
      <h2 className="text-sm font-semibold">{layout.label} · R3</h2>
      <button ref={reset} type="button" onFocus={()=>{focus.current={scope,control:'layout-control'};}}
        onClick={()=>{clearDrag();setSaved(initial);}} className="rounded-md border px-3 py-2 text-xs">Réinitialiser les largeurs</button>
    </div>
    <div ref={grid} data-testid="r3-three-grid" style={{display:'grid',gridTemplateColumns:split.widths[0]+'px 12px '+split.widths[1]+'px 12px '+split.widths[2]+'px',height:'min(70vh,760px)',minHeight:520,width:'100%'}}>
      {pane(0)}{separator(0)}{pane(1)}{separator(1)}{pane(2)}
    </div>
    <p className="mt-2 text-xs text-text-muted">Lecture seule · réglage temporaire · flèches, Début/Fin ou glisser.</p>
  </section>;
}
