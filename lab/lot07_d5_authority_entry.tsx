import React from 'react';
import {createRoot} from 'react-dom/client';
import {R6PatientPresenterControl} from '../frontend/src/features/ortho/R6PatientPresenterControl';
import {gateR6ThreeTimepoints} from '../frontend/src/features/ortho/r6ThreeTimepoints';
import {hasAccess} from '../frontend/src/utils/accessControl';
const w=window as any;
const root=createRoot(document.getElementById('root')!);
const get=async(path:string)=>{
  const res=await fetch('/api'+path,{cache:'no-store'});
  if(!res.ok)throw Error('LAB HTTP '+res.status);
  return res.json();
};
async function mount(){
  const patient=Number(new URL(location.href).searchParams.get('patient'));
  const user=await get('/auth/me');
  w.labAuth={getState:()=>({user,isAuthenticated:true}),subscribe:()=>()=>{}};
  const caseRow=await get('/patients/'+patient+'/ortho-case');
  const route='/patients/'+patient+'/ortho-case/'+caseRow.id;
  const points=await get(route+'/timepoints');
  const comparison=await get(route+'/compare?from_ordinal=0&to_ordinal=1');
  const gate=gateR6ThreeTimepoints(patient,caseRow.id,points);
  if(!gate.ok)throw Error('R6 canonical trajectory denied');
  w.labWire=[];
  const post=MessagePort.prototype.postMessage;
  MessagePort.prototype.postMessage=function(message:any,...args:any[]){
    if(message?.type==='DC_PRESENTER_UPDATE')w.labWire.push(structuredClone(message));
    return (post as any).call(this,message,...args);
  };
  root.render(<R6PatientPresenterControl patientId={patient} caseId={caseRow.id} userId={String(user.id)} allowed={hasAccess(user,'patients')&&hasAccess(user,'clinical')} trajectory={gate.trajectory} comparison={comparison} fromOrdinal={0} toOrdinal={1}/>);
}
void mount().catch(()=>{document.getElementById('root')!.textContent='LAB mount denied';});
