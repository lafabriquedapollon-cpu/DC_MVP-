import React, { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useOfflineQueue } from '../../hooks/useOfflineQueue';
import { CloudOff, RefreshCw, AlertCircle } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';

// The review slot belongs to the current route tree, never to persisted state.
const ReviewQueueContext = createContext<{ target: HTMLDivElement | null; setTarget: (target: HTMLDivElement | null) => void; documentTarget: HTMLDivElement | null; setDocumentTarget: (target: HTMLDivElement | null) => void; clinicalTarget: HTMLDivElement | null; setClinicalTarget: (target: HTMLDivElement | null) => void; dashboardTarget: HTMLDivElement | null; setDashboardTarget: (target: HTMLDivElement | null) => void; briefingTarget: HTMLDivElement | null; setBriefingTarget: (target: HTMLDivElement | null) => void; cephaloTarget: HTMLDivElement | null; setCephaloTarget: (target: HTMLDivElement | null) => void } | null>(null);
export const OfflineQueueReviewProvider: React.FC<React.PropsWithChildren> = ({ children }) => {
  const [target, setTarget] = useState<HTMLDivElement | null>(null);
  const [documentTarget, setDocumentTarget] = useState<HTMLDivElement | null>(null);
  const [clinicalTarget, setClinicalTarget] = useState<HTMLDivElement | null>(null);
  const [dashboardTarget, setDashboardTarget] = useState<HTMLDivElement | null>(null);
  const [briefingTarget, setBriefingTarget] = useState<HTMLDivElement | null>(null);
  const [cephaloTarget, setCephaloTarget] = useState<HTMLDivElement | null>(null);
  return <ReviewQueueContext.Provider value={{ target, setTarget, documentTarget, setDocumentTarget, clinicalTarget, setClinicalTarget, dashboardTarget, setDashboardTarget, briefingTarget, setBriefingTarget, cephaloTarget, setCephaloTarget }}>{children}</ReviewQueueContext.Provider>;
};
export const OfflineQueueReviewSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setTarget} data-offline-queue-review-slot className="min-w-0 empty:hidden" />;
};

export const OfflineQueueDocumentSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setDocumentTarget} data-offline-queue-document-slot className="min-w-0 shrink-0 empty:hidden" />;
};

// The clinical notice reserves its own space above the scrolling workspace.
export const OfflineQueueClinicalSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setClinicalTarget} data-offline-queue-clinical-slot className="min-w-0 shrink-0 max-h-[35dvh] overflow-y-auto px-3 sm:px-4 lg:px-8 pb-2 empty:hidden" />;
};

// The cephalometry notice scrolls with its own workspace, never over measurements.
export const OfflineQueueCephaloSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setCephaloTarget} data-offline-queue-cephalo-slot className="min-w-0 mb-3 empty:hidden" />;
};

// CB04 reserves normal-flow space rather than stacking a viewport-wide banner
// over the read-only briefing. Only one viewer is mounted; the briefing wins.
export const OfflineQueueDashboardSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setDashboardTarget} data-offline-queue-dashboard-slot className="min-w-0 shrink-0 max-h-[25dvh] overflow-y-auto px-3 sm:px-4 lg:px-8 empty:hidden" />;
};
export const OfflineQueueBriefingSlot: React.FC = () => {
  const placement = useContext(ReviewQueueContext);
  return <div ref={placement?.setBriefingTarget} data-offline-queue-briefing-slot className="min-w-0 shrink-0 max-h-[22dvh] overflow-y-auto empty:hidden" />;
};

const OfflineQueueViewerContent: React.FC<{ compactable?: boolean; inline?: boolean; clinical?: boolean; briefing?: boolean; pocket?: boolean }> = ({ compactable = false, inline = false, clinical = false, briefing = false, pocket = false }) => {
  const { queue, isOffline } = useOfflineQueue();
  const [collapsed, setCollapsed] = useState(inline);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const toggle = (next: boolean) => { restoreFocus.current = clinical; setCollapsed(next); };
  useLayoutEffect(() => {
    if (restoreFocus.current) { restoreFocus.current = false; toggleRef.current?.focus(); }
  }, [collapsed]);

  if (!isOffline && queue.length === 0) return null;
  if (compactable && collapsed) return (
    <div data-offline-queue-viewer data-offline-queue-collapsed data-offline-queue-inline={inline || undefined} className={inline ? "w-full min-w-0" : "fixed bottom-2 right-2 z-50 max-w-[calc(100%-1rem)]"}>
      <button type="button" aria-label="Afficher le statut hors-ligne" aria-expanded={false}
        ref={toggleRef} onClick={() => toggle(false)}
        className="min-h-11 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-white shadow-md focus-visible:ring-2 focus-visible:ring-blue-400">
        {isOffline ? 'Hors ligne' : 'Synchronisation'} · {queue.length} action{queue.length > 1 ? 's' : ''}
      </button>
    </div>
  );

  return (
    <AnimatePresence>
      <motion.div 
        initial={inline ? false : { y: 50, opacity: 0 }}
        animate={inline ? undefined : { y: 0, opacity: 1 }}
        exit={inline ? undefined : { y: 50, opacity: 0 }}
        data-offline-queue-viewer
        data-offline-queue-inline={inline || undefined}
        className={inline ? "w-full min-w-0" : "fixed bottom-20 left-4 right-4 z-50 pointer-events-none"}
      >
        <div className={`bg-slate-900 text-white rounded-2xl p-4 shadow-xl pointer-events-auto border border-slate-800 ${briefing ? "[@media(max-height:500px)]:p-1.5" : ""}`}>
          <div className={inline ? `flex flex-wrap items-center justify-between gap-2 mb-3 ${briefing ? "[@media(max-height:500px)]:mb-0 [@media(max-height:500px)]:gap-1" : ""}` : "flex items-center justify-between mb-3"}>
            <div className="flex items-center gap-2">
              {isOffline ? (
                <CloudOff className="w-5 h-5 text-amber-400" />
              ) : (
                <RefreshCw className="w-5 h-5 text-blue-400 animate-spin" />
              )}
              <h3 className="font-semibold text-sm">
                {isOffline ? (pocket ? 'Réseau signalé hors ligne' : 'Mode Hors-ligne') : 'Synchronisation...'}
              </h3>
            </div>
            <span className="bg-slate-800 px-2 py-1 rounded-full text-xs font-bold">
              {queue.length} action{queue.length > 1 ? 's' : ''}
            </span>
            {compactable && <button type="button" aria-label="Réduire le bandeau hors-ligne" aria-expanded={true} ref={toggleRef} onClick={() => toggle(true)} className="min-h-11 shrink-0 rounded-lg border border-slate-600 px-2 text-xs font-semibold focus-visible:ring-2 focus-visible:ring-blue-400">Réduire</button>}
          </div>

          {pocket && isOffline && (
            <p className="mb-2 text-xs text-slate-400">Le serveur local peut rester accessible.</p>
          )}

          {queue.length > 0 ? (
            <div className="space-y-2 max-h-32 overflow-y-auto pr-1 custom-scrollbar">
              {queue.map((action) => (
                <div key={action.id} className="flex items-center justify-between bg-slate-800/50 p-2 rounded-xl">
                  <div className="flex items-center gap-2 overflow-hidden">
                    <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                      action.method === 'POST' ? 'bg-emerald-500/20 text-emerald-400' :
                      action.method === 'DELETE' ? 'bg-rose-500/20 text-rose-400' :
                      'bg-blue-500/20 text-blue-400'
                    }`}>
                      {action.method}
                    </span>
                    <span className={inline ? "text-xs text-slate-300 truncate min-w-0" : "text-xs text-slate-300 truncate w-40"}>
                      {new URL(action.url).pathname.split('/').pop() || 'action'}
                    </span>
                  </div>
                  <span className="text-[10px] text-slate-500">
                    {new Date(action.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-400 flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5" />
              Toutes les actions sont synchronisées.
            </div>
          )}
        </div>
      </motion.div>
    </AnimatePresence>
  );
};

// Public/auth pages must not read the staff queue or overlay controls.
const publicPaths = new Set(['/login','/register','/landing','/download','/activate','/welcome','/terms','/privacy','/mobile/onboarding']);
const PublicConnectionNotice: React.FC = () => {
  const [offline, setOffline] = useState(() => !navigator.onLine);
  useEffect(() => {
    const onOffline = () => setOffline(true);
    const onOnline = () => setOffline(false);
    window.addEventListener('offline', onOffline);
    window.addEventListener('online', onOnline);
    return () => {
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('online', onOnline);
    };
  }, []);
  // Advisory only: a local LAN backend may still be reachable.
  return offline ? <div data-public-connectivity role="status" className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-center text-sm text-amber-900">
    Réseau signalé hors ligne. Le serveur local peut rester accessible.
  </div> : null;
};
// Sensitive cabinet surfaces share the same reserved notice flow as clinical routes.
export const usesCabinetNoticeFlow = (path: string): boolean =>
  ['/settings', '/dashboard', '/cabinet'].includes(path.toLowerCase().replace(/\/+$/, '') || '/');

export const OfflineQueueViewer: React.FC = () => {
  const location = useLocation();
  const placement = useContext(ReviewQueueContext);

  // Workstation recovery and public kiosk surfaces must not mount staff queue
  // storage or obscure local controls. Hub and Control Center retain their own
  // server status. All other routes keep the existing queue viewer unchanged.
  const pathname = location.pathname.toLowerCase().replace(/\/+$/, '') || '/';
  if (publicPaths.has(pathname)) return <PublicConnectionNotice />;
  if (pathname === '/hub' || pathname === '/control-center'
    || pathname === '/station' || pathname.startsWith('/station/')) return null;
  if (pathname === '/dashboard' && import.meta.env.VITE_CROWN_BOT_CB04_READONLY_ENABLED === 'true') {
    const target = placement?.briefingTarget?.isConnected ? placement.briefingTarget
      : placement?.dashboardTarget?.isConnected ? placement.dashboardTarget : null;
    return target ? createPortal(<OfflineQueueViewerContent key="cb04-inline" compactable inline clinical briefing={target === placement?.briefingTarget} />, target) : null;
  }
  if (usesCabinetNoticeFlow(pathname)) return placement?.clinicalTarget?.isConnected
    ? createPortal(<OfflineQueueViewerContent key="cabinet-inline" compactable inline clinical />, placement.clinicalTarget)
    : null;
  const patientRoute = /^\/patients\/\d+$/.test(pathname);
  const tab = new URLSearchParams(location.search).get('tab');
  const cephaloRoute = patientRoute && tab === 'radiology' &&
    (new URLSearchParams(location.search).get('radioTab') === 'cephalo' || placement?.cephaloTarget?.isConnected);
  if (cephaloRoute) return placement?.cephaloTarget?.isConnected
    ? createPortal(<OfflineQueueViewerContent key="cephalo-inline" compactable inline clinical />, placement.cephaloTarget)
    : null;
  const clinicalRoute = patientRoute && tab === 'clinical';
  const documentRoute = patientRoute && tab === 'admin';
  // Do not briefly fall back to an overlay while the protected clinical shell mounts.
  if (clinicalRoute) return placement?.clinicalTarget?.isConnected
    ? createPortal(<OfflineQueueViewerContent key="clinical-inline" compactable inline clinical />, placement.clinicalTarget)
    : null;
  const documentLab = import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && documentRoute;
  const reviewTarget = documentLab && placement?.target?.isConnected ? placement.target : null;
  const documentTarget = documentRoute && placement?.documentTarget?.isConnected ? placement.documentTarget : null;
  // Keep a single notice in normal document flow; review placement has priority.
  // No change to queue storage, sync, visibility conditions or protected routes.
  if (reviewTarget) return createPortal(<OfflineQueueViewerContent key="document-review" compactable inline />, reviewTarget);
  if (documentTarget) return createPortal(<OfflineQueueViewerContent key="document-inline" compactable inline />, documentTarget);
  return <OfflineQueueViewerContent key={documentLab ? 'document-lab' : 'standard'} compactable={documentLab} pocket={pathname === '/mobile/dashboard'} />;
};
