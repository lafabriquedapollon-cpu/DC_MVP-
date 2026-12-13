import { useEffect, useState } from 'react';
import { ShieldCheck, ArrowRight } from 'lucide-react';

const PREFIX='/api/external-lab-rehearsal';
export const isExternalLabRehearsalBuild = import.meta.env.VITE_DC_EXTERNAL_LAB_REHEARSAL === 'true';

export function ExternalLabDesktopEntry() {
  const [state,setState]=useState<'checking'|'denied'|'ready'>('checking');
  useEffect(()=>{
    if(!isExternalLabRehearsalBuild){setState('denied');return;}
    const abort=new AbortController();
    (async()=>{
      try{
        const r=await fetch(PREFIX+'/owner/availability',{credentials:'same-origin',cache:'no-store',signal:abort.signal});
        if(!r.ok||!(r.headers.get('content-type')||'').includes('application/json'))throw Error('unavailable');
        const data=await r.json();
        if(!abort.signal.aborted)setState(data.available===true&&data.mode==='synthetic-rehearsal'?'ready':'denied');
      }catch{if(!abort.signal.aborted)setState('denied');}
    })();
    return()=>abort.abort();
  },[]);
  return <main data-external-lab-entry={state} className="mx-auto w-full max-w-4xl p-6 text-text-main">
    <div className="rounded-2xl border border-border-main bg-card p-6">
      <div className="flex items-center gap-3"><ShieldCheck aria-hidden size={26}/><div>
        <p className="text-xs font-bold uppercase tracking-wider text-text-muted">Digital Crown · LAB synthétique</p>
        <h1 className="text-xl font-bold">Accès des laboratoires</h1>
      </div></div>
      <p role="status" className="my-4 text-sm text-text-muted">{state==='checking'?'Vérification du poste et du propriétaire…':state==='ready'?'Poste et propriétaire vérifiés. Le laboratoire ne reçoit que les commandes explicitement attribuées.':'Accès laboratoire indisponible sur ce poste.'}</p>
      {state==='ready'&&<a className="inline-flex min-h-12 items-center gap-2 rounded-xl bg-primary px-4 py-3 font-bold text-on-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" href={PREFIX+'/desktop'}>Gérer les accès laboratoire <ArrowRight size={18} aria-hidden/></a>}
    </div>
  </main>;
}
