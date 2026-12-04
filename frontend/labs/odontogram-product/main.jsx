import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import {parseAnatomicalReference} from '../../src/components/odontogram/anatomicalReference.mjs';
import adultRaw from '../odontogram-j6/fixtures/anatomical/adult.json?raw';
import '../odontogram-j6/theme.generated.css';
window.checkTamper=()=>{try{parseAnatomicalReference('adult',adultRaw+' ');return false}catch{return true}};
function App(){
 const [type,setType]=useState('ADULT'),[selected,setSelected]=useState([]),[readonly,setReadonly]=useState(false),[numbers,setNumbers]=useState(true),[calls,setCalls]=useState(0);
 return <main data-react={React.version} style={{maxWidth:960,margin:'auto',padding:12,color:'var(--text-main)',background:'var(--bg-medical-pearl)'}}>
 <h1>Qualification du composant produit — données synthétiques</h1>
 <button onClick={()=>{setType(type==='ADULT'?'PEDIATRIC':'ADULT');setSelected([])}}>Dentition</button>
 <button onClick={()=>setReadonly(!readonly)}>Lecture seule</button>
 <button onClick={()=>setNumbers(!numbers)}>Numéros</button>
 <output data-testid="calls">{calls}</output>
 <PremiumOdontogramSVG type={type} multiSelectedTeeth={selected} readOnly={readonly} showNumbers={numbers}
 onToothClick={n=>{setCalls(c=>c+1);setSelected(a=>a.includes(n)?a.filter(x=>x!==n):[...a,n])}}/>
 </main>
}
createRoot(document.getElementById('root')).render(<App/>);
