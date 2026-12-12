// Real Desktop photo editor, no request mocks or injected auth.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import path from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
const root=process.env.DC_G4_ROOT;
const patient=Number(process.env.DC_G4_PATIENT);
const origin='http://127.0.0.1:5173',api='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true'&&root&&Number.isSafeInteger(patient));
const req=createRequire(path.join(process.env.DC_G4_BROWSER,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
for(let i=0;i<60;i++){try{if((await fetch(origin+'/login')).ok)break;}catch{}await sleep(500);}
const browser=await chromium.launch({executablePath:process.env.DC_G4_CHROME,headless:true,args:['--no-sandbox','--disable-background-networking','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
try{
 const ctx=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
 await ctx.route('**/*',r=>[origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const page=await ctx.newPage();
 await page.goto(origin+'/login');
 await page.locator('input[type=email]').fill('g4-a@example.com');
 await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
 const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST');
 await page.locator('button[type=submit]').first().click();assert.equal((await login).status(),200);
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
}finally{await browser.close();}
