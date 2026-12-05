import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PremiumOdontogramSVG} from '../../src/components/odontogram/PremiumOdontogramSVG';
import '../odontogram-j6/theme.generated.css';
import './style.css';
// Synthetic browser bootstrap only. Never register this page in the product.
const lab=window.__DC_BRIDGE_LAB__;
const arches=[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]];
const teeth=arches.flat();
const blank=()=>['','',''];
const snapshot=groups=>({schema_version:1,dentition_type:'ADULT',groups});
const roles=g=>Object.fromEntries((g?.members??[]).map(m=>[m.fdi,m.role]));
const signature=groups=>JSON.stringify([...groups].sort((a,b)=>a.group_id.localeCompare(b.group_id)));
function validMembers(input,groups){
 const values=input.map(Number);
 if(input.some(x=>!x)||new Set(values).size!==3||groups.some(g=>g.members.some(m=>values.includes(m.fdi))))return null;
 const arch=arches.find(a=>values.every(v=>a.includes(v)));
 if(!arch)return null;
 const sorted=values.map((fdi,i)=>({fdi,role:i===1?'pontic':'pillar'})).sort((a,b)=>arch.indexOf(a.fdi)-arch.indexOf(b.fdi));
 const pos=sorted.map(m=>arch.indexOf(m.fdi));
 return pos[1]===pos[0]+1&&pos[2]===pos[1]+1&&sorted[1].role==='pontic'?sorted:null;
}
async function api(id,body,signal){
 const response=await fetch('/api/patients/bridge-lab/'+id,{method:body?'PUT':'GET',headers:{Authorization:'Bearer '+lab.token,...(body?{'Content-Type':'application/json'}:{})},credentials:'same-origin',cache:'no-store',signal,...(body?{body:JSON.stringify(body)}:{})});
 if(!response.ok)throw Object.assign(new Error('HTTP '+response.status),{status:response.status});
 return response.json();
}
function App(){
 const [patient,setPatient]=useState(lab.patients[0]),[saved,setSaved]=useState(null),[groups,setGroups]=useState([]),[edit,setEdit]=useState(blank),[active,setActive]=useState(null);
 const [busy,setBusy]=useState(true),[locked,setLocked]=useState(false),[message,setMessage]=useState('Chargement…'),[reload,setReload]=useState(0),[needsReload,setNeedsReload]=useState(false);
 const changed=signature(groups)!==signature(saved?.snapshot.groups??[]);
 const pending=edit.some(Boolean),dirty=changed||pending;
 const valid=validMembers(edit,groups);
 function failure(e){
  if([401,403,423,404].includes(e.status)){setLocked(true);setGroups([]);setSaved(null);setEdit(blank());setActive(null);setMessage('Accès indisponible — données masquées.')}
  else {setNeedsReload(true);setMessage(e.status===409?'Conflit de révision — brouillon conservé. Rechargez explicitement.':'Enregistrement ou lecture non confirmé. Rechargez avant de réessayer.');}
 }
 useEffect(()=>{
  const controller=new AbortController();setBusy(true);setLocked(false);setNeedsReload(false);setSaved(null);setGroups([]);setEdit(blank());setActive(null);setMessage('Chargement…');
  api(patient,undefined,controller.signal).then(value=>{if(controller.signal.aborted)return;setSaved(value);setGroups(value?.snapshot.groups??[]);setActive(value?.snapshot.groups?.[0]?.group_id??null);setMessage('Dossier chargé');setBusy(false)}).catch(e=>{if(controller.signal.aborted)return;failure(e);setLocked(true);setBusy(false)});
  return ()=>controller.abort();
 },[patient,reload]);
 useEffect(()=>{const guard=e=>{if(dirty||busy){e.preventDefault();e.returnValue='';}};window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard)},[dirty,busy]);
 function discard(){setGroups(saved?.snapshot.groups??[]);setEdit(blank());setActive(saved?.snapshot.groups?.[0]?.group_id??null);setMessage('Brouillon abandonné');}
 function add(){if(!valid||busy||locked)return;const group={group_id:crypto.randomUUID(),members:valid};setGroups([...groups,group]);setActive(group.group_id);setEdit(blank());setMessage('Brouillon non enregistré');}
 async function save(){
  if(!changed||pending||busy||locked||needsReload)return;setBusy(true);setMessage('Enregistrement…');
  try{const value=await api(patient,{...snapshot(groups),expected_revision:saved?.revision??0});setSaved(value);setGroups(value.snapshot.groups);setMessage('Enregistré — révision '+value.revision);}
  catch(e){failure(e)}finally{setBusy(false)}
 }
 function changePatient(id){setBusy(true);setSaved(null);setGroups([]);setEdit(blank());setActive(null);setMessage('Chargement…');setPatient(id);}
 const displayed=groups.find(g=>g.group_id===active);
 const anatomyRef=useRef(null);
 useLayoutEffect(()=>{
  const el=anatomyRef.current;
  if(!el)return;
  const center=()=>{
   const nodes=[...el.querySelectorAll('[data-bridge-role]')];
   if(!nodes.length){el.scrollLeft=0;return;}
   const box=el.getBoundingClientRect(),rects=nodes.map(n=>n.getBoundingClientRect());
   const left=Math.min(...rects.map(r=>r.left)),right=Math.max(...rects.map(r=>r.right));
   el.scrollLeft=Math.max(0,el.scrollLeft+(left+right)/2-box.left-el.clientWidth/2);
  };
  center();
  const observer=new ResizeObserver(center);observer.observe(el);
  return ()=>observer.disconnect();
 },[active,patient,locked,displayed]);
 return <main className="bridge-editor"><header><div className="eyebrow">LAB · DONNÉES SYNTHÉTIQUES</div><h1>Bridges dentaires</h1><p>Groupes adultes de trois éléments. Rôles explicitement renseignés ; aucune indication de traitement automatique.</p></header>
 <section className="panel context"><label>Dossier synthétique <select aria-label="Dossier synthétique" value={patient} disabled={busy||dirty} onChange={e=>changePatient(Number(e.target.value))}>{lab.patients.map((p,i)=><option key={p} value={p}>Dossier {i+1}</option>)}</select></label>
 <div className="meta"><span>Révision {saved?.revision??0}</span><span>{dirty?'Brouillon non enregistré':'Aucune modification en attente'}</span></div></section>
 <p role="status" data-status>{message}</p>
 {locked?<section className="panel"><button onClick={()=>setReload(n=>n+1)} disabled={busy}>Recharger</button></section>:<>
 <section className="panel anatomy"><h2>Aperçu anatomique du groupe sélectionné</h2><p className="active-roles" aria-live="polite">{displayed?displayed.members.map(m=>m.fdi+' · '+(m.role==='pillar'?'Pilier':'Intermédiaire')).join(' / '):'Aucun groupe sélectionné'}</p><div ref={anatomyRef} className="anatomy-scroll" role="region" aria-label="Odontogramme défilable horizontalement" tabIndex={0}><PremiumOdontogramSVG type="ADULT" bridgePreviewRoles={roles(displayed)} readOnly/></div><p className="muted mobile-hint">Faites défiler horizontalement pour lire les numéros FDI.</p><p className="muted">Un seul groupe à la fois ; les autres groupes restent distincts dans la liste.</p></section>
 <section className="panel group-panel"><h2>Groupes du dossier ({groups.length})</h2>{groups.length===0?<p className="muted">Aucun bridge renseigné.</p>:<div className="groups">{groups.map((g,i)=><div className="group" key={g.group_id}><button type="button" aria-pressed={active===g.group_id} onClick={()=>setActive(g.group_id)} disabled={busy}>Groupe {i+1} · {g.members.map(m=>m.fdi).join(' – ')}</button><span className="group-roles">{g.members.map(m=><span key={m.fdi} className="role-chip">{m.fdi} {m.role==='pillar'?'pilier':'intermédiaire'}</span>)}</span><button disabled={busy} aria-label={'Retirer groupe '+(i+1)} onClick={()=>{setGroups(groups.filter(x=>x.group_id!==g.group_id));if(active===g.group_id)setActive(null);setMessage('Retrait en brouillon');}}>Retirer</button></div>)}</div>}</section>
 <section className="panel editor-panel"><h2>Ajouter un groupe</h2><div className="fields">{['Pilier 1','Intermédiaire','Pilier 2'].map((label,i)=><label key={label}>{label}<select aria-label={label} value={edit[i]} disabled={busy} onChange={e=>setEdit(edit.map((x,j)=>i===j?e.target.value:x))}><option value="">Choisir une dent</option>{teeth.map(n=><option key={n} value={n}>{n}</option>)}</select></label>)}</div><p className="muted">{pending&&!valid?'Trois dents adultes contiguës, un intermédiaire central, sans chevauchement.':'Sélection explicite des trois rôles.'}</p><button disabled={busy||!valid} onClick={add}>Ajouter au brouillon</button></section>
 <section className="panel actions"><button disabled={busy||!changed||pending||needsReload} className="primary" onClick={save}>Enregistrer les bridges</button><button disabled={busy||!dirty} onClick={discard}>Abandonner le brouillon</button><button disabled={busy} onClick={()=>{if(!dirty||window.confirm('Abandonner le brouillon et recharger ?'))setReload(n=>n+1)}}>Recharger le dossier</button></section>
 </>}
 </main>
}
function Before(){return <main><header><div className="eyebrow">LAB · RÉFÉRENCE B1</div><h1>Aperçu bridge</h1></header><PremiumOdontogramSVG type="ADULT" bridgePreviewRoles={{14:'pillar',15:'pontic',16:'pillar'}} readOnly/></main>}
if(!lab||!Array.isArray(lab.patients)||!lab.token)throw Error('synthetic bootstrap required');
createRoot(document.getElementById('root')).render(new URLSearchParams(location.search).has('before')?<Before/>:<App/>);
