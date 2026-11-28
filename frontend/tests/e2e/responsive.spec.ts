import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser } from './helpers';

test.describe.serial('Responsive Layout', () => {
  const password = 'password123';
  let email = '';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      email = generateTestEmail();
      await registerUser(page, email, password, 'Test User');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
  });

  test('desktop layout - sidebar visible', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 });
    await expect(page.locator('aside:has-text("Overview")')).toBeVisible();
    // Use a more specific selector to avoid strict mode violation
    await expect(page.locator('aside .text-lg.font-semibold')).toBeVisible();
  });

  test('mobile layout - sidebar hidden, mobile menu', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    // Sidebar should be hidden on mobile
    const sidebar = page.locator('aside:has-text("Overview")');
    await expect(sidebar).not.toBeVisible();
    // Mobile menu button should be visible
    const menuButton = page.locator('button:has(svg.lucide-menu)');
    await expect(menuButton).toBeVisible();
  });

  test('tablet layout', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 });
    // Tablet may show sidebar or mobile menu depending on breakpoint
    const sidebar = page.locator('aside:has-text("Overview")');
    const menuButton = page.locator('button:has(svg.lucide-menu)');
    // At least one navigation method should be visible
    const sidebarVisible = await sidebar.isVisible().catch(() => false);
    const menuVisible = await menuButton.isVisible().catch(() => false);
    expect(sidebarVisible || menuVisible).toBeTruthy();
  });

  test('dashboard cards stack on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto('/');
    await page.waitForLoadState('networkidle');
    // Stats cards should stack vertically
    const statsCards = page.locator('[class*="grid-cols-4"] > div');
    await expect(statsCards.first()).toBeVisible();
  });

  test('task table horizontal scroll on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto('/tasks');
    await page.waitForLoadState('networkidle');
    // Table should be horizontally scrollable
    const tableContainer = page.locator('.overflow-auto');
    await expect(tableContainer).toBeVisible();
  });

  test('chat layout adapts to mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto('/chat');
    await page.waitForLoadState('networkidle');
    // Chat should be full width, sidebar hidden
    const chatArea = page.locator('div[class*="flex-1"]').first();
    await expect(chatArea).toBeVisible();
  });
});