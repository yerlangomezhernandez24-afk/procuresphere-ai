import { defineConfig, devices } from '@playwright/test'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const apiPort = Number(process.env.PROCURE_TEST_API_PORT ?? 18080)
const webPort = Number(process.env.PROCURE_TEST_WEB_PORT ?? 15173)
const baseURL = 'http://127.0.0.1:' + webPort
const backend = resolve(root, 'backend')
const python = resolve(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
const browser = process.env.PROCURE_BROWSER_CHANNEL ?? 'chrome'
const session = 'e2e-' + process.pid + '-' + Date.now()
const postgres = process.env.PROCURE_E2E_DATABASE_URL
const phase5 = postgres && process.env.PROCURE_PHASE5_E2E === '1'
const integration = process.env.PROCURE_PHASE61_E2E === '1'
const phase51 = phase5 && process.env.PROCURE_PHASE51_E2E === '1'
const phase6 = phase5 && process.env.PROCURE_PHASE6_E2E === '1'
const phase52 = phase5 && process.env.PROCURE_PHASE52_E2E === '1'
const phase4 = postgres && process.env.PROCURE_PHASE4_E2E === '1'
const phase3 = postgres && process.env.PROCURE_PHASE3_E2E === '1'
const phase2 = postgres && process.env.PROCURE_PHASE2_E2E === '1'

export default defineConfig({
  testDir: './e2e',
  testMatch: integration ? 'integration.spec.ts' : phase6 ? 'analytics.spec.ts' : phase52 ? 'intelligenceGovernance.spec.ts' : phase51 ? 'intelligenceReliability.spec.ts' : phase5 ? 'intelligence.spec.ts' : phase4 ? 'automation.spec.ts' : phase3 ? 'payables.spec.ts' : phase2 ? 'sourcing.spec.ts' : postgres ? 'enterprise.spec.ts' : 'studio.spec.ts',
  outputDir: integration ? 'test-results/integration' : phase6 ? 'test-results/analytics' : phase52 ? 'test-results/intelligence-governance' : phase51 ? 'test-results/intelligence-reliability' : phase5 ? 'test-results/intelligence' : phase4 ? 'test-results/automation' : phase3 ? 'test-results/payables' : phase2 ? 'test-results/sourcing' : postgres ? 'test-results/enterprise' : 'test-results/legacy',
  workers: 1,
  forbidOnly: !!process.env.CI,
  use: { baseURL, channel: browser === 'chromium' ? undefined : browser, trace: postgres || integration ? 'off' : 'retain-on-failure' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'], viewport: { width: 390, height: 844 } } },
  ],
  webServer: integration ? undefined : [
    {
      command: '"' + python + '" -m uvicorn app.main:app --host 127.0.0.1 --port ' + apiPort + ' --no-proxy-headers',
      cwd: backend, url: 'http://127.0.0.1:' + apiPort + '/api/v1/health',
      env: postgres ? { PROCURE_DATABASE_URL: postgres, PROCURE_MODE: '', PROCURE_AUTOMATION: phase4 || phase5 ? '1' : '', PROCURE_AI: phase5 && process.env.PROCURE_AI === '1' ? '1' : '' }
        : { PROCURE_MODE: 'legacy', PROCURE_DATABASE_URL: '', PROCURE_DB: resolve(root, '.runtime', session, 'workflows.sqlite3') },
      timeout: 30000,
    },
    {
      command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port ' + webPort + ' --strictPort',
      url: baseURL, env: { PROCURE_API_PORT: String(apiPort) }, timeout: 30000,
    },
  ],
})

