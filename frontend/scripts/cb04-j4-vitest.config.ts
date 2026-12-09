import {defineConfig} from 'vitest/config';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],test:{environment:'jsdom',include:['scripts/cb04-j4.test.ts','scripts/cb04-j4-ui.test.tsx']}});
