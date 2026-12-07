/** Synthetic isolated geometry; caller flags do not attest clinical provenance. */
export const DEFAULT_PLANE='LOWER_BORDER_TANGENT_ME_V2' as const;
export const ALTERNATE_PLANE='DC_GO_ME_V1' as const;
type Plane=typeof DEFAULT_PLANE|typeof ALTERNATE_PLANE;
type Point=readonly [number,number];
type Triplet=Readonly<{plane:Plane;FMA:number;IMPA:number;FMIA:number}>;
const EPS=1e-12;
function record(x:unknown):Record<string,unknown>|null{return x!==null&&typeof x==='object'&&!Array.isArray(x)?x as Record<string,unknown>:null;}
function point(p:unknown):Point|null{if(!Array.isArray(p)||p.length!==2)return null;const [x,y]=p;return typeof x==='number'&&typeof y==='number'&&Number.isFinite(x)&&Number.isFinite(y)?[x,y]:null;}
function unit(p:Point,q:Point):Point|null{const x=q[0]-p[0],y=q[1]-p[1],h=Math.hypot(x,y);return Number.isFinite(h)&&h>0?[x/h,y/h]:null;}
const cross=(u:Point,v:Point)=>u[0]*v[1]-u[1]*v[0];
const dot=(u:Point,v:Point)=>u[0]*v[0]+u[1]*v[1];
const angle=(u:Point,v:Point)=>Math.atan2(Math.abs(cross(u,v)),dot(u,v))*180/Math.PI;
export function computeTweedTripletV2(input:unknown):Triplet|null{
 const d=record(input);
 if(!d||!Object.keys(d).every(k=>['orientation','source_confirmed','plane','tangent_confirmed','landmarks'].includes(k))||d.orientation!=='ANTERIOR_RIGHT_Y_DOWN'||d.source_confirmed!==true)return null;
 const plane=Object.prototype.hasOwnProperty.call(d,'plane')?d.plane:DEFAULT_PLANE;
 if(plane!==DEFAULT_PLANE&&plane!==ALTERNATE_PLANE)return null;
 const anchor=plane===DEFAULT_PLANE?'TangentPosterior':'Go';
 if(plane===DEFAULT_PLANE&&d.tangent_confirmed!==true)return null;
 const raw=record(d.landmarks);
 if(!raw||!Object.keys(raw).every(k=>['Po','Or','Me','Go','TangentPosterior','L1_apex','L1_incisal'].includes(k)))return null;
 const po=point(raw.Po),or=point(raw.Or),me=point(raw.Me),post=point(raw[anchor]),apex=point(raw.L1_apex),edge=point(raw.L1_incisal);
 if(!po||!or||!me||!post||!apex||!edge)return null;
 const fh=unit(po,or),mp=unit(post,me),inc=unit(apex,edge);
 if(!fh||!mp||!inc||fh[0]<=EPS||cross(fh,mp)<=EPS||cross(fh,inc)>=-EPS||dot(fh,mp)<=EPS||dot(fh,inc)<=EPS||cross(mp,inc)>=-EPS)return null;
 const FMA=angle(fh,mp),IMPA=180-angle(mp,inc),FMIA=angle(fh,inc);
 if(![FMA,IMPA,FMIA].every(x=>Number.isFinite(x)&&x>0&&x<180)||Math.abs(FMA+IMPA+FMIA-180)>1e-9)return null;
 return {plane,FMA,IMPA,FMIA};
}
