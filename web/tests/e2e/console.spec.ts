import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const fx = JSON.parse(readFileSync(new URL('../../src/mock/fixtures.json', import.meta.url), 'utf8'))

async function signIn(page: any, user = 'neha') {
  await page.goto('/staff')
  await page.getByLabel('Username').fill(user)
  await page.getByLabel('Password').fill('change-me-staff')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel('SMS code').fill('654321')
  await page.getByRole('button', { name: 'Verify' }).click()
}

test('control room shows tiers and the dock timeline', async ({ page }) => {
  await signIn(page)
  await expect(page.getByText('Exception tiers')).toBeVisible()
  await expect(page.getByRole('img', { name: 'Dock timeline' })).toBeVisible()
  await expect(page.getByText('Legacy overrun conflict', { exact: true })).toBeVisible()
  await expect(page.getByRole('tab', { name: /Engineering/ })).toHaveCount(0) // coordinator: no admin tab
})

test('coordinator approves a tier-2 request with a reason', async ({ page }) => {
  test.skip(!fx.console.approvals.length, 'no approval in fixtures')
  await signIn(page)
  await page.getByRole('tab', { name: /Approvals/ }).click()
  const approve = page.getByRole('button', { name: 'Approve' }).first()
  if (fx.console.approvals[0].min_role !== 'coordinator') {
    await expect(approve).toBeDisabled()
    return
  }
  await expect(approve).toBeDisabled()
  await page.getByLabel(/Reason/).first().fill('consignee agreed by phone')
  await approve.click()
  await expect(page.getByText('Decided')).toBeVisible()
})

test('assisted booking from a tier-3 ticket', async ({ page }) => {
  await signIn(page)
  await page.getByRole('tab', { name: /Tickets/ }).click()
  await page.getByRole('row', { name: /contradictory data/ }).click()
  await expect(page.getByText('Hand-off record')).toBeVisible()
  await page.getByRole('button', { name: 'Start from this conversation' }).click()
  await page.getByRole('button', { name: 'Get options' }).click()
  const opts = page.getByRole('radio')
  await expect(opts.first()).toBeVisible()
  if (await opts.count() > 1) {
    await opts.nth(1).check()
    await expect(page.getByRole('button', { name: 'Book' })).toBeDisabled() // not #1 -> reason required
    await opts.nth(0).check()
  } else {
    await opts.nth(0).check()
  }
  await page.getByRole('button', { name: 'Book' }).click()
  await expect(page.getByText(/manual override, audited/)).toBeVisible()
})

test('staff see English with the original and a language badge', async ({ page }) => {
  await signIn(page)
  await page.getByRole('tab', { name: /Tickets/ }).click()
  await page.getByRole('row', { name: /safety/ }).click()
  await expect(page.getByText(/Original: mera accident/)).toBeVisible()
  await expect(page.getByText('machine translation').first()).toBeVisible()
})

test('admin is refused at /staff and signs in at /admin with an authenticator code', async ({ page }) => {
  await page.goto('/staff')
  await page.getByLabel('Username').fill('admin')
  await page.getByLabel('Password').fill('change-me-staff')
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByText('Admins sign in at /admin.')).toBeVisible()
  await page.goto('/admin')
  await page.getByLabel('Username').fill('admin')
  await page.getByLabel('Password').fill('change-me-staff')
  await page.getByRole('button', { name: 'Continue' }).click()
  await page.getByLabel(/authenticator app/).fill('246810')
  await page.getByRole('button', { name: 'Verify' }).click()
  await expect(page.getByRole('tab', { name: /Tickets/ })).toHaveCount(0)        // no operations tabs for admin
  await page.getByRole('tab', { name: /Engineering/ }).click()
  await page.getByRole('button', { name: 'Pause automation' }).click()
  await expect(page.getByText('automation paused')).toBeVisible()
})
