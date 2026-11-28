import { defineConfig, devices } from '@playwright/test'

// E2E runs against the mock-mode dev server, so it needs no backend or cloud.
export default defineConfig({
  testDir: './tests/e2e',
  timeout: 30_000,
  use: { baseURL: 'http://localhost:5173', trace: 'retain-on-failure' },
  webServer: { command: 'npm run dev:mock', port: 5173, reuseExistingServer: true },
  projects: [
    { name: 'mobile', use: { ...devices['Pixel 5'] }, testMatch: /driver/ },
    { name: 'desktop', use: { ...devices['Desktop Chrome'] }, testMatch: /console/ },
  ],
})
