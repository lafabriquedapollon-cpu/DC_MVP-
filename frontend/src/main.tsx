import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ErrorBoundary } from './components/ErrorBoundary.tsx'
import { isDcPreviewDemoRequested } from './features/mobile/previewDemo.ts'
import { bootstrapMobileRuntimeTheme } from './features/mobile/Dashboard/hooks/useMobileRuntimeTheme.ts'
import { bootstrapMobileQuickIntent } from './features/mobile/mobileQuickIntent.ts'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'
import '@fontsource/inter/800.css'
import '@fontsource/inter/900.css'
import '@fontsource/outfit/400.css'
import '@fontsource/outfit/500.css'
import '@fontsource/outfit/600.css'
import '@fontsource/outfit/700.css'
import '@fontsource/outfit/800.css'
import '@fontsource/outfit/900.css'
import '@fontsource/playfair-display/400.css'
import '@fontsource/playfair-display/400-italic.css'
import '@fontsource/playfair-display/500.css'
import '@fontsource/playfair-display/500-italic.css'
import '@fontsource/playfair-display/600.css'
import '@fontsource/playfair-display/600-italic.css'
import '@fontsource/playfair-display/700.css'
import '@fontsource/playfair-display/700-italic.css'
import '@fontsource/playfair-display/800.css'
import '@fontsource/playfair-display/800-italic.css'
import '@fontsource/playfair-display/900.css'
import '@fontsource/playfair-display/900-italic.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import '@fontsource/jetbrains-mono/600.css'
import '@fontsource/jetbrains-mono/700.css'
import '@fontsource/jetbrains-mono/800.css'
import '@fontsource/lora/400.css'
import '@fontsource/lora/400-italic.css'
import '@fontsource/lora/500.css'
import '@fontsource/lora/500-italic.css'
import '@fontsource/lora/600.css'
import '@fontsource/lora/600-italic.css'
import '@fontsource/lora/700.css'
import '@fontsource/lora/700-italic.css'
import '@fontsource/amiri/400.css'
import '@fontsource/amiri/400-italic.css'
import '@fontsource/amiri/700.css'
import '@fontsource/amiri/700-italic.css'
import './index.css'
import './styles/agendaA3Theme.css'
import './styles/mobileGlassSystem.css'
import './styles/patientCompanionTheme.css'
import './features/mobile/mobileRuntimeTheme.css'
import './features/mobile/mobileQuickIntent.css'
import * as Sentry from '@sentry/react'
import { isFrontendCloudTelemetryEnabled } from './telemetryPolicy.ts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { registerSW } from 'virtual:pwa-register'

const isPreviewRequest = isDcPreviewDemoRequested()
const previewPath = window.location.pathname
const isPatientCompanionRequest = previewPath.startsWith('/patient-companion')

if (isPatientCompanionRequest) {
  document.body.dataset.surface = 'patient-companion'
}

if (previewPath.startsWith('/mobile')) {
  bootstrapMobileRuntimeTheme()
  bootstrapMobileQuickIntent()
}

if (isPreviewRequest && (previewPath === '/mobile/demo' || previewPath === '/mobile/superadmin')) {
  const policy = document.createElement('meta')
  policy.httpEquiv = 'Content-Security-Policy'
  policy.content = "connect-src 'none'; form-action 'none'"
  policy.dataset.dcPreviewIsolation = 'true'
  document.head.appendChild(policy)
}

// Cloud observability is fail-closed: a DSN alone must never activate telemetry.
// Patient Companion remains outside Sentry Replay until a patient-specific telemetry policy exists.
const frontendTelemetryEnabled = isFrontendCloudTelemetryEnabled({
  VITE_TELEMETRY_ENABLED: import.meta.env.VITE_TELEMETRY_ENABLED,
  VITE_SENTRY_DSN: import.meta.env.VITE_SENTRY_DSN,
})
if (!isPreviewRequest && !isPatientCompanionRequest && frontendTelemetryEnabled) {
  Sentry.init({
    dsn: import.meta.env.VITE_SENTRY_DSN,
    integrations: [
      Sentry.browserTracingIntegration(),
      Sentry.replayIntegration(),
    ],
    tracesSampleRate: 1.0,
    replaysSessionSampleRate: 0.1,
    replaysOnErrorSampleRate: 1.0,
  })
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 5 * 60 * 1000,
    },
  },
})

const LEGACY_SW_RELOAD_KEY = 'dc_m62_legacy_sw_reload'

function isLegacyMobileWorker(worker: ServiceWorker | null): boolean {
  if (!worker) return false
  try {
    return new URL(worker.scriptURL).pathname === '/sw.js'
  } catch {
    return worker.scriptURL.endsWith('/sw.js')
  }
}

async function deleteLegacySyncDb(): Promise<void> {
  if (!('indexedDB' in window)) return
  await new Promise<void>((resolve) => {
    const request = indexedDB.deleteDatabase('sync-db')
    request.onsuccess = () => resolve()
    request.onerror = () => resolve()
    request.onblocked = () => resolve()
  })
}

async function migrateLegacyMobileOfflineState(): Promise<boolean> {
  const legacyController = isLegacyMobileWorker(navigator.serviceWorker.controller)

  try {
    const registrations = await navigator.serviceWorker.getRegistrations()
    const legacyRegistrations = registrations.filter((registration) =>
      [registration.installing, registration.waiting, registration.active].some(isLegacyMobileWorker)
    )
    await Promise.all(legacyRegistrations.map((registration) => registration.unregister()))
  } catch { /* best effort: le nouveau Workbox remplacera le scope */ }

  try {
    if ('caches' in window) await caches.delete('dc-mobile-v10')
  } catch { /* cache legacy non accessible */ }
  await deleteLegacySyncDb().catch(() => undefined)

  if (legacyController) {
    try {
      if (sessionStorage.getItem(LEGACY_SW_RELOAD_KEY) !== '1') {
        sessionStorage.setItem(LEGACY_SW_RELOAD_KEY, '1')
        window.location.reload()
        return false
      }
    } catch { /* sessionStorage indisponible: ne jamais bloquer le nouveau SW */ }
  }

  try { sessionStorage.removeItem(LEGACY_SW_RELOAD_KEY) } catch { /* ignore */ }
  return true
}

if (!isPreviewRequest && !isPatientCompanionRequest && 'serviceWorker' in navigator) {
  void migrateLegacyMobileOfflineState().then((ready) => {
    if (!ready) return
    registerSW({ immediate: true })
  })
}

async function resolveApplication(): Promise<React.ReactNode> {
  if (isPatientCompanionRequest) {
    const { PatientCompanionEntry } = await import('./patient-companion/PatientCompanionEntry.tsx')
    return <PatientCompanionEntry />
  }

  if (isPreviewRequest) {
    if (previewPath === '/mobile/g3-cert') {
      const { MobileG3BrowserCertHarness } = await import('./features/mobile/Dashboard/MobileG3BrowserCertHarness.tsx')
      return <BrowserRouter><MobileG3BrowserCertHarness /></BrowserRouter>
    }
    if (previewPath === '/mobile/demo') {
      const { MobilePreviewDashboard } = await import('./features/mobile/Dashboard/MobilePreviewDashboard.tsx')
      return <BrowserRouter><MobilePreviewDashboard /></BrowserRouter>
    }
    if (previewPath === '/mobile/superadmin') {
      const [{ MobileSuperAdminView }, { DEMO_SUPERADMIN }] = await Promise.all([
        import('./features/mobile/Dashboard/views/MobileSuperAdminView.tsx'),
        import('./features/mobile/superadmin/previewData.ts'),
      ])
      return <BrowserRouter><MobileSuperAdminView previewData={DEMO_SUPERADMIN} /></BrowserRouter>
    }
    if (previewPath === '/mobile/onboarding') {
      const { MobilePreviewOnboarding } = await import('./features/mobile/Onboarding/MobilePreviewOnboarding.tsx')
      return <BrowserRouter><MobilePreviewOnboarding /></BrowserRouter>
    }
    window.location.replace('/mobile/onboarding?demo=1')
    return null
  }

  // The pairing screen must share App's full router with Pocket. Rendering
  // OnboardingScanner alone in its own BrowserRouter changes the URL after a
  // successful claim without ever mounting MobileDashboard (real WebKit FUE).
  // Do not optimize this route into a standalone component without Routes.
  const { default: App } = await import('./App.tsx')
  return <App />
}

async function bootstrap() {
  const application = await resolveApplication()
  if (!application) return
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
      <ErrorBoundary>
        <QueryClientProvider client={queryClient}>
          {application}
        </QueryClientProvider>
      </ErrorBoundary>
    </React.StrictMode>,
  )
}

void bootstrap()
