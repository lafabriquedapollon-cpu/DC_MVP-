export async function qualifyPocketDocuments({pocket,cockpit,check,shot,mark}){
 const button=cockpit.getByRole('button',{name:'Nouveau document',exact:true});
 await button.waitFor({timeout:30000});
 await shot(pocket,'cpv2-r2-cockpit-before-open');
 await button.click();
 const sheet=pocket.locator('[data-cpv2-document-sheet]');
 await sheet.waitFor();
 for(const [kind,label] of [['libre','Document libre'],['certificat','Certificat'],['ordonnance','Ordonnance'],['devis','Devis'],['honoraires','Note d’honoraires']]){
  await sheet.getByRole('button',{name:label,exact:true}).click();
  const save=sheet.getByRole('button',{name:'Enregistrer et prévisualiser'});
  await save.waitFor();
  await pocket.waitForFunction(()=>{const b=[...document.querySelectorAll('[data-cpv2-document-sheet] button')].find(x=>x.textContent==='Enregistrer et prévisualiser');return b&&!b.disabled;});
  if(kind==='libre'){await sheet.getByLabel('Titre',{exact:true}).fill('CI-SYNTHETIC Document');await sheet.getByLabel('Contenu',{exact:true}).fill('Synthetic qualification only');}
  if(kind==='ordonnance'){await sheet.getByLabel('Médicament 1').fill('SYNTHETIC ONLY');await sheet.getByLabel('Dosage').fill('TEST');await sheet.getByLabel('Forme').fill('TEST');await sheet.getByLabel('Posologie').fill('SYNTHETIC ONLY');}
  if(kind==='devis'||kind==='honoraires'){await sheet.getByLabel('Acte 1').fill('SYNTHETIC ONLY');await sheet.getByLabel('Montant MAD').fill('100');}
  await save.click();
  const preview=sheet.locator('[data-cpv2-preview-hash]');await preview.waitFor({timeout:30000});
  const expected=await preview.getAttribute('data-cpv2-preview-hash');
  await pocket.waitForFunction(()=>{const imgs=[...document.querySelectorAll('[data-cpv2-preview-hash] img')];return imgs.length>0&&imgs.every(i=>i.complete&&i.naturalWidth>0);});
  check('CPV2 R2 '+kind+' PDF page real',await preview.locator('img').count()>0);
  const confirm=sheet.getByRole('button',{name:'Confirmer le contenu'});
  check('CPV2 R2 '+kind+' explicit review required',await confirm.isDisabled());
  await sheet.getByRole('checkbox').check();await confirm.click();
  await sheet.getByRole('button',{name:'Émettre et archiver (LAB)'}).click();
  const download=sheet.getByRole('button',{name:'Vérifier et télécharger le PDF'});await download.waitFor({timeout:30000});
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
 mark('CPV2 R2 actual Pocket five-document flow complete');
}
