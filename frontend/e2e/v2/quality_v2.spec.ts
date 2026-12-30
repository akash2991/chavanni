// Our Quality screen: how sure the figures are, on the demo family with made-up statements and loans.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, openOtherChecks } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_loans.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(180_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1500]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/health`);
      await expect(page.getByRole("heading", { name: "Settle these first" })).toBeVisible();
      await expect(page.getByRole("button", { name: /^Open / }).first()).toBeVisible();
      if (process.env.QUALITY_PICTURES) {
        await page.screenshot({ path: `${process.env.QUALITY_PICTURES}/quality-${width}-${colorScheme}.png`, fullPage: width === 390 });
      }
      await addOverflowFailures(page, `Quality at ${width}, ${colorScheme}`, failures);
      await addAxeFailures(page, `Quality at ${width}, ${colorScheme}`, failures);
      await openOtherChecks(page);
      await expect(page.getByRole("heading", { name: "Statement sources" })).toBeVisible();
      await addOverflowFailures(page, `Its other checks at ${width}, ${colorScheme}`, failures);
      await addAxeFailures(page, `Its other checks at ${width}, ${colorScheme}`, failures);
    }
  }
  expect(failures).toEqual([]);
});

test("a part of a bar lists what is in it, and a yes raises it until it is undone", async ({ page }) => {
  await page.goto(`${server.url}/health`);
  const areas = page.getByRole("list", { name: "How sure each area is" });
  const inferred = areas.getByRole("button", { name: /^Bank payments: 3 Inferred/ });
  await inferred.click();
  await expect(inferred).toHaveAttribute("aria-pressed", "true");
  const list = page.getByRole("region", { name: "Bank payments: 3 Inferred" });
  const before = await inferred.getAttribute("aria-label");
  await list.getByRole("button", { name: /^Yes, this is right: / }).first().click();
  await expect(page.getByRole("status").filter({ hasText: "confirmed" })).toBeVisible();
  await expect(inferred).not.toHaveAttribute("aria-label", before!);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(inferred).toHaveAttribute("aria-label", before!);
});

test("a payment nobody recognised says so in Bank, and a link finds it", async ({ page }) => {
  await page.goto(`${server.url}/health`);
  await page.getByRole("button", { name: /^Bank payments: 1 Unknown/ }).click();
  const list = page.getByRole("region", { name: "Bank payments: 1 Unknown" });
  await list.getByRole("button", { name: /^Open / }).first().click();
  await expect(page.getByRole("heading", { name: "Bank", level: 1 })).toBeVisible();
});

test("privacy mode hides amounts", async ({ page }) => {
  await page.goto(`${server.url}/health`);
  await expect(page.getByRole("button", { name: /^Open / }).first()).toBeVisible();
  await expectPrivacyHidesAmounts(page);
});
