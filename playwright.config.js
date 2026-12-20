import { defineConfig, devices } from '@playwright/test';

// E2E-тесты КТИ Мобайл WEB: Chromium и WebKit (движок Safari), главная
// страница в корне и в подпапке /kti-mobile-web/ — как на GitHub Pages.
export default defineConfig({
  testDir: './e2e',
  timeout: 60000,
  expect: { timeout: 10000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:8091/',
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'python3 -P tools/serve.py --dir dist --port 8091 --base /',
      url: 'http://127.0.0.1:8091/',
      reuseExistingServer: false,
      timeout: 30000,
    },
    {
      command: 'python3 -P tools/serve.py --dir dist --port 8092 --base /kti-mobile-web/',
      url: 'http://127.0.0.1:8092/kti-mobile-web/',
      reuseExistingServer: false,
      timeout: 30000,
    },
    {
      command: 'python3 -P e2e/sw_toggle_server.py --dir dist --port 8093 --marker /tmp/kti-e2e-sw-toggle',
      url: 'http://127.0.0.1:8093/',
      reuseExistingServer: false,
      timeout: 30000,
    },
  ],
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 390, height: 844 } },
    },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'], viewport: { width: 390, height: 844 } },
    },
  ],
});
