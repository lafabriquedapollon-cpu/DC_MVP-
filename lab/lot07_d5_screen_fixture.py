"""Synthetic Window Management API events, NOT native display evidence.
Install on a browser context before navigation. Never part of product bundle."""
SCRIPT=r"""
(() => {
 const make=(left,primary)=>Object.assign(new EventTarget(),{
   left,top:0,width:1920,height:1080,availLeft:left,availTop:0,
   availWidth:1920,availHeight:1040,devicePixelRatio:1,isPrimary:primary,isInternal:primary
 });
 const a=make(0,true), b=make(1920,false);
 const details=Object.assign(new EventTarget(),{screens:[a,b],currentScreen:a});
 const permission=Object.assign(new EventTarget(),{state:'granted'});
 let extended=true, mode='ok', requests=0;
 Object.defineProperty(window.screen,'isExtended',{configurable:true,get:()=>extended});
 Object.defineProperty(window,'getScreenDetails',{configurable:true,writable:true,value:async()=>{
   requests++;
   if(mode==='reject')throw new DOMException('synthetic denial','NotAllowedError');
   if(mode==='late')await new Promise(r=>setTimeout(r,1200));
   return details;
 }});
 const query=navigator.permissions.query.bind(navigator.permissions);
 navigator.permissions.query=async desc=>desc.name==='window-management'?permission:query(desc);
 window.labScreens={
   requests:()=>requests,
   unsupported:()=>{window.getScreenDetails=undefined;},
   reject:()=>{mode='reject';},
   late:()=>{mode='late';},
   deny:()=>{permission.state='denied';permission.dispatchEvent(new Event('change'));},
   unplug:()=>{extended=false;details.screens=[a];details.dispatchEvent(new Event('screenschange'));},
   replug:()=>{extended=true;details.screens=[a,b];details.dispatchEvent(new Event('screenschange'));},
   silent:()=>{b.width=1600;},
   moveParent:()=>{details.currentScreen=b;details.dispatchEvent(new Event('currentscreenchange'));},
   change:()=>{b.devicePixelRatio=2;b.dispatchEvent(new Event('change'));},
   ambiguous:()=>{details.screens=[a,b,make(3840,false)];details.dispatchEvent(new Event('screenschange'));},
   overlap:()=>{b.left=100;},
 };
})();
"""
def install_screen_fixture(context):
    context.add_init_script(SCRIPT)
