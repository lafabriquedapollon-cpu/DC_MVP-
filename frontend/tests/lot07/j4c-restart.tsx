import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import '../../src/index.css';
import {R5MultiViewPreferencesPanel} from '../../src/features/multiview/R5MultiViewPreferencesPanel';
import {PRESETS,authorizeLayout} from '../../src/features/multiview/studioLayouts';
import type {R5VerifiedScope} from '../../src/features/multiview/R5PreferencesPolicy';
import {applyRuntimeTheme} from '../../src/services/runtimeTheme';
const scope=(window as unknown as {__R14_SCOPE:R5VerifiedScope}).__R14_SCOPE;
if(!scope)throw Error('Missing synthetic fixture');
const layouts=PRESETS.filter(l=>['consultation','agenda-cabinet'].includes(l.id));
applyRuntimeTheme({selected_theme:'elite'});
function Lab(){
 const [ratio,setRatio]=useState(50);
 const [applied,setApplied]=useState('none');
 return <main className="p-4 bg-medical-pearl text-text-main min-h-screen">
 <h1>R14 — environnement synthétique</h1>
 <label>Ratio de test<input aria-label="Ratio de test" type="number" min={37} max={63} value={ratio} onChange={e=>setRatio(Number(e.target.value))}/></label>
 <output data-testid="lab-applied">{applied}</output>
 <R5MultiViewPreferencesPanel context={scope} layouts={layouts} ratio={ratio} onApply={(l,r)=>{if(authorizeLayout(l,scope,r).ok){setApplied(l.id+':'+r);setRatio(r)}}}/>
 </main>
}
createRoot(document.getElementById('root')!).render(<Lab/>);
