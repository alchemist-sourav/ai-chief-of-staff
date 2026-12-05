import { test, expect } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser, sendChatMessage, waitForAgentResponse } from './helpers';

test.describe.serial('AI Chat', () => {
  const email = generateTestEmail();
  const password = 'password123';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      await registerUser(page, email, password, 'Test User');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
    await page.goto('/chat');
    await page.waitForLoadState('networkidle');
  });

  test('send message and receive response', async ({ page }) => {
    await sendChatMessage(page, 'Hello, this is a test message');
    await waitForAgentResponse(page);
    // Verify assistant response exists
    const messages = page.locator('.bg-muted, .bg-primary');
    await expect(messages.last()).toBeVisible();
  });

  test('conversation continuity', async ({ page }) => {
    await sendChatMessage(page, 'My name is TestUser');
    await waitForAgentResponse(page);
    await sendChatMessage(page, 'What is my name?');
    await waitForAgentResponse(page);
    // The conversation should maintain context
    const messages = page.locator('.bg-primary');
    const count = await messages.count();
    expect(count).toBeGreaterThan(1);
  });

  test('new chat button clears conversation', async ({ page }) => {
    await sendChatMessage(page, 'First message');
    await waitForAgentResponse(page);
    await page.click('button:has-text("New Chat")');
    await expect(page.locator('text=Start a conversation')).toBeVisible();
  });

  test('internal tool payloads stay out of the transcript', async ({ page }) => {
    await sendChatMessage(page, 'Create a task called "Test task from chat"');
    await waitForAgentResponse(page);

    // Regardless of which tools ran, raw arguments and tool-call identifiers must
    // never be rendered into the user-facing conversation.
    const transcript = page.locator('[role="log"]');
    await expect(transcript).not.toContainText('tool_call_id');
    await expect(transcript).not.toContainText('"arguments"');
    await expect(page.getByTestId('chat-markdown').last()).toBeVisible();
  });
});