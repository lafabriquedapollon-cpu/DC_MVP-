import {useEffect,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {PremiumOdontogramSVG,type BridgePreviewRole} from './PremiumOdontogramSVG';
import './bridgeEditorCandidate.css';

export type BridgeMember={fdi:number;role:BridgePreviewRole};
export type BridgeGroup={group_id:string;members:BridgeMember[]};
export type BridgeSnapshot={schema_version:1;dentition_type:'ADULT';groups:BridgeGroup[]};
export type BridgeUpdate=BridgeSnapshot&{expected_revision:number};
export type BridgeRecord={revision:number;snapshot:BridgeSnapshot;updated_by:number|null};
export type BridgeTransport=(patientId:number,body?:BridgeUpdate,signal?:AbortSignal)=>Promise<BridgeRecord|null>;
export type BridgeEditorProps={
 patientId:number;
 transport:BridgeTransport;
 disabled?:boolean;
 onBoundaryChange?:(dirty:boolean,saving:boolean)=>void;
 renderPatientSelector?:(blocked:boolean)=>ReactNode;
};
// Candidate only. No default transport or product activation; parent must key by patient/session.
const arches=[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]];
const teeth=arches.flat();
const blank=():string[]=>['','',''];
const snapshot=(groups:BridgeGroup[]):BridgeSnapshot=>({schema_version:1,dentition_type:'ADULT',groups});
const roles=(g:BridgeGroup|undefined)=>Object.fromEntries((g?.members??[]).map(m=>[m.fdi,m.role]));
const signature=(groups:BridgeGroup[])=>JSON.stringify([...groups].sort((a,b)=>a.group_id.localeCompare(b.group_id)));
function validMembers(input:string[],groups:BridgeGroup[]):BridgeMember[]|null{
 const values=input.map(Number);
 if(input.some(x=>!x)||new Set(values).size!==3||groups.some(g=>g.members.some(m=>values.includes(m.fdi))))return null;
 const arch=arches.find(a=>values.every(v=>a.includes(v)));
 if(!arch)return null;
 const sorted=values.map<BridgeMember>((fdi,i)=>({fdi,role:i===1?'pontic':'pillar'})).sort((a,b)=>arch.indexOf(a.fdi)-arch.indexOf(b.fdi));
 const pos=sorted.map(m=>arch.indexOf(m.fdi));
 return pos[1]===pos[0]+1&&pos[2]===pos[1]+1&&sorted[1].role==='pontic'?sorted:null;
}
export function BridgeEditorCandidate({patientId,transport,disabled=false,onBoundaryChange,renderPatientSelector}:BridgeEditorProps){
 const patient=patientId;
 const embedded=!renderPatientSelector;
 const [previewOpen,setPreviewOpen]=useState(false);
 const previewVisible=!embedded||previewOpen;
 const [saved,setSaved]=useState<BridgeRecord|null>(null),[groups,setGroups]=useState<BridgeGroup[]>([]),[edit,setEdit]=useState<string[]>(blank),[active,setActive]=useState<string|null>(null);
 const [busy,setBusy]=useState(true),[locked,setLocked]=useState(false),[message,setMessage]=useState('Chargement…'),[reload,setReload]=useState(0),[needsReload,setNeedsReload]=useState(false);
 const sessionEnded=useRef(false),writeController=useRef<AbortController|null>(null),readController=useRef<AbortController|null>(null);
 const changed=signature(groups)!==signature(saved?.snapshot.groups??[]);
 const pending=edit.some(Boolean),dirty=changed||pending;
 const valid=validMembers(edit,groups);
 const blocked=busy||disabled||locked;
 useLayoutEffect(()=>{onBoundaryChange?.(dirty||needsReload,writeController.current!==null&&busy);return()=>onBoundaryChange?.(false,false)},[dirty,needsReload,busy,onBoundaryChange]);
 function failure(e:unknown){
  const status=(e as {status?:number}|null)?.status;
  if(status!==undefined&&[401,403,423,404].includes(status)){setNeedsReload(false);setLocked(true);setGroups([]);setSaved(null);setEdit(blank());setActive(null);setPreviewOpen(false);setMessage('Accès indisponible — données masquées.')}
  else {setNeedsReload(true);setMessage(status===409?'Conflit de révision — brouillon conservé. Rechargez explicitement.':'Enregistrement ou lecture non confirmé. Rechargez avant de réessayer.');}
 }
 useEffect(()=>{
  if(sessionEnded.current)return;
  const controller=new AbortController();readController.current=controller;setBusy(true);setLocked(false);setNeedsReload(false);setSaved(null);setGroups([]);setEdit(blank());setActive(null);setMessage('Chargement…');
  transport(patient,undefined,controller.signal).then(value=>{if(controller.signal.aborted||sessionEnded.current)return;setSaved(value);setGroups(value?.snapshot.groups??[]);setActive(value?.snapshot.groups?.[0]?.group_id??null);setMessage('Dossier chargé');setBusy(false)}).catch(e=>{if(controller.signal.aborted)return;failure(e);setLocked(true);setBusy(false)});
  return ()=>{controller.abort();if(readController.current===controller)readController.current=null;};
 },[patient,reload,transport]);
 useLayoutEffect(()=>{
  const end=()=>{sessionEnded.current=true;readController.current?.abort();writeController.current?.abort();setGroups([]);setSaved(null);setEdit(blank());setActive(null);setPreviewOpen(false);setNeedsReload(false);setBusy(false);setLocked(true);setMessage('Accès indisponible — données masquées.');};
  window.addEventListener('digitalcrown:desktop-session-exit',end);
  return()=>{window.removeEventListener('digitalcrown:desktop-session-exit',end);readController.current?.abort();writeController.current?.abort();};
 },[]);
 useEffect(()=>{const guard=(e:BeforeUnloadEvent)=>{if(dirty||busy){e.preventDefault();e.returnValue='';}};window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard)},[dirty,busy]);
 function discard(){setGroups(saved?.snapshot.groups??[]);setEdit(blank());setActive(saved?.snapshot.groups?.[0]?.group_id??null);setMessage('Brouillon abandonné');}
 function add(){if(!valid||blocked||sessionEnded.current)return;const group={group_id:crypto.randomUUID(),members:valid};setGroups([...groups,group]);setActive(group.group_id);setEdit(blank());setMessage('Brouillon non enregistré');}
 async function save(){
  if(!changed||pending||blocked||needsReload||sessionEnded.current||writeController.current)return;
  const controller=new AbortController();writeController.current=controller;setBusy(true);setMessage('Enregistrement…');
  try{const value=await transport(patient,{...snapshot(groups),expected_revision:saved?.revision??0},controller.signal);if(controller.signal.aborted||sessionEnded.current)return;if(!value)throw Error('missing acknowledgment');setSaved(value);setGroups(value.snapshot.groups);setMessage('Enregistré — révision '+value.revision);}
  catch(e){if(!controller.signal.aborted&&!sessionEnded.current)failure(e)}finally{if(writeController.current===controller){writeController.current=null;if(!sessionEnded.current)setBusy(false)}}
 }
 const displayed=groups.find(g=>g.group_id===active);
 const anatomyRef=useRef<HTMLDivElement>(null);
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
 },[active,patient,locked,displayed,previewVisible]);
 return <section className={"bridge-editor"+(renderPatientSelector?"":" bridge-editor--embedded")} aria-label="Bridges dentaires"><header><h2 className="bridge-title">Bridges dentaires</h2><p>Groupes adultes de trois éléments. Rôles explicitement renseignés ; aucune indication de traitement automatique.</p></header>
 <section className="panel context">{renderPatientSelector?.(busy||dirty||needsReload)}
 <div className="meta"><span>Révision {saved?.revision??0}</span><span>{dirty?'Brouillon non enregistré':'Aucune modification en attente'}</span></div></section>
 <p role="status" data-status>{message}</p>
 {locked?<section className="panel"><button onClick={()=>{if(!sessionEnded.current)setReload(n=>n+1)}} disabled={busy||disabled||sessionEnded.current}>Recharger</button></section>:<>
 <section className="panel anatomy"><h2>Aperçu anatomique du groupe sélectionné</h2><p className="active-roles" aria-live="polite">{displayed?displayed.members.map(m=>m.fdi+' · '+(m.role==='pillar'?'Pilier':'Intermédiaire')).join(' / '):'Aucun groupe sélectionné'}</p>{embedded&&<button type="button" aria-expanded={previewOpen} aria-controls="bridge-anatomy-preview" onClick={()=>setPreviewOpen(v=>!v)}>{previewOpen?'Masquer l’aperçu anatomique':'Afficher l’aperçu anatomique'}</button>}
 <div id={embedded?'bridge-anatomy-preview':undefined} hidden={!previewVisible}>{previewVisible&&<><div ref={anatomyRef} className="anatomy-scroll" role="region" aria-label="Odontogramme défilable horizontalement" tabIndex={0}><PremiumOdontogramSVG type="ADULT" bridgePreviewRoles={roles(displayed)} readOnly/></div><p className="muted mobile-hint">Faites défiler horizontalement pour lire les numéros FDI.</p></>}</div><p className="muted">Un seul groupe à la fois ; les autres groupes restent distincts dans la liste.</p></section>
 <section className="panel group-panel"><h2>Groupes du dossier ({groups.length})</h2>{groups.length===0?<p className="muted">Aucun bridge renseigné.</p>:<div className="groups">{groups.map((g,i)=><div className="group" key={g.group_id}><button type="button" aria-pressed={active===g.group_id} onClick={()=>setActive(g.group_id)} disabled={busy||disabled}>Groupe {i+1} · {g.members.map(m=>m.fdi).join(' – ')}</button><span className="group-roles">{g.members.map(m=><span key={m.fdi} className="role-chip">{m.fdi} {m.role==='pillar'?'pilier':'intermédiaire'}</span>)}</span><button disabled={busy||disabled} aria-label={'Retirer groupe '+(i+1)} onClick={()=>{setGroups(groups.filter(x=>x.group_id!==g.group_id));if(active===g.group_id)setActive(null);setMessage('Retrait en brouillon');}}>Retirer</button></div>)}</div>}</section>
 <section className="panel editor-panel"><h2>Ajouter un groupe</h2><div className="fields">{['Pilier 1','Intermédiaire','Pilier 2'].map((label,i)=><label key={label}>{label}<select aria-label={label} value={edit[i]} disabled={busy||disabled} onChange={e=>setEdit(edit.map((x,j)=>i===j?e.target.value:x))}><option value="">Choisir une dent</option>{teeth.map(n=><option key={n} value={n}>{n}</option>)}</select></label>)}</div><p className="muted">{pending&&!valid?'Trois dents adultes contiguës, un intermédiaire central, sans chevauchement.':'Sélection explicite des trois rôles.'}</p><button disabled={blocked||!valid} onClick={add}>Ajouter au brouillon</button></section>
 <section className="panel actions"><button disabled={blocked||!changed||pending||needsReload} className="primary" onClick={save}>Enregistrer les bridges</button><button disabled={busy||disabled||!dirty} onClick={discard}>Abandonner le brouillon</button><button disabled={busy||disabled} onClick={()=>{if(!dirty||window.confirm('Abandonner le brouillon et recharger ?'))setReload(n=>n+1)}}>Recharger le dossier</button></section>
 </>}
 </section>
}
