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
  const composer = page.getByTestId("chat-composer");
  await composer.fill("Find me a product designer interested in calm AI interfaces and typography.");
  await composer.press("Enter");

  const approve = page.getByRole("button", {
    name: /Send \d+ introduction/i,
  });
  await expect(approve).toBeVisible({ timeout: 120_000 });
  await approve.click();

  await expect(page.getByText(/introduction request\(s\) sent/i)).toBeVisible({ timeout: 120_000 });

  // Switch to Julian and inspect the ranked inbox. Wait for the new session to land
  // before changing tabs: the account-switch effect resets desktop to Agent Chat.
  await page.getByLabel("Switch user account").selectOption("julian@nameone.dev");
  await expect(page.getByRole("button", { name: /Open account menu/i })).toContainText(
    "Julian Vance",
  );
  await nav.getByRole("button", { name: /Incoming Requests/i }).click();

  const mayaCard = page
    .getByTestId("incoming-request-card")
    .filter({ hasText: "Maya Lin" })
    .first();
  await expect(mayaCard).toBeVisible({ timeout: 60_000 });

  await mayaCard.getByRole("button", { name: /Introduce us/ }).click();
  // A matched person leaves the inbox; the thread takes over.
  await expect(mayaCard).toHaveCount(0, { timeout: 60_000 });

  // Back to Maya: accepted introductions leave the outgoing list for the thread instead.
  await page.getByLabel("Switch user account").selectOption("maya@nameone.dev");
  await expect(page.getByRole("button", { name: /Open account menu/i })).toContainText(
    "Maya Lin",
  );
  await nav.getByRole("button", { name: /Outgoing Requests/i }).click();

  const julianCard = page
    .getByTestId("outgoing-request-card")
    .filter({ hasText: "Julian Vance" })
    .first();
  await expect(julianCard).toHaveCount(0, { timeout: 60_000 });

  // The yes opened a thread; a message appears exactly once even though the SSE echo and
  // the POST response both carry the same row.
  await nav.getByRole("button", { name: /^Messages$/i }).click();
  await page.getByRole("button", { name: /Julian Vance/i }).click();
  const directComposer = page.getByLabel("Message", { exact: true });
  await directComposer.fill("Nice to meet you.");
  await directComposer.press("Enter");
  await expect(page.getByTestId("direct-message")).toHaveCount(1, {
    timeout: 15_000,
  });
});
