import React from 'react';
import {createRoot} from 'react-dom/client';
import '../../src/index.css';
import '../../src/features/multiview/CabinetMultiViewLab.css';
import {applyRuntimeTheme} from '../../src/services/runtimeTheme';
import {R3ThreeWorkspace} from '../../src/features/multiview/R3SplitWorkspace';
import type {Layout,WorkspaceContext} from '../../src/features/multiview/studioLayouts';
const layout:Layout={id:'synthetic-three',label:'Dossier + Médias + Suivi',geometry:'three-columns',slots:[{id:'d',module:'dossier'},{id:'m',module:'imagerie'},{id:'s',module:'suivi'}]};
applyRuntimeTheme({selected_theme:new URLSearchParams(location.search).get('theme')});
function Lab(){
 const [width,setWidth]=React.useState(innerWidth),[allowed,setAllowed]=React.useState(true);
 React.useEffect(()=>{const update=()=>setWidth(innerWidth);window.addEventListener('resize',update);return()=>window.removeEventListener('resize',update)},[]);
 const context:WorkspaceContext={authenticated:allowed,tenantId:'synthetic',userId:'synthetic',workstationId:'synthetic',patientId:1,cssViewportWidth:width,allowedModules:['dossier','imagerie','suivi']};
 const slot=(s:Layout['slots'][number])=><div className="p-3 bg-card text-text-main"><h3 className="font-bold">{s.module}</h3><p className="text-text-muted">Contenu synthétique en lecture seule</p></div>;
 return <main data-v15-071-real-cabinet-lab className="bg-medical-pearl text-text-main min-h-screen">
 <header className="p-3 bg-card"><h1 data-testid="synthetic-identity" className="font-bold">PATIENT SYNTHÉTIQUE — TEST-001</h1><p className="text-warning bg-warning-surface">Alerte synthétique — vérifier le contexte</p><button type="button" data-testid="synthetic-command" className="bg-primary text-on-primary px-3 py-2">Commande de test</button></header>
 <R3ThreeWorkspace layout={layout} context={context} renderSlot={slot}/>
 <button type="button" data-testid="synthetic-revoke" onClick={()=>setAllowed(false)} className="border px-3 py-2">Révoquer contexte</button></main>
}
createRoot(document.getElementById('root')!).render(<Lab/>);
