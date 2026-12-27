import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './specs',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: {
    timeout: 15_000,
  },
  outputDir: '../acceptance/out/e2e/artifacts',
  reporter: [
    ['list'],
    ['html', { outputFolder: '../acceptance/out/e2e/html-report', open: 'never' }],
    ['json', { outputFile: '../acceptance/out/e2e/results.json' }],
  ],
  use: {
    browserName: 'chromium',
    headless: true,
    acceptDownloads: true,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    video: 'retain-on-failure',
    viewport: { width: 1280, height: 800 },
  },
});
