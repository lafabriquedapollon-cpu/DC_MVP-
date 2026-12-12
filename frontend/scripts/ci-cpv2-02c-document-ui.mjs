export async function qualifyPocketDocuments({pocket,cockpit,check,shot,mark}){
 const button=cockpit.getByRole('button',{name:'Nouveau document',exact:true});
 await button.waitFor({timeout:30000});
 await shot(pocket,'cpv2-r2-cockpit-before-open');
 await button.click();
 const sheet=pocket.locator('[data-cpv2-document-sheet]');
 await sheet.waitFor();
 check('CPV2 R2 modal covers viewport and isolates app',await sheet.evaluate(e=>{const b=e.getBoundingClientRect();return e.parentElement===document.body&&Math.abs(b.left)<2&&Math.abs(b.top)<2&&Math.abs(b.width-innerWidth)<2&&Math.abs(b.height-innerHeight)<2&&[...document.body.children].filter(x=>x!==e&&x instanceof HTMLElement).every(x=>x.inert)}));
 await sheet.getByRole('button',{name:'Fermer',exact:true}).focus();await pocket.keyboard.press('Shift+Tab');
 check('CPV2 R2 keyboard focus trapped',await sheet.evaluate(e=>e.contains(document.activeElement)));
 const hashes={};
 await sheet.getByRole('button',{name:'Document libre',exact:true}).click();
 const themeAction=sheet.getByRole('button',{name:'Enregistrer et prévisualiser'});
 await themeAction.waitFor({timeout:30000});
 await pocket.waitForFunction(()=>[...document.querySelectorAll('[data-cpv2-document-sheet] button')].some(b=>b.textContent==='Enregistrer et prévisualiser'&&!b.disabled));
 const originalTheme=await pocket.evaluate(()=>document.documentElement.getAttribute('data-theme'));
 for(const theme of ['default','emerald','rose','prestige','ocean','graphite','dark','high-contrast']){
  await pocket.evaluate(t=>document.documentElement.setAttribute('data-theme',t),theme);
  await pocket.waitForTimeout(500);
  const contrast=await sheet.evaluate(e=>{
   const dialog=e.querySelector('[role=dialog]'),btn=e.querySelector('button');
   const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
   function rgb(color){ctx.fillStyle='#000';ctx.fillStyle=color;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3);}
   function lum(color){return rgb(color).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);}
   function ratio(a,b){const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
   const style=getComputedStyle(dialog),primary=[...e.querySelectorAll('button')].find(b=>b.textContent==='Enregistrer et prévisualiser');
   const action=getComputedStyle(primary);
   return {body:ratio(style.color,style.backgroundColor),action:ratio(action.color,action.backgroundColor),button:ratio(getComputedStyle(btn).color,style.backgroundColor)};
  });
  check('CPV2 R2 theme '+theme+' contrast',Object.values(contrast).every(v=>v>=4.5),contrast);
  await shot(pocket,'cpv2-r27-theme-'+theme);
 }
 await pocket.evaluate(t=>t===null?document.documentElement.removeAttribute('data-theme'):document.documentElement.setAttribute('data-theme',t),originalTheme);
 await sheet.getByRole('button',{name:'Retour aux types'}).click();

 if(process.env.DC_R5_MODE==='native'){
 // R5: actual Chrome browser zoom, not CSS zoom, text-only zoom or CDP pinch.
 // The runner uses an isolated Xvfb display and a headed Chrome process.
 const {execFileSync}=await import('node:child_process');
 const xdo=(...args)=>execFileSync('xdotool',args,{timeout:8000,encoding:'utf8',stdio:'pipe'}).trim();
 const key=(...args)=>xdo('key','--clearmodifiers',...args);
 const metrics=()=>pocket.evaluate(()=>({width:innerWidth,outerWidth,outerHeight,dpr:devicePixelRatio,scale:visualViewport.scale,focus:document.hasFocus()}));
 const fits=()=>sheet.evaluate(e=>{const q=e.querySelector('[role=dialog]');return q.scrollWidth<=q.clientWidth+1&&[...q.querySelectorAll('button,input,textarea,select')].every(b=>{const r=b.getBoundingClientRect();return r.left>=-1&&r.right<=innerWidth+1;});});
 const oldTitle=await pocket.evaluate(()=>{const title=document.title;document.title='DC_R5_NATIVE_ZOOM_PROBE';return title;});
 try {
  await pocket.bringToFront();
  const ids=xdo('search','--sync','--onlyvisible','--name','DC_R5_NATIVE_ZOOM_PROBE').split(/\s+/);
  if(ids.length!==1)throw new Error('Native zoom window not unique');
  const windowId=ids[0];
  // Capture physical pixels directly from the isolated X display, independent of Playwright clipping.
  const nativeShot=name=>execFileSync(process.env.DC_PYTHON,['-c',
    'import os,sys; from PIL import ImageGrab; ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(os.path.join(os.environ["DC_EVIDENCE"],sys.argv[1]+".png"))',name],
    {timeout:10000,stdio:'pipe'});

  xdo('windowactivate','--sync',windowId);
  xdo('windowsize','--sync',windowId,'860','900');
  xdo('windowfocus','--sync',windowId);
  key('ctrl+0');
  await pocket.waitForTimeout(600);
  console.log('CPV2_R5_NATIVE_PREFLIGHT '+JSON.stringify(await metrics()));
  await pocket.waitForFunction(()=>document.hasFocus()&&innerWidth>=800&&innerWidth<=900,null,{timeout:10000});
  const before=await metrics();
  if(pocket.viewportSize()!==null)throw new Error('Native zoom requires non-emulated viewport');
  check('CPV2 R5 native browser 100 baseline',before.focus&&Math.abs(before.scale-1)<.01,before);
  await shot(pocket,'cpv2-r5-native100-types');
  nativeShot('cpv2-r53-screen-native100-types');
  for(let i=0;i<5;i++){key('ctrl+equal');await pocket.waitForTimeout(250);}
  console.log('CPV2_R5_NATIVE_ZOOM_METRICS '+JSON.stringify(await metrics()));
  await pocket.waitForFunction(base=>Math.abs(devicePixelRatio/base.dpr-2)<.03&&Math.abs(innerWidth/base.width-.5)<.03&&Math.abs(visualViewport.scale-1)<.01,before,{timeout:10000});
  const after=await metrics();
  check('CPV2 R5 native browser 200 verified',after.focus&&Math.abs(after.dpr/before.dpr-2)<.03&&Math.abs(after.width/before.width-.5)<.03&&Math.abs(after.scale-1)<.01,{before,after});
  check('CPV2 R5 native 200 types fit',await fits());
  await shot(pocket,'cpv2-r5-native200-types');
  nativeShot('cpv2-r53-screen-native200-types');
  await sheet.getByRole('button',{name:'Document libre',exact:true}).click();
  await themeAction.waitFor();
  check('CPV2 R5 native 200 editor fit',await fits());
  await shot(pocket,'cpv2-r5-native200-editor');
  nativeShot('cpv2-r53-screen-native200-editor');
  await sheet.getByRole('button',{name:'Retour aux types'}).click();
 } finally {
  key('ctrl+0');
  await pocket.waitForTimeout(300);
  await pocket.evaluate(t=>{document.title=t;},oldTitle);
  await pocket.setViewportSize({width:390,height:844});
 }
 }
 await pocket.setViewportSize({width:320,height:844});
 const oldSize=await pocket.evaluate(()=>{const old=document.documentElement.style.fontSize;document.documentElement.style.fontSize='200%';return old;});
 check('CPV2 R2 200 percent text reflow',await sheet.evaluate(e=>{const q=e.querySelector('[role=dialog]'),h=q.querySelector('header');return q.scrollWidth<=q.clientWidth+1&&h.getBoundingClientRect().height<=q.clientHeight*.4&&[...q.querySelectorAll('button')].every(b=>b.scrollWidth<=b.clientWidth+1)}));
 await shot(pocket,'cpv2-r27-text200');
 await pocket.evaluate(v=>document.documentElement.style.fontSize=v,oldSize);
 await pocket.setViewportSize({width:390,height:844});
 for(const [kind,label] of [['libre','Document libre'],['certificat','Certificat'],['ordonnance','Ordonnance'],['devis','Devis'],['honoraires','Note d’honoraires']]){
  await sheet.getByRole('button',{name:label,exact:true}).click();
  const save=sheet.getByRole('button',{name:'Enregistrer et prévisualiser'});
  await save.waitFor();
  await pocket.waitForFunction(()=>{const b=[...document.querySelectorAll('[data-cpv2-document-sheet] button')].find(x=>x.textContent==='Enregistrer et prévisualiser');return b&&!b.disabled;});
  if(kind==='libre'){await sheet.getByLabel('Titre',{exact:true}).fill('CI-SYNTHETIC Document');await sheet.getByRole('textbox',{name:'Contenu',exact:true}).fill('Synthetic qualification only');}
  if(kind==='ordonnance'){await sheet.getByLabel('Médicament 1').fill('SYNTHETIC ONLY');await sheet.getByLabel('Dosage').fill('TEST');await sheet.getByLabel('Forme').fill('TEST');await sheet.getByRole('textbox',{name:'Posologie',exact:true}).fill('SYNTHETIC ONLY');}
  if(kind==='devis'||kind==='honoraires'){await sheet.getByLabel('Acte 1').fill('SYNTHETIC ONLY');await sheet.getByLabel('Montant MAD').fill('100');}
  await save.click();
  const preview=sheet.locator('[data-cpv2-preview-hash]');await preview.waitFor({timeout:30000});
  await sheet.getByRole('button',{name:'Retour aux types'}).click();
  await sheet.getByRole('button',{name:label,exact:true}).click();
  await save.waitFor();
  await pocket.waitForFunction(()=>{const b=[...document.querySelectorAll('[data-cpv2-document-sheet] button')].find(x=>x.textContent==='Enregistrer et prévisualiser');return b&&!b.disabled;});
  if(kind==='libre'){check('CPV2 R2 '+kind+' restored',await sheet.getByLabel('Titre',{exact:true}).inputValue()==='CI-SYNTHETIC Document'&&await sheet.getByRole('textbox',{name:'Contenu',exact:true}).inputValue()==='Synthetic qualification only');await sheet.getByRole('textbox',{name:'Contenu',exact:true}).fill('Synthetic qualification revision 2');}
  if(kind==='certificat'){check('CPV2 R2 '+kind+' restored',await sheet.getByLabel('Nature').inputValue()==='Certificat de Présence');await sheet.getByLabel('Nature').selectOption('Certificat médical');await sheet.getByRole('textbox',{name:'Contenu',exact:true}).fill('SYNTHETIC ONLY revision 2');}
  if(kind==='ordonnance'){check('CPV2 R2 '+kind+' restored',await sheet.getByLabel('Médicament 1').inputValue()==='SYNTHETIC ONLY');await sheet.getByRole('textbox',{name:'Posologie',exact:true}).fill('SYNTHETIC ONLY revision 2');}
  if(kind==='devis'||kind==='honoraires'){check('CPV2 R2 '+kind+' restored',await sheet.getByLabel('Montant MAD').inputValue()==='100');await sheet.getByLabel('Montant MAD').fill('120');}
  await save.click();await preview.waitFor({timeout:30000});
  check('CPV2 R2 '+kind+' updated revision 2',await preview.getByText('Aperçu exact · version 2',{exact:true}).count()===1);
  const expected=await preview.getAttribute('data-cpv2-preview-hash');hashes[kind]=expected;
  await pocket.waitForFunction(()=>{const imgs=[...document.querySelectorAll('[data-cpv2-preview-hash] img')];return imgs.length>0&&imgs.every(i=>i.complete&&i.naturalWidth>0);});
  check('CPV2 R2 '+kind+' PDF page real',await preview.locator('img').count()>0);
  const confirm=sheet.getByRole('button',{name:'Confirmer le contenu'});
  check('CPV2 R2 '+kind+' explicit review required',await confirm.isDisabled());
  await sheet.getByRole('checkbox').check();await confirm.click();
  await sheet.getByRole('button',{name:'Émettre et archiver (LAB)'}).click();
  const download=sheet.getByRole('button',{name:'Vérifier et télécharger le PDF'});await download.waitFor({timeout:30000});
  check('CPV2 R2 '+kind+' issued state accurate',await preview.getByText('Document archivé · version 2',{exact:true}).isVisible()&&await preview.getByText(/aperçu non émis/).count()===0);
  const pending=pocket.waitForEvent('download');await download.click();const file=await pending;
  const fs=await import('node:fs');const crypto=await import('node:crypto');
  check('CPV2 R2 '+kind+' archive exact download',crypto.createHash('sha256').update(fs.readFileSync(await file.path())).digest('hex')===expected);
  await shot(pocket,'cpv2-r2-'+kind+'-after');
  await sheet.getByRole('button',{name:'Retour aux types'}).click();
 }
 for(const width of [320,390]){
  await pocket.setViewportSize({width,height:844});
  check('CPV2 R2 width '+width+' no horizontal overflow',await sheet.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
  await shot(pocket,'cpv2-r2-types-'+width);
 }
 await pocket.setViewportSize({width:390,height:844});
 await sheet.getByRole('button',{name:'Fermer',exact:true}).click();
 check('CPV2 R2 return focus',await button.evaluate(e=>e===document.activeElement));
 await button.click();await sheet.waitFor();
 await sheet.getByRole('button',{name:'Document libre',exact:true}).click();
 const stored=sheet.getByRole('button',{name:'Vérifier et télécharger la version 2'});
 await stored.waitFor({timeout:30000});const pending=pocket.waitForEvent('download');await stored.click();const recovered=await pending;
 const fs=await import('node:fs');const crypto=await import('node:crypto');
 check('CPV2 R2 archived PDF reopened',crypto.createHash('sha256').update(fs.readFileSync(await recovered.path())).digest('hex')===hashes.libre);
 await shot(pocket,'cpv2-r2-reopened-archive');
 await sheet.getByRole('button',{name:'Fermer',exact:true}).click();
 mark('CPV2 R2 actual Pocket five-document flow complete');
 await cockpit.getByRole('button',{name:'Tous les patients'}).click();
 const search=pocket.locator('[data-mobile-patient-search]');
 await search.getByPlaceholder('Nom, téléphone ou n° dossier').fill('Fixtureadvanced');
 await search.getByRole('button').filter({hasText:/Fixtureadvanced/i}).first().click();
 await cockpit.getByRole('heading',{name:/Fixtureadvanced/i}).waitFor();
 await cockpit.getByRole('button',{name:'Nouveau document',exact:true}).click();
 await sheet.getByRole('button',{name:'Document libre',exact:true}).click();
 const readOnly=sheet.getByRole('button',{name:'Relire le brouillon existant'});
 await readOnly.waitFor({timeout:30000});
 const advancedStatus=sheet.getByText(/Brouillon Desktop avancé v1/);
 await advancedStatus.waitFor({timeout:30000});
 await pocket.waitForFunction(()=>[...document.querySelectorAll('[data-cpv2-document-sheet] button')].some(b=>b.textContent==='Relire le brouillon existant'&&!b.disabled));
 const readonlyState={statusVisible:await advancedStatus.isVisible(),textboxes:await sheet.getByRole('textbox').count(),inputs:await sheet.locator('input,textarea,select').count(),saveButtons:await sheet.getByRole('button',{name:'Enregistrer et prévisualiser'}).count(),readEnabled:await readOnly.isEnabled()};
 check('CPV2 R2 advanced draft read-only',readonlyState.statusVisible&&readonlyState.textboxes===0&&readonlyState.inputs===0&&readonlyState.saveButtons===0&&readonlyState.readEnabled,readonlyState);
 await shot(pocket,'cpv2-r28-advanced-readonly');
 await readOnly.click();
 await sheet.locator('[data-cpv2-preview-hash]').waitFor();
 check('CPV2 R2 advanced draft exact revision retained',await sheet.getByText('Aperçu exact · version 1',{exact:true}).isVisible());
 await shot(pocket,'cpv2-r27-advanced-draft');
 await sheet.getByRole('button',{name:'Fermer',exact:true}).click();
}
