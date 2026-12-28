// Our Loans screen, on a made-up flat and loans of the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_loans.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("the page and its forms fit a phone and a desktop, and pass the accessibility checks", async ({ page }) => {
  test.setTimeout(180_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1440]) {
      const check = async (what: string) => {
        await addOverflowFailures(page, `${what} at ${width}, ${colorScheme}`, failures);
        await addAxeFailures(page, `${what} at ${width}, ${colorScheme}`, failures);
      };
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/loans`);
      const flat = page.getByRole("group", { name: "Sample Flat" });
      await flat.getByText("Who paid, and costs").click();
      await expect(flat.getByText("Stamp duty")).toBeVisible();
      await expect(page.getByRole("group", { name: "Family loan, Kiran Rao" })).toBeHidden();
      await page.getByText("Closed (1)").press("Enter");
      await expect(page.getByRole("group", { name: "Family loan, Kiran Rao" })).toBeVisible();
      await check("Loans");
      for (const open of ["Edit: Home loan, Example Bank", "Balance: Home loan, Example Bank", "Payments: Home loan, Example Bank", "Owners: Sample Flat", "Value: Sample Flat"]) {
        await page.getByRole("button", { name: open }).click();
        await expect(page.getByRole("dialog")).toBeVisible();
        await expect(page.getByText("Loading…")).toHaveCount(0);
        await check(open);
        await page.keyboard.press("Escape");
        await expect(page.getByRole("dialog")).toHaveCount(0);
      }
    }
  }
  expect(failures).toEqual([]);
});

test("privacy mode hides amounts and people outside the family", async ({ page }) => {
  await page.goto(`${server.url}/loans`);
  await expect(page.getByRole("group", { name: "Sample Flat" })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.locator("main")).not.toContainText("Kiran");
});

test("a phone finds it under More", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto(server.url);
  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("button", { name: /^More/ }).click();
  await page.getByRole("menuitem", { name: "Loans" }).click();
  await expect(page.getByRole("heading", { name: "Loans", level: 1 })).toBeVisible();
});

// Last, as it changes what the others look at.
test("a loan is added, paid, valued against and deleted", async ({ page }) => {
  await page.goto(`${server.url}/loans`);
  const total = page.getByRole("group", { name: "Loans", exact: true });
  await expect(total).toContainText("40,00,000");

  await page.getByRole("button", { name: "Add a loan" }).press("Enter");
  const form = page.getByRole("dialog", { name: "Add a loan" });
  await form.getByLabel("Kind").selectOption("car");
  await form.getByLabel("Lender").fill("Sample Motors");
  await form.getByLabel("Amount borrowed (₹)").fill("2,00,000");
  await form.getByLabel("Start date").fill("2026-01-05");
  await form.getByRole("button", { name: "Save" }).press("Enter");
  await expect(form).toHaveCount(0);
  await expect(total).toContainText("42,00,000");

  await page.getByRole("button", { name: "Payments: Home loan, Example Bank" }).click();
  const payments = page.getByRole("dialog", { name: "Payments" });
  await payments.getByRole("button", { name: "Link", exact: true }).first().click();
  await expect(payments.getByRole("heading", { name: "Linked (1)" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("group", { name: "Home loan, Example Bank" })).toContainText("Paid, 1 payment");

  await page.getByRole("button", { name: "Value: Sample Flat" }).click();
  await page.getByLabel("Whole property (₹)").fill("7000000");
  await page.getByRole("button", { name: "Save" }).click();
  const flat = page.getByRole("group", { name: "Sample Flat" });
  await expect(flat).toContainText("Value entered");
  await expect(flat).toContainText("30,00,000");

  await page.getByRole("button", { name: "Edit: Car loan, Sample Motors" }).click();
  await page.getByRole("button", { name: "Delete…" }).click();
  await page.getByRole("button", { name: "Delete loan" }).click();
  await expect(total).toContainText("40,00,000");
});
