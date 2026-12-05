import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import {parseAnatomicalReference} from '../../src/components/odontogram/anatomicalReference.mjs';
import adultRaw from '../odontogram-j6/fixtures/anatomical/adult.json?raw';
import '../odontogram-j6/theme.generated.css';
window.checkTamper=()=>{try{parseAnatomicalReference('adult',adultRaw+' ');return false}catch{return true}};
function App(){
 const [type,setType]=useState('ADULT'),[selected,setSelected]=useState([]),[readonly,setReadonly]=useState(false),[numbers,setNumbers]=useState(true),[calls,setCalls]=useState(0);
 const [bridge,setBridge]=useState(false),[role,setRole]=useState('pillar'),[roles,setRoles]=useState({});
 const clear=()=>{setSelected([]);setRoles({})};
 return <main data-react={React.version} style={{maxWidth:960,margin:'auto',padding:12,color:'var(--text-main)',background:'var(--bg-medical-pearl)'}}>
 <h1>Qualification du composant produit — données synthétiques</h1>
 <button onClick={()=>{setType(type==='ADULT'?'PEDIATRIC':'ADULT');clear()}}>Dentition</button>
 <button onClick={()=>setReadonly(!readonly)}>Lecture seule</button>
 <button onClick={()=>setNumbers(!numbers)}>Numéros</button>
 <button onClick={()=>{clear();setBridge(!bridge)}}>Aperçu bridge</button>
 {bridge&&<><button onClick={()=>setRole('pillar')} aria-pressed={role==='pillar'}>Pilier</button><button onClick={()=>setRole('pontic')} aria-pressed={role==='pontic'}>Intermédiaire</button><button onClick={clear}>Effacer aperçu</button><button onClick={()=>setRoles({999:'pillar'})}>Fixture invalide</button></>}
 <output data-testid="calls">{calls}</output>
 <PremiumOdontogramSVG type={type} multiSelectedTeeth={selected} bridgePreviewRoles={bridge?roles:undefined} readOnly={readonly} showNumbers={numbers}
 onToothClick={n=>{setCalls(c=>c+1);if(bridge){setRoles(a=>{const next={...a};if(next[n]===role)delete next[n];else next[n]=role;return next})}else setSelected(a=>a.includes(n)?a.filter(x=>x!==n):[...a,n])}}/>
 </main>
}
createRoot(document.getElementById('root')).render(<App/>);
