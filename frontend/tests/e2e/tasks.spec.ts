import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser, createTask, selectRadixOption } from './helpers';

test.describe('Tasks', () => {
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
    await page.goto('/tasks');
    await page.waitForLoadState('networkidle');
  });

  test('tasks page loads', async ({ page }) => {
    // Verify the tasks page is accessible by checking for key elements
    await expect(page.getByText('All Tasks')).toBeVisible({ timeout: 10000 });
  });

  test('filter tasks by priority using Radix Select', async ({ page }) => {
    // Create tasks with different priorities
    await createTask(page, 'High priority task', 'This task has HIGH priority');
    await createTask(page, 'Medium priority task', 'This task has MEDIUM priority');
    await createTask(page, 'Low priority task', 'This task has LOW priority');

    // Filter by HIGH priority using the Radix Select helper
    await selectRadixOption(page, 'All Priorities', 'HIGH');
    // Should see only the HIGH priority task
    await expect(page.getByText('High priority task')).toBeVisible();
    // Should NOT see the LOW priority task when filtered by HIGH
    const lowTask = page.getByText('Low priority task');
    await expect(lowTask).not.toBeVisible();

    // Filter by MEDIUM priority
    await selectRadixOption(page, 'All Priorities', 'MEDIUM');
    await expect(page.getByText('Medium priority task')).toBeVisible();
    await expect(page.getByText('High priority task')).not.toBeVisible();

    // Filter by LOW priority
    await selectRadixOption(page, 'All Priorities', 'LOW');
    await expect(page.getByText('Low priority task')).toBeVisible();
    await expect(page.getByText('Medium priority task')).not.toBeVisible();

    // Show all priorities (select 'All Priorities' option or clear filter)
    // Reset by selecting all priorities or clearing the filter
    await selectRadixOption(page, 'All Priorities', 'URGENT');
  });
});