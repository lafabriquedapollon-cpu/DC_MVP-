// Real Desktop photo editor, no request mocks or injected auth.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import path from 'node:path';
import fs from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
const root=process.env.DC_G4_ROOT;
const patient=Number(process.env.DC_G4_PATIENT);
const origin='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&root&&Number.isSafeInteger(patient));
const req=createRequire(path.join(process.env.DC_G4_BROWSER,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
for(let i=0;i<60;i++){try{if((await fetch(origin+'/login')).ok)break;}catch{}await sleep(500);}
// Reuse CB03 G5's local MV3 tabs.setZoom/getZoom with pinned full Chromium.
const ext=path.join(root,'b06-zoom-extension');
fs.mkdirSync(ext,{mode:0o700});
fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify({manifest_version:3,name:'B06 local zoom probe',version:'1.0',permissions:['tabs'],host_permissions:['http://127.0.0.1/*'],background:{service_worker:'worker.js'}}));
fs.writeFileSync(path.join(ext,'worker.js'),'chrome.runtime.onInstalled.addListener(()=>{});');
const ctx=await chromium.launchPersistentContext(path.join(root,'b06-chrome-profile'),{
 executablePath:chromium.executablePath(),headless:true,viewport:null,serviceWorkers:'block',
 args:['--no-sandbox','--window-size=1440,900','--disable-extensions-except='+ext,'--load-extension='+ext,'--disable-background-networking','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
try{
 await ctx.route('**/*',r=>[origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:20000});
 assert(worker.url().startsWith('chrome-extension://'));
 const page=ctx.pages()[0]||await ctx.newPage();
 const zoom=async factor=>worker.evaluate(async ({url,factor})=>{
   if(!url.startsWith('http://127.0.0.1:5173/patients/'))throw Error('Not B06 synthetic origin');
   const tabs=(await chrome.tabs.query({})).filter(t=>t.url===url);
   if(tabs.length!==1||tabs[0].id===undefined)throw Error('B06 tab missing or ambiguous');
   if(factor!==null)await chrome.tabs.setZoom(tabs[0].id,factor);
   return chrome.tabs.getZoom(tabs[0].id);
 },{url:page.url(),factor});
 // Bounded synthetic diagnostics: no query strings, bodies, cookies, tokens or external URLs.
 const classify=req=>{
   const u=new URL(req.url());
   if(![origin,api].includes(u.origin))return 'EXTERNAL_BLOCKED';
   if(!/^\/api\/[a-zA-Z0-9_./-]+$/.test(u.pathname))return 'OTHER_LOCAL';
   return u.pathname.replace(/\/\d+(?=\/|$)/g,'/:id');
 };
 page.on('requestfailed',req=>console.log('B06_UX_REQUEST_FAILED',req.method(),classify(req),req.failure()?.errorText?.match(/^net::ERR_[A-Z_]+$/)?.[0]||'FAILED'));
 page.on('response',res=>{if(res.status()>=400)console.log('B06_UX_HTTP_ERROR',res.request().method(),classify(res.request()),res.status());});
 await page.goto(origin+'/login');
 await page.locator('input[type=email]').fill('g4-a@example.com');
 await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST');
 await page.locator('button[type=submit]').first().click();const loginResponse=await login;assert.equal(loginResponse.status(),200);
 const access=(await loginResponse.json()).access_token;assert(typeof access==='string'&&access.length>0,'Real login token required');
 await page.goto(origin+'/hub?enroll=1');
 const enrollment=page.locator('[data-workstation-enrollment]');
 await enrollment.waitFor({timeout:45000});
 await enrollment.getByText('Récupération propriétaire sans code',{exact:true}).click();
 await enrollment.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
 const enroll=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST');
 await enrollment.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();
 assert.equal((await enroll).status(),200);
 await enrollment.waitFor({state:'hidden',timeout:30000});
 console.log('G4_RUNTIME_DESKTOP_LOGIN_ENROLL_PASS');
 // Real authenticated API on the browser's own enrolled cookie jar. No UI auth override.
 const headers={Authorization:'Bearer '+access};
 const hub=await ctx.request.get(api+'/api/workstation/bootstrap',{headers});assert.equal(hub.status(),200);assert.equal((await hub.json()).defaultExperience,null);
 const pin=process.env.DC_B06_SYNTH_PIN;assert(/^\d{6}$/.test(pin||''));
 const mode=await ctx.request.post(api+'/api/workstation/mode',{headers,data:{mode:'cabinet',ownerPin:pin}});
 assert.equal(mode.status(),200);assert.equal((await mode.json()).defaultExperience,'cabinet');
 const state=await ctx.request.get(api+'/api/workstation/bootstrap',{headers});assert.equal(state.status(),200);assert.equal((await state.json()).defaultExperience,'cabinet');
 console.log('B06_DESKTOP_EXPLICIT_CABINET_PASS');
 const practitionerResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/patients/'+patient+'/practitioner'&&r.request().method()==='GET'&&r.status()===200,{timeout:30000});
 await page.goto(origin+'/patients/'+patient+'?tab=radiology');
 assert.deepEqual(await (await practitionerResponse).json(),{patient_id:patient,practitioner:null});
 console.log('B06_UX_PRACTITIONER_HTTP_PASS');
 const review=page.locator('[data-b06-review]');await review.waitFor({timeout:30000});
 const image=review.getByRole('img',{name:'Capture de test non attribuée'});await image.waitFor({timeout:15000});
 await page.waitForFunction(()=>{const e=document.querySelector('[data-b06-review] img');return e&&e.complete&&e.naturalWidth>0;});
 const confirm=review.getByRole('button',{name:'Confirmer la revue synthétique'});assert(await confirm.isDisabled());
 const panelFits=()=>review.evaluate(e=>e.scrollWidth<=e.clientWidth+2&&Array.from(e.querySelectorAll('input,button')).every(x=>x.getBoundingClientRect().width<=e.clientWidth+2));
 assert(await panelFits(),'B06 panel desktop overflow');
 // Render the real theme tokens; this is not a test of preference persistence.
 const originalTheme=await page.evaluate(()=>[document.documentElement.dataset.theme??null,document.body.dataset.theme??null]);
 const setTheme=theme=>page.evaluate(value=>{for(const [i,e] of [document.documentElement,document.body].entries()){const v=value[i];if(v===null)delete e.dataset.theme;else e.dataset.theme=v;}},theme);
 const metrics=()=>page.evaluate(()=>({width:innerWidth,dpr:devicePixelRatio}));
 const palette=()=>review.evaluate(e=>({background:getComputedStyle(e).backgroundColor,foreground:getComputedStyle(e).color}));
 // Use the physical Chromium surface, not Playwright's CSS-sized screenshot at native zoom.
 const cdp=await ctx.newCDPSession(page);
 const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 const shot=async (name,anchor=review)=>{
   await anchor.evaluate(e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));
   await settle();
   if(!process.env.DC_EVIDENCE)return;
   const {data}=await cdp.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false});
   const png=Buffer.from(data,'base64');
   const m=await page.evaluate(()=>({w:innerWidth,h:innerHeight,dpr:devicePixelRatio}));
   const w=png.readUInt32BE(16),h=png.readUInt32BE(20);
   assert(Math.abs(w-m.w*m.dpr)<=2&&Math.abs(h-m.h*m.dpr)<=2,'B06 native screenshot surface size '+JSON.stringify({w,h,...m}));
   fs.writeFileSync(path.join(process.env.DC_EVIDENCE,name+'.png'),png);
   console.log('B06_UX_NATIVE_SURFACE_PASS',name,w,h);
 };
 // Horizontal geometry must include the viewport, clipping ancestors and actual text ranges.
 const viewportFit=()=>review.evaluate(root=>{
   const width=document.documentElement.clientWidth;
   const issues=[];
   const add=(kind,e)=>{if(issues.length<20)issues.push(kind+':'+e.tagName);};
   if(document.documentElement.scrollWidth>width+2)add('document-overflow',document.documentElement);
   const bounds=e=>{
     let left=0,right=width;
     for(let p=e.parentElement;p;p=p.parentElement){
       if(['hidden','clip','auto','scroll'].includes(getComputedStyle(p).overflowX)){
         const r=p.getBoundingClientRect();left=Math.max(left,r.left+p.clientLeft);right=Math.min(right,r.left+p.clientLeft+p.clientWidth);
       }
     }
     return {left,right};
   };
   const fits=(r,b)=>r.left>=b.left-2&&r.right<=b.right+2;
   for(const e of [root,...root.querySelectorAll('h2,h3,p,label,input,button,img')]){
     const r=e.getBoundingClientRect();
     if(r.width&&r.height&&!fits(r,bounds(e)))add('element-clipped',e);
   }
   const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
   while(walker.nextNode()){
     const n=walker.currentNode,e=n.parentElement;
     if(!e||!n.textContent.trim()||!e.getClientRects().length)continue;
     const range=document.createRange();range.selectNodeContents(n);
     for(const r of range.getClientRects())if(r.width&&r.height&&!fits(r,bounds(e)))add('text-clipped',e);
   }
   return {width,scrollWidth:document.documentElement.scrollWidth,issues};
 });
 const checkViewport=async label=>{
   const g=await viewportFit();console.log('B06_UX_VIEWPORT_GEOMETRY',label,JSON.stringify(g));
   assert.deepEqual(g.issues,[],'B06 viewport clipping '+label);
 };
 const checkControl=async (loc,label)=>{
   await loc.evaluate(e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));await settle();
   const result=await loc.evaluate(e=>{
     const r=e.getBoundingClientRect(),x=(r.left+r.right)/2,y=(r.top+r.bottom)/2,hit=document.elementFromPoint(x,y);
     return r.left>=-2&&r.right<=innerWidth+2&&r.top>=-2&&r.bottom<=innerHeight+2&&!!hit&&(e===hit||e.contains(hit));
   });
   assert(result,'B06 control clipped or obscured '+label);
 };
 // Resolve actual computed text/background colors in Chromium, including CSS color spaces.
 const contrast=()=>review.evaluate(root=>{
   const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
   const ctx=canvas.getContext('2d',{willReadFrequently:true});
   const color=v=>{ctx.clearRect(0,0,1,1);ctx.fillStyle='#000';ctx.fillStyle=v;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].map(x=>x/255);};
   const over=(fg,bg)=>fg.slice(0,3).map((v,i)=>v*fg[3]+bg[i]*(1-fg[3])).concat(1);
   const luminance=c=>c.slice(0,3).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
   const ratio=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
   const issues=[];let tested=0,min=Infinity;
   for(const e of root.querySelectorAll('h2,h3,p,label,button,input:not([type=checkbox])')){
     if(e.matches(':disabled')||!e.getClientRects().length)continue;
     const style=getComputedStyle(e);
     if(style.visibility==='hidden'||style.display==='none')continue;
     const ancestors=[];for(let p=e;p;p=p.parentElement)ancestors.unshift(p);
     let bg=[1,1,1,1];
     for(const p of ancestors)bg=over(color(getComputedStyle(p).backgroundColor),bg);
     const v=ratio(over(color(style.color),bg),bg),size=parseFloat(style.fontSize),weight=parseInt(style.fontWeight,10);
     const threshold=size>=24||(size>=18.666&&weight>=700)?3:4.5;
     tested++;min=Math.min(min,v);
     if(v+0.01<threshold)issues.push({tag:e.tagName,ratio:Number(v.toFixed(2)),threshold});
   }
   return {tested,min:Number(min.toFixed(2)),issues};
 });
 const checkContrast=async label=>{const c=await contrast();console.log('B06_UX_TEXT_CONTRAST',label,JSON.stringify(c));assert(c.tested>0);assert.deepEqual(c.issues,[],'B06 text contrast '+label);};
 const focusIs=loc=>loc.evaluate(e=>document.activeElement===e&&e.matches(':focus-visible'));
 // Never scroll from the harness before evaluating a focus transition.
 const expectFocus=async(loc,label)=>{
   await loc.waitFor();
   for(let i=0;i<40;i++){
     if(await focusIs(loc)){
       await settle();
       const geometry=await loc.evaluate(e=>{
         const r=e.getBoundingClientRect();
         const fullyInViewport=r.width>0&&r.height>0&&r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight;
         const exposed=[.15,.5,.85].every(x=>[.15,.5,.85].every(y=>{
           const hit=document.elementFromPoint(r.left+r.width*x,r.top+r.height*y);
           return !!hit&&(hit===e||e.contains(hit));
         }));
         return {fullyInViewport,exposed,focusVisible:document.activeElement===e&&e.matches(':focus-visible')};
       });
       console.log('B06_UX_NATURAL_FOCUS_GEOMETRY',label,JSON.stringify(geometry));
       assert(geometry.fullyInViewport&&geometry.exposed&&geometry.focusVisible,'B06 natural focus obscured '+label);
       console.log('B06_UX_TRANSITION_FOCUS_PASS',label);return;
     }
     await sleep(50);
   }
   throw Error('B06 missing visible logical focus: '+label);
 };
 const transitionContrast=async label=>{
   const previous=await page.evaluate(()=>[document.documentElement.dataset.theme??null,document.body.dataset.theme??null]);
   try{for(const theme of ['elite','dark']){
     await setTheme(theme==='elite'?['','']:['dark','dark']);await settle();
     await checkContrast(label+'-'+theme);await checkViewport(label+'-'+theme);
   }}finally{await setTheme(previous);await settle();}
 };
 const dossier=review.getByLabel('Numéro de dossier'),dob=review.getByLabel('Date de naissance (JJ/MM/AAAA)'),consent=review.getByRole('checkbox');
 assert.equal(await zoom(1),1);const initial=await metrics();
 try{
   await setTheme(['','']);const light=await palette();
   for(const theme of ['elite','dark']){
     await setTheme(theme==='elite'?['','']:['dark','dark']);
     assert.equal(await page.evaluate(()=>document.documentElement.dataset.theme),theme==='elite'?'':'dark');
     if(theme==='dark')assert.notDeepEqual(await palette(),light,'Theme tokens unchanged');
     await checkViewport(theme+'-100');
     await shot('b06-'+theme+'-native100');
     assert.equal(await zoom(2),2);
     await page.waitForFunction(base=>Math.abs(devicePixelRatio/base.dpr-2)<0.03&&Math.abs(innerWidth/base.width-0.5)<0.03,initial,{timeout:10000});
     await settle();
     assert(await panelFits(),'B06 panel overflow at native 200');
     await checkViewport(theme+'-200');
     await checkContrast(theme+'-200');
     await dossier.focus();await page.keyboard.press('Tab');assert(await focusIs(dob),'B06 date keyboard focus');
     await page.keyboard.press('Tab');assert(await focusIs(consent),'B06 consent keyboard focus');
     await page.keyboard.press('Shift+Tab');assert(await focusIs(dob),'B06 reverse keyboard focus');
     for(const [control,name] of [[dossier,'dossier'],[dob,'birth'],[consent,'consent'],[confirm,'confirm'],[review.getByRole('button',{name:'Actualiser la revue'}),'refresh']])await checkControl(control,theme+'-'+name);
     await shot('b06-'+theme+'-native200',review.getByRole('heading',{name:'1. Contrôler l’image'}));
     await shot('b06-'+theme+'-native200-identity',dossier);
     await shot('b06-'+theme+'-native200-actions',confirm);
     assert.equal(await zoom(null),2);
     console.log('B06_UX_NATIVE_ZOOM_THEME_PASS',theme,JSON.stringify(await metrics()));
     assert.equal(await zoom(1),1);
     await page.waitForFunction(base=>Math.abs(devicePixelRatio/base.dpr-1)<0.03&&Math.abs(innerWidth/base.width-1)<0.03,initial,{timeout:10000});
   }
 }finally{try{await zoom(1);}finally{await setTheme(originalTheme);}}
 await page.setViewportSize({width:1440,height:900});
 await page.waitForFunction(()=>innerWidth===1440);
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-before.png')});
 await page.setViewportSize({width:768,height:900});
 await page.waitForFunction(()=>innerWidth===768);
 assert(await panelFits(),'B06 panel 768 overflow');
 await checkViewport('768-css');
 if(process.env.DC_EVIDENCE){await review.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-768.png')});}
 await page.setViewportSize({width:1440,height:900});
 await page.waitForFunction(()=>innerWidth===1440);
 console.log('B06_UX_REFLOW_1440_768_PASS');
 // 720 CSS pixels is a responsive reflow probe, not proof of native browser zoom.
 await page.setViewportSize({width:720,height:900});
 await page.waitForFunction(()=>innerWidth===720);
 assert(await panelFits(),'B06 panel 720 overflow');
 await checkViewport('720-css');
 if(process.env.DC_EVIDENCE){await review.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-720.png')});}
 await page.setViewportSize({width:1440,height:900});
 await page.waitForFunction(()=>innerWidth===1440);
 console.log('B06_UX_REFLOW_720_PASS');
 // Real keyboard interaction, including incorrect identity and missing consent.
 await dossier.focus();await page.keyboard.type('WRONG');await page.keyboard.press('Tab');assert(await focusIs(dob));
 await page.keyboard.type('01012000');await page.keyboard.press('Tab');assert(await focusIs(consent));
 await page.keyboard.press('Space');assert(await consent.isChecked());assert(await confirm.isDisabled(),'Wrong dossier enabled confirmation');
 await page.keyboard.press('Shift+Tab');await page.keyboard.press('Shift+Tab');assert(await focusIs(dossier));
 await page.keyboard.press('Control+A');await page.keyboard.type('B06-TEST-a');assert(await confirm.isEnabled());
 await page.keyboard.press('Tab');assert(await focusIs(dob));await page.keyboard.press('Tab');assert(await focusIs(consent));
 await page.keyboard.press('Space');assert(await confirm.isDisabled(),'Unchecked consent enabled confirmation');
 await page.keyboard.press('Space');assert(await confirm.isEnabled());await page.keyboard.press('Tab');assert(await focusIs(confirm));
 console.log('B06_UX_KEYBOARD_NEGATIVE_AND_FOCUS_PASS');
 await transitionContrast('confirm-enabled');assert(await focusIs(confirm));
 const reviewed=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/imaging/acquisition/synthetic-review/'+patient&&r.request().method()==='POST');
 await page.keyboard.press('Enter');const rr=await reviewed;assert.equal(rr.status(),200);const result=await rr.json();assert.equal(result.status,'SYNTHETIC_REVIEWED');assert.equal(result.clinical_enabled,false);assert.equal(result.server_confirmed,false);
 await review.getByRole('status').waitFor();
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-review-after.png')});
 console.log('B06_ACTUAL_DESKTOP_SYNTHETIC_REVIEW_PASS');
 const transfer=review.getByRole('button',{name:'Stocker dans Media Core (test)'});
 await expectFocus(transfer,'review-to-transfer');
 await transitionContrast('reviewed');
 const isTransfer=r=>new URL(r.url()).pathname==='/api/imaging/acquisition/synthetic-review/'+patient+'/transfer'&&r.request().method()==='POST';
 const refused=page.waitForResponse(isTransfer);await page.keyboard.press('Enter');assert.equal((await refused).status(),503);
 const alert=review.getByRole('alert').filter({hasText:'Stockage synthétique non confirmé'});
 await alert.waitFor();
 await expectFocus(transfer,'transfer-refused-retry');
 assert(await transfer.isEnabled());
 assert.equal(await transfer.getAttribute('aria-describedby'),await alert.getAttribute('id'));
 await transitionContrast('transfer-refused');
 assert.equal(await review.locator('[data-b06-transfer-receipt]').count(),0);
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-media-refused.png')});
 fs.writeFileSync(path.join(root,'b06-ui-transfer-refused'),'refused',{flag:'wx'});
 // The parent verifies rollback in real PG, then restores only its test fault.
 const deadline=Date.now()+45000;
 while(!fs.existsSync(path.join(root,'b06-ui-transfer-retry'))&&Date.now()<deadline)await sleep(100);
 assert(fs.existsSync(path.join(root,'b06-ui-transfer-retry')),'B06 rollback verification timeout');
 assert(await focusIs(transfer));
 const stored=page.waitForResponse(isTransfer);await page.keyboard.press('Enter');const sr=await stored;assert.equal(sr.status(),200);
 const receipt=await sr.json();assert.equal(receipt.status,'SYNTHETIC_MEDIA_STORED');
 assert.equal(receipt.capture,result.capture);assert.equal(receipt.sha256,result.sha256);
 assert.equal(receipt.server_confirmed,false);assert.equal(receipt.clinical_enabled,false);
 const receiptStatus=review.locator('[data-b06-transfer-receipt]');
 await receiptStatus.waitFor();
 await expectFocus(receiptStatus,'transfer-success-receipt');
 await transitionContrast('transfer-stored');
 await page.keyboard.press('Tab');
 const refresh=review.getByRole('button',{name:'Actualiser la revue'});
 await expectFocus(refresh,'receipt-to-refresh');
 assert.equal(await review.getByRole('alert').count(),0,'B06 stale local error after successful retry');
 console.log('B06_UX_LOCAL_ERROR_CLEARED_PASS');
 // Do not dismiss or suppress unrelated toasts; report actual observed UI state.
 const networkToast=await page.getByText('Serveur injoignable',{exact:true}).count();
 console.log('B06_UX_NETWORK_TOAST_COUNT',networkToast);
 const retry=await ctx.request.post(api+'/api/imaging/acquisition/synthetic-review/'+patient+'/transfer',{headers,data:{capture:receipt.capture,sha256:receipt.sha256}});
 assert.equal(retry.status(),200);assert.deepEqual(await retry.json(),receipt);
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'b06-media-after.png')});
 console.log('B06_ACTUAL_DESKTOP_SYNTHETIC_TRANSFER_PASS');
 await page.goto(origin+'/patients/'+patient+'/edit');
 const editor=page.locator('[data-patient-photo-editor]');await editor.waitFor({timeout:30000});
 await editor.getByLabel('Importer une photo du patient').setInputFiles(path.join(root,'green.png'));
 const dialog=page.getByRole('dialog',{name:'Recadrer la photo'});await dialog.waitFor({timeout:15000});
 const save=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/patients/'+patient+'/photo'&&r.request().method()==='POST');
 await dialog.getByRole('button',{name:'Enregistrer la photo'}).click();
 assert.equal((await save).status(),200);await dialog.waitFor({state:'hidden'});
 await page.waitForFunction(()=>{const e=document.querySelector('[data-patient-photo-editor] img');if(!e||!e.complete||!e.naturalWidth)return false;const c=document.createElement('canvas');c.width=c.height=1;c.getContext('2d').drawImage(e,0,0,1,1);const p=c.getContext('2d').getImageData(0,0,1,1).data;return p[1]>90&&p[0]<60&&p[2]<60;},{},{timeout:30000});
 console.log('G4_RUNTIME_DESKTOP_CROP_RENDER_PASS');
 if(process.env.DC_EVIDENCE)await page.screenshot({path:path.join(process.env.DC_EVIDENCE,'g4-profile-after.png')});
}finally{await ctx.close();}
