import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {MemoryRouter,Link,useLocation} from 'react-router-dom';
import {OfflineQueueViewer,OfflineQueueReviewProvider,OfflineQueueDocumentSlot} from '../../src/components/mobile/OfflineQueueViewer';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import '../odontogram-j6/theme.generated.css';
import './layout.css';
function Layout(){
 const location=useLocation(),[selected,setSelected]=useState([]);
 const doc=location.pathname==='/patients/1';
 return <OfflineQueueReviewProvider>
  <OfflineQueueViewer/>
  <main style={{maxWidth:960,margin:'auto',padding:12}}>
   <h1>LAB synthétique — disposition du statut réseau</h1>
   <nav><Link to="/patients/1?tab=admin">Document</Link> · <Link to="/agenda">Autre espace</Link> · <Link to="/login">Connexion</Link></nav>
   {doc&&<><OfflineQueueDocumentSlot/><PremiumOdontogramSVG multiSelectedTeeth={selected} onToothClick={n=>setSelected(a=>a.includes(n)?a.filter(x=>x!==n):[...a,n])}/></>}
  </main>
 </OfflineQueueReviewProvider>;
}
createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={['/patients/1?tab=admin']}><Layout/></MemoryRouter>);
