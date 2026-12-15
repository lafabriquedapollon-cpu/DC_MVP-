import React from 'react';
import {createRoot} from 'react-dom/client';
import '../../src/index.css';
import '../../src/features/multiview/CabinetMultiViewLab.css';
import {applyRuntimeTheme} from '../../src/services/runtimeTheme';
import {R3ThreeWorkspace} from '../../src/features/multiview/R3SplitWorkspace';
import {StudioLayoutFrame} from '../../src/features/multiview/StudioLayoutFrame';
import type {Layout,WorkspaceContext} from '../../src/features/multiview/studioLayouts';
const layout:Layout={id:'synthetic-three',label:'Dossier + Médias + Suivi',geometry:'three-columns',slots:[{id:'d',module:'dossier'},{id:'m',module:'imagerie'},{id:'s',module:'suivi'}]};
const params=new URLSearchParams(location.search);
applyRuntimeTheme({selected_theme:params.get('theme')});
function Lab(){
 const [width,setWidth]=React.useState(innerWidth);
 React.useEffect(()=>{const cb=()=>setWidth(innerWidth);window.addEventListener('resize',cb);return()=>window.removeEventListener('resize',cb)},[]);
 const context:WorkspaceContext={authenticated:true,tenantId:'synthetic',userId:'synthetic',workstationId:'synthetic',patientId:1,cssViewportWidth:width,allowedModules:['dossier','imagerie','suivi']};
 const slot=(s:Layout['slots'][number])=><div className="p-3 bg-card text-text-main"><h3 className="font-bold">{s.module}</h3><p className="text-text-muted">Contenu synthétique en lecture seule</p></div>;
 return <main data-v15-071-real-cabinet-lab className="bg-medical-pearl text-text-main min-h-screen"><header className="p-3 bg-card"><h1 className="font-bold" data-testid="synthetic-identity">PATIENT SYNTHÉTIQUE — TEST-001</h1><p className="text-warning bg-warning-surface" data-testid="synthetic-alert">Alerte synthétique — vérifier le contexte</p><button className="bg-primary text-on-primary px-3 py-2" data-testid="synthetic-command">Commande de test</button></header>{params.has('before')?<StudioLayoutFrame layout={layout} context={context} renderSlot={slot}/>:<R3ThreeWorkspace layout={layout} context={context} renderSlot={slot}/>}</main>;
}
createRoot(document.getElementById('root')!).render(<Lab/>);
