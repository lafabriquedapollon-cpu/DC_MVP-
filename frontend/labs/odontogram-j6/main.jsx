import React,{useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import './theme.generated.css';
import './component.css';
const themes=['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast'];
const faces=[['M','Mésiale'],['D','Distale'],['O','Occlusale / incisale'],['V','Vestibulaire'],['P','Palatine / linguale']];
const rows={adult:[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]],child:[[55,54,53,52,51,61,62,63,64,65],[85,84,83,82,81,71,72,73,74,75]]};
const hashPattern=/^[a-f0-9]{64}$/;
const sha=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),v=>v.toString(16).padStart(2,'0')).join('');
const exactKeys=(x,keys)=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.keys(x).sort().join('|')===keys.slice().sort().join('|');
const insist=(x)=>{if(!x)throw Error('REFERENCE_REFUSED')};
const coord=(p)=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)&&p[0]>=0&&p[0]<=1000&&p[1]>=0&&p[1]<=750;
const eq=(a,b)=>a[0]===b[0]&&a[1]===b[1];
const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
const between=(a,b,p)=>Math.abs(cross(a,b,p))<1e-8&&p[0]>=Math.min(a[0],b[0])-1e-8&&p[0]<=Math.max(a[0],b[0])+1e-8&&p[1]>=Math.min(a[1],b[1])-1e-8&&p[1]<=Math.max(a[1],b[1])+1e-8;
const intersects=(a,b,c,d)=>between(a,b,c)||between(a,b,d)||between(c,d,a)||between(c,d,b)||(cross(a,b,c)*cross(a,b,d)<0&&cross(c,d,a)*cross(c,d,b)<0);
const inside=(points,p)=>{let yes=false;for(let i=0,j=points.length-1;i<points.length;j=i++){
 const a=points[j],b=points[i];if(between(a,b,p))return false;
 if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])yes=!yes;
 }return yes;};
const edges=pts=>pts.map((a,i)=>[a,pts[(i+1)%pts.length]]);
function validateZones(zones,expected){
 insist(Array.isArray(zones)&&zones.length===expected.length);
 zones.forEach((z,i)=>{insist(exactKeys(z,['fdi','points','center'])&&z.fdi===expected[i]&&Array.isArray(z.points)&&z.points.length>=3&&z.points.length<=500&&z.points.every(coord)&&coord(z.center)&&inside(z.points,z.center));
 const e=edges(z.points); insist(e.every(([a,b])=>!eq(a,b)));
 for(let a=0;a<e.length;a++)for(let b=a+2;b<e.length;b++){if(a===0&&b===e.length-1)continue;insist(!intersects(...e[a],...e[b]));}
 });
 for(let a=0;a<zones.length;a++)for(let b=a+1;b<zones.length;b++){
  const x=zones[a].points,y=zones[b].points;
  insist(!inside(x,y[0])&&!inside(y,x[0]));
  for(const e of edges(x))for(const f of edges(y))insist(!intersects(...e,...f));
 }
}
function parseReference(svg,expected){
 insist(typeof svg==='string'&&svg.length<=150000&&!/<!DOCTYPE|<!ENTITY/i.test(svg));
 const doc=new DOMParser().parseFromString(svg,'image/svg+xml'),root=doc.documentElement;
 insist(root.localName==='svg'&&root.namespaceURI==='http://www.w3.org/2000/svg'&&root.getAttribute('viewBox')==='0 0 1000 750'&&Array.from(root.attributes).every(a=>['xmlns','viewBox'].includes(a.name)));
 const children=Array.from(root.children);insist(children.length===expected.length+2);
 const paths=children.slice(0,2).map(e=>{insist(e.localName==='path'&&e.namespaceURI===root.namespaceURI&&!e.children.length&&Array.from(e.attributes).every(a=>['d','fill','fill-rule'].includes(a.name))&&e.getAttribute('fill-rule')==='evenodd');const d=e.getAttribute('d');insist(d&&/^[MLZ0-9.\-\s]+$/.test(d));return d});
 const labels=children.slice(2).map((e,i)=>{insist(e.localName==='text'&&e.namespaceURI===root.namespaceURI&&!e.children.length&&e.textContent===String(expected[i])&&Array.from(e.attributes).every(a=>['x','y','font-family','font-size','font-weight','fill','text-anchor'].includes(a.name)));const p=[Number(e.getAttribute('x')),Number(e.getAttribute('y'))];insist(coord(p));return {fdi:expected[i],x:p[0],y:p[1]}});
 return {paths,labels};
}
async function read(name,signal,maxBytes){
 const url=new URL(name,location.href);insist(url.origin===location.origin);
 const r=await fetch(url,{signal,redirect:'error',cache:'no-store',credentials:'omit'});insist(r.ok&&r.headers.get('content-type')?.startsWith('application/json'));
 const bytes=await r.arrayBuffer();insist(bytes.byteLength>0&&bytes.byteLength<=maxBytes);return bytes;
}
async function load(kind,signal){
 const manifest=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(await read('manifest.json',signal,2048)));
 insist(exactKeys(manifest,['schema','hashes'])&&manifest.schema===1&&exactKeys(manifest.hashes,['adult','child'])&&Object.values(manifest.hashes).every(v=>typeof v==='string'&&hashPattern.test(v)));
 const bytes=await read(kind+'.json',signal,500000);insist(await sha(bytes)===manifest.hashes[kind]);
 const p=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));insist(exactKeys(p,['schema','kind','svg','svgSha256','zones'])&&p.schema===1&&p.kind===kind&&typeof p.svg==='string'&&hashPattern.test(p.svgSha256)&&await sha(new TextEncoder().encode(p.svg))===p.svgSha256);
 const expected=rows[kind].flat();validateZones(p.zones,expected);return {...parseReference(p.svg,expected),zones:p.zones};
}
function App(){
 const [kind,setKind]=useState('adult'),[theme,setTheme]=useState('default'),[model,setModel]=useState({kind:null,state:'loading'}),[mode,setMode]=useState('single'),[role,setRole]=useState('pillar'),[selection,setSelection]=useState({}),[active,setActive]=useState(null),[face,setFace]=useState(null);
 const clear=()=>{setSelection({});setActive(null);setFace(null)};
 useEffect(()=>{document.documentElement.dataset.theme=theme},[theme]);
 useEffect(()=>{const abort=new AbortController();setModel({kind,state:'loading'});load(kind,abort.signal).then(data=>{if(!abort.signal.aborted)setModel({kind,state:'ready',data})}).catch(()=>{if(!abort.signal.aborted){clear();setModel({kind,state:'error'})}});return()=>abort.abort()},[kind]);
 const ready=model.kind===kind&&model.state==='ready';
 function changeKind(k){if(k!==kind){clear();setKind(k)}}
 function select(fdi){if(!ready)return;setFace(null);if(mode==='single'){setSelection({[fdi]:'single'});setActive(fdi);return}
 const next={...selection};if(next[fdi]===role){delete next[fdi];setActive(null)}else{next[fdi]=role;setActive(fdi)}setSelection(next)}
 const links=ready&&mode==='bridge'?rows[kind].flatMap(row=>row.slice(1).map((id,i)=>[row[i],id])).filter(([a,b])=>selection[a]&&selection[b]):[];
 const getZone=id=>model.data?.zones.find(z=>z.fdi===id);
 return <main data-lab="odontogram" data-react={React.version}>
 <h1>Odontogramme · LAB isolé</h1><p className="notice">Sélection de démonstration uniquement. Aucun patient, aucun enregistrement clinique.</p>
 <div className="toolbar"><div aria-label="Dentition"><button aria-pressed={kind==='adult'} onClick={()=>changeKind('adult')}>Adulte · 32 dents</button><button aria-pressed={kind==='child'} onClick={()=>changeKind('child')}>Enfant · 20 dents</button></div><label>Thème <select value={theme} onChange={e=>setTheme(e.target.value)}>{themes.map(t=><option key={t} value={t}>{t}</option>)}</select></label></div>
 <section className="panel"><div className="toolbar"><div><button disabled={!ready} aria-pressed={mode==='single'} onClick={()=>{clear();setMode('single')}}>Dent individuelle</button><button disabled={!ready} aria-pressed={mode==='bridge'} onClick={()=>{clear();setMode('bridge')}}>Sélection bridge</button></div><button disabled={!ready} onClick={clear}>Effacer</button></div>
 {mode==='bridge'&&<div className="toolbar"><button disabled={!ready} aria-pressed={role==='pillar'} onClick={()=>setRole('pillar')}>Pilier</button><button disabled={!ready} aria-pressed={role==='pontic'} onClick={()=>setRole('pontic')}>Intermédiaire</button><span>Choisir le rôle puis les dents. Aucun rôle automatique.</span></div>}
 {!ready?<p role="status">{model.state==='error'&&model.kind===kind?'Référence indisponible ou invalide. Sélection bloquée.':'Vérification de la référence…'}</p>:<svg className="chart" viewBox="0 0 1000 750" aria-label="Schéma dentaire LAB">
 {model.data.paths.map((d,i)=><path key={i} d={d} fillRule="evenodd" className={i===0?'anatomy-fill':'anatomy-line'} pointerEvents="none"/>)}
 {model.data.labels.map(t=><text key={t.fdi} x={t.x} y={t.y} className="fdi" textAnchor="middle" pointerEvents="none">{t.fdi}</text>)}
 {links.map(([a,b])=><line key={a+'-'+b} data-link={a+'-'+b} x1={getZone(a).center[0]} y1={getZone(a).center[1]} x2={getZone(b).center[0]} y2={getZone(b).center[1]} className="link" pointerEvents="none"/>)}
 {model.data.zones.map(z=><polygon key={z.fdi} data-fdi={z.fdi} data-selection={selection[z.fdi]||'none'} role="button" tabIndex={0} aria-label={'Dent '+z.fdi} aria-pressed={!!selection[z.fdi]} className="zone" points={z.points.map(p=>p.join(',')).join(' ')} onClick={()=>select(z.fdi)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(z.fdi)}}}/>)}
 </svg>}
 <div aria-live="polite" data-summary="true">{ready&&Object.keys(selection).length?Object.entries(selection).map(([id,r])=><span className="chip" key={id}>{id}{r==='pillar'?' · Pilier':r==='pontic'?' · Intermédiaire':''}</span>):'Aucune dent sélectionnée'}</div>
 <div className="faces" aria-label="Faces explicites">{faces.map(([code,label])=><button key={code} disabled={!ready||mode!=='single'||active===null} aria-pressed={face===code} onClick={()=>{if(ready&&active!==null&&mode==='single')setFace(code)}}>{code} · {label}</button>)}</div>
 <p role="status" data-result="true">{ready&&mode==='single'&&active!==null?'Dent '+active+(face?' · Face '+face:' · Choisir une face'):'Aucune sélection de face'}</p>
 </section></main>
}
if(!['127.0.0.1','localhost'].includes(location.hostname)||!isSecureContext)throw Error('LOOPBACK_ONLY');
createRoot(document.getElementById('root')).render(<App/>);
