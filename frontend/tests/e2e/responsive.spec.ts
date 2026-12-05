import { test, expect, Page } from '@playwright/test';
import { generateTestEmail, registerUser, loginUser } from './helpers';

const VIEWPORTS = [
  { width: 320, height: 768, label: '320px (mobile)' },
  { width: 375, height: 812, label: '375px (mobile)' },
  { width: 390, height: 844, label: '390px (mobile)' },
  { width: 430, height: 932, label: '430px (mobile)' },
  { width: 768, height: 1024, label: '768px (tablet)' },
  { width: 1024, height: 768, label: '1024px (laptop)' },
  { width: 1280, height: 800, label: '1280px (desktop)' },
  { width: 1440, height: 900, label: '1440px (desktop)' },
  { width: 1920, height: 1080, label: '1920px (desktop)' },
];

async function assertNoHorizontalOverflow(page: Page) {
  await page.waitForLoadState('networkidle');
  const info = await page.evaluate(() => {
    const doc = document.documentElement;
    const body = document.body;
    let offender = '';
    let offenderWidth = 0;
    let offenderParent = 0;
    // Walk elements to find one wider than its parent content box.
    const walk = (node: Element) => {
      if (!(node instanceof HTMLElement)) return;
      const rect = node.getBoundingClientRect();
      const parent = node.parentElement;
      const parentInner = parent ? parent.clientWidth : window.innerWidth;
      if (rect.width > parentInner + 1 && rect.width > offenderWidth) {
        offender = (node.tagName + (node.className ? '.' + String(node.className).split(' ').slice(0, 3).join('.') : '')).slice(0, 120);
        offenderWidth = rect.width;
        offenderParent = parentInner;
      }
      node.childNodes.forEach((c) => walk(c as Element));
    };
    walk(doc);
    return {
      scroll: doc.scrollWidth,
      client: doc.clientWidth,
      bodyScroll: body.scrollWidth,
      bodyClient: body.clientWidth,
      offender,
      offenderWidth,
      offenderParent,
    };
  });
  const overflow = info.scroll > info.client;
  if (overflow) {
    console.log(`OVERFLOW DETAILS: ${JSON.stringify(info)}`);
  }
  expect(overflow).toBe(false);
}

test.describe('Responsive viewport audit — public pages', () => {
  const password = 'password123';
  let email = '';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      email = generateTestEmail();
      await registerUser(page, email, password, 'Responsive Tester');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
  });

  for (const vp of VIEWPORTS) {
    test(`login page loads without horizontal overflow at ${vp.label}`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/login');
      await expect(page.getByRole('heading', { name: /Welcome back/i })).toBeVisible();
      await expect(page.getByLabel('Email')).toBeVisible();
      await expect(page.getByLabel('Password')).toBeVisible();
      await expect(page.getByRole('button', { name: /Sign in/i })).toBeVisible();
      await assertNoHorizontalOverflow(page);
    });

    test(`register page loads without horizontal overflow at ${vp.label}`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/register');
      await expect(page.getByRole('heading', { name: /Create your account/i })).toBeVisible();
      await expect(page.getByLabel('Email')).toBeVisible();
      await expect(page.locator('input[name="password"]')).toBeVisible();
      await expect(page.getByRole('button', { name: /Create account/i })).toBeVisible();
      await assertNoHorizontalOverflow(page);
    });
  }
});

test.describe('Responsive viewport audit — Gmail Intelligence', () => {
  const password = 'password123';
  let email = '';
  let isRegistered = false;

  test.beforeEach(async ({ page }) => {
    if (!isRegistered) {
      email = generateTestEmail();
      await registerUser(page, email, password, 'Responsive Gmail');
      isRegistered = true;
    } else {
      await loginUser(page, email, password);
    }
  });

  for (const vp of [320, 768, 1280]) {
    test(`gmail dashboard at ${vp}px: menu + no overflow`, async ({ page }) => {
      await page.setViewportSize({ width: vp, height: 768 });
      await page.goto('/gmail');
      await expect(page.getByRole('heading', { name: 'Gmail Intelligence' })).toBeVisible();

      const tabList = page.getByRole('tablist');
      await expect(tabList).toBeVisible();
      const tabListOverflows = await tabList.evaluate(
        (element) => element.scrollWidth > element.clientWidth + 1
      );
      expect(tabListOverflows).toBe(false);

      await assertNoHorizontalOverflow(page);

      if (vp <= 768) {
        const menu = page.getByRole('button', { name: /Toggle menu/i });
        await expect(menu).toBeVisible();
        await menu.click();
        await expect(page.getByRole('link', { name: /Gmail Intelligence/i })).toBeVisible();
      } else {
        await expect(page.getByRole('link', { name: /Gmail Intelligence/i })).toBeVisible();
      }
    });
  }
});
