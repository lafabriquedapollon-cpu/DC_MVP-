// Synthetic LAB Desktop candidate. Authority is always checked by FastAPI.
// Uses existing Desktop HttpOnly session + workstation cookies, never stores passwords.
const prefix='/api/external-lab-rehearsal';
const el=id=>document.getElementById(id);
const show=(id,value)=>{el(id).textContent=value;};
const val=id=>el(id).value.trim();
const positive=id=>{const x=val(id);if(!/^[1-9][0-9]*$/.test(x)||!Number.isSafeInteger(Number(x)))throw Error('invalid');return Number(x);};
const hex=x=>/^[0-9a-f]{64}$/.test(x);
let busy=false, epoch=0;
function clear(){
 epoch++;el('owner-password').value='';el('owner-confirm').checked=false;el('owner-action').value='';
 el('handoff').value='';show('owner-state','Prêt · confirmation requise');
}
async function run(action){
 if(busy)return;
 const gen=epoch;
 busy=true;for(const b of document.querySelectorAll('[data-owner-action]'))b.disabled=true;
 el('handoff').value='';
 try{
  if(el('owner-action').value!==action||!el('owner-confirm').checked||!el('owner-password').value)throw Error('confirmation');
  const auth={password:el('owner-password').value,confirm:true};
  const lab=positive('owner-lab');
  let data,endpoint;
  if(action==='prepare'||action==='recover'){
   const pub=val('owner-public'),fp=val('owner-fingerprint');
   if(!hex(pub)||!hex(fp))throw Error('fingerprint');
   const bytes=Uint8Array.from(pub.match(/../g),x=>parseInt(x,16));
   const actual=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
   if(actual!==fp||gen!==epoch)throw Error('fingerprint');
   endpoint=action;data={...auth,lab_id:lab,public_key_hex:pub,verified_fingerprint:fp};
  }else if(action==='grant'){
   endpoint='grant';data={...auth,principal_id:val('owner-principal'),order_id:positive('owner-order')};
  }else if(action==='revoke'){
   endpoint='revoke';data={...auth,lab_id:lab};
  }else throw Error('action');
  if(gen!==epoch)return;
  const r=await fetch(prefix+'/owner/'+endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  if(!r.ok)throw Error('refused');
  const result=await r.json();
  if(gen!==epoch)return;
  if(action==='prepare'||action==='recover'){
   el('handoff').value=JSON.stringify(result);
   el('owner-principal').value=result.principal_id;
   show('owner-state','Invitation préparée · transmettre au laboratoire vérifié');
  }else show('owner-state',action==='grant'?'Commande attribuée':'Identité révoquée');
 }catch{if(gen===epoch)show('owner-state','Action refusée ou indisponible');}
 finally{el('owner-password').value='';el('owner-confirm').checked=false;el('owner-action').value='';busy=false;for(const b of document.querySelectorAll('[data-owner-action]'))b.disabled=false;}
}
for(const b of document.querySelectorAll('[data-owner-action]'))b.addEventListener('click',()=>run(b.dataset.ownerAction));
for(const id of ['owner-lab','owner-public','owner-fingerprint','owner-principal','owner-order','owner-action']){
 el(id).addEventListener('input',()=>{epoch++;el('owner-password').value='';el('owner-confirm').checked=false;show('owner-state','Prêt · confirmation requise');});
}
el('owner-clear').addEventListener('click',clear);
window.addEventListener('pagehide',clear);
document.addEventListener('visibilitychange',()=>{if(document.hidden)clear();});
