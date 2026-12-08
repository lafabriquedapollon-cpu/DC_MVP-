import {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {BrowserRouter,useSearchParams} from 'react-router-dom';
import {QueryClient,QueryClientProvider,useQuery} from '@tanstack/react-query';
import {CabinetMultiViewLab,type MultiViewPatient} from '../../src/features/multiview/CabinetMultiViewLab';
import {useAuthStore} from '../../src/stores/useAuthStore';
import {api} from '../../src/services/api';
import type {AppUser} from '../../src/types';
import '../../src/index.css';

const query=new QueryClient({defaultOptions:{queries:{retry:false,refetchOnWindowFocus:false}}});
const wire:unknown[]=[];
const post=MessagePort.prototype.postMessage;
MessagePort.prototype.postMessage=function(message:unknown,...rest:unknown[]){
 if(message && typeof message==='object' && 'type' in message && message.type==='DC_PRESENTER_UPDATE')wire.push(structuredClone(message));
 return Reflect.apply(post,this,[message,...rest]);
};
Object.defineProperty(window,'labWire',{value:wire});
function Lab(){
 const [params,setParams]=useSearchParams();
 const patientId=Number(params.get('patient'));
 const alternative=Number(params.get('alternative'));
 const user=useAuthStore(s=>s.user);
 const [ready,setReady]=useState(false);
 const [failed,setFailed]=useState(false);
 const refresh=async()=>{
  try{const {data}=await api.get<AppUser>('/auth/me');useAuthStore.getState().setUser(data);setReady(true);}
  catch{useAuthStore.getState().setUser(null);setFailed(true);}
 };
 useEffect(()=>{void refresh()},[]);
 const patient=useQuery({queryKey:['d5-lab-patient',user?.id,patientId],enabled:ready&&!!user&&Number.isSafeInteger(patientId)&&patientId>0,queryFn:async()=>(await api.get<MultiViewPatient>('/patients/'+patientId)).data});
 if(failed)return <p role="alert">LAB profil refusé</p>;
 return <main style={{padding:8}}>
  <nav aria-label="Navigation synthétique du banc" className="flex flex-wrap gap-2">
   <button onClick={()=>setParams({patient:String(alternative),alternative:String(patientId)})}>Changer patient LAB</button>
   <button onClick={()=>void refresh()}>Relire profil LAB</button>
  </nav>
  {ready&&user&&patient.data?.id===patientId&&<CabinetMultiViewLab key={user.id+':'+patientId} patient={patient.data} routePatientId={String(patientId)} user={user} enableR3Split/>}
 </main>;
}
createRoot(document.getElementById('root')!).render(<BrowserRouter><QueryClientProvider client={query}><Lab/></QueryClientProvider></BrowserRouter>);