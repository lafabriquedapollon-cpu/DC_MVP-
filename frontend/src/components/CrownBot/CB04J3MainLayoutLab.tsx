// Dev-only isolated browser fixture. Real MainLayout, synthetic identity and intercepted HTTP.
import { createRoot } from 'react-dom/client';
import { MemoryRouter, useNavigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '../../stores/useAuthStore';
import { MainLayout } from '../Layout/MainLayout';
import '../../index.css';
if (!import.meta.env.DEV || import.meta.env.VITE_CB04_J3_MAINLAYOUT_LAB!=='true'
    || location.hostname!=='127.0.0.1' || location.pathname!=='/cb04-j3-mainlayout-lab.html') {
  throw new Error('REFUSED: isolated CB04 browser fixture only');
}
const params=new URLSearchParams(location.search);
const theme=params.get('theme');
if(theme!=='light'&&theme!=='dark')throw new Error('REFUSED: fixture theme');
document.documentElement.setAttribute('data-theme',theme);
const user={id:9,employer_id:9,role:'DENTISTE',nom_complet:'Synthetic owner',is_licensed:true,
  permissions:{agenda:true,patients:true,accounting:true,settings:false}} as never;
useAuthStore.setState({user,isAuthenticated:true,isLoading:false,error:null});
function Workspace(){
  const navigate=useNavigate();
  return <section aria-label="Espace synthétique CB04" data-cb04-lab-workspace>
    <h1>Cabinet synthétique — briefing administratif</h1>
    <p>API interceptée, aucune base de données clinique.</p>
    <button type="button" onClick={()=>navigate('/agenda')}>Changer de page LAB</button>
    <button type="button" onClick={()=>useAuthStore.setState({user:{...user as object,id:19,employer_id:19} as never})}>Changer de cabinet LAB</button>
  </section>;
}
const root=document.getElementById('root');
if(!root)throw Error('Missing LAB root');
createRoot(root).render(<QueryClientProvider client={new QueryClient()}>
  <MemoryRouter initialEntries={['/dashboard']}><MainLayout><Workspace/></MainLayout></MemoryRouter>
</QueryClientProvider>);
