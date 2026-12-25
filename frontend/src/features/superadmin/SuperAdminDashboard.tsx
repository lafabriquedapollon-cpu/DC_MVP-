import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../services/api';
import { Shield, CalendarRange, UserPlus, Zap, CheckCircle2, XCircle, Mail, Archive, AlertTriangle, MessageSquare, History, Ban, Search, Filter, Store } from 'lucide-react';
import toast from 'react-hot-toast';
import { DigitalCrownLoader } from '../../components/DigitalCrownLoader';
import { PocketRevocationInbox } from './PocketRevocationInbox';
import { PocketPlatformAuthorization } from './PocketPlatformAuthorization';

interface ClientStats {
  total_patients: number;
  total_ia_panoramique: number;
  total_ia_cephalo: number;
}

interface Client {
  id: number;
  nom_complet: string;
  email: string;
  telephone: string;
  cabinet_name: string;
  is_licensed: boolean;
  license_expires_at: string | null;
  created_at: string;
  is_archived: boolean;
  is_suspended: boolean;
  internal_notes: string | null;
  last_login_at: string | null;
  subscription_plan: string | null;
  stats: ClientStats;
}

const PLAN_OPTIONS = ['GOLD', 'PREMIUM', 'ELITE'] as const;

interface TrialCode {
  id: number;
  code: string;
  email: string;
  nom_complet: string | null;
  cabinet_name: string | null;
  trial_days: number;
  expires_at: string;
  consumed_at: string | null;
  revoked_at: string | null;
  activation_url: string;
}

export const SuperAdminDashboard: React.FC = () => {
  const [clients, setClients] = useState<Client[]>([]);
  const [trialCodes, setTrialCodes] = useState<TrialCode[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [filterStatus, setFilterStatus] = useState('ALL');
  const [trialForm, setTrialForm] = useState({
    email: '',
    nom_complet: '',
    cabinet_name: '',
    trial_days: 30,
    expires_in_days: 14,
    notes: '',
  });
  
  // Modals state
  const [notesModal, setNotesModal] = useState<{isOpen: boolean, clientId: number | null, notes: string}>({isOpen: false, clientId: null, notes: ''});
  const [historyModal, setHistoryModal] = useState<{isOpen: boolean, clientId: number | null, history: any[]}>({isOpen: false, clientId: null, history: []});

  const fetchTrialCodes = async () => {
    try {
      const res = await api.get('/superadmin/trial-codes');
      setTrialCodes(res.data);
    } catch {
      toast.error("Erreur lors du chargement des codes d'activation.");
    }
  };

  const fetchClients = async () => {
    setLoading(true);
    try {
      const res = await api.get('/superadmin/clients');
      setClients(res.data);
    } catch (err: any) {
      if (err.response?.status === 403) {
        toast.error("Accès refusé. Réservé au SuperAdmin.");
      } else {
        toast.error("Erreur lors de la récupération des clients.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchClients();
    fetchTrialCodes();
  }, []);

  const handleCreateTrialCode = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await api.post('/superadmin/trial-codes', trialForm);
      setTrialForm({
        email: '',
        nom_complet: '',
        cabinet_name: '',
        trial_days: 30,
        expires_in_days: 14,
        notes: '',
      });
      setTrialCodes((prev) => [res.data, ...prev]);
      await navigator.clipboard.writeText(res.data.activation_url);
      toast.success("Code créé. Lien d'activation copié.");
    } catch {
      toast.error("Erreur lors de la création du code.");
    }
  };

  const handleRevokeTrialCode = async (codeId: number) => {
    try {
      await api.post(`/superadmin/trial-codes/${codeId}/revoke`);
      toast.success("Code révoqué.");
      fetchTrialCodes();
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Erreur lors de la révocation.");
    }
  };

  const copyActivationLink = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Lien d'activation copié.");
    } catch {
      toast.error("Impossible de copier le lien.");
    }
  };

  const handleGrantLicense = async (userId: number, action: string) => {
    try {
      await api.post(`/superadmin/clients/${userId}/grant-license`, null, { params: { action } });
      toast.success(action === 'revoke' ? 'Licence révoquée' : 'Licence mise à jour avec succès');
      fetchClients();
    } catch (err) {
      toast.error("Erreur lors de la mise à jour de la licence.");
    }
  };

  const handleSetPlan = async (userId: number, plan: string) => {
    try {
      await api.patch(`/superadmin/clients/${userId}/plan`, {}, { params: { plan } });
      toast.success(`Pack ${plan} attribué.`);
      fetchClients();
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Erreur lors du changement de pack.");
    }
  };

  const handleToggleArchive = async (userId: number) => {
    try {
      await api.patch(`/superadmin/clients/${userId}/archive`);
      toast.success("Statut d'archivage mis à jour");
      fetchClients();
    } catch (err) {
      toast.error("Erreur lors de l'archivage");
    }
  };

  const handleToggleSuspend = async (userId: number) => {
    try {
      await api.patch(`/superadmin/clients/${userId}/suspend`);
      toast.success("Statut de suspension mis à jour");
      fetchClients();
    } catch (err) {
      toast.error("Erreur lors de la suspension");
    }
  };

  const handleSendRenewalEmail = async (userId: number) => {
    try {
      const response = await api.post(`/superadmin/clients/${userId}/send-renewal-email`, { message: "Votre licence expire bientôt." });
      toast.success(response.data?.message || "WhatsApp de relance envoyé.");
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Erreur lors de l'envoi WhatsApp.");
    }
  };

  const saveNotes = async () => {
    if(!notesModal.clientId) return;
    try {
      await api.patch(`/superadmin/clients/${notesModal.clientId}/notes`, { internal_notes: notesModal.notes });
      toast.success("Notes mises à jour");
      setNotesModal({isOpen: false, clientId: null, notes: ''});
      fetchClients();
    } catch (err) {
      toast.error("Erreur lors de la mise à jour des notes");
    }
  };

  const openHistory = async (userId: number) => {
    try {
      const res = await api.get(`/superadmin/clients/${userId}/license-history`);
      setHistoryModal({isOpen: true, clientId: userId, history: res.data});
    } catch (err) {
      toast.error("Erreur lors du chargement de l'historique");
    }
  };

  const formatDate = (dateString: string | null) => {
    if (!dateString) return "N/A";
    const d = new Date(dateString);
    return d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });
  };

  const getExpirationStatus = (dateString: string | null) => {
    if (!dateString) return { expired: true, daysLeft: 0 };
    const diffTime = new Date(dateString).getTime() - new Date().getTime();
    const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
    return { expired: diffDays <= 0, daysLeft: diffDays };
  };

  const filteredClients = clients.filter(c => {
    if (search && !c.nom_complet?.toLowerCase().includes(search.toLowerCase()) && !c.email.toLowerCase().includes(search.toLowerCase())) {
      return false;
    }
    if (filterStatus === 'ACTIVE') return c.is_licensed && !getExpirationStatus(c.license_expires_at).expired && !c.is_suspended && !c.is_archived;
    if (filterStatus === 'EXPIRED') return getExpirationStatus(c.license_expires_at).expired && !c.is_archived;
    if (filterStatus === 'ARCHIVED') return c.is_archived;
    if (filterStatus === 'SUSPENDED') return c.is_suspended;
    return true; // ALL
  });

  if (loading) {
    return <DigitalCrownLoader text="Vérification Sécurité..." textColor="text-[#003380]" spinnerColor="border-[#003380]" />;
  }

  return (
    <div className="min-h-screen bg-background pb-20 relative">
      {/* HEADER */}
      <div className="bg-[#003380] text-white px-4 py-6 sm:px-6 sm:py-8 shadow-lg relative overflow-hidden">
        <div className="absolute inset-0 opacity-10 bg-[radial-gradient(circle_at_center,_var(--tw-gradient-stops))] from-white via-transparent to-transparent"></div>
        <div className="max-w-7xl mx-auto relative z-10 grid gap-4 xl:grid-cols-[minmax(0,1fr)_auto] xl:items-center">
          <div className="flex min-w-0 items-center gap-3 sm:gap-6">
            <div className="shrink-0 w-12 h-12 sm:w-14 sm:h-14 bg-white/10 rounded-2xl flex items-center justify-center border border-white/20 shadow-lg backdrop-blur-sm">
              <Shield className="text-amber-200" size={32} />
            </div>
            <div>
              <h1 className="text-2xl sm:text-3xl font-black tracking-tight flex flex-wrap items-center gap-2">
                Digital Crown <span className="bg-amber-100 text-amber-950 px-2.5 py-1 rounded-lg text-xs font-black uppercase tracking-wide border border-amber-200">SuperAdmin</span>
              </h1>
              <p className="text-blue-200 font-medium mt-1">Gestion Globale des Licences & Clients</p>
            </div>
          </div>
          <div className="grid w-full grid-cols-2 gap-2 sm:grid-cols-[auto_repeat(2,minmax(96px,1fr))] xl:w-auto xl:items-stretch">
            <Link
              to="/approvisionnement/admin"
              className="col-span-2 sm:col-span-1 inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-amber-200 bg-amber-300 px-4 py-2.5 text-sm font-bold text-slate-950 transition hover:bg-amber-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
            >
              <Store size={16} />
              Fournisseurs
            </Link>
            <div className="min-w-0 bg-white/10 border border-white/20 rounded-xl px-3 py-2.5 flex flex-col items-center justify-center">
              <span className="text-2xl sm:text-3xl font-black text-white tabular-nums">{clients.length}</span>
              <span className="text-[10px] uppercase tracking-wide font-bold text-blue-100 text-center">Total Clients</span>
            </div>
            <div className="min-w-0 bg-white/10 border border-white/20 rounded-xl px-3 py-2.5 flex flex-col items-center justify-center">
              <span className="text-2xl sm:text-3xl font-black text-emerald-200 tabular-nums">
                {clients.filter(c => c.is_licensed && !getExpirationStatus(c.license_expires_at).expired && !c.is_suspended && !c.is_archived).length}
              </span>
              <span className="text-[10px] uppercase tracking-wide font-bold text-blue-100 text-center">Actifs</span>
            </div>
          </div>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 mt-8 space-y-6">
        <PocketPlatformAuthorization />
        <PocketRevocationInbox />
        <div className="grid gap-6 xl:grid-cols-[1.15fr_0.85fr]">
          <div className="rounded-[2rem] border border-border-main bg-card p-6 shadow-sm">
            <div className="mb-5">
              <p className="text-[10px] font-black uppercase tracking-widest text-text-main">Après Démo</p>
              <h2 className="mt-2 text-2xl font-black text-text-main">Générer un code d'activation</h2>
              <p className="mt-2 text-sm font-medium text-text-muted">Ce lien public active un essai cabinet pour la durée choisie, puis accompagne le praticien lors de sa première connexion.</p>
            </div>

            <form onSubmit={handleCreateTrialCode} className="grid gap-4 md:grid-cols-2">
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Email professionnel</span><input value={trialForm.email} onChange={(e) => setTrialForm(prev => ({ ...prev, email: e.target.value }))} placeholder="Email professionnel" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" required /></label>
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Nom complet</span><input value={trialForm.nom_complet} onChange={(e) => setTrialForm(prev => ({ ...prev, nom_complet: e.target.value }))} placeholder="Nom complet" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" /></label>
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Nom du cabinet</span><input value={trialForm.cabinet_name} onChange={(e) => setTrialForm(prev => ({ ...prev, cabinet_name: e.target.value }))} placeholder="Nom du cabinet" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" /></label>
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Notes internes</span><input value={trialForm.notes} onChange={(e) => setTrialForm(prev => ({ ...prev, notes: e.target.value }))} placeholder="Notes internes" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" /></label>
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Durée de l’essai (jours)</span><input type="number" min={1} max={90} value={trialForm.trial_days} onChange={(e) => setTrialForm(prev => ({ ...prev, trial_days: Number(e.target.value) || 30 }))} placeholder="Durée essai" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" /></label>
              <label className="grid min-w-0 gap-1.5 text-xs font-bold text-text-main"><span>Validité du code (jours)</span><input type="number" min={1} max={60} value={trialForm.expires_in_days} onChange={(e) => setTrialForm(prev => ({ ...prev, expires_in_days: Number(e.target.value) || 14 }))} placeholder="Validité du code" className="w-full min-w-0 text-text-main rounded-xl border border-border-main bg-background px-4 py-3 font-semibold outline-none focus:ring-2 focus:ring-blue-500" /></label>
              <button type="submit" className="md:col-span-2 rounded-2xl bg-[#003380] px-5 py-4 text-[11px] font-black uppercase tracking-widest text-white shadow-lg shadow-[#003380]/20 transition-all hover:bg-blue-900">
                Générer Et Copier Le Lien
              </button>
            </form>
          </div>

          <div className="rounded-[2rem] border border-border-main bg-slate-950 p-6 text-white shadow-2xl shadow-slate-900/10">
            <p className="text-[10px] font-black uppercase tracking-widest text-blue-200">Distribution</p>
            <h2 className="mt-2 text-2xl font-black">Workflow commercial</h2>
            <ol className="mt-5 space-y-3 text-sm text-slate-200">
              <li>1. Démo réalisée par l'équipe.</li>
              <li>2. Génération d'un code d'activation cabinet.</li>
              <li>3. Envoi du lien public au praticien.</li>
              <li>4. Téléchargement Windows puis activation.</li>
              <li>5. Premier login et setup guidé.</li>
            </ol>
          </div>
        </div>
        
        {/* Filters */}
        <div className="flex flex-col sm:flex-row justify-between gap-4 bg-card p-4 rounded-2xl shadow-sm border border-border-main">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" size={18} />
            <input 
              type="text" 
              placeholder="Rechercher un client (Nom, email)..." 
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-background border border-border-main rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all outline-none"
            />
          </div>
          <div className="flex items-center gap-2">
            <Filter size={18} className="text-text-muted" />
            <select 
              value={filterStatus} 
              onChange={(e) => setFilterStatus(e.target.value)}
              className="bg-background border border-border-main rounded-xl px-4 py-2 font-bold text-text-main outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="ALL">Tous les statuts</option>
              <option value="ACTIVE">Actifs</option>
              <option value="EXPIRED">Expirés</option>
              <option value="SUSPENDED">Suspendus</option>
              <option value="ARCHIVED">Archivés</option>
            </select>
          </div>
        </div>

        <div className="rounded-[2rem] border border-border-main bg-card p-6 shadow-sm">
          <div className="mb-4 flex items-center justify-between gap-4">
            <div>
              <h2 className="text-xl font-black text-text-main">Codes d'activation récents</h2>
              <p className="text-sm font-medium text-text-muted">Copie rapide du lien d'activation ou révocation avant utilisation.</p>
            </div>
            <button onClick={fetchTrialCodes} className="rounded-xl border border-border-main bg-background px-4 py-2 text-[10px] font-black uppercase tracking-widest text-text-muted hover:bg-input-field">
              Actualiser
            </button>
          </div>

          <div className="space-y-3">
            {trialCodes.length === 0 ? (
              <p className="rounded-2xl bg-background px-4 py-6 text-center text-sm font-semibold text-text-muted">Aucun code d'activation généré pour le moment.</p>
            ) : (
              trialCodes.slice(0, 8).map((code) => {
                const isUsed = Boolean(code.consumed_at);
                const isRevoked = Boolean(code.revoked_at);
                return (
                  <div key={code.id} className="rounded-2xl border border-border-main bg-background p-4">
                    <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-black text-text-main">{code.code}</span>
                          <span className={`rounded-lg px-2 py-1 text-[10px] font-black uppercase tracking-widest ${isUsed ? 'bg-success-surface text-success' : isRevoked ? 'bg-danger-surface text-danger' : 'bg-blue-100 text-blue-700'}`}>
                            {isUsed ? 'Utilisé' : isRevoked ? 'Révoqué' : 'Actif'}
                          </span>
                        </div>
                        <p className="mt-1 text-sm font-semibold text-text-muted">{code.email} {code.cabinet_name ? `• ${code.cabinet_name}` : ''}</p>
                        <p className="mt-1 text-xs text-text-muted">Expire le {formatDate(code.expires_at)} • Essai {code.trial_days} jours</p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button onClick={() => copyActivationLink(code.activation_url)} className="rounded-xl bg-[#003380] px-4 py-2 text-[10px] font-black uppercase tracking-widest text-white hover:bg-blue-900">
                          Copier Le Lien
                        </button>
                        {!isUsed && !isRevoked && (
                          <button onClick={() => handleRevokeTrialCode(code.id)} className="rounded-xl border border-danger-border bg-danger-surface px-4 py-2 text-[10px] font-black uppercase tracking-widest text-danger hover:bg-danger-surface">
                            Révoquer
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* CARDS */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {filteredClients.map(client => {
            const expStatus = getExpirationStatus(client.license_expires_at);
            const active = client.is_licensed && !expStatus.expired && !client.is_suspended && !client.is_archived;
            
            // Badge color logic
            let badgeStyle = "bg-input-field text-text-muted border-border-main";
            let badgeText = "Inconnu";
            let BadgeIcon = AlertTriangle;

            if (client.is_archived) {
              badgeStyle = "bg-input-field text-text-muted border-border-hover";
              badgeText = "Archivé";
              BadgeIcon = Archive;
            } else if (client.is_suspended) {
              badgeStyle = "bg-warning-surface text-warning border-warning-border shadow-orange-500/10";
              badgeText = "Suspendu";
              BadgeIcon = Ban;
            } else if (!client.is_licensed) {
              badgeStyle = "bg-input-field text-text-main border-border-main";
              badgeText = "Sans licence";
              BadgeIcon = XCircle;
            } else if (expStatus.expired) {
              badgeStyle = "bg-danger-surface text-danger border-danger-border shadow-rose-500/10";
              badgeText = "Expiré";
              BadgeIcon = XCircle;
            } else {
              badgeStyle = "bg-success-surface text-success border-success-border shadow-emerald-500/10";
              badgeText = "Actif";
              BadgeIcon = CheckCircle2;
              if (expStatus.daysLeft <= 7) {
                badgeStyle = "bg-danger-surface text-danger border-danger-border shadow-rose-500/10";
                badgeText = `Expire sous 7j (${expStatus.daysLeft}j)`;
              } else if (expStatus.daysLeft <= 30) {
                badgeStyle = "bg-warning-surface text-warning border-warning-border shadow-amber-500/10";
                badgeText = `Expire sous 30j (${expStatus.daysLeft}j)`;
              }
            }

            return (
              <div key={client.id} className={`bg-card border border-border-main rounded-[2rem] shadow-sm hover:shadow-xl transition-all overflow-hidden flex flex-col group relative ${client.is_archived ? 'opacity-60' : ''}`}>
                
                {/* Header Card */}
                <div className={`p-6 border-b flex justify-between items-start transition-colors ${active ? 'bg-success-surface/50 border-success-border' : 'bg-background border-border-main'}`}>
                  <div>
                    <h3 className="text-lg font-black text-text-main flex items-center gap-2">
                      {client.nom_complet || 'Sans Nom'}
                      {client.internal_notes && (
                        <div title={client.internal_notes} className="w-5 h-5 rounded-full bg-blue-100 text-blue-600 flex items-center justify-center cursor-help">
                          <MessageSquare size={12} />
                        </div>
                      )}
                    </h3>
                    <p className="text-sm font-bold text-text-muted">{client.cabinet_name || 'Cabinet N/A'}</p>
                    <p className="text-xs text-text-muted mt-1">{client.email} • {client.telephone}</p>
                  </div>
                  <div className={`px-4 py-2 rounded-xl text-xs font-black uppercase tracking-wider flex items-center gap-2 border shadow-sm ${badgeStyle}`}>
                    <BadgeIcon size={16} />
                    {badgeText}
                  </div>
                </div>

                {/* Body Card */}
                <div className="p-6 flex-grow flex flex-col sm:flex-row justify-between gap-6">
                  
                  {/* Stats */}
                  <div className="grid grid-cols-2 gap-4 w-full sm:w-auto">
                    <div className="flex flex-col gap-1">
                      <p className="text-text-muted text-[10px] font-bold uppercase tracking-wider flex items-center gap-1"><CalendarRange size={12}/> Expiration</p>
                      <p className={`font-black text-sm ${expStatus.expired ? 'text-danger' : 'text-text-main'}`}>{formatDate(client.license_expires_at)}</p>
                    </div>
                    <div className="flex flex-col gap-1">
                      <p className="text-text-muted text-[10px] font-bold uppercase tracking-wider flex items-center gap-1"><UserPlus size={12}/> Patients</p>
                      <p className="font-black text-sm text-text-main">{client.stats?.total_patients || 0}</p>
                    </div>
                    <div className="flex flex-col gap-1">
                      <p className="text-text-muted text-[10px] font-bold uppercase tracking-wider flex items-center gap-1"><Zap size={12}/> IA Pano</p>
                      <p className="font-black text-sm text-text-main">{client.stats?.total_ia_panoramique || 0}</p>
                    </div>
                    <div className="flex flex-col gap-1">
                      <p className="text-text-muted text-[10px] font-bold uppercase tracking-wider flex items-center gap-1"><Zap size={12}/> IA Ceph</p>
                      <p className="font-black text-sm text-text-main">{client.stats?.total_ia_cephalo || 0}</p>
                    </div>
                  </div>

                  {/* Actions Rapides */}
                  <div className="flex flex-col gap-2 min-w-[200px] border-l border-border-main pl-0 sm:pl-6">
                    <div className="flex items-center gap-2">
                      <span className="text-[9px] font-black uppercase tracking-widest text-text-muted shrink-0">Pack</span>
                      <select
                        value={client.subscription_plan || 'GOLD'}
                        onChange={(e) => handleSetPlan(client.id, e.target.value)}
                        disabled={client.is_archived}
                        className="flex-1 bg-background border border-border-main rounded-lg px-2 py-1.5 text-[11px] font-black text-text-main outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                      >
                        {PLAN_OPTIONS.map((p) => (
                          <option key={p} value={p}>{p}</option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <button onClick={() => handleGrantLicense(client.id, '1m')} disabled={client.is_archived} className="px-3 py-2 bg-info-surface text-info hover:bg-info-surface/80 rounded-xl text-xs font-bold transition-colors border border-info-border disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-info">
                        + 1 MOIS
                      </button>
                      <button onClick={() => handleGrantLicense(client.id, '3m')} disabled={client.is_archived} className="px-3 py-2 bg-info-surface text-info hover:bg-info-surface/80 rounded-xl text-xs font-bold transition-colors border border-info-border disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-info">
                        + 3 MOIS
                      </button>
                      <button onClick={() => handleGrantLicense(client.id, '6m')} disabled={client.is_archived} className="px-3 py-2 bg-info-surface text-info hover:bg-info-surface/80 rounded-xl text-xs font-bold transition-colors border border-info-border disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-info">
                        + 6 MOIS
                      </button>
                      <button onClick={() => handleGrantLicense(client.id, '1y')} disabled={client.is_archived} className="px-3 py-2 bg-info-surface text-info hover:bg-info-surface/80 rounded-xl text-xs font-bold transition-colors border border-info-border disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-info flex items-center justify-center gap-1">
                        <Zap size={12} /> + 1 AN
                      </button>
                    </div>
                    
                    {/* Admin Actions */}
                    <div className="flex flex-wrap gap-2 mt-2 pt-2 border-t border-border-main">
                      <button onClick={() => setNotesModal({isOpen: true, clientId: client.id, notes: client.internal_notes || ''})} title="Notes internes" aria-label="Notes internes" className="inline-flex size-10 shrink-0 items-center justify-center border border-border-main bg-background text-text-main hover:bg-info-surface hover:text-info rounded-lg transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-info">
                        <MessageSquare size={16} />
                      </button>
                      <button onClick={() => openHistory(client.id)} title="Historique Licences" aria-label="Historique Licences" className="inline-flex size-10 shrink-0 items-center justify-center border border-border-main bg-background text-text-main hover:bg-info-surface hover:text-info rounded-lg transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-info">
                        <History size={16} />
                      </button>
                      <button onClick={() => handleSendRenewalEmail(client.id)} title="Envoyer une relance WhatsApp" aria-label="Envoyer une relance WhatsApp" disabled={client.is_archived} className="inline-flex size-10 shrink-0 items-center justify-center border border-border-main bg-background text-text-main hover:bg-info-surface hover:text-info rounded-lg transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-info disabled:opacity-50">
                        <Mail size={16} />
                      </button>
                      <button onClick={() => { if(window.confirm(`Voulez-vous ${client.is_suspended ? 'réactiver' : 'suspendre'} ce client ?`)) handleToggleSuspend(client.id); }} title={client.is_suspended ? 'Réactiver' : 'Suspendre'} aria-label={client.is_suspended ? 'Réactiver' : 'Suspendre'} className={`inline-flex size-10 shrink-0 items-center justify-center rounded-lg border transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-info ${client.is_suspended ? 'border-warning-border bg-warning-surface text-warning' : 'border-border-main bg-background text-text-main hover:bg-warning-surface hover:text-warning'}`}>
                        <Ban size={16} />
                      </button>
                      <button onClick={() => { if(window.confirm(`Voulez-vous ${client.is_archived ? 'désarchiver' : 'archiver'} ce client ?`)) handleToggleArchive(client.id); }} title={client.is_archived ? 'Désarchiver' : 'Archiver'} aria-label={client.is_archived ? 'Désarchiver' : 'Archiver'} className={`inline-flex size-10 shrink-0 items-center justify-center rounded-lg border transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-info ${client.is_archived ? 'border-danger-border bg-danger-surface text-danger' : 'border-border-main bg-background text-text-main hover:bg-danger-surface hover:text-danger'}`}>
                        <Archive size={16} />
                      </button>
                    </div>
                  </div>

                </div>
              </div>
            );
          })}
        </div>

      </div>

      {/* NOTES MODAL */}
      {notesModal.isOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div role="dialog" aria-modal="true" aria-label="Notes internes SuperAdmin" className="bg-card rounded-3xl p-6 w-full max-w-md shadow-2xl">
            <h3 className="text-xl font-black text-text-main mb-4 flex items-center gap-2"><MessageSquare size={20} className="text-blue-600"/> Notes Internes (SuperAdmin)</h3>
            <textarea 
              className="w-full h-32 p-3 bg-background border border-border-main rounded-xl focus:ring-2 focus:ring-blue-500 outline-none resize-none"
              placeholder="Notes sur ce client (visibles uniquement par les super admins)..."
              value={notesModal.notes}
              onChange={(e) => setNotesModal({...notesModal, notes: e.target.value})}
            ></textarea>
            <div className="flex gap-3 mt-4">
              <button onClick={() => setNotesModal({isOpen: false, clientId: null, notes: ''})} className="flex-1 py-3 font-bold text-text-muted bg-input-field rounded-xl hover:bg-input-field transition-colors">Annuler</button>
              <button onClick={saveNotes} className="flex-1 py-3 font-bold text-white bg-blue-600 rounded-xl hover:bg-blue-700 transition-colors">Enregistrer</button>
            </div>
          </div>
        </div>
      )}

      {/* HISTORY MODAL */}
      {historyModal.isOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div role="dialog" aria-modal="true" aria-label="Historique Licences" className="bg-card rounded-3xl p-6 w-full max-w-2xl shadow-2xl max-h-[80vh] flex flex-col">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-xl font-black text-text-main flex items-center gap-2"><History size={20} className="text-blue-600"/> Historique Licences</h3>
              <button onClick={() => setHistoryModal({isOpen: false, clientId: null, history: []})} aria-label="Fermer l’historique licences" className="p-2 bg-input-field hover:bg-input-field rounded-full"><XCircle size={20} className="text-text-muted"/></button>
            </div>
            <div className="overflow-y-auto flex-1 pr-2 space-y-3">
              {historyModal.history.length === 0 ? (
                <p className="text-center text-text-muted py-4">Aucun historique disponible.</p>
              ) : (
                historyModal.history.map((item, idx) => (
                  <div key={idx} className="flex justify-between items-center p-3 bg-background rounded-xl border border-border-main">
                    <div>
                      <p className="font-bold text-text-main capitalize">{item.action.replace('_', ' ')}</p>
                      <p className="text-xs text-text-muted">{formatDate(item.timestamp)}</p>
                    </div>
                    {item.duration && (
                      <div className="bg-success-surface text-success px-2 py-1 rounded-lg text-xs font-black">
                        +{item.duration} jours
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
