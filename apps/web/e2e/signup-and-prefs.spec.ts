import { expect, test } from "@playwright/test";

test("new user can sign up from the auth gate and land in the app", async ({ page }) => {
  await page.goto("/");

  await page.getByRole("button", { name: /New here\? Create an account/i }).click();
  await page.getByLabel("Display name").fill("E2E Tester");
  await page.getByLabel("Email").fill(`e2e-signup-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("a-long-enough-password");
  await page.getByLabel("Age").fill("30");
  await page.getByLabel(/I accept the terms of service/).check();

  await page.getByRole("button", { name: /^Create account$/i }).click();

  // Signup is uniform (no account-existence oracle) and does not auto-login:
  // it asks the user to verify by email, then sign in.
  await expect(page.getByText(/Check your inbox/i)).toBeVisible();
  await page.getByLabel("Password").fill("a-long-enough-password");
  await page.getByRole("button", { name: /^Sign In$/i }).click();

  const nav = page.locator('nav[aria-label="Primary sections"]');
  await expect(nav.getByRole("button", { name: /Agent Chat/i })).toBeVisible();
  await expect(page.getByTestId("chat-composer")).toBeVisible();
});

test("approval card deselection survives a reload", async ({ page, request }) => {
  const reset = await request.post("/api/auth/reset-demo");
  expect(reset.ok()).toBeTruthy();

  await page.goto("/");
  await page.getByRole("button", { name: /Maya Lin/i }).click();

  const composer = page.getByTestId("chat-composer");
  await composer.fill("Find me a frontend architect who cares about calm UX.");
  await composer.press("Enter");

  const send = page.getByRole("button", { name: /Send \d+ introduction/i });
  await expect(send).toBeVisible({ timeout: 120_000 });

  const boxes = page.getByRole("checkbox");
  const total = await boxes.count();
  expect(total).toBeGreaterThan(1);

  await boxes.first().uncheck();
  const expectedText = await send.innerText();
  await expect(send).toHaveText(expectedText);

  await page.reload();

  // Session persists, chat restores, and the unchecked candidate stays unchecked.
  await expect(page.getByTestId("chat-composer")).toBeVisible();
  await expect(send).toHaveText(expectedText, { timeout: 120_000 });
  await expect(page.getByRole("checkbox").first()).not.toBeChecked();
});
