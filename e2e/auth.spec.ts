import { test, expect } from '@playwright/test';

/**
 * Auth/role tests run against real accounts supplied via env vars.
 * Each block skips when its credentials are not provided so the suite
 * stays green on contributor machines that only have one test account.
 *
 * Required env vars (any subset):
 *   E2E_ADMIN_EMAIL / E2E_ADMIN_PASSWORD
 *   E2E_SENIOR_EMAIL / E2E_SENIOR_PASSWORD
 *   E2E_JUNIOR_EMAIL / E2E_JUNIOR_PASSWORD
 */

const adminEmail = process.env.E2E_ADMIN_EMAIL;
const adminPassword = process.env.E2E_ADMIN_PASSWORD;
const seniorEmail = process.env.E2E_SENIOR_EMAIL;
const seniorPassword = process.env.E2E_SENIOR_PASSWORD;
const juniorEmail = process.env.E2E_JUNIOR_EMAIL;
const juniorPassword = process.env.E2E_JUNIOR_PASSWORD;

test.describe('Admin login', () => {
  test.skip(!adminEmail || !adminPassword, 'E2E_ADMIN_EMAIL / E2E_ADMIN_PASSWORD not set');

  test('Admin can login and see Admin Tools', async ({ page }) => {
    await page.goto('/login');
    await page.fill('input[type="email"]', adminEmail!);
    await page.fill('input[type="password"]', adminPassword!);
    await page.click('button[type="submit"]');

    await page.waitForURL('/dashboard');
    await expect(page.locator('h1')).toContainText('Herramientas');
    await expect(page.locator('text=Herramientas de Admin')).toBeVisible();
  });
});

test.describe('Senior Accountant login', () => {
  test.skip(!seniorEmail || !seniorPassword, 'E2E_SENIOR_EMAIL / E2E_SENIOR_PASSWORD not set');

  test('Senior Accountant can login but does not see Admin Tools', async ({ page }) => {
    await page.goto('/login');
    await page.fill('input[type="email"]', seniorEmail!);
    await page.fill('input[type="password"]', seniorPassword!);
    await page.click('button[type="submit"]');

    await page.waitForURL('/dashboard');
    await expect(page.locator('text=Herramientas de Admin')).toBeHidden();
  });
});

test.describe('Junior Staff login', () => {
  test.skip(!juniorEmail || !juniorPassword, 'E2E_JUNIOR_EMAIL / E2E_JUNIOR_PASSWORD not set');

  test('Junior Staff can login but does not see Admin Tools', async ({ page }) => {
    await page.goto('/login');
    await page.fill('input[type="email"]', juniorEmail!);
    await page.fill('input[type="password"]', juniorPassword!);
    await page.click('button[type="submit"]');

    await page.waitForURL('/dashboard');
    await expect(page.locator('text=Herramientas de Admin')).toBeHidden();
  });
});
