import { expect, test } from '@playwright/test';

test('opens the current portal in fixture mode and preserves the selected view', async ({ page }) => {
  await page.goto('/?section=overview&sub=assurance');
  await expect(page.getByText('Fixture environment')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Business Service Assurance' })).toBeVisible();
  await expect(page.getByText('No business services are registered for assurance.')).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Business Service Assurance' })).toBeVisible();
});

test('shows evidence gaps in Teams quality and network readiness', async ({ page }) => {
  await page.goto('/?section=cloud&sub=teams');
  await expect(page.getByRole('heading', { name: 'Microsoft Teams Assurance' })).toBeVisible();
  await expect(page.getByText('Awaiting the first successful call sync.')).toBeVisible();
  await page.getByRole('button', { name: /Graph Audio Quality/ }).click();
  await expect(page.getByRole('heading', { name: 'Graph Audio Stream Quality' })).toBeVisible();
  await expect(page.getByText('100%', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: /Network Readiness & QoS/ }).click();
  await expect(page.getByText('Unmeasured').first()).toBeVisible();
  await expect(page.getByText('0 (No Drops)')).toHaveCount(0);
});

test('reads alert events and changes the portal theme', async ({ page }) => {
  await page.goto('/?section=events&sub=explorer');
  await expect(page.getByRole('heading', { name: 'Logs & Events' })).toBeVisible();
  await expect(page.getByText('No alert source events have been received.')).toBeVisible();
  const theme = page.getByRole('button', { name: 'Dark theme' });
  await theme.click();
  await expect(theme).toHaveAttribute('aria-pressed', 'true');
  await page.reload();
  await expect(theme).toHaveAttribute('aria-pressed', 'true');
});

test('shows proposed synthetic applications and separates quality from transactions', async ({ page }) => {
  await page.goto('/?section=synthetics&sub=service-assurance');
  await expect(page.getByRole('heading', { name: 'Synthetic Service Assurance' })).toBeVisible();
  await page.getByRole('button', { name: 'Critical applications', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Airline Business Systems' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Amadeus', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'OASES', exact: true }).click();
  await expect(page.getByLabel('Application')).toHaveValue('oases');
  await expect(page.getByText('No configured checks match this view.')).toBeVisible();
  await page.getByRole('button', { name: 'Business transactions', exact: true }).click();
  await expect(page.getByText('No configured checks match this view.')).toBeVisible();
});
