import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { hasAccess } from '../../utils/accessControl';
import { useAuthStore } from '../../stores/useAuthStore';
import { api, DESKTOP_SESSION_EXIT_EVENT } from '../../services/api';
import { workstationModeService } from '../../services/workstationMode';
import type { AppUser } from '../../types';
import {
  fetchOrthoCase, fetchOrthoLongitudinalCompare, fetchOrthoTimepoints,
  type OrthoLongitudinalCompare,
} from './orthoLongitudinalCompare';
import { gateR6ThreeTimepoints, type R6Trajectory } from './r6ThreeTimepoints';
import { acquireR6ScreenGuard, type R6ScreenGuard } from './r6ScreenGuard';
import { normalizeR6PresenterUserId, projectR6Presenter, R6PresenterWindow, type R6PresenterPayload } from './r6PatientPresenter';

type Props = {
  patientId: number;
  caseId: number;
  userId: string | null;
  allowed: boolean;
  trajectory: R6Trajectory | null;
  comparison: OrthoLongitudinalCompare | undefined;
  fromOrdinal: number | null;
  toOrdinal: number | null;
};

const POLL_MS=9_000;
const AUTHORITY_TIMEOUT_MS=8_000;

// Client identity is only a binding, never an authorization grant.
function identity(user: AppUser | null | undefined, expectedUser: string | null): string | null {
  const actor=normalizeR6PresenterUserId(user?.id);
  const employer=user?.employer_id;
  if(!user || !actor || actor!==expectedUser ||
     (employer!==null && (!Number.isSafeInteger(employer) || Number(employer)<=0)) ||
     !hasAccess(user,'patients') || !hasAccess(user,'clinical'))return null;
  return JSON.stringify([actor,employer===null?actor:String(employer)]);
}

async function authority(userId: string | null, principal: string): Promise<string> {
  const {data}=await api.get<AppUser & {is_active:boolean}>('/auth/me');
  if(data.is_active!==true || identity(data,userId)!==principal)throw Error('R6_AUTHORITY');
  // Bootstrap reads verified cookie-bound workstation; unlike /state, it
  // does not automatically enroll an absent workstation.
  const station=await workstationModeService.getBootstrapState();
  if(station.authenticated!==true || station.enrollmentRequired!==false ||
     station.stationLocked!==false || station.defaultExperience!=='cabinet' ||
     typeof station.workstationId!=='string' || !station.workstationId.trim())
    throw Error('R6_WORKSTATION');
  return JSON.stringify([principal,station.workstationId]);
}


function exactRecord(value: unknown, keys: readonly string[]): value is Record<string, unknown> {
  return !!value && typeof value==='object' && !Array.isArray(value) &&
    Object.keys(value).length===keys.length &&
    keys.every(k=>Object.prototype.hasOwnProperty.call(value,k));
}

// The dedicated endpoint is mandatory. Legacy reads are only a consistency
// check, never a fallback grant. Scope remains in the authenticated parent.
async function serverProjection(patientId: number,caseId: number,principal: string,
  bound: string,expected: R6PresenterPayload): Promise<R6PresenterPayload> {
  const {data}=await api.get<unknown>(`/ortho/presenter-authority/${patientId}/${caseId}`,{
    params:{from_ordinal:expected.pair[0],to_ordinal:expected.pair[1]},
  });
  if(!exactRecord(data,['scope','projection']) ||
     !exactRecord(data.scope,['actorId','tenantId','workstationId']) ||
     typeof data.scope.actorId!=='string' || typeof data.scope.tenantId!=='string' ||
     typeof data.scope.workstationId!=='string' ||
     JSON.stringify([JSON.stringify([data.scope.actorId,data.scope.tenantId]),data.scope.workstationId])!==bound ||
     JSON.stringify([data.scope.actorId,data.scope.tenantId])!==principal)
    throw Error('R6_SCOPE');
  const projection=data.projection;
  if(!exactRecord(projection,['pair','points']) || !Array.isArray(projection.pair) ||
     projection.pair.length!==2 || projection.pair[0]!==expected.pair[0] ||
     projection.pair[1]!==expected.pair[1] || !Array.isArray(projection.points) ||
     projection.points.length!==3)throw Error('R6_PROJECTION');
  const points=projection.points.map((point:unknown,i:number)=>{
    const local=expected.points[i];
    if(!exactRecord(point,['ordinal','occurred_at','sources']) ||
       point.ordinal!==i || typeof point.occurred_at!=='string' ||
       !Number.isFinite(Date.parse(point.occurred_at)) ||
       Date.parse(point.occurred_at)!==Date.parse(local.occurred_at) ||
       !Array.isArray(point.sources) || point.sources.length<1 ||
       point.sources.length>32 || point.sources.length!==local.sources.length)
      throw Error('R6_POINT');
    const sources=point.sources.map((source:unknown,j:number)=>{
      if(!exactRecord(source,['kind']) || source.kind!==local.sources[j].kind)
        throw Error('R6_SOURCE');
      return {kind:local.sources[j].kind};
    });
    return {ordinal:i,occurred_at:point.occurred_at,sources};
  });
  return {pair:[expected.pair[0],expected.pair[1]],points};
}

/** DEV-only presentation. Every emitted snapshot follows fresh authority and
 * canonical patient reads. Context changes terminate the window; never reopen
 * automatically. The server continues to enforce patient API authorization. */
export const R6PatientPresenterControl = ({
  patientId,caseId,userId,allowed,trajectory,comparison,fromOrdinal,toOrdinal,
}: Props) => {
  const presenter=useRef<R6PresenterWindow | null>(null);
  const epoch=useRef(0);
  const screenGuard=useRef<R6ScreenGuard|null>(null);
  const timer=useRef<number | undefined>(undefined);
  const deadline=useRef<number | undefined>(undefined);
  const [opened,setOpened]=useState(false);
  const [blocked,setBlocked]=useState(false);
  const snapshot=useMemo(()=>allowed
    ? projectR6Presenter(trajectory,comparison,userId,fromOrdinal,toOrdinal)
    : null,[allowed,trajectory,comparison,userId,fromOrdinal,toOrdinal]);
  const contextKey=JSON.stringify([patientId,caseId,userId,allowed,snapshot]);
  const close=useCallback(()=>{
    epoch.current++;
    window.clearTimeout(timer.current);
    window.clearTimeout(deadline.current);
    screenGuard.current?.release();
    screenGuard.current=null;
    presenter.current?.close();
    presenter.current=null;
    setOpened(false);
  },[]);

  // Layout cleanup invalidates in-flight work before another context is painted.
  // Semantic snapshot changes (including selected pair) require explicit reopen.
  useLayoutEffect(()=>{close();return close;},[contextKey,close]);
  useLayoutEffect(()=>{
    const auth=useAuthStore.getState();
    const principal=identity(auth.user,userId);
    const unsubscribe=useAuthStore.subscribe(state=>{
      if(!state.isAuthenticated || !principal || identity(state.user,userId)!==principal)close();
    });
    const unsubscribeStation=workstationModeService.subscribe(close);
    window.addEventListener(DESKTOP_SESSION_EXIT_EVENT,close);
    window.addEventListener('pagehide',close);
    window.addEventListener('offline',close);
    return ()=>{
      unsubscribe();
      unsubscribeStation();
      window.removeEventListener(DESKTOP_SESSION_EXIT_EVENT,close);
      window.removeEventListener('pagehide',close);
      window.removeEventListener('offline',close);
    };
  },[userId,contextKey,close]);

  const open=async()=>{
    if(!snapshot||!allowed)return;
    close();
    setBlocked(false);
    const serial=epoch.current;
    const auth=useAuthStore.getState();
    const principal=identity(auth.user,userId);
    const current=()=>{
      const state=useAuthStore.getState();
      return serial===epoch.current && state.isAuthenticated &&
        principal!==null && identity(state.user,userId)===principal;
    };
    const deny=()=>{if(serial===epoch.current){close();setBlocked(true);}};
    if(!principal || !current()){deny();return;}
    // Permission prompt is initiated only on this explicit click. A late
    // permission result cannot resurrect a superseded attempt.
    deadline.current=window.setTimeout(deny,AUTHORITY_TIMEOUT_MS);
    try {
      const guard=await acquireR6ScreenGuard(deny);
      if(!current()){guard.release();return;}
      screenGuard.current=guard;
      window.clearTimeout(deadline.current);
      if(!guard.valid()){deny();return;}
    } catch {deny();return;}
    let boundScope:string|null=null;
    const verify=async()=>{
      if(!current()||!screenGuard.current?.valid()){deny();return;}
      deadline.current=window.setTimeout(deny,AUTHORITY_TIMEOUT_MS);
      try {
        const before=await authority(userId,principal);
        if(!current())return;
        if(boundScope!==null && before!==boundScope){deny();return;}
        const [verifiedCase,points]=await Promise.all([
          fetchOrthoCase(patientId),fetchOrthoTimepoints(patientId,caseId),
        ]);
        if(!current())return;
        const fresh=gateR6ThreeTimepoints(patientId,caseId,
          verifiedCase?.id===caseId && verifiedCase.patient_id===patientId?points:null);
        if(!fresh.ok || !trajectory ||
           JSON.stringify(fresh.trajectory)!==JSON.stringify(trajectory)){deny();return;}
        const pair=await fetchOrthoLongitudinalCompare(patientId,caseId,fromOrdinal!,toOrdinal!);
        if(!current())return;
        const verified=projectR6Presenter(fresh.trajectory,pair,userId,fromOrdinal,toOrdinal);
        if(!verified){deny();return;}
        const projection=await serverProjection(patientId,caseId,principal,before,verified);
        if(!current())return;
        if(!screenGuard.current?.valid()){deny();return;}
        boundScope=before;
        window.clearTimeout(deadline.current);
        if(presenter.current){
          if(!presenter.current.update(projection)){deny();return;}
        } else {
          // This branch is reachable only on the explicit initial attempt.
          const next=R6PresenterWindow.open(projection);
          if(!next){deny();return;}
          presenter.current=next;
          setOpened(true);
        }
        // Schedule after completion: never overlap verification requests.
        timer.current=window.setTimeout(()=>{void verify();},POLL_MS);
      } catch {deny();}
    };
    await verify();
  };

  return (
    <div className="mt-3 rounded-xl border border-border-main bg-card/60 p-3"
      data-testid="r6d-patient-presenter-control">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-black text-text-main">Présentation patient · second écran</p>
          <p className="mt-1 text-[11px] text-text-muted">
            Fenêtre détachable en lecture seule. Deux écrans étendus vérifiés requis ; aucun placement automatique.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {opened && <button type="button" onClick={close}
            className="rounded-lg border border-border-main px-3 py-2 text-xs font-bold text-text-main">
            Fermer la présentation
          </button>}
          <button type="button" disabled={!snapshot} onClick={open}
            className="rounded-lg border border-border-main bg-background px-3 py-2 text-xs font-bold text-text-main disabled:opacity-40">
            {opened?'Rouvrir la présentation':'Ouvrir sur un autre écran'}
          </button>
        </div>
      </div>
      {!snapshot && <p role="status" className="mt-2 text-xs text-text-muted">
        Présentation indisponible : accès, sources ou comparaison canonique non vérifiés.
      </p>}
      {blocked && <p role="alert" className="mt-2 text-xs text-text-muted">
        Présentation bloquée : accès, écrans ou fenêtre non vérifiés. Réessayez explicitement après vérification.
      </p>}
    </div>
  );
};
