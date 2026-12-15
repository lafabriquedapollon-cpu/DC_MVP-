import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {createServer} from 'node:http';
import {readFileSync,writeFileSync,cpSync,mkdirSync,readdirSync,unlinkSync,symlinkSync,statSync} from 'node:fs';
import {join,resolve,extname,sep} from 'node:path';
import {verifyUIFonts} from '../../scripts/verify-ui-fonts.mjs';

const out=process.env.DC_EVIDENCE,lab=process.env.DC_FONT_LAB,root=process.cwd();
assert.ok(process.env.GITHUB_ACTIONS==='true'&&process.env.DIGITALCROWN_ISOLATED_RUNTIME==='true'&&lab&&out&&lab.startsWith(process.env.RUNNER_TEMP+sep));
mkdirSync(out,{recursive:true});
const manifest=JSON.parse(readFileSync('public/fonts/provenance.json','utf8'));
const report={head:process.env.GITHUB_SHA,scope:'guarded rehearsal CSS + isolated specimen, real Chromium CDP, no cabinet/clinical runtime',checks:[],files:[],samples:[],requests:[],external:[],shots:[],pass:false};
const check=(id,condition)=>{assert.ok(condition,id);report.checks.push(id);console.log('J4_FONT_PASS '+id)};
const hash=b=>createHash('sha256').update(b).digest('hex');
const {chromium}=createRequire(process.env.DC_BROWSER_TOOLS+'/package.json')('playwright-core');
const dist=resolve('dist-rehearsal');
const base='http://127.0.0.1:5199';
let browser,server;
try{
 report.source=verifyUIFonts();
 check('SOURCE_19_INTEGRITY',report.source.length===19);
 // Negatives run only in a disposable clone; source assets are never mutated.
 const clone=join(lab,'font-negative');
 mkdirSync(join(clone,'src/assets'),{recursive:true});mkdirSync(join(clone,'public'),{recursive:true});
 cpSync('src/assets/fonts',join(clone,'src/assets/fonts'),{recursive:true});
 cpSync('public/fonts',join(clone,'public/fonts'),{recursive:true});
 cpSync('src/index.css',join(clone,'src/index.css'));
 const victim=join(clone,'src/assets/fonts/inter.ttf'),original=readFileSync(victim);
 const notice=join(clone,'public/fonts/inter-OFL.txt'),noticeBytes=readFileSync(notice);
 function rejected(id,mutate,restore){
  mutate();try{assert.throws(()=>verifyUIFonts(clone));check(id,true)}finally{restore()}
 }
 rejected('REFUSE_MISSING_FONT',()=>unlinkSync(victim),()=>writeFileSync(victim,original));
 rejected('REFUSE_SAME_SIZE_TAMPER',()=>{const bad=Buffer.from(original);bad[0]^=1;writeFileSync(victim,bad)},()=>writeFileSync(victim,original));
 rejected('REFUSE_MISSING_NOTICE',()=>unlinkSync(notice),()=>writeFileSync(notice,noticeBytes));
 rejected('REFUSE_SYMLINK_FONT',()=>{unlinkSync(victim);symlinkSync(join(root,'src/assets/fonts/inter.ttf'),victim)},()=>{unlinkSync(victim);writeFileSync(victim,original)});
 const cssPath=join(clone,'src/index.css'),cssOriginal=readFileSync(cssPath);
 rejected('REFUSE_REMOTE_FONT_IMPORT',()=>writeFileSync(cssPath,Buffer.concat([cssOriginal,Buffer.from('\n@import url("https://fonts.googleapis.com/css2");')])),()=>writeFileSync(cssPath,cssOriginal));
 check('RESTORED_FIXTURE_AND_SOURCE',verifyUIFonts(clone).length===19&&verifyUIFonts().length===19);
 const built=JSON.parse(readFileSync(join(dist,'build-manifest.json'),'utf8'));
 check('EXACT_REHEARSAL_HEAD',built.commit===process.env.GITHUB_SHA&&built.environment==='rehearsal');
 const assets=readdirSync(join(dist,'assets'));
 const fonts=assets.filter(x=>x.endsWith('.ttf'));
 const sw=readFileSync(join(dist,'pwa-sw.js'),'utf8');
 for(const f of manifest.faces){
  const matching=fonts.filter(n=>hash(readFileSync(join(dist,'assets',n)))===f.sha256);
  assert.equal(matching.length,1,f.file+' exact packaged face');
  assert.ok(sw.includes('assets/'+matching[0]),f.file+' precache entry');
  report.files.push({file:f.file,built:'assets/'+matching[0],sha256:f.sha256,bytes:f.bytes});
 }
 check('13_EXACT_PACKAGED_FACES_AND_PRECACHE',report.files.length===13);
 for(const n of manifest.notices)assert.deepEqual(readFileSync(join(dist,'fonts',n.file)),readFileSync(join(root,'public/fonts',n.file)));
 assert.deepEqual(readFileSync(join(dist,'fonts/provenance.json')),readFileSync('public/fonts/provenance.json'));
 check('6_NOTICES_AND_MANIFEST_PACKAGED',true);
 const cssFiles=assets.filter(x=>x.endsWith('.css'));
 const allCss=cssFiles.map(n=>readFileSync(join(dist,'assets',n),'utf8')).join('\n');
 check('COMPILED_CSS_NO_REMOTE_FONT',!(/fonts\.(googleapis|gstatic)\.com/i.test(allCss)));
 const fontCss=cssFiles.filter(n=>readFileSync(join(dist,'assets',n),'utf8').includes('@font-face'));
 assert.ok(fontCss.length>0,'No built font stylesheet');
 const classes={'Inter':'font-sans','Outfit':'font-outfit','Playfair Display':'font-playfair','JetBrains Mono':'font-mono','Lora':'font-serif','Amiri':'font-arabic'};
 const specimens=manifest.faces.flatMap(f=>{
  const weights=f.weight.includes(' ')?[400,700,Number(f.weight.split(' ')[1])].filter((v,i,a)=>a.indexOf(v)===i):[Number(f.weight)];
  return weights.map(weight=>({id:'sample-'+f.file.replace('.ttf','')+'-'+weight,file:f.file,family:f.family,style:f.style,weight,cls:classes[f.family],text:f.family==='Amiri'?'العناية بالأسنان واللثة':'Élévation — contrôle, à, ç, œ, 0123456789'}))
 });
 const html='<!doctype html><html lang="fr"><head><meta charset="utf-8">'+fontCss.map(n=>'<link rel="stylesheet" href="/assets/'+n+'">').join('')+
 '<style>body{margin:24px} .specimen{border-bottom:1px solid #cbd5e1;padding:8px;overflow-wrap:anywhere} .sample-label{font:12px system-ui} .sample-text{font-size:24px;line-height:1.4}</style></head><body class="bg-medical-pearl text-text-main"><h1 class="font-sans font-bold">Digital Crown — spécimens synthétiques</h1>'+
 specimens.map(s=>'<div class="specimen"><div class="sample-label">'+s.family+' · '+s.style+' · '+s.weight+'</div><div class="sample-text '+s.cls+'" id="'+s.id+'" '+(s.family==='Amiri'?'lang="ar" dir="rtl"':'')+' style="font-style:'+s.style+';font-weight:'+s.weight+'">'+s.text+'</div></div>').join('')+'</body></html>';
 const mime={'.html':'text/html; charset=utf-8','.css':'text/css','.js':'application/javascript','.ttf':'font/ttf','.json':'application/json','.txt':'text/plain','.png':'image/png','.svg':'image/svg+xml','.ico':'image/x-icon'};
 server=createServer((req,res)=>{
  const u=new URL(req.url,base);
  if(!['GET','HEAD'].includes(req.method)){res.writeHead(405).end();return}
  if(u.pathname==='/font-lab.html'){res.writeHead(200,{'Content-Type':mime['.html']});res.end(html);return}
  const file=resolve(dist,'.'+decodeURIComponent(u.pathname));
  if(!file.startsWith(dist+sep)){res.writeHead(404).end();return}
  try{if(!statSync(file).isFile())throw Error('not file');const bytes=readFileSync(file);
   res.writeHead(200,{'Content-Type':mime[extname(file)]||'application/octet-stream','Content-Length':bytes.length});res.end(req.method==='HEAD'?undefined:bytes)
  }catch{res.writeHead(404).end()}
 });
 await new Promise((ok,fail)=>{server.once('error',fail);server.listen(5199,'127.0.0.1',ok)});
 browser=await chromium.launch({executablePath:process.env.DC_CHROME,headless:true,args:['--no-sandbox','--disable-background-networking','--disable-sync','--disable-quic']});
 async function open(blockFonts){
  const ctx=await browser.newContext({viewport:{width:1440,height:900},serviceWorkers:'block'});
  await ctx.route('**/*',r=>{
   const u=new URL(r.request().url());
   if(u.origin!==base){report.external.push(u.origin);return r.abort()}
   if(blockFonts&&r.request().resourceType()==='font')return r.abort();
   return r.continue();
  });
  const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
  await cdp.send('DOM.enable');await cdp.send('CSS.enable');
  const loaded=new Map();
  page.on('response',r=>{if(r.request().resourceType()==='font')loaded.set(new URL(r.url()).pathname,r.status())});
  await page.goto(base+'/font-lab.html');
  // Load all faces intentionally, including those outside the viewport, then
  // inspect actual glyph rendering rather than relying on document.fonts.check.
  await page.evaluate(async()=>{for(const e of document.querySelectorAll('.sample-text')){
    const s=getComputedStyle(e);try{await document.fonts.load(s.fontStyle+' '+s.fontWeight+' 24px '+s.fontFamily,e.textContent)}catch{}
   }await document.fonts.ready});
  const {root:doc}=await cdp.send('DOM.getDocument');
  for(const s of specimens){
   const {nodeId}=await cdp.send('DOM.querySelector',{nodeId:doc.nodeId,selector:'#'+s.id});
   const {fonts:used}=await cdp.send('CSS.getPlatformFontsForNode',{nodeId});
   const computed=await page.locator('#'+s.id).evaluate(e=>({family:getComputedStyle(e).fontFamily,direction:getComputedStyle(e).direction,width:e.clientWidth,scrollWidth:e.scrollWidth}));
   if(!blockFonts){
    assert.ok(used.length&&used.every(f=>f.isCustomFont&&f.familyName.toLowerCase().startsWith(s.family.toLowerCase())&&f.glyphCount>0),s.id+' actual custom glyphs '+JSON.stringify(used));
    assert.ok(computed.family.includes(s.family)&&computed.scrollWidth<=computed.width+1,s.id+' CSS family or clipping');
    if(s.family==='Amiri')assert.equal(computed.direction,'rtl');
    report.samples.push({id:s.id,file:s.file,weight:s.weight,style:s.style,used,computed});
   }else assert.ok(used.length&&used.every(f=>!f.isCustomFont),s.id+' expected fallback reference');
  }
  const name=blockFonts?'font-fallback-reference':'font-local-after';
  const bytes=await page.screenshot({path:join(out,name+'.png'),fullPage:true,animations:'disabled'});
  report.shots.push({file:name+'.png',sha256:hash(bytes)});
  if(!blockFonts){
   for(const f of report.files)assert.equal(loaded.get('/'+f.built),200,f.file+' cold request');
   report.requests=[...loaded.entries()];
  }
  await ctx.close();
 }
 await open(true);check('FALLBACK_REFERENCE_ALL_SPECIMENS',true);
 await open(false);check('ACTUAL_CUSTOM_GLYPHS_ALL_'+specimens.length,true);
 check('ALL_13_FACES_FETCHED_COLD',report.files.length===13);
 // Exercise the generated worker's actual precache without booting app/auth.
 // CacheStorage is read offline, not an assertion of whole Pocket offline flow.
 const ctx=await browser.newContext({serviceWorkers:'allow'});
 const page=await ctx.newPage();await page.goto(base+'/font-lab.html');
 await page.evaluate(async()=>{await navigator.serviceWorker.register('/pwa-sw.js');await navigator.serviceWorker.ready});
 await ctx.setOffline(true);
 const cached=await page.evaluate(async files=>{
  const keys=await caches.keys(),results=[];
  for(const f of files){
   let r;for(const key of keys){r=await (await caches.open(key)).match('/'+f.built,{ignoreSearch:true});if(r)break}
   if(!r){results.push({file:f.file,missing:true});continue}
   const data=await r.arrayBuffer();
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
   results.push({file:f.file,sha256:digest,bytes:data.byteLength});
  }return results;
 },report.files);
 for(const f of report.files){const c=cached.find(x=>x.file===f.file);assert.equal(c?.sha256,f.sha256);assert.equal(c?.bytes,f.bytes)}
 report.cache=cached;
 check('PWA_CACHE_OFFLINE_13_EXACT_FACES',cached.length===13);
 await ctx.close();
 check('ZERO_EXTERNAL_FONT_OR_OTHER_REQUEST',report.external.length===0);
 report.pass=true;
}finally{
 if(browser)await browser.close();
 if(server)await new Promise(ok=>server.close(ok));
 writeFileSync(join(out,'fonts-offline.json'),JSON.stringify(report,null,2));
}
assert.ok(report.pass);
console.log('J4_FONTS_OFFLINE_PASS '+report.checks.length+' groups, '+report.samples.length+' glyph specimens');
