import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser, createMemory, selectRadixOption } from './helpers';

test.describe.serial('Memory', () => {
  const password = 'password123';
  let isRegistered = false;
  let email = '';

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      email = generateTestEmail();
      await registerUser(page, email, password, 'Test User');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
    await page.goto('/memory');
  });

  test('create memory', async ({ page }) => {
    const key = `test_key_${Date.now()}`;
    await createMemory(page, 'PREFERENCE', key, 'Test memory value');
    await expect(page.locator(`text=${key}`)).toBeVisible();
    await expect(page.locator('text=Test memory value')).toBeVisible();
  });

  test('create memory in different categories', async ({ page }) => {
    const categories = ['PREFERENCE', 'FACT', 'WORK_STYLE', 'CONTACT'];
    for (const category of categories) {
      const key = `${category.toLowerCase()}_${Date.now()}`;
      await createMemory(page, category, key, `Value for ${category}`);
      await expect(page.locator(`text=${key}`)).toBeVisible();
    }
  });

  test('filter by category', async ({ page }) => {
    const key = `filter_test_${Date.now()}`;
    await createMemory(page, 'PREFERENCE', key, 'Test preference');
    await selectRadixOption(page, 'All Categories', 'PREFERENCE');
    await expect(page.locator(`text=${key}`)).toBeVisible();
    await selectRadixOption(page, 'PREFERENCE', 'FACT');
    await expect(page.locator(`text=${key}`)).not.toBeVisible();
  });

  test('search memories', async ({ page }) => {
    const key = `searchable_${Date.now()}`;
    await createMemory(page, 'PREFERENCE', key, 'Unique searchable value');
    await page.fill('input[placeholder="Search memories..."]', 'Unique searchable');
    await expect(page.locator(`text=${key}`)).toBeVisible();
    await page.fill('input[placeholder="Search memories..."]', 'nonexistent');
    await expect(page.locator(`text=${key}`)).not.toBeVisible();
  });

  test('edit memory', async ({ page }) => {
    const key = `edit_test_${Date.now()}`;
    await createMemory(page, 'PREFERENCE', key, 'Original value');
    // Note: Edit functionality test would require clicking edit button and updating
    // For now, verify the memory exists
    await expect(page.locator(`text=${key}`)).toBeVisible();
  });
});