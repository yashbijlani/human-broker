import { expect, test } from "@playwright/test";

test("two users complete the agent-to-agent introduction lifecycle", async ({ page, request }) => {
  // Start from a known demo state (demo reset is dev-gated on the server).
  const reset = await request.post("/api/auth/reset-demo");
  expect(reset.ok()).toBeTruthy();

  await page.goto("/");

  // Enter as Maya, who starts with an unapproved profile.md.
  await page.getByRole("button", { name: /Maya Lin/i }).click();
  const nav = page.locator('nav[aria-label="Primary sections"]');
  await expect(nav.getByRole("button", { name: /Agent Chat/i })).toBeVisible();

  // Ask the agent to find a designer, which triggers the first-request approval gate.
  const composer = page.getByPlaceholder(/Tell your agent about yourself/i);
  await composer.fill("Find me a product designer interested in calm AI interfaces and typography.");
  await composer.press("Enter");

  const approve = page.getByRole("button", {
    name: /Approve profile\.md & Send/i,
  });
  await expect(approve).toBeVisible({ timeout: 120_000 });
  await approve.click();

  await expect(page.getByText(/introduction request\(s\) sent/i)).toBeVisible({ timeout: 120_000 });

  // Switch to Julian and inspect the ranked inbox.
  await page.getByLabel("Switch user account").selectOption("julian@humanbroker.dev");
  await nav.getByRole("button", { name: /Incoming Requests/i }).click();

  const mayaCard = page
    .getByTestId("incoming-request-card")
    .filter({ hasText: "Maya Lin" })
    .first();
  await expect(mayaCard).toBeVisible({ timeout: 60_000 });
  await expect(mayaCard.getByText(/% Compatibility/)).toBeVisible();

  await mayaCard.getByRole("button", { name: /^Accept$/ }).click();
  await expect(mayaCard.getByText("Accepted").first()).toBeVisible();

  // Back to Maya: the outgoing request reflects the decision.
  await page.getByLabel("Switch user account").selectOption("maya@humanbroker.dev");
  await nav.getByRole("button", { name: /Outgoing Requests/i }).click();

  const julianCard = page
    .getByTestId("outgoing-request-card")
    .filter({ hasText: "Julian Vance" })
    .first();
  await expect(julianCard).toBeVisible({ timeout: 60_000 });
  await expect(julianCard.getByText("Accepted").first()).toBeVisible();
});
