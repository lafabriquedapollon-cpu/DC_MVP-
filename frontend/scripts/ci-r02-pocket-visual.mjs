// CI-only WebKit: native UI pairing, no storage/session injection or response mocks.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {createRequire} from 'node:module';

const tools=process.env.DC_POCKET_BROWSER_TOOLS;
const evidence=process.env.DC_POCKET_VISUAL_EVIDENCE;
const req=createRequire(path.join(tools,'package.json'));
assert.equal(req('playwright-core/package.json').version,'1.64.1');
const {webkit}=req('playwright-core');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
assert.equal(input.origin,'https://digitalcrown.local:8005');
assert.match(input.proxy,/^http:\/\/127\.0\.0\.1:\d+$/);
const {origin,proxy}=input;
let phase='LAUNCH',browser,context;
const readStatuses=new Map();
const requiredReads=new Map([['/api/mobile/passkey/status','PASSKEY'],['/api/mobile/capabilities','RIGHTS'],['/api/mobile/snapshot','SNAPSHOT']]);
const marker=s=>console.log('R02_POCKET_VISUAL_'+s);
try {
  browser=await webkit.launch({headless:true,proxy:{server:proxy}});
  context=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:false,
    deviceScaleFactor:1,ignoreHTTPSErrors:false,serviceWorkers:'allow',locale:'fr-FR'});
  const page=await context.newPage();
  if(input.mode==='untrusted'){
    phase='UNTRUSTED_TLS';
    let refused=false;
    try {await page.goto(origin+'/_pocket/entry',{timeout:15000});}
    catch(e){refused=/certificate|SSL|TLS/i.test(String(e));}
    assert(refused);
    marker('UNTRUSTED_TLS_PASS');
  } else if(input.mode==='trusted'){
    phase='TRUSTED_TLS';
    assert.equal((await page.goto(origin+'/_pocket/entry',{timeout:15000})).status(),200);
    assert(await page.evaluate(()=>window.isSecureContext&&!!crypto.subtle));
    marker('TRUSTED_TLS_PASS');
  } else {
    assert.equal(input.mode,'paired');
    assert.match(input.pin,/^\d{6}$/);
    assert.match(input.capability,/^[A-Za-z0-9_-]{43}$/);
    let externalRequests=0,pageErrors=0;
    await context.route('**/*',async route=>{
      const u=new URL(route.request().url());
      if(['https:','http:'].includes(u.protocol)&&u.origin!==origin){
        externalRequests++; await route.abort();
      } else await route.continue();
    });
    context.on('request',r=>{
      const u=new URL(r.url());
      if(['http:','https:'].includes(u.protocol)&&u.origin!==origin)externalRequests++;
    });
    page.on('pageerror',()=>pageErrors++);
    const seen=new Set();
    page.on('response',r=>{
      const u=new URL(r.url());
      if(u.origin===origin){
        if(r.status()===200)seen.add(u.pathname);
        if(requiredReads.has(u.pathname))readStatuses.set(u.pathname,r.status());
      }
    });
    phase='PROXY_DENIAL';
    const denied=await new Promise((resolve,reject)=>{
      const u=new URL(proxy);
      const request=http.request({hostname:u.hostname,port:u.port,method:'CONNECT',path:'example.invalid:443'});
      request.on('connect',(res,socket)=>{socket.destroy();resolve(res.statusCode);});
      request.on('error',reject);request.setTimeout(5000,()=>request.destroy());request.end();
    });
    assert.equal(denied,403);
    marker('PROXY_DENIAL_PASS');
    phase='ANONYMOUS';
    assert.equal((await page.goto(origin+'/mobile/dashboard',{timeout:15000})).status(),403);
    assert.equal((await page.goto(origin+'/_pocket/entry',{timeout:15000})).status(),200);
    assert(await page.evaluate(()=>window.isSecureContext&&!!crypto.subtle));
    phase='ADMISSION';
    await page.locator('#capability').fill(input.capability);
    const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/_pocket/admit',{timeout:15000});
    await page.getByRole('button',{name:'Continuer',exact:true}).click();
    assert.equal((await admitted).status(),204);
    await page.waitForURL(origin+'/mobile/onboarding',{timeout:30000});
    phase='READ_DENIAL';
    const refused=await page.evaluate(async()=>Promise.all([
      fetch('/api/mobile/snapshot?target_date=2026-12-17',{cache:'no-store'}).then(r=>r.status),
      fetch('/api/mobile/capabilities',{cache:'no-store'}).then(r=>r.status),
      fetch('/api/auth/login',{cache:'no-store'}).then(r=>r.status)
    ]));
    assert.deepEqual(refused,[401,401,404]);
    marker('READ_DENIAL_PASS');
    const code=page.getByLabel("Code d'appairage à 6 chiffres");
    const submit=page.getByRole('button',{name:"Valider le code d'appairage"});
    await code.waitFor({state:'visible',timeout:30000});
    assert(await page.evaluate(()=>window.isSecureContext&&!!navigator.serviceWorker&&!!crypto.subtle));
    assert.equal(await page.evaluate(()=>/iphone|ipad|ipod/i.test(navigator.userAgent)),false);
    const shots=[];
    let navigationLabelChecks=0;
    async function assertNavigationLabels(singleLine){
      const nav=page.locator('[data-mobile-bottom-nav]');
      await nav.waitFor({state:'visible'});
      const result=await nav.evaluate(async (el,singleLine)=>{
        const expected=['Aujourd’hui','Agenda','Actions','Patients','Plus'];
        const tabs=Array.from(el.querySelectorAll('[data-mobile-nav-item]'));
        const issues=[];
        const previous=el.scrollLeft;
        for(let i=0;i<tabs.length;i++){
          const tab=tabs[i],label=tab.lastElementChild;
          tab.scrollIntoView({block:'nearest',inline:'center',behavior:'instant'});
          await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
          if(!label||label.textContent!==expected[i]){issues.push('label-'+i);continue;}
          const range=document.createRange();range.selectNodeContents(label);
          const lines=Array.from(range.getClientRects()).filter(r=>r.width>0&&r.height>0);
          const bounds=tab.getBoundingClientRect(),clip=el.getBoundingClientRect();
          const contained=lines.length>0&&lines.every(r=>r.left>=Math.max(bounds.left,clip.left)-1&&r.right<=Math.min(bounds.right,clip.right)+1&&r.top>=Math.max(bounds.top,clip.top)-1&&r.bottom<=Math.min(bounds.bottom,clip.bottom)+1);
          if(!contained||bounds.width<44||bounds.height<44||(singleLine&&lines.length!==1))issues.push('geometry-'+i);
        }
        el.scrollLeft=previous;
        if(tabs.length!==expected.length)issues.push('tab-count');
        return {count:tabs.length,issues};
      },singleLine);
      assert.deepEqual(result.issues,[]);
      navigationLabelChecks+=result.count;
    }
    async function capture(screen,width){
      await page.setViewportSize({width,height:width===390?844:932});
      await page.evaluate(()=>document.fonts.ready);
      await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      const visible=await page.locator('body').innerText();
      assert(!visible.includes(input.pin)&&!visible.includes(input.capability));
      if(screen!=='onboarding')await assertNavigationLabels(true);
      const file=screen+'-'+width+'.png';
      await page.screenshot({path:path.join(evidence,file),animations:'disabled',
        mask:[page.locator('input,textarea')]});
      shots.push(file);
    }
    phase='ONBOARDING';
    await capture('onboarding',390);await capture('onboarding',430);
    await page.setViewportSize({width:390,height:844});
    await code.pressSequentially(input.pin,{delay:80,timeout:15000});
    assert.equal((await code.inputValue()).length,6);
    await submit.waitFor({state:'visible',timeout:10000});
    assert(await submit.isEnabled());
    phase='NATIVE_CLAIM';
    const claimed=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/mobile/claim-token'&&r.request().method()==='POST',{timeout:45000});
    await submit.focus();
    assert(await submit.evaluate(el=>document.activeElement===el));
    await submit.press('Space',{timeout:15000});
    const response=await claimed;
    assert.equal(response.status(),200);
    const claim=await response.json();
    for(const k of ['access_token','refresh_token','device_id','server_public_key_hex','encrypted_master_key_hex'])assert.equal(typeof claim[k],'string');
    assert(!('masterKey' in claim)&&!('master_key' in claim));
    assert.equal(claim.user_id,input.userId);
    assert(Number.isInteger(claim.tenant_id)&&claim.tenant_id>0);
    assert.match(claim.server_public_key_hex,/^04[0-9a-f]{128}$/i);
    assert.match(claim.encrypted_master_key_hex,/^[0-9a-f]{100,}$/i);
    marker('NATIVE_CLAIM_PASS');
    phase='DASHBOARD_ROUTE';
    await page.waitForURL(u=>u.pathname==='/mobile/dashboard',{timeout:45000});
    marker('DASHBOARD_ROUTE_PASS');
    phase='AUTHORIZED_SHELL';
    const shell=page.locator('[data-dc-mobile-shell][data-pocket-read-status="ready"]');
    await shell.waitFor({state:'visible',timeout:45000});
    marker('AUTHORIZED_SHELL_PASS');
    phase='MOBILE_SYNC';
    // The label is deliberately hidden below sm. Verify the visible green
    // status dot, exact DOM label, and actual successful authenticated reads.
    const sync=shell.getByRole('button',{name:'Synchroniser les données mobiles',exact:true});
    await sync.locator('.bg-success').waitFor({state:'visible',timeout:30000});
    assert(await sync.isEnabled());
    assert.equal((await sync.getByText('À jour',{exact:true}).textContent()).trim(),'À jour');
    phase='AUTHENTICATED_READS';
    for(const route of requiredReads.keys())assert(seen.has(route));
    marker('AUTHENTICATED_SNAPSHOT_PASS');
    phase='TODAY';
    const todayNav=shell.locator('[data-mobile-nav-item="today"]');
    const agendaNav=shell.locator('[data-mobile-nav-item="agenda"]');
    await todayNav.click();
    await page.locator('[data-dc-pocket-today]').waitFor({state:'visible',timeout:15000});
    await page.locator('[data-dc-pocket-today]').getByText('Aucun rendez-vous pour cette journée.',{exact:true}).waitFor({timeout:15000});
    await capture('today',390);await capture('today',430);
    marker('TODAY_PASS');
    phase='AGENDA';
    assert(await agendaNav.isEnabled());
    await agendaNav.click();
    await page.locator('[data-dc-pocket-agenda]').waitFor({state:'visible',timeout:15000});
    await page.locator('[data-dc-pocket-agenda]').getByText('Aucun rendez-vous pour cette journée.',{exact:true}).waitFor({timeout:15000});
    await capture('agenda',430);await capture('agenda',390);
    assert.equal(await agendaNav.getAttribute('aria-current'),'page');
    marker('AGENDA_PASS');
    phase='NAV_LABEL_TEXT_200';
    const originalRootSize=await page.evaluate(()=>{
      const root=document.documentElement,previous=root.style.fontSize;
      root.style.fontSize=(parseFloat(getComputedStyle(root).fontSize)*2)+'px';
      return previous;
    });
    try{await assertNavigationLabels(false);}
    finally{await page.evaluate(previous=>{document.documentElement.style.fontSize=previous;},originalRootSize);}
    assert.equal(navigationLabelChecks,25);
    marker('NAV_LABELS_390_430_TEXT_200_PASS');
    phase='BOUNDARIES';
    assert.equal(externalRequests,0);
    assert.equal(pageErrors,0);
    assert.equal(shots.length,6);
    fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify({head:process.env.GITHUB_SHA,
      status:'PASS',browser:'WebKit Windows',playwright:'1.64.1',scope:'installed PE synthetic empty agenda; not iOS',
      externalRequests,pageErrors,navigationLabelChecks,shots},null,2));
    marker('BROWSER_PASS');
  }
} catch {
  marker('FAILED_'+phase);
  for(const [route,label] of requiredReads){
    const status=readStatuses.get(route);
    marker('DIAG_'+label+'_'+(Number.isInteger(status)?String(status):'NOT_SEEN'));
  }
  process.exitCode=1;
} finally {
  try{if(context)await context.close();if(browser)await browser.close();}
  catch{marker('BROWSER_CLEANUP_FAILED');process.exitCode=1;}
}
