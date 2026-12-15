import {describe,it,expect} from 'vitest';
import {threeSplit,moveThreeSeparator,restoreThreeFocus,type FocusScope} from '../../src/features/multiview/studioGeometry';
import type {Layout,WorkspaceContext} from '../../src/features/multiview/studioLayouts';
const layout: Layout={id:'pilot-three',label:'Synthetic',geometry:'three-columns',slots:[{id:'a',module:'dossier'},{id:'b',module:'imagerie'},{id:'c',module:'suivi'}]};
const scope: WorkspaceContext={authenticated:true,tenantId:'t',userId:'u',workstationId:'w',patientId:1,cssViewportWidth:1524,allowedModules:['dossier','imagerie','suivi']};
const start=()=>threeSplit(layout,scope)!;
describe('J3-a three pane pure sizing',()=>{
 it('uses real module minima and subtracts two gutters',()=>expect(start()).toEqual({available:1500,minima:[440,450,440],widths:[496,506,498]}));
 it('rejects below existing admission threshold',()=>expect(threeSplit(layout,{...scope,cssViewportWidth:1373})).toBeNull());
 it('accepts exact threshold',()=>expect(threeSplit(layout,{...scope,cssViewportWidth:1374})?.widths.reduce((a,b)=>a+b,0)).toBe(1350));
 it.each([{authenticated:false},{patientId:null},{allowedModules:['dossier']},{cssViewportWidth:NaN},{workstationId:null}])('denies context %#',patch=>expect(threeSplit(layout,{...scope,...patch} as WorkspaceContext)).toBeNull());
 it('denies W',()=>expect(threeSplit({...layout,slots:[{...layout.slots[0],access:'W'},...layout.slots.slice(1)]},scope)).toBeNull());
 it('denies other geometry',()=>expect(threeSplit({...layout,geometry:'two-columns'},scope)).toBeNull());
 it('first separator clamps without moving third',()=>expect(moveThreeSeparator(start(),0,999)?.widths).toEqual([552,450,498]));
 it('second separator clamps without moving first',()=>expect(moveThreeSeparator(start(),1,-999)?.widths).toEqual([496,450,554]));
 it.each([0,1] as const)('conserves total and minima under repeated motion %s',separator=>{
   let split=start();
   for(let delta=-300;delta<=300;delta+=7){
     const old=split;split=moveThreeSeparator(split,separator,delta)!;
     expect(split.widths.reduce((a,b)=>a+b,0)).toBe(1500);
     expect(split.widths.every((w,i)=>w>=split.minima[i])).toBe(true);
     expect(split.widths[separator===0?2:0]).toBe(old.widths[separator===0?2:0]);
   }
 });
 it('rejects nonfinite delta',()=>expect(moveThreeSeparator(start(),0,NaN)).toBeNull());
 it('rejects inconsistent split',()=>expect(moveThreeSeparator({...start(),available:1},0,1)).toBeNull());
 it('rejects bad previous widths',()=>expect(threeSplit(layout,scope,[NaN,1,2])).toBeNull());
 it.each([1374,1524,1920,2560,1524.7])('resize preserves integer sums and minima at %s',cssViewportWidth=>{
   const previous=moveThreeSeparator(start(),0,30)!.widths;
   const next=threeSplit(layout,{...scope,cssViewportWidth},previous)!;
   expect(next.widths.reduce((a,b)=>a+b,0)).toBe(Math.floor(cssViewportWidth)-24);
   expect(next.widths.every((w,i)=>Number.isInteger(w)&&w>=next.minima[i])).toBe(true);
 });
});
describe('J3-a focus target policy, not actual DOM focus',()=>{
 const f:FocusScope={tenantId:'t',userId:'u',workstationId:'w',patientId:1};
 it('restores known control only in same scope',()=>expect(restoreThreeFocus(f,{...f},'separator-2',['separator-2'])).toBe('separator-2'));
 it('falls back to layout control when separator gone',()=>expect(restoreThreeFocus(f,f,'separator-2',['layout-control'])).toBe('layout-control'));
 it('returns null if no safe control',()=>expect(restoreThreeFocus(f,f,'separator-2',[])).toBeNull());
 it.each([{tenantId:'other'},{userId:'other'},{workstationId:'other'},{patientId:2},{patientId:0}])('denies cross-context restore %#',patch=>expect(restoreThreeFocus(f,{...f,...patch},'separator-1',['separator-1','layout-control'])).toBeNull());
 it('rejects unknown control',()=>expect(restoreThreeFocus(f,f,'unknown' as never,['layout-control'])).toBeNull());
});
