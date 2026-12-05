import {defineConfig} from 'vite';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=fileURLToPath(new URL('.',import.meta.url));
const frontend=path.resolve(root,'../..');
export default defineConfig({
 root,base:'/bridge-ui/',
 plugins:[{name:'lab-remove-remote-font-import-only',enforce:'pre',transform(code,id){
  if(id.split('?')[0]!==path.join(frontend,'src/index.css'))return;
  const remote=code.match(/^@import url\('https:\/\/fonts\.googleapis\.com\/[^\n]*'\);$/gm);
  if(remote?.length!==1)throw Error('Expected one external font import');
  return code.replace(remote[0],'/* External fonts omitted in isolated LAB. */');
 }}],
 css:{postcss:frontend},
 build:{outDir:'dist',emptyOutDir:true,sourcemap:false},
 esbuild:{jsx:'automatic'}
});
