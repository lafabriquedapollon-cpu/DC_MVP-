// G501 CI-only entry: actual clinic MainLayout and its genuine CrownBotChat.
// Synthetic browser role context only; API intercepted in this qualification stage.
import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Routes, Route, useNavigate, useLocation, createMemoryRouter, RouterProvider } from 'react-router-dom';
import { PatientDraftRouteGuard } from '../../features/patients/PatientDraftRouteGuard';
const PatientDetails = lazy(() => import('../../features/patients/PatientDetails').then(m=>({default:m.PatientDetails})));
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '../../stores/useAuthStore';
import { authService } from '../../services/auth';
import { MainLayout } from '../Layout/MainLayout';
import '../../index.css';

if (import.meta.env.VITE_CB03_G501_MAINLAYOUT_LAB !== 'true'
    || import.meta.env.VITE_CROWN_BOT_CB03_CHAT_ENABLED !== 'true'
    || location.hostname !== '127.0.0.1'
    || location.pathname !== '/cb03-g5-01-mainlayout-lab.html') {
  throw new Error('REFUSED: G501 CI-only MainLayout needs explicit loopback opt-in');
}
const ownerId = Number(import.meta.env.VITE_CB03_G501_SYNTHETIC_OWNER_ID);
if (!Number.isSafeInteger(ownerId) || ownerId <= 0) {
  throw new Error('REFUSED: invalid synthetic G501 owner ID');
}
const role = new URLSearchParams(location.search).get('role');
if (role !== 'dentist' && role !== 'secretary') throw new Error('REFUSED: role');
const realHttp = import.meta.env.VITE_CB03_G501_REAL_HTTP_LAB === 'true';
async function mount() {
if (realHttp) {
  const user = await authService.getCurrentUser();
  if (!user || user.id !== (role === 'dentist' ? ownerId : Number(import.meta.env.VITE_CB03_G501_SYNTHETIC_SECRETARY_ID))
      || user.role !== (role === 'dentist' ? 'DENTISTE' : 'SECRETAIRE')
      || (user.employer_id ?? user.id) !== ownerId) {
    throw new Error('REFUSED: real server principal mismatch');
  }
  useAuthStore.setState({user, isAuthenticated:true, isLoading:false, error:null});
} else useAuthStore.setState({
  user: {id: role === 'dentist' ? ownerId : ownerId + 1, employer_id: ownerId, role: role === 'dentist' ? 'DENTISTE' : 'SECRETAIRE', nom_complet: "Synthetic Person", is_licensed: true, permissions: {agenda:true,patients:true,settings:false}} as never,
  isAuthenticated: true,
  isLoading: false,
  error: null,
});
const root = document.getElementById('root');
if (!root) throw new Error('No G501 root');
const workspace = <section aria-label="Espace clinique synthétique G501" data-cb03-g501-workspace data-role={role}>
  <h1>Cabinet synthétique — certification MainLayout</h1>
  <p>{realHttp ? 'Patient fictif. API réelle et base temporaire isolée.' : 'Patient fictif. API interceptée dans ce banc navigateur ; aucune base clinique connectée.'}</p>
</section>;
function ReturnToLab() {
  const navigate=useNavigate();
  return <button type="button" onClick={()=>navigate('/dashboard')}>Retour au laboratoire</button>;
}
// Native accessibility fixture: observe the actual router destination, never mount
// or simulate the clinical editor. Real editor readiness is qualified separately.
function NativeHandoffWitness() {
  const location = useLocation();
  const match = /^\/patients\/(\d+)$/.exec(location.pathname);
  if (!match) return null;
  const params = new URLSearchParams(location.search);
  return <section role="region" aria-label="Destination du transfert synthétique"
    data-native-handoff-patient={match[1]} data-native-handoff-tab={params.get('tab') ?? ''}
    data-native-handoff-document={params.get('documentTab') ?? ''}
    className="rounded-xl border border-border-main bg-card p-4 mt-3">
    <h2>Transfert synthétique — destination observée</h2>
    <p>Patient fictif #{match[1]} · {params.get('documentTab')}</p>
    <p>Éditeur non monté dans ce banc natif. Qualification réelle séparée.</p>
  </section>;
}
const shell = realHttp
  ? <PatientDraftRouteGuard><MainLayout><Suspense fallback={<p>Chargement du dossier…</p>}><Routes>
      <Route path="/dashboard" element={workspace}/>
      <Route path="/patients/:id" element={<><ReturnToLab/><PatientDetails/></>}/>
    </Routes></Suspense></MainLayout></PatientDraftRouteGuard>
  : <MainLayout>{workspace}<NativeHandoffWitness/></MainLayout>;
createRoot(root).render(<QueryClientProvider client={new QueryClient()}>
  {realHttp ? <RouterProvider router={createMemoryRouter([{path:'*',element:shell}],{initialEntries:['/dashboard']})}/>
    : <MemoryRouter initialEntries={['/dashboard']}>{shell}</MemoryRouter>}
</QueryClientProvider>);
}
void mount();
