import {useState} from 'react';
import {createRoot} from 'react-dom/client';
import '../../src/index.css';
import {R5MultiViewPreferencesPanel} from '../../src/features/multiview/R5MultiViewPreferencesPanel';
import {PRESETS,authorizeLayout} from '../../src/features/multiview/studioLayouts';
import type {R5VerifiedScope,R5Signature} from '../../src/features/multiview/R5PreferencesPolicy';
import {R5SignaturePreferencesPanel} from '../../src/features/desktop-experience/R5SignaturePreferencesPanel';
import '../../src/features/desktop-experience/SignatureIconicCabinetPreview.css';
import {useAuthStore} from '../../src/stores/useAuthStore';
import type {AppUser} from '../../src/types';
import {applyRuntimeTheme} from '../../src/services/runtimeTheme';
const scope=(window as unknown as {__R14_SCOPE:R5VerifiedScope}).__R14_SCOPE;
if(!scope)throw Error('Missing synthetic fixture');
const layouts=PRESETS.filter(l=>['consultation','agenda-cabinet'].includes(l.id));
applyRuntimeTheme({selected_theme:'elite'});
function Lab(){
 const [ratio,setRatio]=useState(50);
 const [applied,setApplied]=useState('none');
 return <main className="p-4 bg-medical-pearl text-text-main min-h-screen">
 <h1>R14 — environnement synthétique</h1>
 <label>Ratio de test<input aria-label="Ratio de test" type="number" min={37} max={63} value={ratio} onChange={e=>setRatio(Number(e.target.value))}/></label>
 <output data-testid="lab-applied">{applied}</output>
 <R5MultiViewPreferencesPanel context={scope} layouts={layouts} ratio={ratio} onApply={(l,r)=>{if(authorizeLayout(l,scope,r).ok){setApplied(l.id+':'+r);setRatio(r)}}}/>
 </main>
}
function D3Lab(){
 const [mode,setMode]=useState<R5Signature>('core');
 const user=useAuthStore(s=>s.user);
 return <div data-r4-signature={mode} className="bg-medical-pearl text-text-main min-h-screen">
  <main className="p-6">
   <header className="p-3 bg-card">
    <h1 data-testid="d3-identity" className="font-bold break-words">PATIENT SYNTHÉTIQUE — TEST-001</h1>
    <p data-testid="d3-alert" className="text-warning bg-warning-surface">Alerte synthétique — vérifier le contexte</p>
    <button type="button" data-testid="d3-command" className="min-h-11 px-3 bg-primary text-on-primary">Commande de test</button>
   </header>
   <R5SignaturePreferencesPanel user={user} mode={mode} onChange={setMode}/>
   <button type="button" data-testid="d3-logout" onClick={()=>useAuthStore.setState({user:null,isAuthenticated:false})}>Fin du contexte synthétique</button>
  </main>
 </div>;
}
const d3=(window as unknown as {__R14_D3?:boolean}).__R14_D3===true;
if(d3){
 const synthetic:AppUser={id:scope.userId!,employer_id:Number(scope.tenantId),email:'synthetic@example.invalid',role:'DENTISTE',permissions:{patients:true,clinical:true},app_metadata:{},user_metadata:{},aud:'authenticated',created_at:'2000-01-01T00:00:00Z'};
 useAuthStore.setState({user:synthetic,isAuthenticated:true,isLoading:false});
}
createRoot(document.getElementById('root')!).render(d3?<D3Lab/>:<Lab/>);
