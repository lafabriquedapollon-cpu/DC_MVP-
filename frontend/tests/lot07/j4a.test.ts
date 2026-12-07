// @vitest-environment jsdom
import {afterEach,beforeEach,describe,expect,it} from 'vitest';
import {applyRuntimeTheme} from '../../src/services/runtimeTheme';
import {createR5Preference,readR5Preference,type R5VerifiedScope} from '../../src/features/multiview/R5PreferencesPolicy';

const scope:R5VerifiedScope={authenticated:true,workstationVerified:true,tenantId:'tenant-test',userId:'user-test',workstationId:'station-test',patientId:1,cssViewportWidth:1920,allowedModules:['dossier','imagerie']};
const layout={id:'synthetic',label:'Synthetic',geometry:'two-columns' as const,slots:[{id:'a',module:'dossier' as const},{id:'b',module:'imagerie' as const}]};
const luminance=(hex:string)=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[0.2126,0.7152,0.0722][i],0);
const contrast=(a:string,b:string)=>(Math.max(luminance(a),luminance(b))+0.05)/(Math.min(luminance(a),luminance(b))+0.05);
beforeEach(()=>{localStorage.clear();applyRuntimeTheme(null);});
afterEach(()=>{applyRuntimeTheme(null);localStorage.clear();});
describe('J4-a existing theme contract, not a rendered contrast certification',()=>{
 it.each(['elite','emerald','rose','prestige','ocean','graphite','dark','high-contrast'])('reuses named theme %s without persistence',theme=>{
  applyRuntimeTheme({selected_theme:theme});
  for(const node of [document.documentElement,document.body]) expect(node.dataset.theme).toBe(theme==='elite'?'':theme);
  expect(localStorage.getItem('digitalcrown_theme')).toBeNull();
 });
 it('falls back to elite for unknown theme and removes stale color tokens',()=>{
  applyRuntimeTheme({selected_theme:'dark',primary_color:'#123456',secondary_color:'#abcdef'});
  applyRuntimeTheme({selected_theme:'invalid',primary_color:'not-a-color'});
  for(const node of [document.documentElement,document.body]){
   expect(node.dataset.theme).toBe('');
   expect(node.style.getPropertyValue('--primary')).toBe('');
   expect(node.style.getPropertyValue('--secondary')).toBe('');
   expect(node.style.getPropertyValue('--text-on-primary')).toBe('');
  }
 });
 it.each(['#000000','#ffffff','#777777','#767676','#808080','#db2777','#059669','#4f46e5'])('custom primary contrast >=4.5 for %s',primary=>{
  applyRuntimeTheme({primary_color:primary});
  const ink=document.documentElement.style.getPropertyValue('--text-on-primary');
  expect(contrast(primary,ink)).toBeGreaterThanOrEqual(4.5);
 });
});
describe('J4-a current R5 contract boundary',()=>{
 it.each(['theme','density','widths','separatorRatios'])('rejects undeclared top-level preference %s',field=>{
  const record=createR5Preference(scope,'core',layout)!;
  expect(record).not.toBeNull();
  expect(readR5Preference({...record,[field]:'synthetic'},scope)).toBeNull();
 });
 it.each(['density','widths','separatorRatios'])('rejects undeclared nested layout preference %s',field=>{
  const record=createR5Preference(scope,'core',layout)!;
  expect(readR5Preference({...record,layout:{...record.layout,[field]:[1,2,3]}},scope)).toBeNull();
 });
 it('preserves exact v1 projection across a signature change',()=>{
  const core=createR5Preference(scope,'core',layout)!;
  const iconic=createR5Preference(scope,'iconic',layout)!;
  expect(readR5Preference(iconic,scope)).toEqual({...core,signature:'iconic'});
  expect(Object.keys(iconic).sort()).toEqual(['layout','signature','tenantId','userId','version','workstationId'].sort());
 });
});
