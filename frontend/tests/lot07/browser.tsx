import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {R3ThreeWorkspace} from '../../src/features/multiview/R3SplitWorkspace';
import {StudioLayoutFrame} from '../../src/features/multiview/StudioLayoutFrame';
import type {Layout,WorkspaceContext} from '../../src/features/multiview/studioLayouts';
const layout:Layout={id:'synthetic-three',label:'Dossier + Médias + Suivi',geometry:'three-columns',slots:[{id:'d',module:'dossier'},{id:'m',module:'imagerie'},{id:'s',module:'suivi'}]};
function Lab(){
 const [width,setWidth]=useState(innerWidth);
 const [patient,setPatient]=useState(1);
 const [allowed,setAllowed]=useState(true);
 React.useEffect(()=>{const cb=()=>setWidth(innerWidth);window.addEventListener('resize',cb);return()=>window.removeEventListener('resize',cb)},[]);
 const context:WorkspaceContext={authenticated:allowed,tenantId:'synthetic-tenant',userId:'synthetic-user',workstationId:'synthetic-station',patientId:patient,cssViewportWidth:width,allowedModules:['dossier','imagerie','suivi']};
 const renderSlot=(slot:Layout['slots'][number])=><div style={{padding:16,border:'1px solid #9ca3af',height:480,background:'#f1f5f9'}}><h3>{slot.module}</h3><p>SYNTHETIC {patient}</p></div>;
 return <><nav><button onClick={()=>setPatient(p=>p+1)}>Changer patient synthétique</button><button onClick={()=>setAllowed(false)}>Révoquer contexte</button></nav>{new URLSearchParams(location.search).has('before')?<StudioLayoutFrame layout={layout} context={context} renderSlot={renderSlot}/>:<R3ThreeWorkspace layout={layout} context={context} renderSlot={renderSlot}/>}</>;
}
createRoot(document.getElementById('root')!).render(<Lab/>);
