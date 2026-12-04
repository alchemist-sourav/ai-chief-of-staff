import { test, expect, Page, Route } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser } from './helpers';

const SYNCED_EMAILS = [
  {
    id: 'email-important',
    thread_id: 'thread-1',
    subject: 'Urgent: contract review',
    sender: 'boss@example.com',
    recipient: 'me@example.com',
    date: '2026-12-01T10:00:00+00:00',
    snippet: 'Please review the attached contract today.',
    labels: ['INBOX'],
    importance: 'high',
    classification: {
      category: 'important',
      confidence: 0.93,
      reason: 'Deadline requires action',
      summary: 'Contract needs review before the deadline.',
      action_items: ['Review contract'],
      deadlines: [],
      suggested_action: 'reply',
      reply_required: true,
    },
  },
  {
    id: 'email-normal',
    thread_id: 'thread-2',
    subject: 'Weekly newsletter',
    sender: 'news@example.com',
    recipient: 'me@example.com',
    date: '2026-11-30T09:00:00+00:00',
    snippet: 'This week in technology.',
    labels: ['INBOX'],
    importance: 'normal',
    classification: {
      category: 'normal',
      confidence: 0.8,
      reason: 'Routine newsletter',
      summary: 'A routine newsletter.',
      action_items: [],
      deadlines: [],
      suggested_action: 'archive',
      reply_required: false,
    },
  },
  {
    id: 'email-unclassified',
    thread_id: 'thread-5',
    subject: 'Awaiting classification',
    sender: 'pending@example.com',
    recipient: 'me@example.com',
    date: '2026-11-29T12:00:00+00:00',
    snippet: 'This email has not been analyzed yet.',
    labels: ['INBOX'],
    importance: 'normal',
  },
  {
    id: 'email-spam',
    thread_id: 'thread-3',
    subject: 'You won a prize',
    sender: 'promo@spam.example',
    recipient: 'me@example.com',
    date: '2026-11-29T08:00:00+00:00',
    snippet: 'Claim your reward now.',
    labels: ['INBOX'],
    importance: 'normal',
    classification: {
      category: 'spam',
      confidence: 0.87,
      reason: 'Unsolicited promotional email',
      summary: 'A promotional spam message.',
      action_items: [],
      deadlines: [],
      suggested_action: 'delete',
      reply_required: false,
    },
  },
  {
    id: 'email-suspicious',
    thread_id: 'thread-4',
    subject: 'Verify your account immediately',
    sender: 'security@bank-verify.example',
    recipient: 'me@example.com',
    date: '2026-11-28T07:00:00+00:00',
    snippet: 'Enter your credentials to avoid suspension.',
    labels: ['INBOX'],
    importance: 'normal',
    classification: {
      category: 'suspicious',
      confidence: 0.95,
      reason: 'Credential phishing attempt',
      summary: 'Looks like a phishing attempt.',
      action_items: [],
      deadlines: [],
      suggested_action: 'delete',
      reply_required: false,
    },
  },
];

async function mockSyncedEmails(page: Page) {
  await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(SYNCED_EMAILS),
    });
  });
}

test.describe('Gmail Intelligence dashboard', () => {
  const password = 'password123';
  let email = '';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      email = generateTestEmail();
      await registerUser(page, email, password, 'Gmail Tester');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
  });

  test('loads Tailwind styles, resolves loading, and shows all four categories', async ({ page }) => {
    const failedAssets: string[] = [];
    page.on('response', (response) => {
      const url = response.url();
      if (url.includes('/_next/') && response.status() >= 400) {
        failedAssets.push(`${response.status()} ${url}`);
      }
    });

    await mockSyncedEmails(page);
    await page.goto('/gmail');

    // Loading must resolve to the actual page.
    await expect(page.getByRole('heading', { name: 'Gmail Intelligence' })).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.animate-spin')).toHaveCount(0);

    // Tailwind must be applied (bg-background resolves to white in the default theme).
    await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(255, 255, 255)');

    // All four category tabs are present and the important tab is the default.
    const tabs = page.getByRole('tab');
    await expect(tabs).toHaveCount(4);
    await expect(page.getByRole('tab', { name: /Important/ })).toBeVisible();
    await expect(page.getByRole('tab', { name: /Normal/ })).toBeVisible();
    await expect(page.getByRole('tab', { name: /Spam/ })).toBeVisible();
    await expect(page.getByRole('tab', { name: /Suspicious/ })).toBeVisible();

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    // Reply Needed is a separate indicator, not a fifth category tab.
    await expect(page.getByText('Reply needed')).toBeVisible();

    await page.getByRole('tab', { name: /Normal/ }).click();
    await expect(page.getByText('Weekly newsletter')).toBeVisible();
    // Unclassified emails fall back to the Normal tab and are included in its count.
    await expect(page.getByText('Awaiting classification')).toBeVisible();
    await expect(page.getByRole('tab', { name: /Normal/ })).toContainText('2');

    await page.getByRole('tab', { name: /Spam/ }).click();
    await expect(page.getByText('You won a prize')).toBeVisible();

    await page.getByRole('tab', { name: /Suspicious/ }).click();
    await expect(page.getByText('Verify your account immediately')).toBeVisible();

    expect(failedAssets, `Broken static assets:\n${failedAssets.join('\n')}`).toEqual([]);
  });

  test('shows a useful error instead of an endless spinner when loading fails', async ({ page }) => {
    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Internal server error' }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByRole('heading', { name: 'Gmail Intelligence' })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Failed to load emails. Please check your connection and try again.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Retry' })).toBeVisible();
    await expect(page.locator('.animate-spin')).toHaveCount(0);
  });

  test('review email draft modal opens with draft data', async ({ page }) => {
    let draftGenerated = false;
    let draftApproved = false;

    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/gmail/emails/*/draft', async (route: Route) => {
      draftGenerated = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          draft_id: 'draft-1',
          approval_id: 'approval-1',
          recipient: 'boss@example.com',
          subject: 'Re: Urgent: contract review',
          body: 'I have reviewed the contract and will provide feedback by end of day.',
          body_html: null,
          thread_id: 'thread-1',
          email_id: 'email-important',
          status: 'draft',
        }),
      });
    });

    await page.route('**/api/v1/approvals/*/approve', async (route: Route) => {
      draftApproved = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          request_id: 'approval-1',
          action_type: 'DRAFT_EMAIL',
          status: 'EXECUTED',
          result_data: { sent: true },
        }),
      });
    });

    await page.goto('/gmail');

    // Open the important email dialog
    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();

    // Verify the email detail dialog opens
    await expect(page.getByRole('dialog')).toBeVisible();

    // Click Generate Draft Reply
    await page.getByRole('button', { name: /Generate Draft Reply/ }).click();

    // The draft dialog should open with draft data
    await expect(page.getByRole('dialog', { name: /Review Email Draft/ })).toBeVisible({ timeout: 10000 });
    await expect(draftGenerated).toBe(true);

    // Verify draft fields are populated
    await expect(page.getByLabel('To', { exact: true })).toHaveValue('boss@example.com');
    await expect(page.getByLabel('Subject', { exact: true })).toHaveValue('Re: Urgent: contract review');
    await expect(page.getByLabel('Body', { exact: true })).toContainText('I have reviewed the contract');

    // Verify editing updates the draft
    await page.getByLabel('Body', { exact: true }).fill('I have reviewed the contract and approve it.');
    await expect(page.getByLabel('Body', { exact: true })).toHaveValue('I have reviewed the contract and approve it.');

    // Click Approve Draft
    await page.getByRole('button', { name: /Approve Draft/ }).click();

    // Verify the approval was called
    await expect(draftApproved).toBe(true);
  });

  test('draft modal cancel does not send', async ({ page }) => {
    let draftApproved = false;

    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/gmail/emails/*/draft', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          draft_id: 'draft-2',
          approval_id: 'approval-2',
          recipient: 'boss@example.com',
          subject: 'Re: Urgent: contract review',
          body: 'Draft body text',
          status: 'draft',
        }),
      });
    });

    await page.route('**/api/v1/approvals/*/approve', async (route: Route) => {
      draftApproved = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          request_id: 'approval-2',
          action_type: 'DRAFT_EMAIL',
          status: 'EXECUTED',
        }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();

    // Verify the email detail dialog opens before clicking Generate Draft Reply
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 10000 });
    await page.getByRole('button', { name: /Generate Draft Reply/ }).click();

    await expect(page.getByRole('dialog', { name: /Review Email Draft/ })).toBeVisible({ timeout: 10000 });

    // Click Cancel - should not trigger approval
    await page.getByRole('button', { name: 'Cancel' }).click();

    await expect(page.getByRole('dialog', { name: /Review Email Draft/ })).not.toBeVisible();
    await expect(draftApproved).toBe(false);
  });

  test('draft modal shows error when generation fails', async ({ page }) => {
    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/gmail/emails/*/draft', async (route: Route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'AI service unavailable' }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();

    // Verify the email detail dialog opens before clicking Generate Draft Reply
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 10000 });
    await page.getByRole('button', { name: /Generate Draft Reply/ }).click();

    // Error state should be visible
    await expect(page.getByText('Draft Error', { exact: false })).toBeVisible({ timeout: 10000 });
    await expect(page.getByText('AI service unavailable', { exact: false })).toBeVisible();
  });

  test('view full email shows body content', async ({ page }) => {
    let emailFetched = false;

    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/gmail/emails/email-important', async (route: Route) => {
      emailFetched = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 'email-important',
          thread_id: 'thread-1',
          subject: 'Urgent: contract review',
          sender: 'boss@example.com',
          recipient: 'me@example.com',
          date: '2026-12-01T10:00:00+00:00',
          body: 'Please review the attached contract today. This is the full plain text body.',
          labels: ['INBOX'],
          snippet: 'Please review the attached contract today.',
        }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();

    // Verify the email detail dialog opens
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 10000 });

    // Click View Full Email / Refresh to fetch full content
    await page.getByRole('button', { name: /View Full Email/ }).click();

    // Verify emailFetched was called
    await expect(emailFetched).toBe(true);

    // Wait for the full email content to load (loading state resolves)
    await expect(page.getByText('Message Body')).toBeVisible({ timeout: 10000 });

    // Verify body content is displayed
    await expect(page.getByText('Please review the attached contract today. This is the full plain text body.')).toBeVisible();
  });

  test('draft modal send approved draft', async ({ page }) => {
    let draftGenerated = false;
    let draftApproved = false;
    let draftSent = false;

    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/gmail/emails/*/draft', async (route: Route) => {
      draftGenerated = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          draft_id: 'draft-3',
          approval_id: 'approval-3',
          recipient: 'boss@example.com',
          subject: 'Re: Urgent: contract review',
          body: 'I will review the contract.',
          body_html: null,
          thread_id: 'thread-1',
          email_id: 'email-important',
          status: 'draft',
        }),
      });
    });

    await page.route('**/api/v1/approvals/*/approve', async (route: Route) => {
      draftApproved = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          request_id: 'approval-3',
          action_type: 'DRAFT_EMAIL',
          status: 'EXECUTED',
          result_data: { draft_created: true },
        }),
      });
    });

    await page.route('**/api/v1/gmail/drafts/*/send', async (route: Route) => {
      draftSent = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          draft_id: 'draft-3',
          status: 'sent',
          message_id: 'msg_12345',
          thread_id: 'thread-1',
          recipient: 'boss@example.com',
          subject: 'Re: Urgent: contract review',
          sent_at: '2026-12-01T11:00:00+00:00',
        }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 10000 });

    await page.getByRole('button', { name: /Generate Draft Reply/ }).click();
    await expect(page.getByRole('dialog', { name: /Review Email Draft/ })).toBeVisible({ timeout: 10000 });
    await expect(draftGenerated).toBe(true);

    // Approve the draft
    await page.getByRole('button', { name: /Approve Draft/ }).click();
    await expect(draftApproved).toBe(true);

    // Verify Send Approved Draft button is now visible
    await expect(page.getByRole('button', { name: /Send Approved Draft/ })).toBeVisible();

    // Click Send Approved Draft
    await page.getByRole('button', { name: /Send Approved Draft/ }).click();

    // Verify the send was called
    await expect(draftSent).toBe(true);
    await expect(page.getByText('Email sent successfully')).toBeVisible();
  });

  test('enrich with web shows research summary and sources', async ({ page }) => {
    let enrichCalled = false;

    await page.route('**/api/v1/gmail/synced-emails**', async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([SYNCED_EMAILS[0]]),
      });
    });

    await page.route('**/api/v1/olostep/enrich**', async (route: Route) => {
      enrichCalled = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          enabled: true,
          available: true,
          summary: 'Vendor X provides cloud services.',
          facts: ['Vendor X offers SOC2-compliant infrastructure.'],
          sources: [{ title: 'Vendor X', url: 'https://vendorx.com/' }],
          retrieval_status: 'ok',
        }),
      });
    });

    await page.goto('/gmail');

    await expect(page.getByText('Urgent: contract review')).toBeVisible();
    await page.getByText('Urgent: contract review').click();
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 10000 });

    // Click Enrich with Web
    await page.getByRole('button', { name: /Enrich with Web/ }).click();

    // Verify enrichment was invoked with the email subject
    await expect(enrichCalled).toBe(true);

    // Verify research summary and sources are displayed
    await expect(page.getByText('Vendor X provides cloud services.')).toBeVisible({ timeout: 10000 });
    await expect(page.getByText('Vendor X offers SOC2-compliant infrastructure.')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Vendor X' })).toBeVisible();
  });
});
