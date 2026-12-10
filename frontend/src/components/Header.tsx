import { useState, useEffect, useRef } from 'react';
import { Bell, UserCircle, Settings, LogOut, Calculator, Shield, Bot, AlertTriangle, ArrowRight, LayoutGrid } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { OfflineQueueDashboardSlot } from './mobile/OfflineQueueViewer';
import { cabinetApi } from '../services/templateApi';
import { api } from '../services/api';
import { safeStorage } from '../hooks/useLocalStorage';
import { useAuthStore } from '../stores/useAuthStore';
import { hasAccess } from '../utils/accessControl';
import { authService } from '../services/auth';
import { TutorialHelpButton } from '../features/tutorial/VoluntaryTutorial';

interface HeaderProps { isCrownBotOpen?: boolean; crownBotUnreadCount?: number; onToggleCrownBot?: () => void; }
type ConnectHubItem = { id:string; source:'proactive_alert'|'treasury_hub'|string; title:string; message:string; destination:string; priority:string; channel:string; delivery_state:string; delivery_verified:boolean; patient_id?:number|null; patient_name?:string|null; action?:string|null; };
type ConnectHubPayload = { total:number; requires_attention:number; items:ConnectHubItem[]; delivery_semantics:string; };

export const Header = ({ isCrownBotOpen=false, crownBotUnreadCount=0, onToggleCrownBot }: HeaderProps) => {
  const [cabinetName,setCabinetName]=useState('Votre cabinet'); const [,setPraticienName]=useState('Praticien');
  const [connectHub,setConnectHub]=useState<ConnectHubPayload>({total:0,requires_attention:0,items:[],delivery_semantics:'source_state_only'});
  const [showNotifs,setShowNotifs]=useState(false); const [showLogoutConfirm,setShowLogoutConfirm]=useState(false); const {user}=useAuthStore(); const notifRef=useRef<HTMLDivElement>(null);
  const location=useLocation();
  const cb04Dashboard=location.pathname.replace(/\/+$/, '') === '/dashboard' && import.meta.env.VITE_CROWN_BOT_CB04_READONLY_ENABLED === 'true';
  const logoutDialogRef=useRef<HTMLDialogElement>(null);
  const logoutTriggerRef=useRef<HTMLButtonElement>(null);
  const logoutCancelRef=useRef<HTMLButtonElement>(null);
  const dismissLogoutConfirm=()=>{
    // Close while still attached to the DOM, releasing native modal inertness
    // before restoring focus explicitly to the invoking control.
    logoutDialogRef.current?.close();
    logoutTriggerRef.current?.focus({preventScroll:true});
    setShowLogoutConfirm(false);
  };
  useEffect(()=>{
    if(!showLogoutConfirm)return;
    const dialog=logoutDialogRef.current;
    if(!dialog)return;
    // Native modal top layer escapes the workspace/header stacking contexts
    // and prevents the Crown Bot dock from intercepting confirmation clicks.
    dialog.showModal();
    logoutCancelRef.current?.focus({preventScroll:true});
    return()=>{if(dialog.open)dialog.close();};
  },[showLogoutConfirm]);
  useEffect(()=>{const handleClickOutside=(event:MouseEvent)=>{if(notifRef.current&&!notifRef.current.contains(event.target as Node))setShowNotifs(false)};document.addEventListener('mousedown',handleClickOutside);return()=>document.removeEventListener('mousedown',handleClickOutside)},[]);
  useEffect(()=>{if(!showNotifs)return;const handleEscape=(event:KeyboardEvent)=>{if(event.key==='Escape')setShowNotifs(false)};document.addEventListener('keydown',handleEscape);return()=>document.removeEventListener('keydown',handleEscape)},[showNotifs]);
  useEffect(() => {
    let active = true;
    let changedCabinet = false;
    setCabinetName('Votre cabinet');
    setPraticienName('Praticien');

    const fetchData = async () => {
      if (!user) return;
      try {
        // Settings are optional for staff: cabinet identity is not.
        const config = hasAccess(user, 'settings')
          ? await cabinetApi.getMine()
          : (await api.get('/admin/cabinet/me')).data;
        if (!active || changedCabinet) return;
        setCabinetName(String(config?.nom_cabinet || '').trim() || 'Votre cabinet');
        if (hasAccess(user, 'settings') && Array.isArray(config?.header_lines_fr)) {
          setPraticienName(config.header_lines_fr[0] || 'Praticien');
        }
      } catch {
        // Never guess a cabinet identity from a localStorage key.
        if (active && !changedCabinet) setCabinetName('Votre cabinet');
      }
    };

    let intervalId: ReturnType<typeof setInterval> | null = null;
    const fetchConnectHub = async () => {
      try {
        const res = await api.get('/intelligence/connect-hub');
        if (active) setConnectHub(res.data);
      } catch (error: any) {
        const status = error?.response?.status;
        if ((status === 401 || status === 402) && intervalId !== null) clearInterval(intervalId);
      }
    };
    if (user) {
      void fetchData();
      void fetchConnectHub();
      intervalId = setInterval(fetchConnectHub, 60000);
    }
    const handleCabinetChange = (event: any) => {
      if (!active) return;
      const cabinet = event?.detail?.cabinet;
      if (!cabinet) return;
      changedCabinet = true;
      setCabinetName(cabinet.nom || 'Votre cabinet');
      setPraticienName(cabinet.specialty || 'Praticien');
      void fetchConnectHub();
    };
    window.addEventListener('cabinet-changed', handleCabinetChange);
    return () => {
      active = false;
      if (intervalId !== null) clearInterval(intervalId);
      window.removeEventListener('cabinet-changed', handleCabinetChange);
    };
  }, [user?.id, user?.employer_id, user?.role]);
  const handleLogout=async()=>{safeStorage.remove('appMode');await authService.logout();}; const attentionCount=connectHub.requires_attention||connectHub.total;
  const formatAttentionMessage=(item:ConnectHubItem)=>{const hasInvalidDate=/\bil y a\s+-\d+\s+jours?\b/i.test(item.message);if(item.patient_id)return `${hasInvalidDate?'Date à vérifier · ':''}Cette alerte nécessite votre attention.`;return hasInvalidDate?`Date à vérifier · ${item.message}`:item.message;};
  return <><header className="h-20 bg-transparent flex items-center justify-end gap-2 pl-16 pr-3 sm:pl-20 sm:pr-6 lg:gap-6 lg:px-8 shrink-0 relative z-[1000]">
    <div className="flex items-center gap-1 sm:gap-2">
      {user?.is_superadmin&&<Link to="/super-admin" className="hidden lg:flex items-center gap-2 px-3 py-2 bg-amber-400/10 text-amber-500 hover:bg-amber-400/20 rounded-elite-sm font-black text-xs transition-elite border border-amber-400/20 mr-2">Gestion des Dentistes</Link>}
      {user?.is_superadmin&&<Link to="/super-admin" className="hidden sm:flex lg:hidden p-2.5 text-amber-500 bg-amber-400/10 hover:bg-amber-400/20 rounded-elite-sm transition-elite border border-amber-400/20" title="Gestion des Dentistes"><Shield size={20}/></Link>}
      {onToggleCrownBot&&<button type="button" data-ux1-c-crownbot-header onClick={onToggleCrownBot} aria-label={isCrownBotOpen?'Fermer CrownBot':'Ouvrir CrownBot'} aria-expanded={isCrownBotOpen} className="lg:hidden relative min-w-11 min-h-11 inline-flex items-center justify-center text-text-muted hover:text-primary hover:bg-primary/5 rounded-elite-sm transition-elite"><Bot size={20}/>{crownBotUnreadCount>0&&!isCrownBotOpen&&<span className="absolute top-1 right-1 min-w-4 h-4 px-1 bg-amber-400 text-slate-900 text-[8px] font-black rounded-full flex items-center justify-center border border-card-bg">{crownBotUnreadCount}</span>}</button>}
      <TutorialHelpButton />
      <Link to="/hub?select=1" className="p-2.5 text-text-muted hover:text-primary hover:bg-primary/5 rounded-elite-sm transition-elite" title="Changer d'espace" aria-label="Changer d'espace"><LayoutGrid size={20}/></Link>
      {hasAccess(user, "settings")&&<Link to="/settings" className="p-2.5 text-text-muted hover:text-primary hover:bg-primary/5 rounded-elite-sm transition-elite" title="Réglages"><Settings size={20}/></Link>}
      <div className="relative" ref={notifRef}><button onClick={()=>setShowNotifs(!showNotifs)} aria-label="Ouvrir le centre d’attention" aria-expanded={showNotifs} className="p-2.5 text-text-muted hover:text-primary hover:bg-primary/5 rounded-elite-sm transition-elite relative group"><Bell size={20} className="group-hover:scale-110 transition-elite"/>{attentionCount>0&&<span className="absolute top-1 right-1 min-w-4 h-4 px-1 bg-red-500 text-white text-[8px] font-black rounded-full border border-card-bg flex items-center justify-center">{attentionCount>99?'99+':attentionCount}</span>}</button>
      {showNotifs&&<div className="fixed left-3 right-3 top-[4.75rem] sm:absolute sm:left-auto sm:right-0 sm:top-full sm:mt-2 sm:w-[22rem] bg-card-bg border border-border-main rounded-3xl shadow-elite p-4 animate-in slide-in-from-top-2 duration-300 z-50 backdrop-blur-xl" role="region" aria-label="Centre d’attention">
        <div className="flex items-start justify-between gap-3 mb-3 px-1"><div className="min-w-0"><h4 className="text-sm sm:text-xs font-black text-main">Centre d’attention</h4><p className="text-[10px] sm:text-[9px] font-bold text-text-muted mt-1 sm:mt-0.5 leading-relaxed">Alertes cabinet et relances, au même endroit</p></div>{attentionCount>0&&<span className="shrink-0 px-2 py-1 rounded-full bg-red-500/10 text-red-500 text-[9px] font-black">{attentionCount}</span>}</div>
        <div className="max-h-[min(24rem,calc(100vh-10.5rem))] overflow-y-auto custom-scrollbar space-y-1">{connectHub.items.length>0?connectHub.items.map(item=>{const isTreasury=item.source==='treasury_hub';return <Link key={item.id} to={item.destination} onClick={()=>setShowNotifs(false)} className="flex items-start gap-3 p-3 hover:bg-primary/5 rounded-2xl transition-all border border-transparent hover:border-primary/10"><div className={`w-9 h-9 shrink-0 rounded-xl flex items-center justify-center ${isTreasury?'bg-primary/10 text-primary':'bg-amber-400/10 text-amber-500'}`}>{isTreasury?<Calculator size={17}/>:<AlertTriangle size={17}/>}</div><div className="min-w-0 flex-1"><p className="text-xs font-black text-main leading-tight truncate">{item.patient_id?'Alerte patient':item.title}</p>{item.patient_id&&<p className="text-[11px] text-main/80 font-bold mt-1 truncate">Dossier patient #{item.patient_id}</p>}<p className="text-[11px] text-text-muted font-semibold mt-1 line-clamp-2 leading-relaxed">{formatAttentionMessage(item)}</p></div><ArrowRight size={14} className="shrink-0 mt-2 text-text-muted"/></Link>}):<div className="text-center py-7"><p className="text-xs font-black text-main">Tout est à jour</p><p className="text-[10px] font-bold text-text-muted mt-1">Aucune attention requise pour le moment.</p></div>}</div>
        <div className="mt-3 pt-3 border-t border-border-main flex items-end justify-between gap-3 px-1"><span className="text-[10px] font-semibold leading-relaxed text-text-muted max-w-[15rem]">Ces alertes sont affichées dans l’application ; aucun message externe n’est confirmé.</span>{hasAccess(user, "accounting")&&<Link to="/accounting?tab=treasury" onClick={()=>setShowNotifs(false)} className="shrink-0 text-[9px] font-black text-primary hover:opacity-80">Trésorerie</Link>}</div>
      </div>}</div>
    </div><div className="hidden lg:block w-px h-6 bg-border-main mx-2"/><div className="hidden lg:flex items-center gap-4"><div className="text-right hidden lg:block"><p data-testid="shared-header-cabinet-name" className="text-sm font-black text-primary leading-none tracking-tight font-outfit">{cabinetName}</p><p className="text-[10px] font-bold text-text-muted mt-1 uppercase tracking-tighter">{user?.nom_complet||(user?.role==='SECRETAIRE'?'Assistante':'Praticien')}</p></div><div className="w-11 h-11 rounded-elite-sm bg-card-bg border border-border-main flex items-center justify-center text-primary shadow-elite transition-elite hover:scale-105"><UserCircle size={24}/></div></div>
    <button ref={logoutTriggerRef} onClick={()=>setShowLogoutConfirm(true)} className="ml-0 lg:ml-2 p-2.5 text-text-muted hover:text-red-600 hover:bg-red-500/10 rounded-elite-sm transition-elite group" title="Déconnexion"><LogOut size={20} className="group-hover:scale-110 transition-elite"/></button>
    {showLogoutConfirm&&<dialog ref={logoutDialogRef} aria-labelledby="logout-confirm-title" aria-describedby="logout-confirm-description" onCancel={event=>{event.preventDefault();dismissLogoutConfirm();}} className="fixed inset-0 m-auto w-[calc(100%_-_2rem)] max-w-sm max-h-[calc(100dvh_-_2rem)] overflow-y-auto bg-card-bg text-main border border-border-main rounded-3xl p-6 shadow-elite backdrop:bg-black/60 backdrop:backdrop-blur-sm animate-in zoom-in-95 duration-200"><div className="flex flex-col items-center text-center"><div className="w-16 h-16 rounded-full bg-red-500/10 flex items-center justify-center text-red-500 mb-4"><LogOut size={32}/></div><h3 id="logout-confirm-title" className="text-xl font-black text-main mb-2">Déconnexion</h3><p id="logout-confirm-description" className="text-sm font-bold text-text-muted mb-6">Êtes-vous sûr de vouloir vous déconnecter de votre session ? Les modifications non enregistrées seront perdues.</p><div className="flex w-full gap-3"><button ref={logoutCancelRef} onClick={dismissLogoutConfirm} className="flex-1 py-3 rounded-xl border border-border-main font-bold text-text-muted hover:text-main hover:bg-main/5 transition-elite focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">Annuler</button><button onClick={()=>{setShowLogoutConfirm(false);handleLogout()}} className="flex-1 py-3 rounded-xl bg-red-500 text-white font-black shadow-lg shadow-red-500/20 hover:bg-red-600 transition-elite focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">Confirmer</button></div></div></dialog>}
  </header>{cb04Dashboard && <OfflineQueueDashboardSlot />}</>;
};
