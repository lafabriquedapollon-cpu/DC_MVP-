import {build} from 'esbuild';
import {resolve} from 'node:path';
const repo=process.env.GITHUB_WORKSPACE;
const output=process.env.RUNNER_TEMP+'/r6-controller.js';
await build({entryPoints:[resolve(repo,process.env.DC_CONTROLLER_ENTRY || 'lab/lot07_d5_controller_entry.tsx')],outfile:output,bundle:true,platform:'browser',format:'esm',jsx:'automatic',nodePaths:[resolve(process.cwd(),'node_modules')],plugins:[{
  name:'isolated-http-and-auth-adapters',
  setup(b){
    b.onResolve({filter:/^(\.\.\/\.\.\/services\/api|\.\/api)$/},()=>({path:'api',namespace:'lab'}));
    b.onResolve({filter:/^\.\.\/\.\.\/stores\/useAuthStore$/},()=>({path:'auth',namespace:'lab'}));
    b.onLoad({filter:/^auth$/,namespace:'lab'},()=>({contents:'export const useAuthStore={getState:()=>window.labAuth.getState(),subscribe:fn=>window.labAuth.subscribe(fn)};',loader:'js'}));
    b.onLoad({filter:/^api$/,namespace:'lab'},()=>({contents:
      "export const API_BASE=location.origin; export const DESKTOP_SESSION_EXIT_EVENT='digitalcrown:desktop-session-exit'; export const api={get:async(path,options)=>{const url=new URL('/api'+path,location.origin);for(const [k,v] of Object.entries(options?.params??{}))url.searchParams.set(k,String(v));const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw Object.assign(Error('HTTP '+r.status),{response:{status:r.status}});return {data:await r.json()};}};",loader:'js'}));
  }
}]});
