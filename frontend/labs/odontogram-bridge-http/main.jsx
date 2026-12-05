import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import {BridgeEditorCandidate} from '../../src/components/odontogram/BridgeEditorCandidate';
import {ClinicalHub} from '../../src/features/patients/components/ClinicalHub';
import {hasUnsavedPatientDraft,isClinicalSaveInFlight} from '../../src/features/patients/patientDocumentBoundary';
import '../../src/index.css';
import './style.css';
import {createMemoryRouter,RouterProvider,Outlet,Link} from 'react-router-dom';
import {QueryClient,QueryClientProvider} from '@tanstack/react-query';
import {PatientDetails} from '../../src/features/patients/PatientDetails';
import {PatientDraftRouteGuard} from '../../src/features/patients/PatientDraftRouteGuard';
import {authService} from '../../src/services/auth';
import {useAuthStore} from '../../src/stores/useAuthStore';
import {MobileStorage} from '../../src/services/zka/MobileStorage';
import toast from 'react-hot-toast';
// Explicit isolated fixture bootstrap. Ephemeral synthetic token only, no production route.
const lab=window.__DC_BRIDGE_LAB__;
const params=new URLSearchParams(location.search);
document.body.classList.add(params.has('dossier')||params.has('clinical')||params.has('default')?'lab-clinical':'lab-isolated');
if(lab?.token&&!lab.shell)sessionStorage.setItem('token',lab.token);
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
if(!lab||!Array.isArray(lab.patients)||(!lab.token&&!lab.shell))throw Error('synthetic bootstrap required');
const root=createRoot(document.getElementById('root'));
async function mountDossier(){
 // Real backend identity and real production guard. The memory router is isolated
 // to this LAB entry; no production route, auth gate or transport is changed.
 localStorage.setItem('token',lab.token);localStorage.setItem('refresh_token',lab.refresh);
 const user=await authService.getCurrentUser();
 if(!user||!user.permissions?.clinical)throw Error('LAB clinical identity unavailable');
 useAuthStore.getState().setUser(user);
 const router=createMemoryRouter([{path:'/',element:<PatientDraftRouteGuard><nav aria-label="Navigation LAB" className="flex flex-wrap gap-4 p-3"><Link to={'/patients/'+lab.patients[0]+'?tab=clinical'}>Dossier LAB A</Link><Link to={'/patients/'+lab.patients[1]+'?tab=clinical'}>Dossier LAB B</Link><button type="button" onClick={()=>void useAuthStore.getState().logout()}>Déconnexion LAB</button></nav><Outlet/></PatientDraftRouteGuard>,children:[{path:'patients/:id',element:<PatientDetails bridgeTransport={params.get('dossier')==='candidate'?api:undefined}/>}]}],{initialEntries:['/patients/'+lab.patients[1]+'?tab=clinical']});
 root.render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false,refetchOnWindowFocus:false}}})}><RouterProvider router={router}/></QueryClientProvider>);
}
async function mountShell(){
 // Dedicated disposable browser context. Exercise the actual IndexedDB queue,
 // with non-authoritative synthetic pairing metadata; never replay these entries.
 if(lab.fueQueue&&lab.token&&lab.refresh){
  const restoreDesktop=()=>{localStorage.setItem('token',lab.token);localStorage.setItem('refresh_token',lab.refresh);};
  if(!sessionStorage.getItem('dc-fue-queue-seeded')){
   const key=Array.from(crypto.getRandomValues(new Uint8Array(32)),b=>b.toString(16).padStart(2,'0')).join('');
   await MobileStorage.saveCredentials({publicId:'f0e0000000000001',masterKey:key,access_token:'LAB_NOT_AUTHORITY',refresh_token:'LAB_NOT_AUTHORITY',device_id:'synthetic-fue-device',api_base_url:location.origin});
   for(let i=1;i<=4;i++)await MobileStorage.enqueueAction(location.origin+'/api/mobile/appointments/'+(900000+i)+'/status','PATCH',{status:'CONFIRMED'},'synthetic-fue-'+i);
   restoreDesktop();sessionStorage.setItem('dc-fue-queue-seeded','1');
  }
  window.__dcFueQueueRead=async()=> (await MobileStorage.getActionQueue()).map(a=>({id:a.id,method:a.method}));
  window.__dcFueQueueClear=()=>MobileStorage.clearActionQueue();
  window.__dcFueQueueCleanup=async()=>{await MobileStorage.clearAll();restoreDesktop();};
  window.__dcFueToast=()=>toast('Notification synthétique de qualification',{id:'dc-fue-toast',duration:Infinity});
  window.__dcFueDismiss=()=>toast.dismiss('dc-fue-toast');
 }
 const {default:RealApp,createCabinetDataRouter}=await import('../../src/App');
 const router=createCabinetDataRouter(lab.candidate&&lab.token?api:undefined);
 // Expose only a navigation command in this separately built synthetic harness.
 window.__dcLabNavigate=path=>router.navigate(path);
 root.render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false,refetchOnWindowFocus:false}}})}><RealApp router={router}/></QueryClientProvider>);
}
if(lab.shell)void mountShell().catch(()=>root.render(<p role="alert">Shell LAB indisponible.</p>));
else if(params.has('dossier'))void mountDossier().catch(()=>root.render(<p role="alert">Identité LAB indisponible.</p>));
else root.render(params.has('before')?<Before/>:params.has('clinical')?<Integrated/>:params.has('default')?<DefaultHub/>:<App/>);
