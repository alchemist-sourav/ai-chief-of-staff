import { Page, expect } from '@playwright/test';

export function generateTestEmail(): string {
  return `test_${Date.now()}_${Math.random().toString(36).substring(7)}@example.com`;
}

/**
 * Select an option from a Radix UI Select component
 * @param page - Playwright page
 * @param triggerText - Text content of the SelectTrigger button (e.g., "All Categories")
 * @param optionText - Text content of the option to select
 */
export async function selectRadixOption(page: Page, triggerText: string, optionText: string) {
  // Use evaluate to directly click the trigger, bypassing overlay interception entirely
  // The overlay dismissal was causing issues with certain page contexts
  const trigger = await page.$(`button:has-text("${triggerText}")`);
  if (trigger) {
    await page.evaluate((el: HTMLElement) => el.click(), trigger as any);
  } else {
    // Fallback: try button selector
    const trigger2 = await page.$(`[role="button"]:has-text("${triggerText}")`);
    if (trigger2) {
      await page.evaluate((el: HTMLElement) => el.click(), trigger2 as any);
    }
  }
  // Wait for the portal/content to appear and click the option
  // Try multiple selector strategies for the option element
  const optionSelectors = [
    `[role="option"]:has-text("${optionText}")`,
    `div[role="option"]:has-text("${optionText}")`,
    `span:has-text("${optionText}")`,
    `:has-text("${optionText}")`,
  ];
  let optionClicked = false;
  for (const selector of optionSelectors) {
    try {
      await page.click(selector);
      optionClicked = true;
      break;
    } catch {
      continue;
    }
  }
  if (!optionClicked) {
    // Last resort: just click any element with the option text
    const option = await page.$(`:has-text("${optionText}")`);
    if (option) {
      await page.evaluate((el: HTMLElement) => el.click(), option as any);
    }
  }
  // Wait a moment for the selection to register
  await page.waitForTimeout(100);
}

/**
 * Register a new user with the given credentials
 * @param page - Playwright page
 * @param email - User email
 * @param password - User password
 * @param fullName - User full name
 */
export async function registerUser(page: Page, email: string, password: string, fullName: string) {
  await page.goto('/register');
  await page.fill('input[id="full_name"]', fullName);
  await page.fill('input[id="email"]', email);
  await page.fill('input[id="password"]', password);
  await page.fill('input[id="confirmPassword"]', password);

  // Listen for console errors
  const consoleErrors: string[] = [];
  page.on('console', msg => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });

  // Listen for failed network requests
  const failedRequests: string[] = [];
  page.on('requestfailed', request => {
    failedRequests.push(`${request.method()} ${request.url()} - ${request.failure()?.errorText}`);
  });

  await page.click('button[type="submit"]');

  // Wait for redirect to dashboard - wait for a dashboard element instead of URL
  // (Next.js RSC params like _rsc=... can cause waitForURL to timeout)
  await page.waitForSelector('h1:has-text("Overview"), h1:has-text("Dashboard")', { timeout: 15000 }).catch(() => null);

  // Check for console errors
  if (consoleErrors.length > 0) {
    console.log('Console errors:', consoleErrors);
  }

  // Check for failed requests
  if (failedRequests.length > 0) {
    console.log('Failed requests:', failedRequests);
  }

  // If still on register page, check for error
  if (page.url().includes('/register')) {
    const errorText = await page.locator('[role="alert"], .text-destructive').first().textContent().catch(() => '');
    const toastText = await page.locator('[data-sonner-toast]').first().textContent().catch(() => '');
    throw new Error(`Registration failed. URL: ${page.url()}, Alert: ${errorText}, Toast: ${toastText}, Console errors: ${consoleErrors.join('; ')}, Failed requests: ${failedRequests.join('; ')}`);
  }

  // Verify we have a token (authentication succeeded)
  const token = await page.evaluate(() => localStorage.getItem('access_token'));
  if (!token) {
    throw new Error('Registration succeeded but no token found in localStorage');
  }
}

/**
 * Log in an existing user
 * @param page - Playwright page
 * @param email - User email
 * @param password - User password
 */
export async function loginUser(page: Page, email: string, password: string) {
  await page.goto('/login');
  await page.fill('input[id="email"]', email);
  await page.fill('input[id="password"]', password);
  await page.click('button[type="submit"]');
  // Wait for redirect to dashboard (success) or stay on login (failure)
  // Wait for a dashboard element instead of URL (Next.js RSC params can cause waitForURL to timeout)
  await page.waitForSelector('h1:has-text("Overview"), h1:has-text("Dashboard")', { timeout: 30000 });

  // Verify we have a token
  const token = await page.evaluate(() => localStorage.getItem('access_token'));
  if (!token) {
    throw new Error('Login succeeded but no token found in localStorage');
  }
}

/**
 * Log out the current user
 * @param page - Playwright page
 */
export async function logoutUser(page: Page) {
  // Click user menu (avatar button in header) -
  // the avatar button has no aria-label, unlike the mobile menu button
  await page.click('header button:not([aria-label])');
  // Click logout in dropdown
  await page.click('[role="menuitem"]:has-text("Log out")');
  await expect(page).toHaveURL('/login', { timeout: 10000 });
}

/**
 * Create a new task with the given title and description
 * @param page - Playwright page
 * @param title - Task title
 * @param description - Task description
 */
export async function createTask(page: Page, title: string, description?: string) {
  await page.goto('/tasks');
  // Wait for the page to load
  await page.waitForLoadState('domcontentloaded');

  // Debug: log console errors and network failures
  const consoleErrors: string[] = [];
  page.on('console', msg => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
      console.log('CONSOLE ERROR:', msg.text());
    }
  });
  page.on('pageerror', error => {
    consoleErrors.push(error.message);
    console.log('PAGE ERROR:', error.message);
  });
  const failedRequests: string[] = [];
  page.on('requestfailed', request => {
    failedRequests.push(`${request.method()} ${request.url()} - ${request.failure()?.errorText}`);
  });

  // Track API requests
  const apiRequests: string[] = [];
  page.on('request', request => {
    if (request.url().includes('/api/v1/tasks')) {
      apiRequests.push(`${request.method()} ${request.url()}`);
    }
  });
  page.on('response', response => {
    if (response.url().includes('/api/v1/tasks')) {
      apiRequests.push(`${response.request().method()} ${response.url()} - ${response.status()}`);
    }
  });

  // Wait for the button to be visible - use Plus icon selector
  await page.waitForSelector('button:has(svg.lucide-plus)', { timeout: 30000 });
  console.log('Button initially found');

  // Check if token exists in localStorage
  const token = await page.evaluate(() => localStorage.getItem('access_token'));
  console.log('Token in localStorage:', token ? 'present' : 'missing');

  // Wait a bit for API calls to complete
  await page.waitForTimeout(5000);

  // Check API requests
  console.log('API requests:', apiRequests);

  // Check button state using Playwright locator
  const btnLocator = page.locator('button:has(svg.lucide-plus)');
  const buttonState = await btnLocator.evaluate((btn: HTMLButtonElement) => ({
    found: true,
    disabled: btn.disabled,
    innerHTML: btn.innerHTML,
    className: btn.className
  })).catch(() => ({ found: false }));
  console.log('New Task button state after API:', buttonState);

  // Print console errors if any
  if (consoleErrors.length > 0) {
    console.log('Console errors:', consoleErrors);
  }

  // Check loading state
  const loadingState = await page.evaluate(() => {
    const loader = document.querySelector('.animate-spin');
    const toasts = document.querySelectorAll('[data-sonner-toast]');
    return {
      hasLoader: !!loader,
      toastCount: toasts.length,
      toastTexts: Array.from(toasts).map(t => t.textContent)
    };
  }).catch(() => ({ hasLoader: false, toastCount: 0, toastTexts: [] }));
  console.log('Loading state:', loadingState);

  // Check page content
  const pageContent = await page.evaluate(() => {
    return {
      title: document.title,
      bodyText: document.body.innerText.substring(0, 500),
      hasTable: !!document.querySelector('table'),
      hasHeader: !!document.querySelector('h1'),
    };
  }).catch(() => ({ title: '', bodyText: '', hasTable: false, hasHeader: false }));
  console.log('Page content:', pageContent);

  // Wait for the button to be enabled using Playwright's built-in waiting
  await btnLocator.waitFor({ state: 'attached' });
  await btnLocator.waitFor({ state: 'visible' });
  await expect(btnLocator).toBeEnabled({ timeout: 30000 });

  // Click the button
  await btnLocator.click();

  // Wait for dialog to open
  await page.waitForSelector('input[id="title"]', { timeout: 5000 });
  await page.fill('input[id="title"]', title);
  if (description) {
    await page.fill('textarea[id="description"]', description);
  }
  await page.click('button[type="submit"]:has-text("Create Task")');
  await expect(page.locator('text=' + title)).toBeVisible({ timeout: 10000 });

  if (consoleErrors.length > 0) {
    console.log('Console errors during createTask:', consoleErrors);
  }
  if (failedRequests.length > 0) {
    console.log('Failed requests during createTask:', failedRequests);
  }
}

/**
 * Edit an existing task
 * @param page - Playwright page
 * @param originalTitle - Current task title to find the row
 * @param newTitle - New task title
 */
export async function editTask(page: Page, originalTitle: string, newTitle: string) {
  await page.goto('/tasks');
  // Wait for the table to load
  await page.waitForSelector('table', { timeout: 10000 });
  // Find the row by title in the first cell and click the edit button using a more robust selector
  const row = page.locator('tbody tr').filter({ hasText: originalTitle });
  await expect(row).toBeVisible({ timeout: 5000 });
  await row.locator('button:has(svg.lucide-edit)').click({ timeout: 5000 });
  await page.fill('input[id="title"]', newTitle);
  await page.click('button[type="submit"]:has-text("Save Changes")');
  await expect(page.locator('text=' + newTitle)).toBeVisible({ timeout: 5000 });
}

/**
 * Delete an existing task
 * @param page - Playwright page
 * @param title - Task title to delete
 */
export async function deleteTask(page: Page, title: string) {
  await page.goto('/tasks');
  // Wait for the table to load
  await page.waitForSelector('table', { timeout: 10000 });
  // Find the row by title using a more robust selector
  const row = page.locator('tbody tr').filter({ hasText: title });
  await expect(row).toBeVisible({ timeout: 5000 });
  page.on('dialog', dialog => dialog.accept());
  await row.locator('button:has(svg.lucide-trash-2)').click({ timeout: 5000 });
  await expect(page.locator('text=' + title)).not.toBeVisible({ timeout: 5000 });
}

/**
 * Create a new memory with the given category, key, and value
 * @param page - Playwright page
 * @param category - Memory category (e.g., 'PREFERENCE', 'FACT', 'WORK_STYLE', 'CONTACT')
 * @param key - Memory key
 * @param value - Memory value
 */
export async function createMemory(page: Page, category: string, key: string, value: string) {
  await page.goto('/memory');
  await page.click('button:has-text("Add Memory")');
  // Wait for dialog to open
  await page.waitForSelector('input[id="key"]', { timeout: 5000 });
  // Use Radix Select interaction for category
  await selectRadixOption(page, 'All Categories', category);
  await page.fill('input[id="key"]', key);
  await page.fill('textarea[id="value"]', value);
  await page.click('button[type="submit"]:has-text("Add Memory")');
  await expect(page.locator('text=' + key)).toBeVisible({ timeout: 5000 });
}

/**
 * Send a chat message
 * @param page - Playwright page
 * @param message - Message text
 */
export async function sendChatMessage(page: Page, message: string) {
  await page.fill('input[placeholder="Message AI Chief of Staff..."]', message);
  await page.click('button[type="submit"]:has(svg.lucide-send)');
  await expect(page.locator('text=' + message)).toBeVisible({ timeout: 10000 });
}

/**
 * Wait for chat response to detach
 * @param page - Playwright page
 * @param timeout - Timeout in milliseconds
 */
export async function waitForChatResponse(page: Page, timeout = 30000) {
  await page.waitForSelector('div[role="status"], .animate-spin', { state: 'detached', timeout });
}

/**
 * Wait for agent response
 * @param page - Playwright page
 * @param timeout - Timeout in milliseconds
 */
export async function waitForAgentResponse(page: Page, timeout = 60000) {
  await page.waitForFunction(
    () => document.querySelectorAll('[class*="bg-primary"], [class*="bg-muted"]').length > 1,
    { timeout }
  );
}
