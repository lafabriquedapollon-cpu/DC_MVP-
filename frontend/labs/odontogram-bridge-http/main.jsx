import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import {BridgeEditorCandidate} from '../../src/components/odontogram/BridgeEditorCandidate';
import {ClinicalHub} from '../../src/features/patients/components/ClinicalHub';
import {hasUnsavedPatientDraft,isClinicalSaveInFlight} from '../../src/features/patients/patientDocumentBoundary';
import '../../src/index.css';
import './style.css';
// Explicit isolated fixture bootstrap. Ephemeral synthetic token only, no production route.
const lab=window.__DC_BRIDGE_LAB__;
const params=new URLSearchParams(location.search);
document.body.classList.add(params.has('clinical')||params.has('default')?'lab-clinical':'lab-isolated');
if(lab?.token)sessionStorage.setItem('token',lab.token);
window.__dcBridgeBoundary=()=>({dirty:hasUnsavedPatientDraft(),saving:isClinicalSaveInFlight()});
async function api(id,body,signal){
 const response=await fetch('/api/patients/bridge-lab/'+id,{method:body?'PUT':'GET',headers:{Authorization:'Bearer '+lab.token,...(body?{'Content-Type':'application/json'}:{})},credentials:'same-origin',cache:'no-store',signal,...(body?{body:JSON.stringify(body)}:{})});
 if(!response.ok)throw Object.assign(new Error('HTTP '+response.status),{status:response.status});
 return response.json();
}
function App(){
 const [patient,setPatient]=useState(lab.patients[0]);
 return <BridgeEditorCandidate key={patient} patientId={patient} transport={api}
  renderPatientSelector={blocked=><label>Dossier synthétique <select aria-label="Dossier synthétique" value={patient} disabled={blocked} onChange={e=>setPatient(Number(e.target.value))}>{lab.patients.map((p,i)=><option key={p} value={p}>Dossier {i+1}</option>)}</select></label>}/>;
}
function Integrated(){
 const patient=lab.patients[1];
 return <main data-integrated-hub><ClinicalHub key={patient} patientId={patient} bridgeTransport={api}/></main>;
}
function DefaultHub(){return <main data-default-hub><ClinicalHub patientId={lab.patients[1]}/></main>;}
function Before(){return <main><header><div className="eyebrow">LAB · RÉFÉRENCE B1</div><h1>Aperçu bridge</h1></header><PremiumOdontogramSVG type="ADULT" bridgePreviewRoles={{14:'pillar',15:'pontic',16:'pillar'}} readOnly/></main>}
if(!lab||!Array.isArray(lab.patients)||!lab.token)throw Error('synthetic bootstrap required');
createRoot(document.getElementById('root')).render(new URLSearchParams(location.search).has('before')?<Before/>:new URLSearchParams(location.search).has('clinical')?<Integrated/>:new URLSearchParams(location.search).has('default')?<DefaultHub/>:<App/>);
