// Only generated synthetic geometry is permitted in this repository/CI.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
const root=fileURLToPath(new URL('.',import.meta.url));
const sha=b=>createHash('sha256').update(b).digest('hex');
const css=fs.readFileSync(path.join(root,'../../src/index.css'),'utf8');
const names=new Set(['bg-medical-pearl','card-bg','text-main','text-muted','border-color','border-hover','primary','primary-ink','secondary','accent','text-on-primary','status-danger','status-danger-surface','status-warning','status-warning-surface']);
const themes=["default","emerald","rose","prestige","ocean","graphite","dark","high-contrast"];
const blocks=[];
for(const m of css.matchAll(/(^:root|^\[data-theme='(?:emerald|rose|prestige|ocean|graphite|dark|high-contrast)'\](?:,\s*\[data-theme='prestige'\])?)\s*\{([^{}]*)\}/gm)){
 const declarations=m[2].split('\n').map(l=>l.match(/^\s*--([\w-]+):\s*([^;]+);/)).filter(x=>x&&names.has(x[1])).map(x=>'--'+x[1]+':'+x[2]+';');
 if(declarations.length)blocks.push(m[1]+'{'+declarations.join('')+'}');
}
if(!blocks.some(x=>x.startsWith(':root{'))||themes.slice(1).some(t=>!blocks.some(b=>b.includes("[data-theme='"+t+"']"))))throw Error('THEME_SOURCE_INCOMPLETE');
fs.writeFileSync(path.join(root,'theme.generated.css'),blocks.join('\n'));
const rows={adult:[[18,17,16,15,14,13,12,11,21,22,23,24,25,26,27,28],[48,47,46,45,44,43,42,41,31,32,33,34,35,36,37,38]],child:[[55,54,53,52,51,61,62,63,64,65],[85,84,83,82,81,71,72,73,74,75]]};
fs.mkdirSync(path.join(root,'public'),{recursive:true});
const hashes={};
for(const [kind,arches] of Object.entries(rows)){
 const zones=[],labels=[],paths=[];
 arches.forEach((row,j)=>row.forEach((fdi,i)=>{
  const step=960/row.length,x=20+step*(i+.5),y=j?490:260,w=step*.62,h=55;
  const points=[[x-w/2,y-h/2],[x+w/2,y-h/2],[x+w/2,y+h/2],[x-w/2,y+h/2]];
  zones.push({fdi,points,center:[x,y]});paths.push('M'+points.map(p=>p.join(' ')).join('L')+'Z');labels.push('<text x="'+x+'" y="'+(j?560:190)+'" font-size="22" font-weight="700" text-anchor="middle">'+fdi+'</text>');
 }));
 const svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 750"><path fill-rule="evenodd" d="'+paths.join('')+'"/><path fill-rule="evenodd" d="'+paths.join('')+'"/>'+labels.join('')+'</svg>';
 const payload=JSON.stringify({schema:1,kind,svg,svgSha256:sha(svg),zones});hashes[kind]=sha(payload);fs.writeFileSync(path.join(root,'public',kind+'.json'),payload);
}
fs.writeFileSync(path.join(root,'public','manifest.json'),JSON.stringify({schema:1,hashes}));
console.log('ODONTO_SYNTHETIC_ONLY_THEME_SOURCE_PASS');
