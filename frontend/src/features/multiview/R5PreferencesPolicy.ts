/**
 * LOT07 R5 / 07-D — inert, fail-closed preference contract (DEV foundation).
 * Never persist this record to localStorage, Firebase, or an unauthenticated API.
 * Real storage MUST use an independently verified user + tenant + workstation
 * server scope, with fresh authorization on every restore and context change.
 */
import {
  authorizeLayout, projectLayoutPreference,
  type Geometry, type Layout, type LayoutPreference, type Slot, type WorkspaceContext,
} from './studioLayouts';

export type R5Signature = 'core' | 'iconic';
export type R5VerifiedScope = WorkspaceContext & Readonly<{ workstationVerified: boolean }>;
export type R5PreferenceRecord = Readonly<{
  version: 1;
  tenantId: string;
  userId: string;
  workstationId: string;
  signature: R5Signature;
  layout: LayoutPreference | null;
}>;
export type R5PreviewSession = Readonly<{
  applied: R5PreferenceRecord;
  preview: R5PreferenceRecord | null;
  previous: R5PreferenceRecord | null;
}>;

function safeScope(scope: R5VerifiedScope): boolean {
  return scope.authenticated === true && scope.workstationVerified === true &&
    typeof scope.tenantId === 'string' && scope.tenantId.trim().length > 0 &&
    typeof scope.userId === 'string' && scope.userId.trim().length > 0 &&
    typeof scope.workstationId === 'string' && scope.workstationId.trim().length > 0;
}

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value) &&
    (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null);
}

function onlyKeys(value: Record<string, unknown>, keys: readonly string[]): boolean {
  const actual = Object.keys(value);
  return actual.length === keys.length && actual.every(key => keys.includes(key));
}

function isSignature(value: unknown): value is R5Signature {
  return value === 'core' || value === 'iconic';
}

/** Sanitized projection: no patient, clinical content, free-form labels, tokens or drafts. */
export function createR5Preference(
  scope: R5VerifiedScope, signature: R5Signature, layout: Layout | null, ratio = 50,
): R5PreferenceRecord | null {
  if (!safeScope(scope) || !isSignature(signature)) return null;
  let projected: LayoutPreference | null = null;
  if (layout !== null) {
    if (!Number.isFinite(ratio) || !authorizeLayout(layout,scope,ratio).ok) return null;
    projected = projectLayoutPreference(layout,scope.userId!,scope.workstationId!,ratio);
    if (!projected) return null;
  }
  return {
    version:1,tenantId:scope.tenantId!,userId:scope.userId!,
    workstationId:scope.workstationId!,signature,layout:projected,
  };
}

/** Reject untrusted persisted JSON instead of trusting TypeScript casts.
 * Replays the latest UI permission/desktop/patient checks, NOT server RBAC.
 */
export function readR5Preference(raw: unknown, scope: R5VerifiedScope): R5PreferenceRecord | null {
  if (!safeScope(scope) || !object(raw) ||
      !onlyKeys(raw,['version','tenantId','userId','workstationId','signature','layout']) ||
      raw.version !== 1 || raw.tenantId !== scope.tenantId ||
      raw.userId !== scope.userId || raw.workstationId !== scope.workstationId ||
      !isSignature(raw.signature)) return null;
  if (raw.layout === null) return createR5Preference(scope,raw.signature,null);

  const pref=raw.layout;
  if (!object(pref) || !onlyKeys(pref,['version','userId','workstationId','id','geometry','slots','ratio']) ||
      pref.version !== 1 || pref.userId !== scope.userId ||
      pref.workstationId !== scope.workstationId || typeof pref.id !== 'string' ||
      typeof pref.geometry !== 'string' || !Array.isArray(pref.slots) ||
      !Number.isInteger(pref.ratio) || (pref.ratio as number) < 37 || (pref.ratio as number) > 63) return null;
  if (!pref.slots.every(slot => object(slot) && onlyKeys(slot,['id','module']) &&
      typeof slot.id === 'string' && typeof slot.module === 'string')) return null;

  // The canonical registry validates module names, slot IDs, geometry and cardinality;
  // the reconstructed label is constant and cannot carry patient-identifying text.
  const layout: Layout={
    id:pref.id,label:'Préférence R5',geometry:pref.geometry as Geometry,
    slots:pref.slots as Slot[],
  };
  const clean=createR5Preference(scope,raw.signature,layout,pref.ratio as number);
  if (!clean?.layout || clean.layout.id !== pref.id || clean.layout.geometry !== pref.geometry ||
      clean.layout.ratio !== pref.ratio || clean.layout.slots.length !== pref.slots.length ||
      clean.layout.slots.some((slot,index) =>
        slot.id !== (pref.slots as Array<{id:string;module:string}>)[index].id ||
        slot.module !== (pref.slots as Array<{id:string;module:string}>)[index].module)) return null;
  return clean;
}

/** Volatile preview only. No I/O is performed by any of these transitions. */
export function beginR5Preview(
  applied: unknown, scope: R5VerifiedScope,
): R5PreviewSession | null {
  const clean=readR5Preference(applied,scope);
  return clean ? {applied:clean,preview:null,previous:null} : null;
}

export function previewR5Preference(
  session: R5PreviewSession, next: unknown, scope: R5VerifiedScope,
): R5PreviewSession | null {
  const applied=readR5Preference(session.applied,scope);
  const preview=readR5Preference(next,scope);
  return applied && preview ? {applied,preview,previous:session.previous} : null;
}

export function cancelR5Preview(
  session: R5PreviewSession, scope: R5VerifiedScope,
): R5PreviewSession | null {
  const applied=readR5Preference(session.applied,scope);
  return applied ? {applied,preview:null,previous:session.previous} : null;
}

export function applyR5Preview(
  session: R5PreviewSession, scope: R5VerifiedScope,
): R5PreviewSession | null {
  const current=readR5Preference(session.applied,scope);
  const next=readR5Preference(session.preview,scope);
  return current && next ? {applied:next,preview:null,previous:current} : null;
}

export function rollbackR5Preference(
  session: R5PreviewSession, scope: R5VerifiedScope,
): R5PreviewSession | null {
  const current=readR5Preference(session.applied,scope);
  const previous=readR5Preference(session.previous,scope);
  return current && previous ? {applied:previous,preview:null,previous:null} : null;
}

/** v2 is negotiated explicitly; v1 readers stay byte-shape compatible. */
export const R5_THEMES = ['elite','emerald','rose','prestige','ocean','graphite','dark','high-contrast'] as const;
export type R5Theme = typeof R5_THEMES[number];
export type R5Appearance = Readonly<{theme:R5Theme;density:'comfortable'|'compact'}>;
export const R5_DEFAULT_APPEARANCE:R5Appearance = Object.freeze({theme:'elite',density:'comfortable'});
export type R5PreferenceRecordV2 = Readonly<Omit<R5PreferenceRecord,'version'> & {version:2;appearance:R5Appearance}>;

export function readR5Appearance(value:unknown):R5Appearance|null {
  if(!object(value)||!onlyKeys(value,['theme','density'])||
      typeof value.theme!=='string'||!R5_THEMES.includes(value.theme as R5Theme)||
      (value.density!=='comfortable'&&value.density!=='compact'))return null;
  return {theme:value.theme as R5Theme,density:value.density};
}

/** Metadata only: validates canonical projection, not permission to mount a layout.
 * Signature settings can safely preserve a saved layout even without an active patient.
 * MultiView must still call readR5Preference/authorizeLayout in its actual context.
 */
export function readR5V2Preference(raw:unknown,scope:R5VerifiedScope):R5PreferenceRecordV2|null {
  if(!safeScope(scope)||!object(raw)||
      !onlyKeys(raw,['version','tenantId','userId','workstationId','signature','layout','appearance'])||
      raw.version!==2||raw.tenantId!==scope.tenantId||raw.userId!==scope.userId||
      raw.workstationId!==scope.workstationId||!isSignature(raw.signature))return null;
  const appearance=readR5Appearance(raw.appearance);
  if(!appearance)return null;
  const base=createR5Preference(scope,raw.signature,null);
  if(!base)return null;
  if(raw.layout===null)return {...base,version:2,appearance};
  const p=raw.layout;
  if(!object(p)||!onlyKeys(p,['version','userId','workstationId','id','geometry','slots','ratio'])||
      p.version!==1||p.userId!==scope.userId||p.workstationId!==scope.workstationId||
      typeof p.id!=='string'||typeof p.geometry!=='string'||!Array.isArray(p.slots)||
      !Number.isInteger(p.ratio)||(p.ratio as number)<37||(p.ratio as number)>63)return null;
  const slots=p.slots;
  if(!slots.every((s,i)=>object(s)&&onlyKeys(s,['id','module'])&&
      s.id==='slot-'+(i+1)&&typeof s.module==='string')||
      new Set(slots.map(s=>s.module)).size!==slots.length)return null;
  const projected=projectLayoutPreference({id:p.id,label:'Préférence R5',geometry:p.geometry as Geometry,
    slots:slots as Slot[]},base.userId,base.workstationId,p.ratio as number);
  if(!projected||projected.id!==p.id||projected.geometry!==p.geometry||projected.ratio!==p.ratio||
      projected.slots.length!==slots.length||
      projected.slots.some((s,i)=>s.id!==slots[i].id||s.module!==slots[i].module))return null;
  return {...base,version:2,layout:projected,appearance};
}

export function createR5V2Preference(scope:R5VerifiedScope,signature:R5Signature,
  appearance:R5Appearance,layout:LayoutPreference|null):R5PreferenceRecordV2|null {
  const base=createR5Preference(scope,signature,null);
  return base?readR5V2Preference({...base,version:2,appearance,layout},scope):null;
}

export type R5PersistedV2 = Readonly<{revision:number;record:R5PreferenceRecordV2|null;canRollback:boolean}>;
export function readR5V2State(raw:unknown,scope:R5VerifiedScope):R5PersistedV2|null {
  if(!safeScope(scope)||!object(raw)||!onlyKeys(raw,['revision','record','canRollback'])||
      !Number.isSafeInteger(raw.revision)||(raw.revision as number)<0||typeof raw.canRollback!=='boolean')return null;
  if(raw.record===null)return raw.revision===0&&!raw.canRollback?{revision:0,record:null,canRollback:false}:null;
  const record=readR5V2Preference(raw.record,scope);
  if(!record||(raw.revision as number)<1||(raw.revision===1&&raw.canRollback))return null;
  return {revision:raw.revision as number,record,canRollback:raw.canRollback};
}
