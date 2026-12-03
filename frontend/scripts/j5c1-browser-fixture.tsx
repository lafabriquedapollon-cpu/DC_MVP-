// Disposable component-level FUE-I fixture. No application route or production entry.
import React, {useState} from 'react';
import {createRoot} from 'react-dom/client';
import '../src/index.css';
import '../src/styles/mobileGlassSystem.css';
import {FinalizedDeliveryLab, DELIVERY_KINDS, deliveryLabEnabled, type DeliveryKind} from '../src/features/documents/FinalizedDeliveryLab';
import {MobileQuickDocumentSheet} from '../src/features/mobile/Dashboard/views/MobileQuickDocumentSheet';
import {MobileStorage,type ZKACredentials} from '../src/services/zka/MobileStorage';
type Fixture={patient:number;audience:'desktop'|'pocket';desktopToken:string;mobile:ZKACredentials};
async function boot(){
  if(!deliveryLabEnabled||location.hostname!=='127.0.0.1')throw Error('LAB only');
  const f=(window as Window&{__DC_J5C1_FIXTURE?:Fixture}).__DC_J5C1_FIXTURE;
  if(!f)throw Error('Missing synthetic fixture');
  delete (window as Window&{__DC_J5C1_FIXTURE?:Fixture}).__DC_J5C1_FIXTURE;
  if(f.audience==='desktop')localStorage.setItem('token',f.desktopToken);
  else await MobileStorage.saveCredentials(f.mobile);
  function Desktop(){
    const [kind,setKind]=useState<DeliveryKind>('libre');
    return <main className="mx-auto max-w-2xl p-4 space-y-3"><h1 className="text-xl font-bold text-text-main">Patient synthétique · LAB</h1><label className="block text-sm">Type documentaire<select className="block w-full min-h-11 border rounded-xl p-2" value={kind} onChange={e=>setKind(e.target.value as DeliveryKind)}>{DELIVERY_KINDS.map(k=><option key={k.kind} value={k.kind}>{k.label}</option>)}</select></label><FinalizedDeliveryLab key={kind} patientId={String(f!.patient)} kind={kind} audience="desktop"/></main>;
  }
  createRoot(document.getElementById('root')!).render(f.audience==='desktop'?<Desktop/>:
    <MobileQuickDocumentSheet patient={{id:f.patient,name:'Patient synthétique · LAB'}} onClose={()=>{document.getElementById('root')!.replaceChildren();}}/>);
}
void boot();
