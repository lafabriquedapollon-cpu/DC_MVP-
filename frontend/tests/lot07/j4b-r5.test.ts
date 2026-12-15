// @vitest-environment jsdom
import {createElement,StrictMode} from 'react';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';
import {R5MultiViewPreferencesPanel} from '../../src/features/multiview/R5MultiViewPreferencesPanel';
import {createR5Preference,type R5VerifiedScope} from '../../src/features/multiview/R5PreferencesPolicy';
import type {R5PersistedState} from '../../src/features/multiview/R5PreferencesService';
const api=vi.hoisted(()=>({load:vi.fn(),save:vi.fn(),rollback:vi.fn()}));
vi.mock('../../src/features/multiview/R5PreferencesService',()=>({r5PreferencesService:api}));
const layout={id:'synthetic',label:'Disposition synthétique',geometry:'two-columns' as const,slots:[{id:'a',module:'dossier' as const},{id:'b',module:'imagerie' as const}]};
const scope:R5VerifiedScope={authenticated:true,workstationVerified:true,tenantId:'tenant-test',userId:'user-test',workstationId:'station-test',patientId:1,cssViewportWidth:1920,allowedModules:['dossier','imagerie']};
function deferred(){let resolve!:(s:R5PersistedState)=>void;let reject!:(e:Error)=>void;const promise=new Promise<R5PersistedState>((r,j)=>{resolve=r;reject=j;});return {promise,resolve,reject};}
afterEach(()=>{cleanup();vi.resetAllMocks();});
describe('R5 late response admission gate; service double, no server claim',()=>{
 it.each(['save','rollback'] as const)('rejects late %s after patient context changes',async operation=>{
  const record=createR5Preference(scope,'core',layout)!;
  expect(record).not.toBeNull();
  const initial={record,revision:1,canRollback:true};
  const late=deferred();
  api.load.mockResolvedValue(initial);
  api[operation].mockReturnValue(late.promise);
  const oldApply=vi.fn(),newApply=vi.fn();
  const view=render(createElement(R5MultiViewPreferencesPanel,{context:scope,layouts:[layout],ratio:50,onApply:oldApply}));
  await screen.findByTestId('r5-multiview-toggle');
  fireEvent.click(screen.getByTestId('r5-multiview-toggle'));
  oldApply.mockClear();
  fireEvent.click(screen.getByRole('button',{name:operation==='save'?'Appliquer':'Rollback',exact:true}));
  await waitFor(()=>expect(api[operation]).toHaveBeenCalledTimes(1));
  api.load.mockResolvedValue({record:null,revision:0,canRollback:false});
  view.rerender(createElement(R5MultiViewPreferencesPanel,{context:{...scope,patientId:2},layouts:[layout],ratio:50,onApply:newApply}));
  await waitFor(()=>expect(api.load).toHaveBeenCalledTimes(2));
  await act(async()=>{late.resolve({...initial,revision:2});});
  // A late operation must not apply to either context or replace the current revision.
  expect.soft(oldApply).not.toHaveBeenCalled();
  expect.soft(newApply).not.toHaveBeenCalled();
  expect.soft(screen.getByText(/Disposition standard · poste vérifié · révision 0/)).toBeTruthy();
 });
});

const initial={record:createR5Preference(scope,'core',layout)!,revision:1,canRollback:true};
const empty={record:null,revision:0,canRollback:false};
const panel=(context:R5VerifiedScope,onApply:ReturnType<typeof vi.fn>)=>
 createElement(R5MultiViewPreferencesPanel,{context,layouts:[layout],ratio:50,onApply});
async function start(operation:'save'|'rollback',onApply=vi.fn()){
 const late=deferred();
 api.load.mockResolvedValue(initial);
 api[operation].mockReturnValue(late.promise);
 const view=render(panel(scope,onApply));
 await screen.findByTestId('r5-multiview-toggle');
 fireEvent.click(screen.getByTestId('r5-multiview-toggle'));
 onApply.mockClear();
 fireEvent.click(screen.getByRole('button',{name:operation==='save'?'Appliquer':'Rollback',exact:true}));
 await waitFor(()=>expect(api[operation]).toHaveBeenCalledTimes(1));
 return {view,late,onApply};
}
describe('R5 lifetime and operation lock',()=>{
 const changes: [string,Partial<R5VerifiedScope>][]=[
  ['tenant',{tenantId:'tenant-other'}],['account',{userId:'user-other'}],
  ['station',{workstationId:'station-other'}],['permissions',{allowedModules:['dossier']}],
  ['instance isolation',{independentlyMountable:['imagerie']}],
  ['viewport',{cssViewportWidth:960}],['logout',{authenticated:false}],
  ['revocation',{workstationVerified:false}],
 ];
 for(const operation of ['save','rollback'] as const){
  it.each(changes)('ignores late '+operation+' after %s changes',async (_name,delta)=>{
   const {view,late,onApply}=await start(operation);
   const fresh=vi.fn();
   api.load.mockResolvedValue(empty);
   view.rerender(panel({...scope,...delta},fresh));
   if(delta.authenticated!==false&&delta.workstationVerified!==false)
    await screen.findByText(/révision 0/);
   await act(async()=>late.resolve({...initial,revision:2}));
   expect(onApply).not.toHaveBeenCalled();expect(fresh).not.toHaveBeenCalled();
   if(delta.authenticated===false||delta.workstationVerified===false){
    expect(screen.queryByTestId('r5-multiview-prefs')).toBeNull();
    expect(api.load).toHaveBeenCalledTimes(1);
   }else expect(screen.getByText(/révision 0/)).toBeTruthy();
  });
  it('ignores '+operation+' after A-B-A, including old error/finally',async()=>{
   const {view,late,onApply}=await start(operation);
   api.load.mockResolvedValue(empty);
   const fresh=vi.fn();
   view.rerender(panel({...scope,patientId:2},fresh));
   await screen.findByText(/révision 0/);
   api.load.mockResolvedValue({...initial,revision:4});
   view.rerender(panel(scope,fresh));
   await screen.findByText(/révision 4/);
   fresh.mockClear();
   fireEvent.click(screen.getByTestId('r5-multiview-toggle'));
   const next=deferred();
   api.save.mockReturnValue(next.promise);
   fireEvent.click(screen.getByRole('button',{name:'Appliquer',exact:true}));
   await act(async()=>late.reject(new Error('late')));
   expect(onApply).not.toHaveBeenCalled();expect(fresh).not.toHaveBeenCalled();
   expect(screen.queryByRole('alert')).toBeNull();
   expect((screen.getByRole('button',{name:'Appliquer',exact:true}) as HTMLButtonElement).disabled).toBe(true);
   await act(async()=>next.resolve({...initial,revision:5}));
   expect(fresh).toHaveBeenCalledTimes(1);
   expect(screen.getByText(/révision 5/)).toBeTruthy();
  });
  it('ignores '+operation+' after unmount',async()=>{
   const {view,late,onApply}=await start(operation);
   view.unmount();
   await act(async()=>late.resolve({...initial,revision:2}));
   expect(onApply).not.toHaveBeenCalled();
  });
  it('applies current '+operation+' once using latest callback',async()=>{
   const {view,late,onApply}=await start(operation);
   const fresh=vi.fn();
   view.rerender(panel(scope,fresh));
   await act(async()=>late.resolve({...initial,revision:2}));
   expect(onApply).not.toHaveBeenCalled();
   expect(fresh).toHaveBeenCalledTimes(1);
   expect(fresh).toHaveBeenCalledWith(layout,50);
   expect(screen.getByText(/révision 2/)).toBeTruthy();
  });
 }
 it('allows one mutation for batched save and rollback clicks',async()=>{
  api.load.mockResolvedValue(initial);
  const late=deferred();api.save.mockReturnValue(late.promise);
  const onApply=vi.fn();render(panel(scope,onApply));
  await screen.findByTestId('r5-multiview-toggle');
  fireEvent.click(screen.getByTestId('r5-multiview-toggle'));
  const save=screen.getByRole('button',{name:'Appliquer',exact:true});
  const rollback=screen.getByRole('button',{name:'Rollback',exact:true});
  act(()=>{save.click();save.click();rollback.click();});
  expect(api.save).toHaveBeenCalledTimes(1);expect(api.rollback).not.toHaveBeenCalled();
  await act(async()=>late.resolve({...initial,revision:2}));
  expect(screen.getByText(/révision 2/)).toBeTruthy();
 });
 it('ignores late load across StrictMode replay',async()=>{
  const first=deferred();const second=deferred();
  api.load.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
  const onApply=vi.fn();render(createElement(StrictMode,null,panel(scope,onApply)));
  await waitFor(()=>expect(api.load).toHaveBeenCalledTimes(2));
  await act(async()=>second.resolve(empty));
  await screen.findByText(/révision 0/);
  await act(async()=>first.resolve(initial));
  expect(onApply).not.toHaveBeenCalled();expect(screen.getByText(/révision 0/)).toBeTruthy();
 });
 it('reports current rejection without applying and permits retry',async()=>{
  const {late,onApply}=await start('save');
  await act(async()=>late.reject(new Error('current')));
  expect(screen.getByRole('alert')).toBeTruthy();expect(onApply).not.toHaveBeenCalled();
  expect((screen.getByRole('button',{name:'Appliquer',exact:true}) as HTMLButtonElement).disabled).toBe(false);
 });
});
