// Synthetic AFTER component contract. Actual SecurityTab, mocked HTTP only.
import React from 'react';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
const calls = vi.hoisted(() => ({post:vi.fn(),get:vi.fn(),delete:vi.fn()}));
vi.mock('../../../../services/api',()=>({api:calls}));
vi.mock('../../Security/MobileSecurity',()=>({MobileSecurity:()=>null}));
vi.mock('../../Security/AuditLogViewer',()=>({AuditLogViewer:()=>null}));
vi.mock('./BlockedPrintJobsReadOnly',()=>({BlockedPrintJobsReadOnly:()=>null}));
vi.mock('react-hot-toast',()=>({default:{success:vi.fn(),error:vi.fn()}}));
import { SecurityTab } from './SecurityTab';
const fixture={restore_id:'00000000000000000000000000000001',status:'preflight_ready',original_name:'synthetic.enc',size_bytes:10,archive_type:'synthetic',compatible:true,restore_database:true,restore_media:false,preserved:[],warnings:[],errors:[]};
beforeEach(()=>{vi.resetAllMocks();calls.post.mockImplementation(async (path:string)=>({data:{...fixture,status:path.endsWith('/prepare')?'prepared':'preflight_ready'}}));});
afterEach(cleanup);
async function prepared(){
 const {container}=render(React.createElement(SecurityTab));
 const input=container.querySelector('input[type=file]') as HTMLInputElement;
 expect(input).not.toBeNull();
 fireEvent.change(input,{target:{files:[new File(['synthetic'],'synthetic.enc')]}});
 fireEvent.click(await screen.findByRole('button',{name:'Préparer la restauration'}));
 await screen.findByText(/Préparation sécurisée validée/);
}
test('F01: explicit HOLD, no Apply control or request',async()=>{
 await prepared();
 expect(screen.getByText('Restauration suspendue')).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Redémarrer et restaurer'})).toBeNull();
 expect(screen.queryByPlaceholderText('RESTAURER')).toBeNull();
 expect(calls.post.mock.calls.some(([path])=>String(path).endsWith('/apply'))).toBe(false);
 expect((screen.getByRole('button',{name:'Analyser une sauvegarde'}) as HTMLButtonElement).disabled).toBe(true);
 console.log('J601_F01_FIXED_PASS');
});
test('F02: failed DELETE preserves job and blocks replacement until confirmed retry',async()=>{
 await prepared();
 calls.delete.mockRejectedValueOnce({response:{status:409,data:{detail:'Annulation refusée'}}});
 fireEvent.click(screen.getByRole('button',{name:'Fermer ce préflight'}));
 await screen.findByText(/Annulation non confirmée/);
 expect(screen.getByText('synthetic.enc')).toBeTruthy();
 expect(screen.queryByText(/Préparation sécurisée validée/)).toBeNull();
 expect((screen.getByRole('button',{name:'Analyser une sauvegarde'}) as HTMLButtonElement).disabled).toBe(true);
 calls.delete.mockResolvedValueOnce({data:{status:'cancelled'}});
 fireEvent.click(screen.getByRole('button',{name:'Fermer ce préflight'}));
 await waitFor(()=>expect(screen.queryByText('synthetic.enc')).toBeNull());
 expect(calls.delete).toHaveBeenCalledTimes(2);
 expect(screen.queryByText(/Annulation non confirmée/)).toBeNull();
 expect((screen.getByRole('button',{name:'Analyser une sauvegarde'}) as HTMLButtonElement).disabled).toBe(false);
 console.log('J601_F02_RETRY_PASS');
});
test('F02: HTTP success without cancelled receipt is not cancellation',async()=>{
 await prepared();
 calls.delete.mockResolvedValueOnce({data:{status:'pending'}});
 fireEvent.click(screen.getByRole('button',{name:'Fermer ce préflight'}));
 await screen.findByText(/Annulation non confirmée/);
 expect(screen.getByText('synthetic.enc')).toBeTruthy();
 console.log('J601_F02_UNCONFIRMED_PASS');
});
test('F02: cancel is single-flight while request pending',async()=>{
 await prepared();
 let finish:(value:unknown)=>void=()=>{};
 calls.delete.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
 fireEvent.click(screen.getByRole('button',{name:'Fermer ce préflight'}));
 const b=screen.getByRole('button',{name:'Annulation en cours…'}) as HTMLButtonElement;
 expect(b.disabled).toBe(true);
 fireEvent.click(b);
 expect(calls.delete).toHaveBeenCalledTimes(1);
 finish({data:{status:'cancelled'}});
 await waitFor(()=>expect(screen.queryByText('synthetic.enc')).toBeNull());
 console.log('J601_F02_SINGLE_FLIGHT_PASS');
});
