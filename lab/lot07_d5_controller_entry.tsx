import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {R6PatientPresenterControl} from '../frontend/src/features/ortho/R6PatientPresenterControl';
import {gateR6ThreeTimepoints} from '../frontend/src/features/ortho/r6ThreeTimepoints';

const w=window as any;
const root=createRoot(document.getElementById('root')!);
const actor={id:101,employer_id:201,role:'DENTISTE',permissions:{patients:true,clinical:true},is_active:true};
let auth={user:actor,isAuthenticated:true};
const listeners=new Set<(state:any)=>void>();
w.labAuth={getState:()=>auth,subscribe:(fn:any)=>{listeners.add(fn);return ()=>listeners.delete(fn);}};
w.labSetAuth=(user:any)=>{auth={user,isAuthenticated:!!user};listeners.forEach(fn=>fn(auth));};
w.labWire=[];
const post=MessagePort.prototype.postMessage;
MessagePort.prototype.postMessage=function(message:any,...args:any[]){
  if(message?.type==='DC_PRESENTER_UPDATE')w.labWire.push(structuredClone(message));
  return (post as any).call(this,message,...args);
};
w.labRender=(patient=11,pair=[0,1],allowed=true)=>{
  const caseId=patient+100;
  const points=[0,1,2].map(i=>({id:patient*10+i,ordinal:i,patient_id:patient,ortho_case_id:caseId,
    occurred_at:'2025-01-0'+(i+1)+'T12:00:00Z',note:null,
    evidences:[{id:patient*100+i,cephalo_analysis_id:patient*1000+i,clinical_asset_id:null,panoramic_analysis_id:null,created_by:null,created_at:'2025-01-01'}]}));
  const gate=gateR6ThreeTimepoints(patient,caseId,points);
  if(!gate.ok)throw Error('fixture trajectory');
  const comparison={patient_id:patient,ortho_case_id:caseId,from_timepoint:points[pair[0]],to_timepoint:points[pair[1]],interpretation_policy:'NUMERIC_ONLY_CLINICIAN_INTERPRETATION',measurements:[],measurement_status:'NO_COMMON_MEASUREMENTS'};
  flushSync(()=>root.render(<R6PatientPresenterControl patientId={patient} caseId={caseId} userId="101" allowed={allowed} trajectory={gate.trajectory} comparison={comparison as any} fromOrdinal={pair[0]} toOrdinal={pair[1]}/>));
};
w.labRender();
