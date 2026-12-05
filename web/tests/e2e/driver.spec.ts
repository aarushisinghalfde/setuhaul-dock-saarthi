import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

const fx = JSON.parse(readFileSync(new URL('../../src/mock/fixtures.json', import.meta.url), 'utf8'))

// Demo-mode E2E: login -> delay -> cards -> hold -> confirm -> trip shows the new slot.
test('driver reports delay, holds and confirms a slot', async ({ page }) => {
  await page.goto('/driver')
  await page.getByRole('button', { name: 'ਪੰਜਾਬੀ' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText('ਸਾਈਨ ਇਨ')
  await page.getByRole('button', { name: 'English' }).click()
  await page.getByLabel('Driver ID').fill(fx.driver.driver_id)
  await page.getByLabel(/Booking code/).fill(fx.driver.booking_code)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByTestId('trip')).toContainText(fx.driver.trip_before.order_reference)

  await page.getByLabel('Type your message…').fill(fx.driver.message_text)
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(page.getByText('Nothing is booked until you tap Hold')).toBeVisible()
  const cards = page.getByTestId('offer')
  await expect(cards.first()).toBeVisible()
  expect(await cards.count()).toBeGreaterThan(0)

  await cards.first().getByRole('button', { name: 'Hold' }).click()
  await expect(page.getByRole('timer')).toBeVisible()
  await page.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByText(/^Booked: Dock/)).toBeVisible()
  const s = fx.driver.trip_after.current_slot
  await expect(page.getByTestId('trip')).toContainText(`Dock ${s.dock_code}, ${s.start.slice(11, 16)}`)
  await expect(page.getByText('Did this solve it?')).toBeVisible()
})

test('wrong booking code gets a generic error', async ({ page }) => {
  await page.goto('/driver')
  await page.getByLabel('Driver ID').fill(fx.driver.driver_id)
  await page.getByLabel(/Booking code/).fill('ZZZZZZ')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Check your driver ID and booking code')
})

test('driver app fits a 360px phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/driver')
  const w = await page.evaluate(() => document.documentElement.scrollWidth)
  expect(w).toBeLessThanOrEqual(360)
})

test('no booking code: password step, then a passcode by SMS (no code shown on screen)', async ({ page }) => {
  await page.goto('/driver')
  await page.getByLabel('Driver ID').fill(fx.driver.driver_id)
  await page.getByRole('button', { name: /No booking code/ }).click()
  await expect(page.getByLabel('Password')).toBeVisible()
  await page.getByRole('button', { name: /Text me a passcode/ }).click()
  await expect(page.getByText(/demo code/i)).toHaveCount(0)
  await page.getByLabel(/6-digit code/).fill('123456')
  await page.getByRole('button', { name: 'Verify' }).click()
  await expect(page.getByTestId('trip')).toContainText(fx.driver.trip_before.order_reference)
})
