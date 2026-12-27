import { useOrthoStore } from '../stores/useOrthoStore';
import type { DonneesEtape3 } from '../cephaloTypes';
import {fillBlankPlanningNote,treatmentDraftSections,parseTreatmentDraft,replaceTreatmentDraftField} from '../cephaloManualPlanning';

export function Step4TreatmentNotes(){
 const { etape3Data,diag,setEtape3Data,setDiag }=useOrthoStore();
 const draft=parseTreatmentDraft(diag.strategie_therapeutique);
 return <section aria-labelledby="ce4-treatment-title" className="rounded-2xl border border-border-main bg-card p-5 text-text-main">
  <header className="mb-4">
   <h2 id="ce4-treatment-title" className="text-base font-bold">Traitement — note du praticien</h2>
   <p className="mt-1 text-sm text-text-muted">Brouillon manuel à confirmer. Aucune technique ou indication n’est sélectionnée automatiquement, et le contenu historique n’est pas une validation clinique.</p>
  </header>
  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
   <div className="rounded-xl border border-border-main p-3">
    <h3 className="text-xs font-bold text-text-muted">Note diagnostique issue de l’étape précédente</h3>
    <p className="mt-2 whitespace-pre-wrap break-words text-sm">{diag.synthese_diagnostique.trim()||'Non renseignée'}</p>
    <p className="mt-2 text-xs text-text-muted">Origine non vérifiée · ne vaut pas diagnostic validé.</p>
   </div>
   <div className="rounded-xl border border-border-main p-3">
    <label htmlFor="ce4-technique" className="block text-xs font-bold text-text-muted">Préférence technique — saisie manuelle</label>
    <select id="ce4-technique" value={etape3Data.preference_technique || ''} onChange={e=>setEtape3Data(prev=>({...prev,preference_technique:e.target.value as DonneesEtape3['preference_technique']}))} className="mt-2 min-h-11 w-full rounded-lg border border-border-main bg-card p-2 text-sm">
     <option value="">Non renseignée</option><option value="DAMON">Damon (Autoligaturant)</option><option value="CLASSIC">Multi-attaches classique</option><option value="ALIGNEURS">Aligneurs</option>
    </select>
    <p className="mt-2 text-xs text-text-muted">Stade CVM saisi au diagnostic : {etape3Data.cvm || 'Non renseigné'} (modifiable à l’étape Diagnostic).</p>
   </div>
   <div className="rounded-xl border border-border-main p-3 lg:col-span-2">
    <label htmlFor="ce4-treatment-note" className="block text-xs font-bold text-text-muted">Note thérapeutique libre — à valider</label>
    <div className="mt-2 flex flex-wrap items-center gap-2"><button type="button" disabled={Boolean(diag.strategie_therapeutique.trim())} onClick={()=>setDiag(prev=>({...prev,strategie_therapeutique:fillBlankPlanningNote('treatment',prev.strategie_therapeutique)}))} className="rounded-lg border border-border-main bg-card px-3 py-2 text-xs font-bold text-text-main disabled:opacity-50">Préparer la trame thérapeutique</button><span className="text-xs text-text-muted">Aucun traitement proposé automatiquement.</span></div>
    {draft && <>
     <p className="mt-3 text-xs text-text-muted">Rubriques de documentation libre. La note de discussion du consentement n’est ni une signature ni une preuve de consentement. En cas de titre répété, passage au texte libre sans perte.</p>
     <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
      {treatmentDraftSections.map(section=><label key={section} className="flex flex-col gap-1.5 rounded-lg border p-3 text-xs font-semibold" style={{borderColor:'var(--control-border)'}}>
       {section}<textarea aria-label={section} rows={3} value={draft[section]} onChange={e=>{const value=e.target.value;setDiag(prev=>({...prev,strategie_therapeutique:replaceTreatmentDraftField(prev.strategie_therapeutique,section,value)}))}} className="w-full resize-y rounded-md border bg-card p-2 text-sm font-normal outline-none focus-visible:outline-2 focus-visible:outline-offset-2" style={{borderColor:'var(--control-border)',outlineColor:'var(--control-focus)'}} placeholder="Saisie manuelle, si applicable."/>
      </label>)}
     </div>
    </>}
    <details open={!draft} className="mt-3 rounded-lg border border-border-main p-2"><summary className="cursor-pointer text-xs font-semibold">Note complète (texte libre)</summary>
     <textarea id="ce4-treatment-note" value={diag.strategie_therapeutique} onChange={e=>setDiag(prev=>({...prev,strategie_therapeutique:e.target.value}))} rows={5} className="mt-2 w-full resize-y rounded-lg border border-border-main bg-card p-3 text-sm leading-relaxed" placeholder="Saisir les notes du praticien, sans conclusion automatique."/>
    </details>
   </div>
  </div>
 </section>
}
