import { describe, it, expect } from 'vitest';
import { PRESETS, validLayout, authorizeLayout, projectLayoutPreference, type Layout, type ModuleKey } from '../../src/features/multiview/studioLayouts';
import { createR5Preference, readR5Preference, beginR5Preview, previewR5Preference, cancelR5Preview, applyR5Preview, rollbackR5Preference, type R5VerifiedScope } from '../../src/features/multiview/R5PreferencesPolicy';
import { geometryGridStyle, geometrySlotStyle } from '../../src/features/multiview/studioGeometry';
import { clampSplitRatio, splitTracks } from '../../src/features/multiview/R3SplitWorkspace';

const modules: ModuleKey[] = ['dossier','agenda','imagerie','galerie','cephalo','photos','traitement','suivi','documents','presentation'];
const scope: R5VerifiedScope = {authenticated:true, workstationVerified:true,userId:'11',tenantId:'22',workstationId:'station-test-a',patientId:101,cssViewportWidth:2400,allowedModules:modules};
const layout: Layout = {id:'pilot',label:'Synthetic layout',geometry:'two-columns',slots:[{id:'a',module:'dossier'},{id:'b',module:'imagerie'}]};
const deny = (l: Layout | undefined, changes: Partial<R5VerifiedScope>, reason: string, ratio=50) => expect(authorizeLayout(l,{...scope,...changes},ratio)).toEqual({ok:false,reason});
const record = () => createR5Preference(scope,'core',layout)!;

describe('FUE-0 catalogue contract (not runtime availability)',()=>{
  it('has exactly the nine declared product starting points',()=>{
    expect(PRESETS.map(p=>[p.id,p.geometry,p.slots.map(s=>s.module)])).toEqual([
      ['vue-ensemble','hero-two',['dossier','agenda','imagerie']],
      ['consultation','two-columns',['dossier','agenda']],
      ['agenda-cabinet','two-columns',['agenda','dossier']],
      ['imagerie','two-columns',['imagerie','galerie']],
      ['comparaison-orthodontique','three-columns',['cephalo','cephalo','photos']],
      ['planification-traitements','hero-two',['traitement','dossier','imagerie']],
      ['suivi-clinique','two-rows',['suivi','photos']],
      ['gestion-administrative','two-columns',['agenda','documents']],
      ['presentation-patient','single',['presentation']]
    ]);
    expect(new Set(PRESETS.map(p=>p.id)).size).toBe(9);
  });
  it.each(PRESETS.map(p=>[p.id,p] as const))('%s is structurally valid',(_id,p)=>expect(validLayout(p)).toBe(true));
  it.each([
    {...layout,slots:[]},{...layout,id:'bad id'},{...layout,label:''},
    {...layout,slots:[layout.slots[0],layout.slots[0]]},
    {...layout,slots:[layout.slots[0],{id:'b',module:'unknown'}]},
    {...layout,geometry:'unknown'},{...layout,slots:[layout.slots[0],{id:'b',module:'imagerie',access:'Q'}]}
  ])('rejects malformed layout %#',bad=>deny(bad as Layout,{},'INVALID_LAYOUT'));
  it('rejects undefined layout',()=>deny(undefined,{},'INVALID_LAYOUT'));
});
describe('FUE-0 UI preconditions, not server authorization',()=>{
  it('accepts a valid synthetic R context',()=>expect(authorizeLayout(layout,scope).ok).toBe(true));
  it.each([{authenticated:false},{userId:null},{tenantId:null},{workstationId:null},{userId:' '},{tenantId:' '},{workstationId:' '}])('denies unverified context %#',patch=>deny(layout,patch,'SESSION_NOT_VERIFIED'));
  it.each([null,0,-1,1.5,NaN,Infinity])('denies invalid patient %s',patientId=>deny(layout,{patientId},'PATIENT_MISSING'));
  it('denies missing module permission',()=>deny(layout,{allowedModules:['dossier']},'MODULE_DENIED'));
  it.each(['W','X'] as const)('denies uncertified %s',access=>deny({...layout,slots:[{...layout.slots[0],access},layout.slots[1]]},{},access==='W'?'WRITE_SLOT_NOT_CERTIFIED':'EXCLUSIVE_SLOT_NOT_CERTIFIED'));
  it('denies width 1279',()=>deny(layout,{cssViewportWidth:1279},'DESKTOP_ONLY'));
  it('accepts width 1280 with adequate tracks',()=>expect(authorizeLayout(layout,{...scope,cssViewportWidth:1280},50).ok).toBe(true));
  it.each([37,63])('accepts bounded ratio %s when both panes fit',ratio=>expect(authorizeLayout(layout,scope,ratio).ok).toBe(true));
  it('denies undersized three-column tracks',()=>deny({...layout,geometry:'three-columns',slots:[...layout.slots,{id:'c',module:'suivi'}]},{cssViewportWidth:1373},'UNREADABLE_LAYOUT'));
  it('accepts three-column minimum boundary',()=>expect(authorizeLayout({...layout,geometry:'three-columns',slots:[...layout.slots,{id:'c',module:'suivi'}]},{...scope,cssViewportWidth:1374}).ok).toBe(true));
  it('denies duplicate unqualified instances',()=>deny(PRESETS[4],{},'INSTANCE_ISOLATION_MISSING'));
  it('allows duplicate only with explicit synthetic isolation input (not proof of actual isolation)',()=>expect(authorizeLayout(PRESETS[4],{...scope,independentlyMountable:['cephalo']}).ok).toBe(true));
});
describe('FUE-0 R5 sanitized preference contract',()=>{
  it('projects only canonical fields, strips free-form labels and identifiers',()=>{
    const p=projectLayoutPreference({...layout,id:'synthetic-marker',label:'synthetic-marker',slots:[{id:'synthetic-marker',module:'dossier'},layout.slots[1]]},'11','station-test-a',50);
    expect(p).toEqual({version:1,userId:'11',workstationId:'station-test-a',id:'custom-two-columns-dossier-imagerie',geometry:'two-columns',slots:[{id:'slot-1',module:'dossier'},{id:'slot-2',module:'imagerie'}],ratio:50});
    expect(JSON.stringify(p)).not.toContain('synthetic-marker');
  });
  it('round trips canonical record',()=>expect(readR5Preference(record(),scope)).toEqual(record()));
  it.each(['patientId','token','media','draft'])('rejects unexpected field %s',key=>expect(readR5Preference({...record(),[key]:'synthetic'},scope)).toBeNull());
  it.each([{tenantId:'other'},{userId:'other'},{workstationId:'other'},{authenticated:false},{workstationVerified:false},{allowedModules:['dossier']},{patientId:null}])('rejects changed scope %#',patch=>expect(readR5Preference(record(),{...scope,...patch} as R5VerifiedScope)).toBeNull());
  it.each([36,64,50.5,NaN])('rejects persisted ratio %s',ratio=>expect(readR5Preference({...record(),layout:{...record().layout,ratio}},scope)).toBeNull());
  it('rejects wrong version',()=>expect(readR5Preference({...record(),version:2},scope)).toBeNull());
  it('rejects injected layout patient field',()=>expect(readR5Preference({...record(),layout:{...record().layout,patientId:101}},scope)).toBeNull());
  it('rejects injected slot access',()=>expect(readR5Preference({...record(),layout:{...record().layout,slots:[{id:'slot-1',module:'dossier',access:'W'},{id:'slot-2',module:'imagerie'}]}},scope)).toBeNull());
  it('rejects forged layout id',()=>expect(readR5Preference({...record(),layout:{...record().layout,id:'synthetic-marker'}},scope)).toBeNull());
  it('preview, cancel, apply and rollback retain scope and original record',()=>{
    const original=record(), next=createR5Preference(scope,'iconic',layout,55)!;
    const started=beginR5Preview(original,scope)!;
    const preview=previewR5Preference(started,next,scope)!;
    expect(preview.applied).toEqual(original); expect(preview.preview).toEqual(next);
    expect(cancelR5Preview(preview,scope)).toEqual(started);
    const applied=applyR5Preview(preview,scope)!;
    expect(applied).toEqual({applied:next,preview:null,previous:original});
    expect(rollbackR5Preference(applied,scope)).toEqual(started);
    expect(applyR5Preview(preview,{...scope,userId:'other'})).toBeNull();
    expect(rollbackR5Preference(applied,{...scope,workstationVerified:false})).toBeNull();
  });
});
describe('FUE-0 R3 baseline characterization (three-pane interactive gap remains)',()=>{
  it('three columns have three equal tracks',()=>expect(geometryGridStyle('three-columns').gridTemplateColumns).toBe('repeat(3,minmax(0,1fr))'));
  it('hero primary spans two rows',()=>expect(geometrySlotStyle('hero-two',0).gridRow).toBe('1 / span 2'));
  it.each([[0,37],[100,63],[NaN,50],[49.6,50]])('clamps %s to %s',(input,expected)=>expect(clampSplitRatio(input)).toBe(expected));
  it('two column splitter has explicit gutter',()=>expect(splitTracks('two-columns',50,'strict')).toBe('minmax(0,50fr) 12px minmax(0,50fr)'));
  it('three-pane interactive splitter is NOT yet implemented',()=>expect(()=>splitTracks('three-columns',50,'strict')).toThrow());
});
