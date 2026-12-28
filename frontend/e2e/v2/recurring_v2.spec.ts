// Our Recurring screen, on a made-up year of statements for the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_recurring.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("it fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1440]) {
      const what = `Recurring at ${width}, ${colorScheme}`;
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/recurring`);
      await expect(page.getByRole("heading", { name: "Must pay" })).toBeVisible();
      await page.getByRole("button", { name: /^Details: Sample Landlord/ }).click();
      await addOverflowFailures(page, what, failures);
      await addAxeFailures(page, what, failures);
    }
  }
  expect(failures).toEqual([]);
});

test("an EMI to an own account is counted with the keyboard, and undone", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  const yes = page.getByRole("button", { name: /^Yes, count it: To Aarav.* as Loan EMI/ });
  await yes.focus();
  await page.keyboard.press("Enter");
  await expect(yes).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Details: To Aarav/ })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(yes).toBeVisible();
});

test("privacy mode hides amounts and payees", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  await expect(page.getByRole("heading", { name: "Must pay" })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.getByText("Name hidden").first()).toBeVisible();
  const said = await page.evaluate(() =>
    [document.body.textContent, ...Array.from(document.querySelectorAll("[aria-label]"), (el) => el.getAttribute("aria-label"))].join("\n")
  );
  expect(said).not.toMatch(/Sample Landlord|Sample Cook|Netflix/i);
});

test("a phone finds it under More", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(server.url);
  await page.getByRole("button", { name: /^More/ }).click();
  await page.getByRole("menuitem", { name: "Recurring" }).click();
  await expect(page.getByRole("heading", { name: "Must pay" })).toBeVisible();
});
