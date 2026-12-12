/// <reference types="vitest" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

import { VitePWA } from 'vite-plugin-pwa'

const certPath = path.resolve(__dirname, '../certs/cert.pem')
const keyPath = path.resolve(__dirname, '../certs/key.pem')
const enableHttps = process.env.VITE_ENABLE_HTTPS === 'true'
const httpsConfig = enableHttps && fs.existsSync(certPath) && fs.existsSync(keyPath)
  ? {
      cert: fs.readFileSync(certPath),
      key: fs.readFileSync(keyPath),
    }
  : undefined

function getVendorChunk(id: string): string | undefined {
  if (!id.includes('node_modules')) return undefined
  if (id.includes('react-dom') || id.includes('react-router') || id.includes('/react/') || id.includes('zustand')) return 'react-vendor'
  if (id.includes('@tanstack/react-query') || id.includes('axios')) return 'data-vendor'
  if (id.includes('recharts') || id.includes('d3-')) return 'charts-vendor'
  if (id.includes('html5-qrcode') || id.includes('onnxruntime-web') || id.includes('@noble/')) return 'scanner-vendor'
  if (id.includes('framer-motion') || id.includes('lucide-react') || id.includes('date-fns') || id.includes('react-hot-toast')) return 'ui-vendor'
  if (id.includes('react-markdown') || id.includes('remark-') || id.includes('rehype-')) return 'markdown-vendor'
  if (id.includes('@dnd-kit/')) return 'dnd-vendor'
  if (id.includes('localforage') || id.includes('@supabase/supabase-js')) return 'storage-vendor'
  return undefined
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    { name: 'dc-ui-font-integrity', apply: 'build', buildStart() {
      execFileSync(process.execPath, [path.resolve(__dirname, 'scripts/verify-ui-fonts.mjs')], { stdio: 'inherit' })
    } },
    VitePWA({
      registerType: 'autoUpdate',
      injectRegister: 'auto',
      filename: 'pwa-sw.js',
      includeAssets: ['logo.svg', 'logo.png'],
      manifest: false, // Utilise public/manifest.json
      devOptions: {
        // Disable DEV service-worker registration only in the loopback-only
        // CB-02 Windows native NVDA lab. Workbox dependency reoptimization
        // caused full Vite reloads during speech and reset React form state.
        // Normal development and all production PWA settings remain intact.
        enabled: process.env.VITE_CB02_NATIVE_A11Y_LAB !== 'true'
          && process.env.VITE_CB03_G4_NATIVE_A11Y_LAB !== 'true',
        type: 'classic',
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg,ttf}'],
        importScripts: ['push-sw.js'],
        // Les navigations API doivent toujours atteindre FastAPI. Sans cette denylist,
        // Workbox peut servir index.html pour /api/auth/google/authorize et court-circuiter OAuth.
        navigateFallbackDenylist: [/^\/api\//, /^\/mobile\/laboratory(?:\/|$)/],
        // Zéro cache API dans le SW : MobileStorage est la source offline métier unique.
        runtimeCaching: []
      }
    })
  ],
  server: {
    host: true,
    port: 5173,
    strictPort: true,
    https: httpsConfig,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.ts',
  },
  build: {
    chunkSizeWarningLimit: 550,
    rollupOptions: {
      output: {
        manualChunks(id) {
          return getVendorChunk(id)
        }
      }
    }
  }
})
