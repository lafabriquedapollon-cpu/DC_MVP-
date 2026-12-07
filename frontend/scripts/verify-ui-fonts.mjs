import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,lstatSync,readdirSync,realpathSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const hash=(data,alg='sha256')=>createHash(alg).update(data).digest('hex');
const blob=data=>hash(Buffer.concat([Buffer.from('blob '+data.length+'\0'),data]),'sha1');
function read(root,rel){
 const path=join(root,rel),s=lstatSync(path);
 assert.ok(s.isFile()&&!s.isSymbolicLink()&&realpathSync(path)===resolve(path),'Invalid asset path '+rel);
 return readFileSync(path);
}
export function verifyUIFonts(base=root){
 const manifest=JSON.parse(read(base,'public/fonts/provenance.json'));
 assert.equal(manifest.version,1);
 assert.equal(manifest.source,'https://github.com/google/fonts');
 assert.equal(manifest.commit,'4662aa00aa3cbe69de11428b65ead922c2ab9683');
 assert.equal(manifest.license,'OFL-1.1');
 assert.equal(manifest.faces.length,13);assert.equal(manifest.notices.length,6);
 assert.equal(new Set(manifest.faces.map(x=>x.family)).size,6);
 const css=read(base,'src/assets/fonts/ui-fonts.css').toString();
 const entry=read(base,'src/index.css').toString();
 assert.ok(entry.includes('@import "./assets/fonts/ui-fonts.css";'));
 assert.ok(!/fonts\.(googleapis|gstatic)\.com/i.test(entry+css));
 const report=[];
 for(const f of manifest.faces){
  assert.match(f.file,/^[a-z-]+\.ttf$/);
  const data=read(base,'src/assets/fonts/'+f.file);
  assert.equal(data.length,f.bytes,f.file+' size');
  assert.equal(hash(data),f.sha256,f.file+' SHA256');
  assert.equal(blob(data),f.gitBlob,f.file+' Git blob');
  const declaration='font-family: "'+f.family+'";\n  font-style: '+f.style+';\n  font-weight: '+f.weight+';\n  font-display: swap;\n  src: url("./'+f.file+'") format("truetype");';
  assert.ok(css.includes(declaration),f.file+' missing or wrong CSS declaration');
  report.push({file:f.file,sha256:hash(data),bytes:data.length});
 }
 assert.equal((css.match(/@font-face/g)||[]).length,13);
 assert.deepEqual(readdirSync(join(base,'src/assets/fonts')).sort(),['ui-fonts.css',...manifest.faces.map(f=>f.file)].sort());
 for(const f of manifest.notices){
  assert.match(f.file,/^[a-z]+-OFL\.txt$/);
  const data=read(base,'public/fonts/'+f.file);
  assert.equal(data.length,f.bytes,f.file+' size');
  assert.equal(blob(data),f.gitBlob,f.file+' notice blob');
  assert.match(data.toString(),/SIL OPEN FONT LICENSE Version 1\.1/);
  report.push({file:f.file,sha256:hash(data),bytes:data.length});
 }
 assert.deepEqual(readdirSync(join(base,'public/fonts')).sort(),['provenance.json',...manifest.notices.map(f=>f.file)].sort());
 return report;
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
 const assets=verifyUIFonts();
 console.log('UI_FONTS_INTEGRITY_PASS '+assets.length+' assets');
 console.log(JSON.stringify(assets));
}
