// CI-only real server principal; never synthesize user or API response.
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '../../stores/useAuthStore';
import { authService } from '../../services/auth';
import { MainLayout } from '../Layout/MainLayout';
import '../../index.css';
if (!import.meta.env.DEV || import.meta.env.VITE_CB04_J3_REAL_HTTP_LAB!=='true'
    || import.meta.env.VITE_CROWN_BOT_CB04_READONLY_ENABLED!=='true'
    || location.hostname!=='127.0.0.1' || location.pathname!=='/cb04-j3-real-http-lab.html') {
  throw new Error('REFUSED: isolated CB04 real HTTP fixture only');
}
const apiBase=new URL(import.meta.env.VITE_API_URL);
if(apiBase.protocol!=='http:'||apiBase.hostname!=='127.0.0.1'||!apiBase.port||apiBase.username||apiBase.password||apiBase.pathname!=='/'||apiBase.search||apiBase.hash)throw new Error('REFUSED: non-loopback API');
const actor=new URLSearchParams(location.search).get('actor');
if(!actor||!['owner','foreign','secretary','denied'].includes(actor))throw new Error('REFUSED: actor');
const actors=JSON.parse(import.meta.env.VITE_CB04_J3_REAL_ACTORS) as Record<string,[number,number,string]>;
const [id,tenant,role]=actors[actor];
if(!Number.isSafeInteger(id)||id<=0||!Number.isSafeInteger(tenant)||tenant<=0)throw new Error('REFUSED: invalid fixture IDs');
async function mount(){
  const user=await authService.getCurrentUser();
  if(!user||user.id!==id||(user.employer_id??user.id)!==tenant||user.role!==role)throw new Error('REFUSED: real server principal mismatch');
  useAuthStore.setState({user,isAuthenticated:true,isLoading:false,error:null});
  const root=document.getElementById('root');
  if(!root)throw new Error('Missing LAB root');
  createRoot(root).render(<QueryClientProvider client={new QueryClient()}>
    <MemoryRouter initialEntries={['/dashboard']}><MainLayout>
      <section aria-label="Cabinet synthétique CB04 HTTP réel" data-cb04-real-workspace data-actor={actor}>
        <h1>Cabinet synthétique — briefing administratif</h1><p>API réelle et base temporaire isolée.</p>
      </section>
    </MainLayout></MemoryRouter>
  </QueryClientProvider>);
}
void mount();
