"""LOT07 B10 — empty top-level patient display with real HTTP CSP sandbox.

No patient, source, token, session or case data appears in this HTTP response.
Patient projection arrives after loading through a dedicated MessageChannel only.
The CSP header (NOT a meta tag) makes this top-level document opaque-origin.
"""
import base64
import hashlib
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

_STYLE = """html{font-family:system-ui,Arial,sans-serif;background:#0d1b2a;color:#f5f8fc;font-size:100%;line-height:1.5}
body{box-sizing:border-box;max-width:1600px;margin:0 auto;padding:clamp(16px,4vw,64px)}
header{border-bottom:1px solid #526175;padding-bottom:clamp(12px,2vw,24px)}
h1{font-size:clamp(1.5rem,3vw,2.75rem);line-height:1.2;margin:.35em 0;overflow-wrap:anywhere}
small,p{color:#cfdae9}small{font-size:.875rem;letter-spacing:.08em;text-transform:uppercase}
p{font-size:clamp(1rem,1.35vw,1.25rem);margin:.5em 0}
main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:clamp(12px,1.7vw,24px);margin-top:clamp(16px,2.5vw,36px)}
article{min-width:0;border:1px solid #566983;border-radius:16px;background:#1b3045;padding:clamp(16px,2.2vw,32px)}
h2{font-size:clamp(1.75rem,3vw,2.75rem);line-height:1.15;margin:0 0 .4em}
ul{padding-inline-start:1.25em;margin:.65em 0 .25em}
li{font-size:clamp(1rem,1.5vw,1.375rem);margin:.3em 0;overflow-wrap:anywhere}
footer{padding-top:clamp(16px,2.5vw,32px);font-size:clamp(.9375rem,1.2vw,1.125rem);color:#c5d2e2;overflow-wrap:anywhere}
@media(max-width:900px){main{grid-template-columns:1fr}}
@media(forced-colors:active){article,header{border-color:CanvasText}}"""
_SCRIPT = r"""(() => {
'use strict';
const params=new URLSearchParams(location.search);
const origin=params.get('origin');
const channel=params.get('channel');
if(!origin || !/^https?:\/\/[^/]+$/.test(origin) ||
   !channel || !/^[0-9a-f-]{36}$/.test(channel)) return;
let attached=false;
let terminated=false;
let activePort=null;
let lastSeq=0;
let expiry;
let heartbeatExpiry;
const HEARTBEAT_TIMEOUT_MS=8000;
const parent=window.opener;
const armHeartbeat=()=>{
  clearTimeout(heartbeatExpiry);
  heartbeatExpiry=setTimeout(close,HEARTBEAT_TIMEOUT_MS);
};
const make=(tag,value,attr)=>{
  const el=document.createElement(tag);
  el.textContent=value;
  if(attr)el.setAttribute('data-testid',attr);
  return el;
};
const exactKeys=(value,keys)=>Boolean(value && typeof value==='object' &&
  !Array.isArray(value) && Object.keys(value).length===keys.length &&
  keys.every(k=>Object.prototype.hasOwnProperty.call(value,k)));
const valid=(snapshot)=>{
  if(!exactKeys(snapshot,['pair','points']) || !Array.isArray(snapshot.pair) ||
      snapshot.pair.length!==2 || ![0,1].includes(snapshot.pair[0]) ||
      ![1,2].includes(snapshot.pair[1]) ||
      snapshot.pair[0]>=snapshot.pair[1] ||
      !Array.isArray(snapshot.points) || snapshot.points.length!==3)return false;
  return snapshot.points.every((p,i)=>
    exactKeys(p,['ordinal','occurred_at','sources']) &&
    p.ordinal===i && typeof p.occurred_at==='string' && p.occurred_at.length<=64 &&
    Number.isFinite(Date.parse(p.occurred_at)) &&
    Array.isArray(p.sources) && p.sources.length>0 && p.sources.length<=32 &&
    p.sources.every(s=>exactKeys(s,['kind']) &&
      ['CLINICAL_ASSET','CEPHALO','PANORAMIC'].includes(s.kind)));
};
const close=()=>{
  if(terminated)return;
  terminated=true;
  clearTimeout(expiry);
  clearTimeout(heartbeatExpiry);
  activePort?.close();
  activePort=null;
  document.body.replaceChildren();
  window.close();
};
const render=(snapshot)=>{
  const header=document.createElement('header');
  header.append(
    make('small','Digital Crown · Présentation en lecture seule'),
    make('h1','Suivi orthodontique · T0 → T1 → T2'),
    make('p','Comparaison sélectionnée : T'+snapshot.pair[0]+' → T'+snapshot.pair[1],'r6d-pair'),
  );
  const main=document.createElement('main');
  main.setAttribute('data-testid','r6d-readonly-presenter');
  for(const point of snapshot.points){
    const card=document.createElement('article');
    card.setAttribute('data-r6d-ordinal',String(point.ordinal));
    const date=new Date(point.occurred_at);
    card.append(make('h2','T'+point.ordinal),
      make('p',date.toLocaleDateString('fr-FR',{year:'numeric',month:'long',day:'numeric'})));
    const sources=document.createElement('ul');
    // Group identical categories for readability, without exposing source IDs.
    // Counts preserve the exact number of server-authorized source references.
    const counts=new Map();
    for(const source of point.sources)counts.set(source.kind,(counts.get(source.kind)||0)+1);
    for(const [kind,count] of counts){
      const label=kind==='CEPHALO'?'Céphalo':kind==='PANORAMIC'?'Panoramique':'Média';
      const item=make('li',label+(count>1?' · '+count+' sources':''));
      item.setAttribute('data-source-count',String(count));
      sources.append(item);
    }
    card.append(sources);
    main.append(card);
  }
  document.body.replaceChildren(header,main,
    make('footer','Sources canoniques vérifiées. Lecture seule. Aucune interprétation clinique automatique.'));
  clearTimeout(expiry);
  expiry=setTimeout(close,28000);
};
window.addEventListener('message',(event)=>{
  if(terminated || attached || !parent || event.source!==parent ||
     event.origin!==origin || event.data?.type!=='DC_PRESENTER_INIT' ||
     event.data.channel!==channel || event.ports?.length!==1)return;
  const port=event.ports[0];
  activePort=port;
  attached=true;
  port.onmessage=(message)=>{
    const data=message.data;
    if(terminated || !data || data.channel!==channel)return;
    if(data.type==='DC_PRESENTER_CLOSE'){close();return;}
    if(data.type==='DC_PRESENTER_HEARTBEAT'){
      armHeartbeat();
      port.postMessage({type:'DC_PRESENTER_HEARTBEAT_ACK',channel});
      return;
    }
    if(data.type!=='DC_PRESENTER_UPDATE')return;
    if(!Number.isSafeInteger(data.seq) || data.seq!==lastSeq+1 || !valid(data.snapshot)){
      close();return;
    }
    lastSeq=data.seq;
    render(data.snapshot);
    armHeartbeat();
    port.postMessage({type:'DC_PRESENTER_ACK',channel,seq:data.seq});
  };
  port.start();
  armHeartbeat();
  port.postMessage({type:'DC_PRESENTER_READY',channel});
});
if(parent){
  parent.postMessage({type:'DC_PRESENTER_HELLO',channel},origin);
  window.opener=null;
}
setTimeout(()=>{if(!attached)close();},10000);
})();"""

def _hash(source: str) -> str:
    return base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")

_HTML = (
    "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>Digital Crown · Présentation du suivi</title>"
    "<style>" + _STYLE + "</style></head><body>"
    "<main role='status'>Initialisation de la présentation sécurisée…</main>"
    "<script>" + _SCRIPT + "</script></body></html>"
)
_CSP = (
    "sandbox allow-scripts; default-src 'none'; "
    "script-src 'sha256-" + _hash(_SCRIPT) + "'; "
    "style-src 'sha256-" + _hash(_STYLE) + "'; "
    "connect-src 'none'; img-src 'none'; object-src 'none'; "
    "form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
)

@router.get("/presenter-window", include_in_schema=False)
def empty_opaque_patient_presentation() -> HTMLResponse:
    """Public empty shell only; a validated authenticated parent supplies data."""
    return HTMLResponse(
        content=_HTML,
        headers={
            "Content-Security-Policy": _CSP,
            "Cache-Control": "no-store, max-age=0",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        },
    )
