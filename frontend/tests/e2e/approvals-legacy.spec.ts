import { test, expect, Page } from '@playwright/test';

interface MockApproval {
  id: string;
  action_type: string;
  summary: string;
  status: string;
  proposed_payload: Record<string, unknown>;
}

const LEGACY_APPROVAL: MockApproval = {
  id: 'legacy-approval-1',
  action_type: 'TRIGGER_N8N_WORKFLOW',
  summary: 'Legacy daily email workflow trigger',
  status: 'PENDING',
  proposed_payload: { workflow_id: 'daily_email', workflow_name: 'Daily Email' },
};

const SEND_EMAIL_APPROVAL: MockApproval = {
  id: 'send-approval-1',
  action_type: 'SEND_EMAIL',
  summary: 'Send weekly update email',
  status: 'PENDING',
  proposed_payload: { to: 'exec@example.com', subject: 'Weekly update', body: 'Hello' },
};

async function mockAuthAndApprovals(page: Page, approvals: MockApproval[]) {
  await page.addInitScript(() => {
    localStorage.setItem('access_token', 'fake-test-token');
  });

  await page.route(
    (url) => url.pathname.endsWith('/api/v1/auth/me'),
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 'test-user-1',
          email: 'legacy@example.com',
          full_name: 'Legacy User',
          is_active: true,
          created_at: '2025-01-01T10:00:00Z',
        }),
      });
    }
  );

  await page.route(
    (url) => url.pathname.endsWith('/api/v1/approvals'),
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          approvals.map((a) => ({
            ...a,
            user_id: 'test-user-1',
            payload_hash: 'deadbeef',
            created_at: '2025-01-01T10:00:00Z',
            updated_at: '2025-01-01T10:00:00Z',
          }))
        ),
      });
    }
  );
}

test.describe('Legacy approval records', () => {
  test('renders retired action type as LEGACY — REMOVED with no decision controls', async ({ page }) => {
    await mockAuthAndApprovals(page, [LEGACY_APPROVAL]);

    await page.goto('/approvals');
    await page.waitForLoadState('networkidle');

    // Retired action types are labelled as legacy, not as active functionality.
    await expect(page.getByText('LEGACY — REMOVED')).toBeVisible();
    // Original status is preserved.
    await expect(page.getByText('PENDING', { exact: true })).toBeVisible();

    await page.locator('button:has(svg.lucide-eye)').first().click();
    await expect(page.getByRole('heading', { name: 'Approval Request', exact: true })).toBeVisible();

    // Historical details remain visible.
    const detailDialog = page.getByRole('dialog');
    await expect(page.getByText('Legacy action — removed from the system')).toBeVisible();
    await expect(detailDialog.getByText('Legacy daily email workflow trigger')).toBeVisible();

    // No approve/reject/retry controls are offered for legacy records.
    await expect(page.getByRole('button', { name: 'Approve' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Reject' })).toHaveCount(0);
    await expect(detailDialog.getByRole('button', { name: 'Close' }).first()).toBeVisible();
  });

  test('current SEND_EMAIL approvals still offer approve and reject controls', async ({ page }) => {
    await mockAuthAndApprovals(page, [SEND_EMAIL_APPROVAL]);

    await page.goto('/approvals');
    await page.waitForLoadState('networkidle');

    await expect(page.getByText('SEND EMAIL')).toBeVisible();

    await page.locator('button:has(svg.lucide-eye)').first().click();
    await expect(page.getByRole('heading', { name: 'Approval Request', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Approve' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Reject' })).toBeVisible();
  });
});
