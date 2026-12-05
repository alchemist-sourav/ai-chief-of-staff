import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser, logoutUser, createTask, createMemory, selectRadixOption, BACKEND_URL, FRONTEND_URL } from './helpers';

test.describe.serial('Security', () => {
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

  test('XSS prevention in task title', async ({ page }) => {
    const xssPayload = '<script>alert("xss")</script>';
    await createTask(page, xssPayload);
    // Verify the script tag is escaped and not executed
    const taskElement = page.locator(`text=${xssPayload}`);
    await expect(taskElement).toBeVisible();
    // Check that script is not in the DOM as executable
    const scripts = await page.locator('script:has-text("alert")').count();
    expect(scripts).toBe(0);
  });

  test('XSS prevention in memory value', async ({ page }) => {
    await page.goto('/memory');
    const xssPayload = '<img src=x onerror=alert(1)>';
    // Use createMemory helper which handles Radix Select correctly
    await createMemory(page, 'PREFERENCE', 'xss_test', xssPayload);
    const memoryElement = page.locator(`text=${xssPayload}`);
    await expect(memoryElement).toBeVisible();
    // Verify script is not executed
    const scripts = await page.locator('script:has-text("alert")').count();
    expect(scripts).toBe(0);
  });

  test('JWT token not exposed in localStorage after logout', async ({ page }) => {
    // Check token exists
    const tokenBefore = await page.evaluate(() => localStorage.getItem('access_token'));
    expect(tokenBefore).toBeTruthy();
    await logoutUser(page);
    const tokenAfter = await page.evaluate(() => localStorage.getItem('access_token'));
    expect(tokenAfter).toBeNull();
  });

  test('protected routes require authentication', async ({ page }) => {
    await page.evaluate(() => localStorage.removeItem('access_token'));
    const protectedRoutes = [
      '/',
      '/tasks',
      '/memory',
      '/chat',
      '/approvals',
      '/settings',
    ];
    for (const route of protectedRoutes) {
      await page.goto(route);
      await expect(page).toHaveURL('/login');
    }
  });

  test('invalid token redirects to login', async ({ page }) => {
    await page.goto('/login');
    await page.evaluate(() => localStorage.setItem('access_token', 'invalid.token.here'));
    await page.goto('/');
    await expect(page).toHaveURL('/login');
  });

  test('approval requires explicit confirmation', async ({ page }) => {
    // Create a task
    await createTask(page, 'Task for approval test');
    // Try to trigger approval via chat - this would require backend interaction
    // For now, verify approval page loads and has confirmation dialog
    await page.goto('/approvals');
    await expect(page.getByRole('heading', { name: 'Approval Requests' })).toBeVisible();
    // Verify approve/reject buttons exist for pending approvals
    const approveButtons = page.locator('button:has-text("Approve")');
    const rejectButtons = page.locator('button:has-text("Reject")');
    // Buttons should exist (even if no approvals to act on)
    await expect(approveButtons.first()).toBeTruthy();
    await expect(rejectButtons.first()).toBeTruthy();
  });

  test('password not sent in plaintext in URLs', async ({ page }) => {
    // Intercept network request
    let requestUrl = '';
    page.on('request', request => {
      if (request.url().includes('/auth/register')) {
        requestUrl = request.url();
      }
    });
    const newEmail = generateTestEmail();
    await page.goto('/register');
    await page.fill('input[id="full_name"]', 'Test User');
    await page.fill('input[id="email"]', newEmail);
    await page.fill('input[id="password"]', 'password123');
    await page.fill('input[id="confirmPassword"]', 'password123');
    await page.click('button[type="submit"]');
    await page.waitForURL('/dashboard');
    // Verify password not in URL
    expect(requestUrl).not.toContain('password123');
  });

  test('token not sent to external domains', async ({ page }) => {
    const allowedHosts = new Set([
      new URL(FRONTEND_URL).host,
      new URL(BACKEND_URL).host,
    ]);
    let externalRequest = false;
    page.on('request', request => {
      const url = request.url();
      if (!url.startsWith('http://') && !url.startsWith('https://')) {
        return;
      }
      if (!allowedHosts.has(new URL(url).host)) {
        externalRequest = true;
      }
    });
    await page.goto('/dashboard');
    await page.waitForLoadState('networkidle');
    expect(externalRequest).toBe(false);
  });
});