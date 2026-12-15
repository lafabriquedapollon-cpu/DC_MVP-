import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import {fileURLToPath} from 'node:url';
export default defineConfig({
 root:fileURLToPath(new URL('.',import.meta.url)),
 base:'/d5-integrated/',
 plugins:[react()],
 css:{postcss:fileURLToPath(new URL('../..',import.meta.url))},
 define:{'import.meta.env.DEV':'true','import.meta.env.VITE_LOT07_R6_071C_LAB':'"true"','import.meta.env.VITE_LOT07_R6_071D_LAB':'"true"','import.meta.env.VITE_V15_07_R5_PREFS_LAB':'"true"','import.meta.env.VITE_API_URL':'"http://127.0.0.1:8005"'},
 build:{outDir:process.env.DC_D5_DIST!,emptyOutDir:true,rollupOptions:{input:fileURLToPath(new URL('./d5-integrated.html',import.meta.url))}}
});