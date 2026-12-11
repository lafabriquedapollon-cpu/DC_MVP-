// Synthetic component diagnostic. Actual SecurityTab, mocked HTTP only.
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
 const {container}=render(<SecurityTab/>);
 const input=container.querySelector('input[type=file]') as HTMLInputElement;
 expect(input).not.toBeNull();
 fireEvent.change(input,{target:{files:[new File(['synthetic'],'synthetic.enc')]}});
 fireEvent.click(await screen.findByRole('button',{name:'Préparer la restauration'}));
 await screen.findByText(/Préparation sécurisée validée/);
}
test('F01 diagnostic: UI enables Apply while server capability absent',async()=>{
 await prepared();
 const input=screen.getByPlaceholderText('RESTAURER');
 fireEvent.change(input,{target:{value:'RESTAURER'}});
 const b=screen.getByRole('button',{name:'Redémarrer et restaurer'}) as HTMLButtonElement;
 expect(b.disabled).toBe(false);
 console.log('J601_F01_REPRODUCED');
});
test('F02 diagnostic: failed DELETE clears visible restore job',async()=>{
 await prepared();
 calls.delete.mockRejectedValueOnce({response:{status:409,data:{detail:'Annulation refusée'}}});
 fireEvent.click(screen.getByRole('button',{name:'Fermer ce préflight'}));
 await waitFor(()=>expect(screen.queryByText('synthetic.enc')).toBeNull());
 expect(calls.delete).toHaveBeenCalledTimes(1);
 expect(screen.queryByText('Annulation refusée')).toBeNull();
 console.log('J601_F02_REPRODUCED');
});
