// Geometry checks copied exactly from the qualified J6 LAB at c461d1825c8ed38d29b3cec74f9df61bdb2d0727.
// Inputs are owner-authorized non-patient assets, pinned by bytes.
import {sha256} from '@noble/hashes/sha2.js';
import {bytesToHex} from '@noble/hashes/utils.js';
import adultRaw from '../../../labs/odontogram-j6/fixtures/anatomical/adult.json?raw';
import childRaw from '../../../labs/odontogram-j6/fixtures/anatomical/child.json?raw';
const rows={adult:[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]],child:[[55,54,53,52,51,61,62,63,64,65],[85,84,83,82,81,71,72,73,74,75]]};
const raw={adult:adultRaw,child:childRaw};
const expectedHash={adult:'a464ae4a5ef55ec06484ed87e032d454e519037291bae2db3a54d5bf7799d97c',child:'72533f031690600e0a6d1012bd47ec9c99c6cbb563860be88f1b5cd312cd38ef'};
const hashPattern=/^[a-f0-9]{64}$/;
const sha=s=>bytesToHex(sha256(new TextEncoder().encode(s)));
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

export function parseAnatomicalReference(kind,source){
 insist(kind==='adult'||kind==='child');
 insist(typeof source==='string'&&source.length<=500000&&sha(source)===expectedHash[kind]);
 const p=JSON.parse(source);
 insist(exactKeys(p,['schema','kind','svg','svgSha256','zones'])&&p.schema===1&&p.kind===kind&&typeof p.svg==='string'&&hashPattern.test(p.svgSha256)&&sha(p.svg)===p.svgSha256);
 const expected=rows[kind].flat();validateZones(p.zones,expected);
 return {...parseReference(p.svg,expected),zones:p.zones};
}
export function getAnatomicalReference(kind){return parseAnatomicalReference(kind,raw[kind]);}
