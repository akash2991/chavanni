// Our Recurring screen, on a made-up year of statements for the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, openPart } from "./uiChecks";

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
      // Tall enough that no button is half under the phone's bottom bar.
      await page.setViewportSize({ width, height: 5000 });
      await page.goto(`${server.url}/recurring`);
      await expect(page.getByRole("group", { name: /^Minimum a/ })).toBeVisible();
      for (const part of ["By month", "Must pay", "Regular", "To confirm", "Stopped and add"]) {
        await openPart(page, part);
        if (part === "Must pay") await page.getByRole("button", { name: /^Details: Sample Landlord/ }).click();
        await addOverflowFailures(page, `${part}: ${what}`, failures);
        await addAxeFailures(page, `${part}: ${what}`, failures);
      }
    }
  }
  expect(failures).toEqual([]);
});

test("an EMI to an own account is counted with the keyboard, and undone", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  await openPart(page, "To confirm");
  const yes = page.getByRole("button", { name: /^Yes, count it: To Aarav.* as Loan EMI/ });
  await yes.focus();
  await page.keyboard.press("Enter");
  await expect(yes).toHaveCount(0);
  await openPart(page, "Must pay");
  await expect(page.getByRole("button", { name: /^Details: To Aarav/ })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await openPart(page, "To confirm");
  await expect(yes).toBeVisible();
});

test("privacy mode hides amounts and payees", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  await expect(page.getByRole("group", { name: /^Minimum a/ })).toBeVisible();
  for (const part of ["By month", "Must pay", "Regular", "To confirm", "Stopped and add"]) {
    await openPart(page, part);
    await expectPrivacyHidesAmounts(page);
  }
  await page.getByRole("button", { name: "Privacy" }).click();
  for (const part of ["By month", "Must pay", "Regular", "To confirm", "Stopped and add"]) {
    await openPart(page, part);
    if (part === "Must pay") await expect(page.getByText("Name hidden").first()).toBeVisible();
    const said = await page.evaluate(() =>
      [document.body.textContent, ...Array.from(document.querySelectorAll("[aria-label]"), (el) => el.getAttribute("aria-label"))].join("\n")
    );
    expect(said, part).not.toMatch(/Sample Landlord|Sample Cook|Netflix/i);
  }
});

test("a phone finds it under Bank", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(server.url);
  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("button", { name: "Bank" }).click();
  await page.getByRole("navigation", { name: "Bank pages" }).getByRole("button", { name: "Recurring" }).click();
  await expect(page.getByRole("group", { name: /^Minimum a/ })).toBeVisible();
});

test("a premium that may be paid by card is counted with its amount, for a year or a month", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  const minimum = page.getByRole("group", { name: /^Minimum a/ });
  await openPart(page, "To confirm");
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toBeVisible();
  const before = await minimum.innerText();
  await page.getByRole("button", { name: /^Still paying/ }).click();
  await page.getByLabel(/Last amount/).fill("21,000");
  await page.getByRole("button", { name: "Count it", exact: true }).click();
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toHaveCount(0);
  await openPart(page, "Must pay");
  await expect(page.getByText("Not seen in bank", { exact: true })).toBeVisible();
  expect(await minimum.innerText()).not.toBe(before);
  await choiceIn(page, "Per month").click();
  await expect(page.getByRole("group", { name: "Minimum a month" })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await openPart(page, "To confirm");
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toBeVisible();
});

test("a premium that ended moves to Stopped, and comes back with Undo", async ({ page }) => {
  await page.goto(`${server.url}/recurring`);
  await openPart(page, "To confirm");
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toBeVisible();
  const minimum = page.getByRole("group", { name: /^Minimum a/ });
  // The amount to be asked about goes; the least to pay, which never had it, stays.
  const figure = async () => (await minimum.innerText()).match(/₹[\d,]+/)?.[0];
  const before = await figure();
  await page.getByRole("button", { name: /^Ended: / }).press("Enter");
  await expect(page.getByText("Moved to Stopped.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toHaveCount(0);
  expect(before).toBeTruthy();
  expect(await figure()).toBe(before);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("heading", { name: "May be paid by card" })).toBeVisible();
});
