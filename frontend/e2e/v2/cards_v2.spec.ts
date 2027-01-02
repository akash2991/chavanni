// Our Credit cards screen, on made-up statements for the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { openPage } from "./menu";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, openPart } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_cards.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("it fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 5000 });
      await page.goto(`${server.url}/cards`);
      // The page opens on the part that was open last, which the round before left on Payments.
      await openPart(page, "Cards");
      await expect(page.getByRole("group", { name: /^HDFC Bank ••7890/ })).toBeVisible();
      await addOverflowFailures(page, `Cards at ${width}, ${colorScheme}`, failures);
      await addAxeFailures(page, `Cards at ${width}, ${colorScheme}`, failures);
      await openPart(page, "Payments");
      await page.getByRole("button", { name: /^HDFC Bank ••7890/ }).first().click();
      await expect(page.getByText("Credit card bill").first()).toBeVisible();
      await addOverflowFailures(page, `Credit cards at ${width}, ${colorScheme}`, failures);
      await addAxeFailures(page, `Credit cards at ${width}, ${colorScheme}`, failures);
    }
  }
  expect(failures).toEqual([]);
});

test("the dates change the total, and the menu opens the page beside Loans", async ({ page }) => {
  await page.goto(server.url);
  await openPage(page, "Credit cards");
  const total = page.getByRole("group", { name: "Card bills paid" });
  await expect(total).toBeVisible();
  const before = await total.innerText();
  await choiceIn(page.getByLabel("Date range: Credit cards"), "6M").click();
  await expect.poll(() => total.innerText()).not.toBe(before);
});

test("privacy mode hides amounts and digits", async ({ page }) => {
  await page.goto(`${server.url}/cards`);
  await expect(page.getByRole("group", { name: "Card bills paid" })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await openPart(page, "Payments");
  await expectPrivacyHidesAmounts(page);
});
