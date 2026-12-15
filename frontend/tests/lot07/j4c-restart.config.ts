import base from './visual.config';
import {defineConfig,mergeConfig} from 'vite';
export default mergeConfig(base,defineConfig({server:{proxy:{'/api':{target:'http://127.0.0.1:8005',changeOrigin:false}}}}));
