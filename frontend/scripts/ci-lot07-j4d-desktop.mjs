// Actual built Digital Crown Desktop, same login/Hub enrollment pattern as G4.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const root=process.env.DC_LOT07_DEV_V2_ROOT;
const origin='http://127.0.0.1:5173', api='http://127.0.0.1:8008';
assert(process.env.GITHUB_ACTIONS==='true' && process.env.RUNNER_ENVIRONMENT==='github-hosted' && root);
const req=createRequire(path.join(process.env.DC_G4_BROWSER,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.61.0');
const {chromium}=req('playwright-core');
const launchOnly=process.argv.includes('--launch-only');
let stage='launch';
let browser;
try {
  // Use the pinned Playwright distribution from the private job directory.
  const browserRoot=path.join(process.env.DC_G4_BROWSER,'browsers');
  const privateRoot=fs.statSync(process.env.DC_G4_BROWSER);
  assert(privateRoot.isDirectory()&&privateRoot.uid===process.getuid()&&(privateRoot.mode&0o077)===0);
  assert.equal(process.env.PLAYWRIGHT_BROWSERS_PATH,browserRoot);
  const executablePath=chromium.executablePath();
  assert(executablePath.startsWith(browserRoot+'/'));
  stage='binary-metadata';
  const resolved=fs.realpathSync(executablePath);
  const binary=fs.statSync(executablePath);
  // Numeric metadata only; do not emit resolved paths or environment values.
  console.log('J4D_CHROME_BINARY_METADATA',JSON.stringify({
    samePath:resolved===executablePath,regularFile:binary.isFile(),
    ownerUid:binary.uid,mode:(binary.mode&0o7777).toString(8)
  }));
  stage='binary-path';
  assert.equal(resolved,executablePath);
  stage='binary-type';
  assert(binary.isFile());
  stage='binary-owner';
  assert.equal(binary.uid,process.getuid());
  stage='binary-permissions';
  assert.equal(binary.mode&0o022,0);
  stage='binary-parent-permissions';
  for(let dir=path.dirname(executablePath);dir.startsWith(browserRoot);dir=path.dirname(dir)){
    const st=fs.statSync(dir);
    assert(st.isDirectory()&&st.uid===process.getuid()&&(st.mode&0o022)===0);
    assert.equal(fs.realpathSync(dir),dir);
  }
  stage='binary-executable';
  fs.accessSync(executablePath,fs.constants.X_OK);
  console.log('J4D_SYSTEM_CHROME_EXECUTABLE_PASS');
  stage='launch';
  browser=await chromium.launch({executablePath,headless:true,chromiumSandbox:true,
    args:['--disable-background-networking','--disable-sync','--no-proxy-server','--lang=en-US']});
  const version=browser.version();
  assert(/^\d+\.\d+\.\d+\.\d+$/.test(version));
  console.log('J4D_CHROMIUM_LAUNCH_PASS',version);
  stage='sandbox-proof';
  const sandboxPage=await browser.newPage({locale:'en-US'});
  try {
    await sandboxPage.goto('chrome://sandbox/',{waitUntil:'domcontentloaded',timeout:10000});
    const status=await sandboxPage.locator('body').innerText({timeout:10000});
    const pid=/PID namespaces\s+Yes\b/i.test(status);
    const network=/Network namespaces\s+Yes\b/i.test(status);
    const seccomp=/Seccomp-BPF sandbox\s+Yes\b/i.test(status);
    console.log('J4D_SANDBOX_STATUS',Number(pid),Number(network),Number(seccomp));
    assert(pid&&network&&seccomp);
    console.log('J4D_ACTIVE_SANDBOX_PASS');
  } finally { await sandboxPage.close(); }
  stage='preflight';
  if(launchOnly) {
    const page=await browser.newPage();
    await page.setContent('<main>J4D synthetic browser check</main>');
    assert.equal(await page.locator('main').textContent(),'J4D synthetic browser check');
    await page.close();
    console.log('J4D_BROWSER_PREFLIGHT_PASS');
  } else {
  const cases=JSON.parse(fs.readFileSync(path.join(root,'cases.json'),'utf8'));
  assert.equal(cases.length,3);
  const ctx=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
  await ctx.route('**/*',r=>[origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
  const page=await ctx.newPage();
  stage='login';
  await page.goto(origin+'/login');
  await page.locator('input[type=email]').fill('j4d-owner@example.com');
  await page.locator('input[type=password]').fill(process.env.DC_SYNTH_PASSWORD);
  const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login'&&r.request().method()==='POST');
  await page.locator('button[type=submit]').first().click();
  const loginResponse=await login;assert.equal(loginResponse.status(),200);
  const access=(await loginResponse.json()).access_token;
  assert(typeof access==='string'&&access.length>0);
  stage='enrollment';
  await page.goto(origin+'/hub?enroll=1');
  const enrollment=page.locator('[data-workstation-enrollment]');
  await enrollment.waitFor({timeout:45000});
  await enrollment.getByText('Récupération propriétaire sans code',{exact:true}).click();
  await enrollment.getByLabel('Mot de passe du compte propriétaire').fill(process.env.DC_SYNTH_PASSWORD);
  const enroll=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/workstation/enroll'&&r.request().method()==='POST');
  await enrollment.getByRole('button',{name:'Réenregistrer le poste',exact:true}).click();
  assert.equal((await enroll).status(),200);
  await enrollment.waitFor({state:'hidden',timeout:30000});
  const headers={Authorization:'Bearer '+access};
  const mode=await ctx.request.post(api+'/api/workstation/mode',{headers,data:{mode:'cabinet',ownerPin:process.env.DC_SYNTH_PIN}});
  assert.equal(mode.status(),200);
  console.log('J4D_BROWSER_LOGIN_ENROLL_PASS');
  stage='workspace-patient';
  const patientPath='/api/patients/'+cases[0].patient;
  const profile=page.waitForResponse(r=>new URL(r.url()).pathname===patientPath&&r.request().method()==='GET',{timeout:30000});
  await page.goto(origin+'/patients/'+cases[0].patient+'?tab=radiology&radioTab=cephalo');
  const patientResponse=await profile;
  console.log('J4D_BROWSER_PATIENT_STATUS',patientResponse.status());
  assert.equal(patientResponse.status(),200);
  const patientData=await patientResponse.json();
  assert.equal(patientData.id,cases[0].patient);
  assert.equal(patientData.dossier?.is_ortho_active,true);
  stage='workspace';
  await page.locator('[data-ortho-workspace-title]').waitFor({timeout:45000});
  console.log('J4D_BROWSER_WORKSPACE_PASS');
  for (const c of cases) {
    stage='history-open_'+c.variant;
    const dto=JSON.parse(fs.readFileSync(path.join(root,'api-'+c.study+'.json'),'utf8'));
    const detailPath='/api/ia/analyses/'+c.study;
    const endpoint=detailPath+'/dev-candidate-v2';
    let candidateResponse;
    const observe=r=>{
      if(r.request().method()!=='GET') return;
      const pathname=new URL(r.url()).pathname;
      const kinds=new Map([
        ['/api/ia/patients/'+c.patient+'/cephalo-analyses','history'],
        ['/api/ia/patients/'+c.patient+'/cephalo-trash','trash'],
        [detailPath,'detail'],[endpoint,'candidate']]);
      if(kinds.has(pathname)) console.log('J4D_BROWSER_STUDY_HTTP',c.variant,kinds.get(pathname),r.status());
      if(pathname===endpoint&&r.status()===200) candidateResponse=r;
    };
    page.on('response',observe);
    await page.getByRole('button',{name:'Historique',exact:true}).click();
    stage='history-row_'+c.variant;
    const study=page.locator('[data-cephalo-history-analysis-id="'+c.study+'"]');
    await study.waitFor({timeout:30000});
    console.log('J4D_BROWSER_HISTORY_ROW_PASS',c.variant);
    stage='study-detail_'+c.variant;
    const [detail]=await Promise.all([
      page.waitForResponse(r=>new URL(r.url()).pathname===detailPath&&r.request().method()==='GET',{timeout:30000}),
      study.click()
    ]);
    if(detail.status()===409){
      let tag='OTHER';
      try {
        if((await detail.json()).detail==='Agenda occupé par une autre opération. Vérifiez le rendez-vous avant de réessayer.') tag='DB_BUSY';
      } catch {}
      console.log('J4D_BROWSER_DETAIL_CONFLICT',c.variant,tag);
    }
    assert.equal(detail.status(),200);
    const loaded=await detail.json();
    assert.equal(loaded.id,c.study);
    assert.equal(loaded.angles_data?._evidence_graph_v1?.schema_version,'CEPHALO_EVIDENCE_V1');
    assert.equal(loaded.angles_data?._evidence_graph_v1?.revision,c.revision);
    stage='study-selected_'+c.variant;
    await page.locator('[data-cephalo-selected-analysis-id="'+c.study+'"]').waitFor({timeout:30000});
    console.log('J4D_BROWSER_STUDY_SELECTED_PASS',c.variant);
    stage='candidate-panel_'+c.variant;
    const panel=page.locator('[data-lot07-dev-candidate]');
    await panel.waitFor({timeout:30000});
    stage='candidate-render_'+c.variant;
    await panel.locator('[data-lot07-variant="'+c.variant+'"]').waitFor({timeout:30000});
    assert(candidateResponse);
    assert.deepEqual(await candidateResponse.json(),dto);
    page.off('response',observe);
    const values=await panel.locator('[data-lot07-v2-row]').evaluateAll(rows=>rows.map(e=>({
      method:e.getAttribute('data-lot07-v2-row'),display:e.querySelector('[data-lot07-v2-value]')?.textContent})));
    assert.deepEqual(values,dto.rows.map(r=>({method:r.candidate_method_id,display:r.display})));
    assert((await panel.innerText()).includes(dto.notice));
    stage='pdf_'+c.variant;
    const pdfResponse=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint+'/pdf'&&r.status()===200,{timeout:30000});
    await panel.getByRole('button',{name:'Préparer l’aperçu PDF',exact:true}).click();
    const pdf=await pdfResponse;
    assert.equal(pdf.headers()['x-dc-candidate-sha256'],dto.presentation_sha256);
    const link=panel.getByRole('link',{name:'Ouvrir l’aperçu PDF',exact:true});
    await link.waitFor({timeout:15000});
    assert((await link.getAttribute('href')).startsWith('blob:'));
    fs.writeFileSync(path.join(root,'browser-'+c.study+'.pdf'),await pdf.body());
    await panel.scrollIntoViewIfNeeded();
    assert(await panel.evaluate(e=>e.scrollWidth<=e.clientWidth+2));
    await page.screenshot({path:path.join(process.env.DC_EVIDENCE,c.variant+'-desktop.png')});
    console.log('J4D_BROWSER_API_UI_PDF_PASS',c.variant);
  }
  await ctx.close();
  }
} catch (e) {
  const msg=String(e?.message||'').toLowerCase();
  const tags=[
    ['no usable sandbox','NO_USABLE_SANDBOX'],
    ['failed to move to new namespace','NAMESPACE_FAILURE'],
    ['operation not permitted','OPERATION_NOT_PERMITTED'],
    ['permission denied','PERMISSION_DENIED'],
    ['error while loading shared libraries','NATIVE_LIBRARY'],
    ['executable doesn\'t exist','EXECUTABLE_MISSING'],
    ['segmentation fault','SEGFAULT'],
    ['sigtrap','SIGTRAP'],
    ['target page, context or browser has been closed','BROWSER_CLOSED']
  ];
  const matches=tags.filter(([phrase])=>msg.includes(phrase)).map(([,tag])=>tag);
  console.log('J4D_BROWSER_FAILURE',stage,e?.name||'Error',matches.join(',')||'UNCLASSIFIED');
  process.exitCode=1;
} finally { if(browser)await browser.close(); }
