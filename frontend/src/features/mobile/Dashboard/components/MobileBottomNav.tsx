import { useEffect, useRef, useState } from 'react';
import { Bell, BookOpen, Bot, CalendarDays, ClipboardList, FlaskConical, LayoutDashboard, MoreHorizontal, Package, Plus, ShieldCheck, ShoppingCart, TrendingUp, UserRound, Users, UsersRound, X } from 'lucide-react';
import { cn } from '../../../../utils/cn';
import type { Tab, Snapshot } from '../types';
import { canOpenPocketReadTab, type PocketReadAccess } from '../pocketReadCapabilities';

export function MobileBottomNav({
  activeTab,
  setActiveTab,
  totalCount,
  termineCount,
  snapshot,
  readAccess,
  quickActionsAvailable,
  quickActionsOpen,
  onToggleQuickActions,
}: {
  activeTab: Tab;
  setActiveTab: (t: Tab) => void;
  totalCount: number;
  termineCount: number;
  snapshot: Snapshot | null;
  readAccess: PocketReadAccess;
  quickActionsAvailable: boolean;
  quickActionsOpen: boolean;
  onToggleQuickActions: () => void;
}) {
  const [moreOpen, setMoreOpen] = useState(false);
  const moreDialogRef = useRef<HTMLElement | null>(null);
  const navRef = useRef<HTMLElement | null>(null);
  const [navScrollable, setNavScrollable] = useState(false);
  const moreTriggerRef = useRef<HTMLButtonElement | null>(null);
  const role = snapshot?.role ?? '';
  const waitingCount = snapshot?.appointments.filter(appointment => appointment.status === 'EN_ATTENTE').length ?? 0;
  const secondaryTabs = [
    {
      id: 'waiting-room' as Tab,
      icon: UsersRound,
      label: 'Salle d’attente',
      allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'],
      badge: waitingCount > 0 ? waitingCount : undefined,
    },
    { id: 'frontdesk' as Tab, icon: ClipboardList, label: 'Accueil', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    { id: 'notifications' as Tab, icon: Bell, label: 'Notifications', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    { id: 'stock' as Tab, icon: Package, label: 'Stock', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    { id: 'library' as Tab, icon: BookOpen, label: 'Bibliothèque', allowedRoles: ['DENTISTE', 'ADMIN'] },
    { id: 'marketplace' as Tab, icon: ShoppingCart, label: 'Approvisionnement', allowedRoles: ['DENTISTE', 'ADMIN'] },
    { id: 'dentists' as Tab, icon: Users, label: 'Équipe', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    { id: 'finance' as Tab, icon: TrendingUp, label: 'Trésorerie', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    { id: 'lab' as Tab, icon: FlaskConical, label: 'Envois Labo', allowedRoles: ['DENTISTE', 'ADMIN'] },
    { id: 'bot' as Tab, icon: Bot, label: 'Assistant', allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'] },
    {
      id: 'securite' as Tab,
      icon: ShieldCheck,
      label: 'Sécurité',
      allowedRoles: ['DENTISTE', 'ADMIN', 'SECRETAIRE'],
    },
  ].filter(tab => tab.allowedRoles.includes(role) && canOpenPocketReadTab(tab.id, readAccess));

  const isMoreActive = secondaryTabs.some(tab => tab.id === activeTab);
  const agendaHasPending = readAccess.agenda && totalCount > 0 && termineCount < totalCount;
  // Five equally sized targets. The active highlight glides between them;
  // quick actions and Plus retain their existing callbacks/permissions.
  const selectedNavIndex = quickActionsOpen ? 2
    : moreOpen || isMoreActive ? 4
      : activeTab === 'patients' ? 3
        : activeTab === 'agenda' ? 1 : 0;
  const navItemClass = 'relative z-10 flex min-h-[calc(22px+2rem)] min-w-0 flex-col items-center justify-center gap-0.5 rounded-[23px] text-[0.6875rem] font-semibold transition-[color,transform] duration-200 ease-out active:scale-[0.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 motion-reduce:transition-none motion-reduce:active:scale-100';
  // Use the full tab width for labels; keep wrapping available at enlarged text sizes.
  const navLabelClass = 'block min-w-0 max-w-full whitespace-normal [overflow-wrap:anywhere] text-center leading-[1.15]';


  useEffect(() => {
    if (!moreOpen) return;

    const dialog = moreDialogRef.current;
    const focusable = Array.from(dialog?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) ?? []);
    (focusable[0] ?? dialog)?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setMoreOpen(false);
        return;
      }
      if (event.key !== 'Tab' || !dialog) return;

      const currentFocusable = Array.from(dialog.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ));
      if (currentFocusable.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }

      const first = currentFocusable[0];
      const last = currentFocusable[currentFocusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (moreTriggerRef.current) moreTriggerRef.current.focus();
    };
  }, [moreOpen]);

  // The five targets become wider at text 200%; keep swipe/keyboard navigation
  // and expose a visible affordance only when a real horizontal scroll exists.
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const update = () => setNavScrollable(nav.scrollWidth > nav.clientWidth + 2);
    update();
    // The test DOM may not implement ResizeObserver; production browsers do.
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(update);
    observer.observe(nav);
    if (nav.firstElementChild) observer.observe(nav.firstElementChild);
    return () => observer.disconnect();
  }, []);

  const selectTab = (tab: Tab) => {
    if (typeof navigator !== 'undefined' && navigator.vibrate) navigator.vibrate(35);
    setMoreOpen(false);
    setActiveTab(tab);
  };

  return (
    <>
      {moreOpen && (
        <div className="fixed inset-0 z-[60]" data-mobile-more-menu>
          <button
            type="button"
            className="absolute inset-0 backdrop-blur-[3px]"
            style={{ backgroundColor: 'color-mix(in srgb, var(--text-main) 48%, transparent)' }}
            aria-label="Fermer le menu Plus"
            onClick={() => setMoreOpen(false)}
          />
          <section
            ref={moreDialogRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-labelledby="mobile-more-title"
            className="absolute left-3 right-3 bottom-[calc(32px+4rem+env(safe-area-inset-bottom))] mx-auto max-w-[720px] rounded-[26px] border border-border-main bg-card p-4 shadow-elite"
            style={{ backgroundColor: 'var(--card-bg)', fontFamily: 'var(--app-font-family, "Inter", system-ui, sans-serif)' }}
          >
            <div className="mb-3 flex items-center justify-between gap-3">
              <div>
                <h2 id="mobile-more-title" className="text-[1.25rem] font-bold text-text-main">Plus</h2>
                <p className="mt-0.5 text-[0.75rem] font-medium text-text-muted">Accès secondaires</p>
              </div>
              <button
                type="button"
                aria-label="Fermer Plus"
                onClick={() => setMoreOpen(false)}
                className="grid h-11 w-11 place-items-center rounded-full border border-glass-border bg-background text-text-muted"
              >
                <X size={18} />
              </button>
            </div>

            <div className="grid gap-2 max-h-[min(62dvh,560px)] overflow-y-auto overscroll-contain pr-0.5">
              {secondaryTabs.some(tab => tab.id === 'waiting-room') && (
                <p className="px-2 py-1 text-[0.6875rem] font-bold uppercase tracking-wider text-primary">Accueil &amp; attente</p>
              )}
              {secondaryTabs.map(({ id, icon: Icon, label, badge }) => (
                <button
                  key={id}
                  type="button"
                  data-mobile-more-item={id}
                  aria-label={id === 'bot' ? 'Assistant' : label}
                  onClick={() => selectTab(id)}
                  className={cn('flex min-h-[54px] items-center gap-3 rounded-[16px] border border-border-main bg-background px-3.5 text-left text-text-main transition-colors active:bg-primary/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50', id === 'waiting-room' || id === 'frontdesk' ? 'border-primary/25 bg-primary/5' : '')}
                >
                  <span className="relative grid h-10 w-10 shrink-0 place-items-center rounded-[13px] bg-primary/10 text-primary">
                    <Icon size={19} />
                  </span>
                  <span className="flex-1 text-[0.875rem] font-semibold leading-snug">{label}</span>
                  {badge != null && (
                    <span data-mob5i-waiting-badge className="grid min-h-7 min-w-7 place-items-center rounded-full bg-warning-surface border border-warning-border px-2 text-[0.6875rem] font-bold text-warning">
                      {badge}
                    </span>
                  )}
                </button>
              ))}
              {secondaryTabs.length === 0 && (
                <div className="rounded-[18px] border border-glass-border bg-background px-4 py-4 text-[0.6875rem] font-medium text-text-muted">
                  Aucun accès secondaire disponible pour ce rôle.
                </div>
              )}
            </div>
          </section>
        </div>
      )}

      {navScrollable && (
        <span
          data-pocket-nav-scroll-hint
          role="note"
          className="pointer-events-none fixed right-4 z-[66] whitespace-nowrap rounded-full border border-border-main bg-card px-2.5 py-1 text-[0.5rem] font-semibold leading-tight text-text-muted shadow-sm"
          style={{ bottom: 'calc(20px + 4rem + max(12px, env(safe-area-inset-bottom)))' }}
        >
          ⇆ Balayer les onglets
        </span>
      )}
      <nav
        ref={navRef}
        data-mobile-bottom-nav
        data-pocket-glass-nav
        inert={moreOpen}
        onFocusCapture={(event) => {
          // At 200% text size the five tabs scroll horizontally; keyboard users
          // must see the focused target, even in WebKit.
          const target = (event.target as HTMLElement).closest('[data-mobile-nav-item]');
          // jsdom has no scrollIntoView; real browsers scroll the focused tab.
          if (target && typeof target.scrollIntoView === 'function') {
            target.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'auto' });
          }
        }}
        aria-label="Navigation mobile principale"
        className="fixed left-3 right-3 z-[65] mx-auto h-[calc(12px+4rem)] max-w-[720px] overflow-x-auto overflow-y-hidden overscroll-x-contain rounded-[30px] border shadow-elite isolate"
        style={{
          backgroundColor: 'var(--card-bg)',
          borderColor: 'color-mix(in srgb, var(--primary) 14%, var(--glass-border) 86%)',
          WebkitBackdropFilter: 'blur(24px) saturate(165%)',
          backdropFilter: 'blur(24px) saturate(165%)',
          bottom: 'max(12px, env(safe-area-inset-bottom))',
        }}
      >
        <div className="relative grid h-full grid-flow-col items-center px-1.5"
          style={{ gridAutoColumns: 'max(4rem, calc((100% - 12px) / 5))' }}>
          <span
            data-mobile-nav-indicator
            aria-hidden="true"
            className="pointer-events-none absolute z-0 h-[calc(24px+2rem)] rounded-[24px] border transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
            style={{
              left: '6px',
              top: '50%',
              width: 'max(4rem, calc((100% - 12px) / 5))',
              transform: `translate(${selectedNavIndex * 100}%, -50%)`,
              backgroundColor: 'color-mix(in srgb, var(--primary) 11%, transparent)',
              borderColor: 'color-mix(in srgb, var(--primary) 14%, transparent)',
            }}
          />
          <button
            data-mobile-nav-item="today"
            type="button"
            aria-current={activeTab === 'today' ? 'page' : undefined}
            onClick={() => selectTab('today')}
            className={cn(navItemClass, activeTab === 'today' ? 'text-primary' : 'text-text-muted')}
          >
            <span className="relative grid h-8 w-11 place-items-center">
              <LayoutDashboard size={21} strokeWidth={activeTab === 'today' ? 2.35 : 1.9} />
              {agendaHasPending && <span className="absolute right-0.5 top-0.5 h-1.5 w-1.5 rounded-full bg-primary ring-2 ring-card" />}
            </span>
            <span className={navLabelClass}>Aujourd’hui</span>
          </button>

          <button
            data-mobile-nav-item="agenda"
            disabled={!readAccess.agenda}
            title={!readAccess.agenda ? 'Agenda non autorisé ou droits à vérifier' : undefined}
            type="button"
            aria-current={activeTab === 'agenda' ? 'page' : undefined}
            onClick={() => selectTab('agenda')}
            className={cn(navItemClass, 'disabled:cursor-not-allowed disabled:opacity-35', activeTab === 'agenda' ? 'text-primary' : 'text-text-muted')}
          >
            <span className="grid h-8 w-11 place-items-center"><CalendarDays size={21} strokeWidth={activeTab === 'agenda' ? 2.35 : 1.9} /></span>
            <span className={navLabelClass}>Agenda</span>
          </button>

          <button
            data-mobile-nav-item="actions"
            type="button"
            aria-label={quickActionsOpen ? 'Fermer les actions rapides' : 'Ouvrir les actions rapides'}
            aria-expanded={quickActionsOpen}
            disabled={!quickActionsAvailable}
            onClick={() => {
              setMoreOpen(false);
              onToggleQuickActions();
            }}
            className={cn(navItemClass, 'disabled:cursor-not-allowed disabled:opacity-35', quickActionsOpen ? 'text-primary' : 'text-text-muted')}
          >
            <span className="grid h-8 w-11 place-items-center">
              {quickActionsOpen ? <X size={21} strokeWidth={2.2} /> : <Plus size={23} strokeWidth={2.2} />}
            </span>
            <span className={navLabelClass}>Actions</span>
          </button>

          <button
            data-mobile-nav-item="patients"
            disabled={!readAccess.patients}
            title={!readAccess.patients ? 'Dossiers non autorisés ou droits à vérifier' : undefined}
            type="button"
            aria-current={activeTab === 'patients' ? 'page' : undefined}
            onClick={() => selectTab('patients')}
            className={cn(navItemClass, 'disabled:cursor-not-allowed disabled:opacity-35', activeTab === 'patients' ? 'text-primary' : 'text-text-muted')}
          >
            <span className="grid h-8 w-11 place-items-center"><UserRound size={21} strokeWidth={activeTab === 'patients' ? 2.35 : 1.9} /></span>
            <span className={navLabelClass}>Patients</span>
          </button>

          <button
            ref={moreTriggerRef}
            data-mobile-nav-item="more"
            type="button"
            aria-current={isMoreActive ? 'page' : undefined}
            aria-expanded={moreOpen}
            onClick={() => {
              if (typeof navigator !== 'undefined' && navigator.vibrate) navigator.vibrate(35);
              setMoreOpen(value => !value);
            }}
            className={cn(navItemClass, isMoreActive || moreOpen ? 'text-primary' : 'text-text-muted')}
          >
            <span className="grid h-8 w-11 place-items-center"><MoreHorizontal size={22} strokeWidth={isMoreActive || moreOpen ? 2.35 : 1.9} /></span>
            <span className={navLabelClass}>Plus</span>
          </button>
        </div>
      </nav>
    </>
  );
}
