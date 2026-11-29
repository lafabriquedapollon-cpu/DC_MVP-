// Candidate external-only Pocket UI. Never shares the clinical staff route.
// No persisted bearer token, no HTML interpolation, no automatic key recovery.
import {createDeviceKey,getDevicePublicKey,signBoundDeviceProof,deleteDeviceKey} from './client.mjs';
const byId=id=>document.getElementById(id);
const PREFIX='/api/external-lab-rehearsal';
let token=null, busy=false, epoch=0;
const text=(id,value)=>{byId(id).textContent=value;};
const value=id=>byId(id).value.trim();
const idValue=id=>{const x=value(id);if(!/^[1-9][0-9]*$/.test(x)||!Number.isSafeInteger(Number(x)))throw Error('invalid');return Number(x);};
const hex=bytes=>Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
const parse=m=>JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Uint8Array.from(m.message_hex.match(/../g),x=>parseInt(x,16))));
async function post(path,data){
 const r=await fetch(PREFIX+path,{method:'POST',credentials:'omit',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
 if(!r.ok)throw Error('refused');
 return r.json();
}
function binding(){
 return {key:value('key-id'),pub:value('public-key'),device:value('device-id'),principal:value('principal-id'),cabinet:idValue('cabinet-id'),lab:idValue('lab-id')};
}
function clear(){
 epoch++;token=null;text('result','');text('state','Verrouillé');
}
async function run(fn){
 if(busy)return;
 busy=true;const generation=epoch;
 for(const button of document.querySelectorAll('button[data-action]'))button.disabled=true;
 try{await fn(generation);if(generation!==epoch)clear();}catch{clear();text('state','Accès refusé ou indisponible');}
 finally{busy=false;for(const button of document.querySelectorAll('button[data-action]'))button.disabled=false;}
}
byId('create-key').addEventListener('click',()=>run(async generation=>{
 const p=await createDeviceKey(value('key-id'));
 if(generation!==epoch)return;
 byId('public-key').value=p;
 text('state','Clé créée. Faire vérifier son empreinte par le propriétaire.');
 const fp=hex(await crypto.subtle.digest('SHA-256',Uint8Array.from(p.match(/../g),x=>parseInt(x,16))));
 if(generation===epoch)text('key-fingerprint',fp);
}));
byId('preview-invitation').addEventListener('click',()=>{clear();byId('confirm-invitation').checked=false;text('invitation-preview','');return run(async generation=>{
 const raw=byId('received-invitation').value;
 if(raw.length>4096)throw Error('invitation');
 const m=JSON.parse(raw),a=parse(m);
 const uuid=x=>typeof x==='string'&&/^[0-9a-f-]{36}$/.test(x);
 const pub=value('public-key'),cabinet=idValue('cabinet-id'),lab=idValue('lab-id');
 if(Object.keys(m).sort().join(',')!=='device_id,message_hex,nonce,organization_id,principal_id'||
 !Array.isArray(a)||a.length!==9||a[0]!=='dc/external-lab-enrollment/v1'||
 a[1]!==m.nonce||a[2]!==cabinet||a[3]!==lab||a[4]!==pub||
 a[5]!==m.principal_id||a[6]!==m.organization_id||a[7]!==m.device_id||
 !uuid(m.device_id)||!uuid(m.principal_id)||!uuid(m.organization_id)||
 !Number.isFinite(Date.parse(a[8]+'Z'))||Date.parse(a[8]+'Z')<=Date.now()||
 await getDevicePublicKey(value('key-id'))!==pub)throw Error('binding');
 if(generation!==epoch)return;
 byId('device-id').value=m.device_id;byId('principal-id').value=m.principal_id;
 text('invitation-preview','Cabinet '+cabinet+' · Laboratoire '+lab+' · clé correspondante. Vérifier le propriétaire par un canal de confiance.');
 text('state','Invitation prête à confirmer');
});});
byId('accept-invitation').addEventListener('click',()=>{clear();return run(async generation=>{
 const b=binding();
 if(!byId('confirm-invitation').checked||await getDevicePublicKey(b.key)!==b.pub)throw Error('confirmation');
 const raw=byId('received-invitation').value;
 if(raw.length>4096)throw Error('invitation');
 const m=JSON.parse(raw);
 if(Object.keys(m).sort().join(',')!=='device_id,message_hex,nonce,organization_id,principal_id'||
    m.device_id!==b.device||m.principal_id!==b.principal||
    !/^[a-f0-9-]{36}$/.test(m.organization_id))throw Error('binding');
 const expected=['dc/external-lab-enrollment/v1',m.nonce,b.cabinet,b.lab,b.pub,b.principal,m.organization_id,b.device,parse(m).at(-1)];
 const sig=await signBoundDeviceProof(b.key,m.message_hex,b.pub,expected);
 if(generation!==epoch)return;
 const r=await post('/enrollment/complete',{nonce:m.nonce,signature_hex:sig});
 if(generation!==epoch)return;
 if(r.device_id!==b.device||r.principal_id!==b.principal)throw Error('binding');
 byId('received-invitation').value='';byId('confirm-invitation').checked=false;text('invitation-preview','');
 text('state','Invitation acceptée · aucune commande attribuée automatiquement');
});});
byId('connect').addEventListener('click',()=>{clear();return run(async generation=>{
 const b=binding();
 if(await getDevicePublicKey(b.key)!==b.pub)throw Error('key');
 const m=await post('/session/challenge',{device_id:b.device,cabinet_id:b.cabinet});
 const expected=['dc/external-lab-session/v1',m.nonce,b.device,b.principal,b.cabinet,b.lab,parse(m).at(-1)];
 const sig=await signBoundDeviceProof(b.key,m.message_hex,b.pub,expected);
 const r=await post('/session/issue',{nonce:m.nonce,signature_hex:sig});
 if(generation!==epoch)return;
 token={raw:r.token,b};text('state','Session active');
});});
byId('read-order').addEventListener('click',()=>run(async generation=>{
 if(!token)throw Error('locked');
 const {raw,b}=token,order=idValue('order-id');
 if(JSON.stringify(b)!==JSON.stringify(binding()))throw Error('binding changed');
 const args={raw_token:raw,device_id:b.device,cabinet_id:b.cabinet,resource_id:order};
 const m=await post('/read/challenge',args);
 const digest=hex(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('dc/external-session/v1:'+raw)));
 const exp=['dc/external-device-read/v1',digest,b.device,'assigned-order.read',b.cabinet,order,m.nonce];
 const sig=await signBoundDeviceProof(b.key,m.message_hex,b.pub,exp);
 const r=await post('/read/complete',{...args,nonce:m.nonce,signature_hex:sig});
 if(generation!==epoch)return;
 if(Object.keys(r).sort().join(',')!=='deadline,order_id,status'||r.order_id!==order)throw Error('projection');
 text('result','Commande '+r.order_id+' · '+r.status+' · '+r.deadline);
 text('state','Lecture autorisée');
}));
byId('lock').addEventListener('click',()=>{clear();byId('received-invitation').value='';byId('confirm-invitation').checked=false;});
byId('forget-key').addEventListener('click',()=>{clear();return run(async generation=>{
 const id=value('key-id');await deleteDeviceKey(id);if(generation===epoch)text('state','Clé locale supprimée. Révocation Desktop requise.');
});});
for(const input of document.querySelectorAll('input[data-binding]'))input.addEventListener('input',()=>{clear();byId('confirm-invitation').checked=false;text('invitation-preview','');});
byId('received-invitation').addEventListener('input',()=>{clear();byId('confirm-invitation').checked=false;text('invitation-preview','');});
window.addEventListener('pagehide',()=>{clear();byId('received-invitation').value='';byId('confirm-invitation').checked=false;});
document.addEventListener('visibilitychange',()=>{if(document.hidden){clear();byId('received-invitation').value='';byId('confirm-invitation').checked=false;}});
