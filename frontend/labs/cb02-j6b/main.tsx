import React from 'react';
import {createRoot} from 'react-dom/client';
import { CrownBotWorkflowPreview } from '../../src/components/CrownBot/CrownBotWorkflowPreview';
import '../../src/index.css';

if (import.meta.env.VITE_CB02_NATIVE_A11Y_LAB !== 'true'
    || location.hostname !== '127.0.0.1'
    || location.pathname !== '/labs/cb02-j6b/') throw new Error('CB02 lab refused');
const root=document.getElementById('root');
if(!root) throw new Error('Lab root missing');
createRoot(root).render(<React.StrictMode><main className="flex min-w-0 min-h-screen bg-slate-100 p-3">
  <div className="flex w-full max-w-[590px] min-w-0 flex-col mx-auto">
    <h1 className="p-2 text-lg font-bold">Crown Bot — laboratoire synthétique</h1>
    {import.meta.env.VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED === 'true'
      ? <CrownBotWorkflowPreview/> : <p>Assistant désactivé</p>}
  </div>
</main></React.StrictMode>);
