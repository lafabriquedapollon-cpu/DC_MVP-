import React, { useEffect, useState } from 'react';
import { useOfflineQueue } from '../../hooks/useOfflineQueue';
import { CloudOff, RefreshCw, AlertCircle } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';

const OfflineQueueViewerContent: React.FC = () => {
  const { queue, isOffline } = useOfflineQueue();

  if (!isOffline && queue.length === 0) return null;

  return (
    <AnimatePresence>
      <motion.div 
        initial={{ y: 50, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={{ y: 50, opacity: 0 }}
        data-offline-queue-viewer
        className="fixed bottom-20 left-4 right-4 z-50 pointer-events-none"
      >
        <div className="bg-slate-900 text-white rounded-2xl p-4 shadow-xl pointer-events-auto border border-slate-800">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              {isOffline ? (
                <CloudOff className="w-5 h-5 text-amber-400" />
              ) : (
                <RefreshCw className="w-5 h-5 text-blue-400 animate-spin" />
              )}
              <h3 className="font-semibold text-sm">
                {isOffline ? 'Mode Hors-ligne' : 'Synchronisation...'}
              </h3>
            </div>
            <span className="bg-slate-800 px-2 py-1 rounded-full text-xs font-bold">
              {queue.length} action{queue.length > 1 ? 's' : ''}
            </span>
          </div>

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
                    <span className="text-xs text-slate-300 truncate w-40">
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
const publicPaths = new Set(['/login','/register','/landing','/download','/activate','/welcome','/terms','/privacy']);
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
export const OfflineQueueViewer: React.FC = () => {
  const location = useLocation();

  // Workstation recovery and public kiosk surfaces must not mount staff queue
  // storage or obscure local controls. Hub and Control Center retain their own
  // server status. All other routes keep the existing queue viewer unchanged.
  const pathname = location.pathname.toLowerCase().replace(/\/+$/, '') || '/';
  if (publicPaths.has(pathname)) return <PublicConnectionNotice />;
  if (pathname === '/hub' || pathname === '/control-center'
    || pathname === '/station' || pathname.startsWith('/station/')) return null;
  return <OfflineQueueViewerContent />;
};
