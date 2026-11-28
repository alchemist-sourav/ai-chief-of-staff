import { chromium, FullConfig } from '@playwright/test';

async function globalSetup(config: FullConfig) {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  // Wait for the dev server to be ready
  await page.goto(config.projects[0].use.baseURL || 'http://localhost:3000', {
    waitUntil: 'networkidle',
    timeout: 120000,
  });
  await browser.close();
}

export default globalSetup;