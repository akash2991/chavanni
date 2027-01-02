// Our Loans screen, on a made-up flat and loans of the demo family.

import path from "node:path";
import type { Page } from "@playwright/test";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, choose, exactText, openAddForm, openPart } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_loans.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

/** The flat's own panel in Holdings, where its value, owners and costs are. */
async function openFlat(page: Page) {
  await page.goto(`${server.url}/#holdings?view=list`);
  // A phone has a card that opens first; a wide screen has a table row.
  const card = page.getByRole("article", { name: "Sample Flat" });
  const row = page.getByRole("row", { name: /Sample Flat/ }).getByText("Sample Flat", { exact: true }).first();
  await expect(card.or(row).first()).toBeVisible();
  if (await card.isVisible()) {
    await card.getByRole("button", { name: /^Sample Flat/ }).click();
    await card.getByRole("button", { name: "View details for Sample Flat" }).click();
  } else await row.click();
  const flat = page.getByRole("complementary").getByRole("group", { name: "Sample Flat" });
  await expect(flat).toBeVisible();
  return flat;
}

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
      await expect(page.getByRole("group", { name: "Car loan, Sample Motors" })).toContainText("Not counted in net worth yet");
      await openPart(page, "Seen in the bank");
      await expect(page.getByRole("list", { name: "Seen in the bank" })).toContainText("ROHAN VERMA");
      await check("Seen in the bank");
      await openPart(page, "Lent to friends");
      await expect(page.locator("main")).toContainText(/In cash, you said so₹4,000/);
      await check("Lent to friends");
      await openPart(page, "Loans");
      await expect(page.getByRole("group", { name: "Sample Flat" })).toHaveCount(0);
      await expect(page.getByRole("group", { name: "Family loan, Kiran Rao" })).toBeHidden();
      await page.getByText("Closed (4)").press("Enter");
      await expect(page.getByRole("group", { name: "TV: Loan, lender not known" })).toContainText("about Apr 2025 to —");
      await expect(page.getByRole("group", { name: "Personal loan, Sample Finance" })).toContainText("₹4,000 of it interest");
      await expect(page.getByRole("group", { name: "Family loan, Kiran Rao" })).toBeVisible();
      await check("Loans");
      for (const open of ["Edit: Home loan, Example Bank", "Balance: Home loan, Example Bank", "Payments: Home loan, Example Bank", "Payments: KIRAN RAO", "Cash: KIRAN RAO", "Edit: TV: Loan, lender not known"]) {
        if (open.endsWith("KIRAN RAO")) await openPart(page, "Lent to friends");
        else await openPart(page, "Loans");
        // A part that is opened again has its closed loans folded away.
        if (open.includes("TV:") && !(await page.getByRole("button", { name: open }).isVisible())) await page.getByText("Closed (4)").press("Enter");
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

test("a house shows its value, owners, costs and loans in Holdings", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const flat = await openFlat(page);
    await expect(flat).toContainText("Paid for with Home loan, Example Bank");
    await flat.getByText("Who paid, and costs").click();
    await expect(flat.getByText("Stamp duty")).toBeVisible();
    for (const open of ["Owners: Sample Flat", "Value: Sample Flat"]) {
      await flat.getByRole("button", { name: open }).click();
      await expect(page.getByRole("dialog", { name: open.startsWith("Owners") ? "Owners" : "What it is worth" })).toBeVisible();
      await addAxeFailures(page, `${open} at ${width}`, failures);
      await page.keyboard.press("Escape");
    }
    await addOverflowFailures(page, `Property at ${width}`, failures);
  }
  expect(failures).toEqual([]);
});

test("privacy mode hides amounts and people outside the family", async ({ page }) => {
  await page.goto(`${server.url}/loans`);
  await expect(page.getByRole("group", { name: "Home loan, Example Bank" })).toBeVisible();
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
test("Holdings and Summary say the same gain with a flat that isn't valued yet, for everyone and in dollars", async ({ page }) => {
  test.setTimeout(120_000);
  const gain = async (place: string, card: string) => {
    await page.goto(`${server.url}/${place}`);
    const figure = page.getByRole("group", { name: card, exact: true });
    await expect(figure).toContainText(/[+−][₹$]/);
    // A page opened before shows the last person's figures, with a notice, until the new ones arrive.
    await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
    return (await exactText(figure)).match(/[+−][₹$][\d,.]+/)?.[0];
  };
  const seen = new Set<string>();
  for (const currency of ["Original", "US dollars"]) {
    for (const person of ["Family", "Aarav", "Meera"]) {
      await page.goto(`${server.url}/#overview`);
      await choiceIn(page.getByRole("complementary", { name: "Left navigation rail" }), currency).click();
      await choose(page.getByLabel("PAN scope"), person);
      const summary = await gain("#overview", "Gain on what you hold");
      expect(summary, `${person}, ${currency}`).toBeTruthy();
      expect(await gain("#holdings", "Gain, not sold yet"), `${person}, ${currency}`).toBe(summary);
      seen.add(summary!);
    }
  }
  expect(seen.size).toBe(6);
});

test("tax held back is asked for only when money is taken out of a deposit", async ({ page }) => {
  await page.goto(server.url);
  await openAddForm(page);
  const form = page.getByRole("complementary", { name: "Add manual transaction or asset" });
  await form.getByLabel("Asset kind").selectOption("fixed_deposit");
  const tds = form.getByLabel(/^Tax held back/);
  await expect(form.getByLabel("Event type")).toBeVisible();
  await expect(tds).toHaveCount(0);
  await form.getByLabel("Event type").selectOption("WITHDRAWAL");
  await tds.fill("120.50");
  await expect(tds).toHaveValue("120.50");
  const failures: string[] = [];
  await addAxeFailures(page, "Tax held back", failures);
  expect(failures).toEqual([]);
});

test("a loan is added, paid, valued against and deleted", async ({ page }) => {
  await page.goto(`${server.url}/loans`);
  const total = page.getByRole("group", { name: "Loans", exact: true });
  await expect(total).toContainText("40,00,000");

  await page.getByRole("button", { name: "Add a loan" }).press("Enter");
  const form = page.getByRole("dialog", { name: "Add a loan" });
  await form.getByLabel("Kind").selectOption("car");
  await form.getByLabel("Lender").fill("Test Wheels");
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

  const flat = await openFlat(page);
  await flat.getByRole("button", { name: "Value: Sample Flat" }).click();
  await page.getByLabel("Whole property (₹)").fill("7000000");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(flat).toContainText("Value entered");
  await expect(flat).toContainText("30,00,000");

  await page.goto(`${server.url}/loans`);
  await page.getByRole("button", { name: "Edit: Car loan, Test Wheels" }).click();
  await page.getByRole("button", { name: "Delete…" }).click();
  await page.getByRole("button", { name: "Delete loan" }).click();
  await expect(total).toContainText("40,00,000");
});
