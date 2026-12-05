import { test, expect, type Page, type Route } from '@playwright/test';
import { generateTestEmail, loginUser, registerUser } from './helpers';

const CHAT_INPUT = 'input[placeholder="Message AI Chief of Staff..."]';
const CHAT_ENDPOINT = '**/api/v1/agent/chat';

interface MockChatOptions {
  reply: string;
  toolCalls?: unknown[];
  pendingApprovalId?: string | null;
  executionSteps?: unknown[];
  memoriesUsed?: string[];
}

function mockChatResponse(options: MockChatOptions) {
  return {
    conversation_id: '11111111-1111-1111-1111-111111111111',
    user_message_id: '22222222-2222-2222-2222-222222222222',
    assistant_message_id: '33333333-3333-3333-3333-333333333333',
    model: 'test-model',
    reply: options.reply,
    tool_calls_executed: options.toolCalls ?? [],
    pending_approval_id: options.pendingApprovalId ?? null,
    execution_steps: options.executionSteps ?? [],
    usage: { total_tokens: 0 },
    memories_used: options.memoriesUsed ?? [],
  };
}

async function respondWith(page: Page, options: MockChatOptions) {
  await page.route(CHAT_ENDPOINT, async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(mockChatResponse(options)),
    });
  });
}

async function sendMessage(page: Page, message: string) {
  await page.fill(CHAT_INPUT, message);
  await page.click('button[type="submit"]:has(svg.lucide-send)');
}

test.describe.serial('Chat rendering and privacy', () => {
  const email = generateTestEmail();
  const password = 'password123';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      await registerUser(page, email, password, 'Chat Render User');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
    await page.goto('/chat');
    await expect(page.getByRole('main').getByRole('heading', { name: 'AI Assistant' })).toBeVisible();
  });

  test('renders GitHub-flavored markdown including tables and code', async ({ page }) => {
    const reply = [
      '# Weekly Plan',
      '',
      'Here is your **schedule** with `focus blocks`.',
      '',
      '| Day | Focus |',
      '| --- | :---: |',
      '| Monday | Deep work |',
      '| Tuesday | Reviews |',
      '',
      '1. Draft the plan',
      '2. Share the plan',
      '',
      '- [x] Collect inputs',
      '- [ ] Confirm owners',
      '',
      '> Protect the mornings.',
      '',
      '```python',
      "print('hello')",
      '```',
      '',
      '[Open the dashboard](https://example.com/dashboard)',
    ].join('\n');

    await respondWith(page, { reply });
    await sendMessage(page, 'Show me the plan');

    const markdown = page.getByTestId('chat-markdown');
    await expect(markdown.locator('h1')).toHaveText('Weekly Plan');
    await expect(markdown.locator('strong').first()).toHaveText('schedule');
    await expect(markdown.locator('code').first()).toHaveText('focus blocks');
    await expect(markdown.locator('table')).toBeVisible();
    await expect(markdown.locator('th', { hasText: 'Focus' })).toBeVisible();
    await expect(markdown.locator('td', { hasText: 'Deep work' })).toBeVisible();
    await expect(markdown.locator('ol > li')).toHaveCount(2);
    await expect(markdown.locator('.task-list-item')).toHaveCount(2);
    await expect(markdown.locator('.task-list-item').first().locator('.task-check-checked')).toBeVisible();
    await expect(markdown.locator('blockquote')).toContainText('Protect the mornings.');
    await expect(markdown.locator('pre code')).toContainText("print('hello')");
    await expect(markdown.locator('a')).toHaveAttribute('href', 'https://example.com/dashboard');
  });

  test('shows structured results and hides internal tool details', async ({ page }) => {
    const deleteApprovalId = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';
    const emailApprovalId = 'ffffffff-1111-2222-3333-444444444444';

    await respondWith(page, {
      reply: 'Here is what I found.',
      pendingApprovalId: deleteApprovalId,
      memoriesUsed: ['PREFERENCE:response_style'],
      executionSteps: [
        {
          step: 1,
          action_type: 'TOOL_CALLS',
          detail: 'Invoked 3 tool(s): list_tasks, draft_email, delete_task',
        },
        {
          step: 2,
          action_type: 'FINAL_RESPONSE',
          detail: 'Generated natural-language response.',
        },
      ],
      toolCalls: [
        {
          tool_name: 'list_tasks',
          arguments: { status: 'TODO', limit: 5 },
          requires_approval: false,
          result: {
            tasks: [
              {
                id: 'task-1',
                title: 'Ship the release',
                description: 'Final QA and deploy',
                priority: 'HIGH',
                status: 'TODO',
                due_date: '2026-12-10T00:00:00',
              },
            ],
            count: 1,
          },
        },
        {
          tool_name: 'draft_email',
          arguments: {
            recipient: 'ceo@example.com',
            subject: 'Q4 update',
            body: 'Status update',
          },
          requires_approval: true,
          result: {
            approval_id: emailApprovalId,
            draft_id: 'draft-1',
            action_type: 'DRAFT_EMAIL',
            recipient: 'ceo@example.com',
            subject: 'Q4 update',
            status: 'PENDING',
          },
        },
        {
          tool_name: 'delete_task',
          arguments: { task_id: 'task-1', reason: 'duplicate' },
          requires_approval: true,
          result: {
            approval_id: deleteApprovalId,
            action_type: 'DELETE_TASK',
            task_id: 'task-1',
            task_title: 'Ship the release',
            status: 'PENDING',
          },
        },
      ],
    });

    await sendMessage(page, 'Review my tasks and prepare the update');

    await expect(page.getByTestId('tool-results')).toBeVisible();
    await expect(page.getByText('1 task found')).toBeVisible();
    await expect(page.getByText('Ship the release').first()).toBeVisible();
    await expect(page.getByText('HIGH', { exact: true })).toBeVisible();
    await expect(page.getByText('ceo@example.com')).toBeVisible();
    await expect(page.getByText('Q4 update')).toBeVisible();
    await expect(page.getByText('Email draft')).toBeVisible();
    await expect(page.getByText('Approval required')).toBeVisible();
    await expect(page.getByText('Task deletion')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Review approval' })).toHaveCount(2);
    await expect(page.getByText('Personalized with your saved context')).toBeVisible();

    const pageText = await page.locator('body').innerText();
    expect(pageText).not.toContain('list_tasks');
    expect(pageText).not.toContain('draft_email');
    expect(pageText).not.toContain('delete_task');
    expect(pageText).not.toContain('TOOL_CALLS');
    expect(pageText).not.toContain('Generated natural-language response');
    expect(pageText).not.toContain('PREFERENCE:response_style');
    expect(pageText).not.toContain('"limit"');
    expect(pageText).not.toContain('task_id');
  });

  test('sanitizes raw HTML and unsafe links from model output', async ({ page }) => {
    await respondWith(page, {
      reply: [
        'Hello <script>window.__xss = "executed"</script>',
        '',
        '<img src="x" onerror="window.__xssImg = true" />',
        '',
        '[unsafe link](javascript:alert(1))',
      ].join('\n'),
    });

    await sendMessage(page, 'Try to inject content');

    const markdown = page.getByTestId('chat-markdown');
    await expect(markdown).toBeVisible();
    await expect(markdown.locator('script')).toHaveCount(0);
    await expect(markdown.locator('img')).toHaveCount(0);
    await expect(markdown.locator('a')).toHaveCount(0);

    const injected = await page.evaluate(() => {
      const candidate = window as unknown as Record<string, unknown>;
      return {
        script: candidate.__xss,
        image: candidate.__xssImg,
        link: candidate.__xssLink,
      };
    });
    expect(injected).toEqual({ script: undefined, image: undefined, link: undefined });
  });

  test('renders a structured task once and keeps the explanation', async ({ page }) => {
    await respondWith(page, {
      reply: [
        'Here is the task that needs attention.',
        '',
        '| Task | Priority | Status | Due Date |',
        '| --- | --- | --- | --- |',
        '| Ship the release | HIGH | TODO | Dec 10, 2026 |',
        '',
        'Would you like me to walk you through the remaining steps?',
      ].join('\n'),
      toolCalls: [
        {
          tool_name: 'list_tasks',
          arguments: { status: 'TODO' },
          requires_approval: false,
          result: {
            tasks: [
              {
                id: 'task-1',
                title: 'Ship the release',
                priority: 'HIGH',
                status: 'TODO',
                due_date: '2026-12-10T00:00:00',
              },
            ],
            count: 1,
          },
        },
      ],
    });

    await sendMessage(page, 'Any task to complete?');

    await expect(page.getByText('Ship the release', { exact: true })).toHaveCount(1);
    await expect(page.getByTestId('chat-markdown').locator('table')).toHaveCount(0);
    await expect(page.getByText('Here is the task that needs attention.')).toBeVisible();
    await expect(
      page.getByText('Would you like me to walk you through the remaining steps?')
    ).toBeVisible();
  });

  test('renders multiple structured tasks once each', async ({ page }) => {
    const tasks = [
      {
        id: 'task-1',
        title: 'Ship the release',
        priority: 'HIGH',
        status: 'TODO',
        due_date: '2026-12-10T00:00:00',
      },
      {
        id: 'task-2',
        title: 'Review the budget',
        priority: 'MEDIUM',
        status: 'IN_PROGRESS',
        due_date: null,
      },
      {
        id: 'task-3',
        title: 'Plan the offsite',
        priority: 'LOW',
        status: 'TODO',
        due_date: null,
      },
    ];

    await respondWith(page, {
      reply: [
        'All three tasks are active this week.',
        '',
        '| Task | Priority | Status |',
        '| --- | --- | --- |',
        '| Ship the release | HIGH | TODO |',
        '| Review the budget | MEDIUM | IN_PROGRESS |',
        '| Plan the offsite | LOW | TODO |',
        '',
        'Let me know if you want help prioritizing them.',
      ].join('\n'),
      toolCalls: [
        {
          tool_name: 'list_tasks',
          arguments: { limit: 10 },
          requires_approval: false,
          result: { tasks, count: tasks.length },
        },
      ],
    });

    await sendMessage(page, 'What are my tasks?');

    for (const task of tasks) {
      await expect(page.getByText(task.title, { exact: true })).toHaveCount(1);
    }
    await expect(page.getByTestId('chat-markdown').locator('table')).toHaveCount(0);
    await expect(page.getByText('All three tasks are active this week.')).toBeVisible();
    await expect(page.getByText('Let me know if you want help prioritizing them.')).toBeVisible();
  });

  test('keeps unrelated markdown tables when structured tasks exist', async ({ page }) => {
    await respondWith(page, {
      reply: [
        'Here is the task and the schedule for the week.',
        '',
        '| Task | Priority |',
        '| --- | --- |',
        '| Ship the release | HIGH |',
        '',
        '| Day | Focus |',
        '| --- | --- |',
        '| Monday | Deep work |',
      ].join('\n'),
      toolCalls: [
        {
          tool_name: 'list_tasks',
          arguments: {},
          requires_approval: false,
          result: {
            tasks: [
              {
                id: 'task-1',
                title: 'Ship the release',
                priority: 'HIGH',
                status: 'TODO',
                due_date: null,
              },
            ],
            count: 1,
          },
        },
      ],
    });

    await sendMessage(page, 'Show my task and weekly schedule');

    const markdown = page.getByTestId('chat-markdown');
    await expect(markdown.locator('table')).toHaveCount(1);
    await expect(markdown.locator('th', { hasText: 'Focus' })).toBeVisible();
    await expect(markdown.locator('th', { hasText: 'Priority' })).toHaveCount(0);
    await expect(page.getByText('Ship the release', { exact: true })).toHaveCount(1);
    await expect(
      page.getByText('Here is the task and the schedule for the week.')
    ).toBeVisible();
  });

  test('keeps task-shaped markdown tables when there are no structured results', async ({ page }) => {
    await respondWith(page, {
      reply: [
        'This table comes from the written response only.',
        '',
        '| Task | Priority | Status |',
        '| --- | --- | --- |',
        '| Ship the release | HIGH | TODO |',
      ].join('\n'),
    });

    await sendMessage(page, 'Show me a summary table');

    const markdown = page.getByTestId('chat-markdown');
    await expect(markdown.locator('table')).toHaveCount(1);
    await expect(markdown.locator('td', { hasText: 'Ship the release' })).toBeVisible();
    await expect(
      page.getByText('This table comes from the written response only.')
    ).toBeVisible();
    await expect(page.getByTestId('tool-results')).toHaveCount(0);
  });

  test('keeps wide tables and code blocks from overflowing on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole('button', { name: 'Start new chat' })).toBeVisible();

    const wideCell = 'A'.repeat(120);
    const longCode = `const value = "${'y'.repeat(200)}";`;
    const reply = [
      '| Column one | Column two | Column three |',
      '| --- | --- | --- |',
      `| ${wideCell} | B | C |`,
      '',
      '```ts',
      longCode,
      '```',
    ].join('\n');

    await respondWith(page, { reply });
    await sendMessage(page, 'Show me a wide table');

    const markdown = page.getByTestId('chat-markdown');
    await expect(markdown.locator('.chat-table-wrap')).toHaveCSS('overflow-x', 'auto');

    const horizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth
    );
    expect(horizontalOverflow).toBeLessThanOrEqual(1);
  });

  test('shows an inline error and retries a failed request', async ({ page }) => {
    let attempts = 0;
    await page.route(CHAT_ENDPOINT, async (route: Route) => {
      attempts += 1;
      if (attempts === 1) {
        await route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Agent temporarily unavailable' }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(mockChatResponse({ reply: 'Recovered **successfully**.' })),
      });
    });

    await sendMessage(page, 'This will fail once');

    const errorCard = page.getByTestId('chat-error');
    await expect(errorCard).toBeVisible();
    await expect(errorCard).toContainText('Agent temporarily unavailable');

    await errorCard.getByRole('button', { name: 'Try again' }).click();

    await expect(page.getByTestId('chat-markdown').last()).toContainText('Recovered successfully.');
    await expect(page.getByTestId('chat-error')).toHaveCount(0);
    expect(attempts).toBe(2);
  });
});
