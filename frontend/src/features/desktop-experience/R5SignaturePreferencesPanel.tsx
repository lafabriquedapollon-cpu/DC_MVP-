import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import type { AppUser } from '../../types';
import {useAuthStore} from '../../stores/useAuthStore';
import {workstationModeService,type WorkstationBootstrapState} from '../../services/workstationMode';
import {mountR5RuntimeAppearance} from '../../services/runtimeTheme';
import {DESKTOP_SESSION_EXIT_EVENT} from '../../services/api';
import {createR5V2Preference,readR5Appearance,readR5V2State,R5_THEMES,R5_DEFAULT_APPEARANCE,
  type R5Appearance,type R5PersistedV2,type R5Signature,type R5VerifiedScope} from '../multiview/R5PreferencesPolicy';
import {r5PreferencesV2Service} from '../multiview/R5PreferencesService';
import {SignatureIconicCabinetControls} from './SignatureIconicCabinetControls';

function tenantId(user:AppUser):string|null {
  if(typeof user.employer_id==='number'&&user.employer_id>0)return String(user.employer_id);
  if(user.employer_id===null&&(user.role==='DENTISTE'||user.role==='ADMIN'))return String(user.id);
  return null;
}
function principal(user:AppUser|null):string{
  return JSON.stringify(user?[user.id,tenantId(user),user.role,user.permissions??null]:null);
}
function verifiedStation(s:WorkstationBootstrapState):s is WorkstationBootstrapState & {workstationId:string}{
  return s.authenticated===true&&s.enrollmentRequired===false&&s.stationLocked===false&&
    (s.defaultExperience==='cabinet'||s.defaultExperience===null)&&typeof s.workstationId==='string'&&Boolean(s.workstationId.trim());
}
const labels:Record<R5Appearance['theme'],string>={elite:'Elite',emerald:'Émeraude',rose:'Rose',prestige:'Prestige',ocean:'Océan',graphite:'Graphite',dark:'Sombre','high-contrast':'Contraste élevé'};
type Props={user:AppUser|null;mode:R5Signature;onChange:(value:R5Signature)=>void;compactOnPatientRoute?:boolean};
function equal(a:R5Appearance,b:R5Appearance){return a.theme===b.theme&&a.density===b.density}

/** DEV-only existing Signature panel. One v2 snapshot/CAS for appearance and signature.
 * No clinical layout is mounted here. The v1 MultiView consumer rechecks its own scope.
 */
export function R5SignaturePreferencesPanel(props:Props){
  const authenticated=useAuthStore(s=>s.isAuthenticated);
  const current=useAuthStore(s=>s.user);
  const allowed=authenticated&&props.user&&principal(current)===principal(props.user)?props.user:null;
  return <ScopedSignature key={principal(allowed)} {...props} user={allowed}/>;
}
function ScopedSignature({user,mode,onChange,compactOnPatientRoute=false}:Props){
  const [scope,setScope]=useState<R5VerifiedScope|null>(null);
  const [saved,setSaved]=useState<R5PersistedV2|null>(null);
  const [draft,setDraft]=useState<R5Signature>('core');
  const [appearance,setAppearance]=useState<R5Appearance>(R5_DEFAULT_APPEARANCE);
  const [display,setDisplay]=useState<R5Appearance|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState<string|null>(null);
  const [detailsOpen,setDetailsOpen]=useState(false);
  const [epoch,setEpoch]=useState(0);
  const lifetime=useRef<object|null>(null),pending=useRef<object|null>(null);
  const release=useRef<(()=>void)|null>(null),change=useRef(onChange);
  const showDetails=!compactOnPatientRoute||detailsOpen;
  useLayoutEffect(()=>{change.current=onChange},[onChange]);
  useLayoutEffect(()=>{
    if(!display||!lifetime.current)return;
    const dispose=mountR5RuntimeAppearance(display.theme,display.density);
    release.current=dispose;
    return ()=>{dispose();if(release.current===dispose)release.current=null};
  },[display]);

  function samePrincipal(){
    const auth=useAuthStore.getState();
    return Boolean(user&&auth.isAuthenticated&&principal(auth.user)===principal(user));
  }
  useLayoutEffect(()=>{
    const token={};lifetime.current=token;pending.current=null;
    const live=()=>lifetime.current===token&&samePrincipal();
    setScope(null);setSaved(null);setDraft('core');setAppearance(R5_DEFAULT_APPEARANCE);
    setDisplay(null);setBusy(false);setError(null);setDetailsOpen(false);change.current('core');
    const invalidate=()=>{
      if(lifetime.current!==token)return;
      lifetime.current=null;pending.current=null;release.current?.();
      setScope(null);setSaved(null);setDisplay(null);change.current('core');setEpoch(n=>n+1);
    };
    const unsub=workstationModeService.subscribe(invalidate);
    window.addEventListener('dc-r5-layout-updated',invalidate);
    window.addEventListener(DESKTOP_SESSION_EXIT_EVENT,invalidate);
    async function load(){
      if(!user||!tenantId(user)||!live())return;
      try{
        const station=await workstationModeService.getBootstrapState();
        if(!live()||!verifiedStation(station))return;
        const verified:R5VerifiedScope={authenticated:true,workstationVerified:true,
          userId:String(user.id),tenantId:tenantId(user),workstationId:station.workstationId,
          patientId:null,cssViewportWidth:window.innerWidth,allowedModules:[]};
        const response=readR5V2State(await r5PreferencesV2Service.load(),verified);
        if(!live())return;
        if(!response)throw new Error('Invalid R5 response');
        const a=response.record?.appearance??R5_DEFAULT_APPEARANCE;
        const s=response.record?.signature??'core';
        setScope(verified);setSaved(response);setDraft(s);setAppearance(a);setDisplay(a);change.current(s);
      }catch{if(live())setError('Préférences indisponibles : aucun changement enregistré.')}
    }
    void load();
    return ()=>{
      if(lifetime.current===token)lifetime.current=null;
      pending.current=null;release.current?.();unsub();
      window.removeEventListener('dc-r5-layout-updated',invalidate);
      window.removeEventListener(DESKTOP_SESSION_EXIT_EVENT,invalidate);
    };
  },[epoch]);
  useEffect(()=>{setDetailsOpen(false)},[compactOnPatientRoute]);

  const confirmed=saved?.record?.appearance??R5_DEFAULT_APPEARANCE;
  const confirmedSignature=saved?.record?.signature??'core';
  const dirty=draft!==confirmedSignature||!equal(appearance,confirmed);
  function restore(){
    setDraft(confirmedSignature);setAppearance(confirmed);setDisplay(confirmed);change.current(confirmedSignature);
  }
  function begin(){
    const token=lifetime.current;
    if(!token||pending.current||!scope||!saved||!samePrincipal())return null;
    const op={};pending.current=op;setBusy(true);setError(null);
    const current=()=>lifetime.current===token&&pending.current===op&&samePrincipal();
    return {current,finish:()=>{if(current()){pending.current=null;setBusy(false)}}};
  }
  async function mutate(rollback:boolean){
    if(!scope||!saved||(rollback?!saved.canRollback:!dirty))return;
    const op=begin();if(!op)return;
    try{
      const station=await workstationModeService.getBootstrapState();
      if(!op.current())return;
      if(!verifiedStation(station)||station.workstationId!==scope.workstationId){
        lifetime.current=null;pending.current=null;release.current?.();setDisplay(null);
        setSaved(null);setScope(null);setBusy(false);change.current('core');
        setError('Poste non vérifié : préférences verrouillées.');return;
      }
      const record=createR5V2Preference(scope,draft,appearance,saved.record?.layout??null);
      if(!rollback&&!record)throw new Error('Invalid preference');
      const raw=rollback?await r5PreferencesV2Service.rollback(saved.revision):
        await r5PreferencesV2Service.save(record!,saved.revision);
      if(!op.current())return;
      const result=readR5V2State(raw,scope);
      if(!result?.record||result.revision!==saved.revision+1||
        (!rollback&&(result.record.signature!==draft||!equal(result.record.appearance,appearance))))throw new Error('Invalid response');
      setSaved(result);setDraft(result.record.signature);setAppearance(result.record.appearance);
      setDisplay(result.record.appearance);change.current(result.record.signature);setDetailsOpen(false);
      window.dispatchEvent(new Event('dc-r5-signature-updated'));
    }catch{
      if(op.current()){restore();setError(rollback?'Rollback refusé : contexte ou révision à revérifier.':
        'Enregistrement refusé ou modifié dans un autre onglet. Rechargez la page.')}
    }finally{op.finish()}
  }
  if(!scope||!saved)return <section>
    <p data-testid="r5-signature-locked" className="text-xs text-text-muted" role="status">R5 · Préférences verrouillées tant que le compte et le poste ne sont pas vérifiés.</p>
    {error&&<p role="alert" className="text-xs text-danger">{error}</p>}
  </section>;
  return <section data-testid="r5-signature-prefs" aria-label="R5 préférences Signature"
    className={'mb-2 rounded-xl border border-border-main bg-card px-3 py-2 text-text-main lg:mb-1 lg:py-1.5 '+(compactOnPatientRoute?'lg:border-transparent lg:bg-medical-pearl/40':'')}>
    {compactOnPatientRoute&&<div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs">
        <strong>Signature du cabinet</strong><span className="text-text-muted">{confirmedSignature==='iconic'?'Iconic':'Core'} · {labels[confirmed.theme]} · {confirmed.density==='compact'?'Compact':'Confort'} · poste vérifié · révision {saved.revision}</span>
      </div>
      <button type="button" data-testid="r5-signature-toggle" disabled={busy} aria-expanded={showDetails} aria-controls="r5-signature-settings"
        onClick={()=>{if(showDetails)restore();setDetailsOpen(v=>!v)}} className="dc-r5-action rounded-lg border border-border-main px-3 py-1.5 text-xs font-semibold">{showDetails?'Replier':'Personnaliser'}</button>
    </div>}
    {showDetails&&<fieldset id="r5-signature-settings" disabled={busy} className="flex min-w-0 flex-col gap-3 pt-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><h2 className="text-sm font-bold">Signature et apparence du cabinet</h2><p className="text-xs text-text-muted">Préférences personnelles · compte et poste vérifiés.</p></div>
        <span className="rounded-full border border-border-main bg-medical-pearl px-3 py-1 text-xs text-text-muted">Compte et poste vérifiés · révision {saved.revision}</span>
      </div>
      <SignatureIconicCabinetControls mode={draft} onChange={setDraft} persisted/>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex flex-wrap items-center gap-2 text-sm font-semibold">Thème
          <select aria-label="Thème R5" value={appearance.theme} onChange={e=>{const a=readR5Appearance({...appearance,theme:e.target.value});if(a)setAppearance(a)}}
            className="dc-r5-action max-w-full rounded-lg border border-border-main bg-card px-3 text-text-main">{R5_THEMES.map(t=><option key={t} value={t}>{labels[t]}</option>)}</select>
        </label>
        <label className="flex flex-wrap items-center gap-2 text-sm font-semibold">Densité
          <select aria-label="Densité R5" value={appearance.density} onChange={e=>{const a=readR5Appearance({...appearance,density:e.target.value});if(a)setAppearance(a)}}
            className="dc-r5-action max-w-full rounded-lg border border-border-main bg-card px-3 text-text-main"><option value="comfortable">Confort</option><option value="compact">Compact</option></select>
        </label>
      </div>
      <p className="text-xs text-text-muted">Compact réduit les espacements du bureau à partir de 1280 px, jamais la taille du texte ni les cibles cliniques.</p>
      <div className="flex flex-wrap items-center gap-2 border-t border-border-main pt-3">
        <button type="button" disabled={busy||(!dirty&&mode===draft&&(!display||equal(display,appearance)))}
          onClick={()=>{setDisplay(appearance);change.current(draft)}} className="dc-r5-action rounded-lg border border-border-main px-3 text-xs font-semibold disabled:opacity-50">Aperçu</button>
        <button type="button" disabled={!dirty||busy} onClick={()=>void mutate(false)}
          className="dc-r5-action rounded-lg bg-primary px-4 text-xs font-bold text-on-primary disabled:opacity-50">Appliquer et enregistrer</button>
        <button type="button" onClick={restore} className="dc-r5-action rounded-lg border border-border-main px-3 text-xs">Annuler</button>
        <button type="button" disabled={!saved.canRollback||busy} onClick={()=>void mutate(true)}
          className="dc-r5-action rounded-lg border border-border-main px-3 text-xs disabled:opacity-50">Rollback</button>
      </div>
      <p className="text-xs text-text-muted">Rollback rétablit la dernière préférence complète (signature, disposition, thème et densité).</p>
      <p role="status" data-testid="r5-appearance-status" className="text-xs text-text-muted">{dirty?'Sélection non enregistrée.':saved.record?'Préférence actuelle enregistrée pour ce compte et ce poste.':'Valeurs par défaut, non enregistrées.'}</p>
    </fieldset>}
    {error&&<p role="alert" className="mt-1 text-xs text-danger">{error}</p>}
  </section>;
}
