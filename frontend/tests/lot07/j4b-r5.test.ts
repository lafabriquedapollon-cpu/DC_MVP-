// @vitest-environment jsdom
import {createElement} from 'react';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';
import {R5MultiViewPreferencesPanel} from '../../src/features/multiview/R5MultiViewPreferencesPanel';
import {createR5Preference,type R5VerifiedScope} from '../../src/features/multiview/R5PreferencesPolicy';
import type {R5PersistedState} from '../../src/features/multiview/R5PreferencesService';
const api=vi.hoisted(()=>({load:vi.fn(),save:vi.fn(),rollback:vi.fn()}));
vi.mock('../../src/features/multiview/R5PreferencesService',()=>({r5PreferencesService:api}));
const layout={id:'synthetic',label:'Disposition synthétique',geometry:'two-columns' as const,slots:[{id:'a',module:'dossier' as const},{id:'b',module:'imagerie' as const}]};
const scope:R5VerifiedScope={authenticated:true,workstationVerified:true,tenantId:'tenant-test',userId:'user-test',workstationId:'station-test',patientId:1,cssViewportWidth:1920,allowedModules:['dossier','imagerie']};
function deferred(){let resolve!:(s:R5PersistedState)=>void;const promise=new Promise<R5PersistedState>(r=>{resolve=r;});return {promise,resolve};}
afterEach(()=>{cleanup();vi.resetAllMocks();});
describe('R5 late response characterization; service double, no server claim',()=>{
 it.each(['save','rollback'] as const)('observes whether a late %s invokes obsolete onApply',async operation=>{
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
  // Characterize existing source, deliberately not an admission test.
  const obsolete=oldApply.mock.calls.length;
  console.log('R5_CHARACTERIZATION '+operation+' obsolete_onApply='+obsolete+' current_onApply='+newApply.mock.calls.length);
  expect(newApply).not.toHaveBeenCalled();
  expect(obsolete).toBeLessThanOrEqual(1);
 });
});
