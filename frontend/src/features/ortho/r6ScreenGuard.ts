/** D5 GATE03: volatile, conservative browser display trust. No placement,
 * fingerprint persistence, identity labels, patient content or permission grant.
 * Browser evidence is not a physical monitor or OS routing attestation. */
type Display=EventTarget & Readonly<{
  left:number;top:number;width:number;height:number;availLeft:number;availTop:number;
  availWidth:number;availHeight:number;devicePixelRatio:number;isPrimary:boolean;
  isInternal:boolean;
}>;
type Details=EventTarget & {readonly screens:readonly Display[];readonly currentScreen:Display};
type ScreenWindow=Window & {getScreenDetails?:()=>Promise<Details>};
export type R6ScreenGuard={valid:()=>boolean;release:()=>void};

function geometry(s:Display):readonly (number|boolean)[] {
  const values=[s.left,s.top,s.width,s.height,s.availLeft,s.availTop,s.availWidth,s.availHeight,s.devicePixelRatio];
  if(!values.every(Number.isFinite)||s.width<=0||s.height<=0||s.availWidth<=0||s.availHeight<=0||
     s.devicePixelRatio<=0||typeof s.isPrimary!=='boolean'||typeof s.isInternal!=='boolean')
    throw Error('R6_SCREEN_GEOMETRY');
  return [...values,s.isPrimary,s.isInternal];
}
/** Invoke directly from the explicit presenter click, before asynchronous HTTP.
 * No permission request is made by mounting the clinical workspace. */
export async function acquireR6ScreenGuard(onLoss:()=>void):Promise<R6ScreenGuard> {
  const host=window as ScreenWindow;
  if(!window.isSecureContext||typeof host.getScreenDetails!=='function'||
     !navigator.permissions?.query)throw Error('R6_SCREEN_UNAVAILABLE');
  const details=await host.getScreenDetails();
  const permission=await navigator.permissions.query({name:'window-management' as PermissionName});
  if(permission.state!=='granted'||!details||typeof details.addEventListener!=='function')
    throw Error('R6_SCREEN_PERMISSION');
  const screens=[...details.screens],current=details.currentScreen;
  // First release supports exactly two independent extended displays.
  // More than two is ambiguous until an explicit qualified target selector.
  if(screens.length!==2||new Set(screens).size!==2||!screens.includes(current)||
     (window.screen as Screen & {isExtended?:boolean}).isExtended!==true)
    throw Error('R6_SCREEN_TOPOLOGY');
  const initial=screens.map(geometry);
  const [a,b]=screens;
  if(Math.max(a.left,b.left)<Math.min(a.left+a.width,b.left+b.width)&&
     Math.max(a.top,b.top)<Math.min(a.top+a.height,b.top+b.height))
    throw Error('R6_SCREEN_OVERLAP');
  let live=true;
  let timer:number|undefined;
  const removers:(()=>void)[]=[];
  const release=()=>{
    if(!live)return;
    live=false;
    window.clearInterval(timer);
    for(const remove of removers.splice(0))remove();
  };
  const valid=()=>{
    if(!live)return false;
    try{
      return permission.state==='granted'&&
        (window.screen as Screen & {isExtended?:boolean}).isExtended===true&&
        details.screens.length===2&&details.currentScreen===current&&
        screens.every((s,i)=>details.screens.includes(s)&&JSON.stringify(geometry(s))===JSON.stringify(initial[i]));
    }catch{return false;}
  };
  const lose=()=>{if(live){release();onLoss();}};
  const listen=(target:EventTarget,name:string)=>{
    target.addEventListener(name,lose);
    removers.push(()=>target.removeEventListener(name,lose));
  };
  try{
    listen(details,'screenschange');listen(details,'currentscreenchange');
    for(const s of screens)listen(s,'change');
    listen(permission,'change');
    if(!valid())throw Error('R6_SCREEN_CHANGED');
    timer=window.setInterval(()=>{if(!valid())lose();},250);
    return {valid,release};
  }catch(e){release();throw e;}
}
