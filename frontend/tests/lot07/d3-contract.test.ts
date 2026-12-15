// @vitest-environment jsdom
import {afterEach,describe,expect,it} from 'vitest';
import {applyRuntimeTheme,mountR5RuntimeAppearance} from '../../src/services/runtimeTheme';
import {createR5Preference,createR5V2Preference,readR5Preference,readR5V2Preference,readR5V2State,R5_THEMES,R5_DEFAULT_APPEARANCE,type R5VerifiedScope} from '../../src/features/multiview/R5PreferencesPolicy';
const scope:R5VerifiedScope={authenticated:true,workstationVerified:true,tenantId:'tenant-test',userId:'user-test',workstationId:'station-test',patientId:1,cssViewportWidth:1920,allowedModules:['dossier','agenda']};
const layout={id:'consultation',label:'Consultation',geometry:'two-columns' as const,slots:[{id:'dossier',module:'dossier' as const},{id:'agenda',module:'agenda' as const}]};
const v1=createR5Preference(scope,'core',layout)!;
const shell={...scope,patientId:null,allowedModules:[]};
afterEach(()=>{applyRuntimeTheme(null);localStorage.clear()});
describe('D3 strict negotiated client contract',()=>{
 for(const theme of R5_THEMES)for(const density of ['comfortable','compact'] as const)
  it('accepts '+theme+' '+density+' without authorizing a clinical mount',()=>{
   const v2=createR5V2Preference(shell,'iconic',{theme,density},v1.layout)!;
   expect(v2).toEqual({...v1,version:2,signature:'iconic',appearance:{theme,density}});
   expect(readR5V2Preference(v2,shell)).toEqual(v2);
   expect(readR5Preference(v2,scope)).toBeNull();
   expect(readR5Preference(v1,shell)).toBeNull();
  });
 const valid=createR5V2Preference(shell,'core',R5_DEFAULT_APPEARANCE,v1.layout)!;
 it.each([{version:1},{appearance:null},{appearance:{theme:'other',density:'compact'}},
  {appearance:{theme:'dark',density:'small'}},{appearance:{theme:'dark',density:'compact',patientId:1}},
  {patientId:1},{userId:'foreign'},{workstationId:'foreign'},{tenantId:'foreign'},
  {layout:{...v1.layout,id:'patient-123'}},{layout:{...v1.layout,ratio:99}},
  {layout:{...v1.layout,slots:[{id:'slot-1',module:'dossier'},{id:'slot-2',module:'dossier'}]}}])('refuses untrusted mutation %j',delta=>{
   expect(readR5V2Preference({...valid,...delta},shell)).toBeNull();
  });
 it('keeps legacy projection strict, rejects invalid state and lost scope',()=>{
   expect(readR5Preference(v1,scope)).toEqual(v1);
   expect(readR5V2State({revision:0,record:null,canRollback:false},shell)).toEqual({revision:0,record:null,canRollback:false});
   expect(readR5V2State({revision:1,record:null,canRollback:false},shell)).toBeNull();
   expect(readR5V2State({revision:1,record:valid,canRollback:true},shell)).toBeNull();
   expect(readR5V2State({revision:2,record:valid,canRollback:true},{...shell,workstationVerified:false})).toBeNull();
  });
});
describe('D3 ephemeral appearance overlay',()=>{
 it.each(R5_THEMES)('renders %s and restores clinic profile without localStorage',t=>{
   applyRuntimeTheme({selected_theme:'ocean',primary_color:'#123456'});
   const release=mountR5RuntimeAppearance(t,'compact');
   expect(document.documentElement.dataset.theme).toBe(t==='elite'?'':t);
   expect(document.documentElement.dataset.r5Density).toBe('compact');
   expect(document.documentElement.style.getPropertyValue('--primary')).toBe('');
   expect(localStorage.length).toBe(0);
   release();
   expect(document.documentElement.dataset.theme).toBe('ocean');
   expect(document.documentElement.style.getPropertyValue('--primary')).toBe('#123456');
   expect(document.documentElement.dataset.r5Density).toBeUndefined();
 });
 it('latest clinic profile remains independent and stale owner cannot undo a newer override',()=>{
   applyRuntimeTheme({selected_theme:'ocean'});
   const old=mountR5RuntimeAppearance('dark','compact');
   applyRuntimeTheme({selected_theme:'rose'},true);
   expect(document.documentElement.dataset.theme).toBe('dark');
   expect(localStorage.getItem('digitalcrown_theme')).toBe('rose');
   const current=mountR5RuntimeAppearance('graphite','comfortable');
   old();expect(document.documentElement.dataset.theme).toBe('graphite');
   current();expect(document.documentElement.dataset.theme).toBe('rose');
 });
 it('public reset drops private appearance even before stale disposer runs',()=>{
   const old=mountR5RuntimeAppearance('dark','compact');
   applyRuntimeTheme(null);old();
   expect(document.documentElement.dataset.theme).toBe('');
   expect(document.documentElement.dataset.r5Density).toBeUndefined();
 });
});
