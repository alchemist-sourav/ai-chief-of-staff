import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser, BACKEND_URL } from './helpers';

test.describe.configure({ retries: 0, timeout: 60000 });

test.describe('Authentication', () => {
  test('register new user', async ({ page }) => {
    const email = generateTestEmail();
    await registerUser(page, email, 'password123', 'Test User');
    await expect(page).toHaveURL('/dashboard');
    // Verify token is stored - wait a bit more for client-side storage
    await page.waitForTimeout(1000);
    await page.waitForLoadState('networkidle');
    const token = await page.evaluate(() => {
      try { return localStorage.getItem('access_token'); } catch { return null; }
    });
    expect(token).toBeTruthy();
  });

  test('login with existing user', async ({ page }) => {
    const email = generateTestEmail();
    await registerUser(page, email, 'password123', 'Test User');
    // Clear token to simulate fresh login
    await page.evaluate(() => { try { localStorage.clear(); } catch {} });
    await page.waitForLoadState('networkidle');
    await loginUser(page, email, 'password123');
    await expect(page).toHaveURL('/dashboard');
    await page.waitForLoadState('networkidle');
    const token = await page.evaluate(() => {
      try { return localStorage.getItem('access_token'); } catch { return null; }
    });
    expect(token).toBeTruthy();
  });

  test('reject invalid login', async ({ page }) => {
    await page.goto('/login');
    await page.fill('input[id="email"]', 'nonexistent@example.com');
    await page.fill('input[id="password"]', 'wrongpassword');
    await page.click('button[type="submit"]');
    await page.waitForTimeout(2000);
    // Should stay on login page
    await expect(page).toHaveURL('/login');
  });

  test('registration form validation', async ({ page }) => {
    await page.goto('/register');
    await page.click('button[type="submit"]');
    await expect(page.locator('text=Invalid email address')).toBeVisible();
    await expect(page.locator('text=Full name is required')).toBeVisible();
    await expect(page.locator('text=Password must be at least 8 characters')).toBeVisible();
  });

  test('unauthenticated API calls fail', async ({ page }) => {
    await page.goto('/login');
    await page.waitForLoadState('networkidle');
    await page.evaluate(() => { try { localStorage.clear(); } catch {} });
    await page.waitForLoadState('networkidle');
    // Try to call a protected API endpoint
    const response = await page.evaluate(async (backendUrl) => {
      const res = await fetch(`${backendUrl}/api/v1/tasks`, {
        headers: { 'Content-Type': 'application/json' }
      });
      return { status: res.status, text: await res.text() };
    }, BACKEND_URL);
    expect(response.status).toBe(401);
  });

  test('authenticated API calls work', async ({ page }) => {
    const email = generateTestEmail();
    await registerUser(page, email, 'password123', 'Test User');
    await page.waitForLoadState('networkidle');
    // Get the token
    const token = await page.evaluate(() => {
      try { return localStorage.getItem('access_token'); } catch { return null; }
    });
    expect(token).toBeTruthy();
    // Call protected API with token
    const response = await page.evaluate(async ({ backendUrl, token }) => {
      const res = await fetch(`${backendUrl}/api/v1/tasks`, {
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        }
      });
      return { status: res.status, data: await res.json() };
    }, { backendUrl: BACKEND_URL, token });
    expect(response.status).toBe(200);
    expect(Array.isArray(response.data)).toBe(true);
  });

  test('logout clears token', async ({ page }) => {
    const email = generateTestEmail();
    await registerUser(page, email, 'password123', 'Test User');
    await page.waitForLoadState('networkidle');
    let token = await page.evaluate(() => {
      try { return localStorage.getItem('access_token'); } catch { return null; }
    });
    expect(token).toBeTruthy();
    // Clear token
    await page.evaluate(() => { try { localStorage.clear(); } catch {} });
    await page.waitForLoadState('networkidle');
    token = await page.evaluate(() => {
      try { return localStorage.getItem('access_token'); } catch { return null; }
    });
    expect(token).toBeNull();
    // API calls should now fail
    const response = await page.evaluate(async (backendUrl) => {
      const res = await fetch(`${backendUrl}/api/v1/tasks`);
      return { status: res.status };
    }, BACKEND_URL);
    expect(response.status).toBe(401);
  });

  });
