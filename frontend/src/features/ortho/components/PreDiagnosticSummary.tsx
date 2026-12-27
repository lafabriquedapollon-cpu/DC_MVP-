import {observationSummary} from '../cephaloObservationSummary';

export function PreDiagnosticSummary({value,error}:{value:unknown;error?:string}){
 let groups;
 try {groups=error?null:observationSummary(value)} catch {error='Bilan prédiagnostique incompatible : aucune donnée ne sera remplacée.';}
 if(error)return <section aria-label="Observations prédiagnostiques"><p role="alert" className="text-sm text-text-main">{error}</p></section>;
 return <section aria-label="Observations prédiagnostiques" className="space-y-3">
  <header><h3 className="text-sm font-bold text-text-main">Observations des moulages et photos</h3><p className="text-xs text-text-muted">Lecture seule · saisies manuelles non validées. Aucune conclusion diagnostique ou thérapeutique automatique.</p></header>
  {!groups?<p className="text-sm text-text-muted">Bilan non renseigné. Complétez les observations à l’étape Moulages.</p>:<div className="grid grid-cols-1 gap-3 lg:grid-cols-2">{groups.map((g)=><article key={g.title} className="rounded-xl border border-border-main p-3 bg-card">
  <h4 className="mb-2 font-bold text-sm text-text-main">{g.title}</h4>
  <dl className="space-y-1.5">{g.rows.map(r=><div key={r.label} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-border-main pb-1"><dt className="text-xs text-text-muted">{r.label}</dt><dd className="max-w-full break-words text-sm text-text-main">{r.value}</dd></div>)}</dl>
  </article>)}</div>}
 </section>
}
