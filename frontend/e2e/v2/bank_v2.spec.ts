// Our Bank screen, on made-up statements for the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, openFiles, openPart } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_bank.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

const SECRETS = /KIRAN|ROHAN|SWIGGY|SAMPLE INTERIORS|50000000\d|12345678901|(?<!•)••[ \u00a0]?\d|\.xlsx/;

test("every tab fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(180_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [360, 1440]) {
      const check = async (what: string) => {
        await addOverflowFailures(page, `${what} at ${width}, ${colorScheme}`, failures);
        await addAxeFailures(page, `${what} at ${width}, ${colorScheme}`, failures);
      };
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/bank`);
      // The page opens on the part that was open last, which the round before left on Accounts.
      await openPart(page, "Where it went");
      await expect(page.getByRole("heading", { name: "Where the money went" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Needs attention" })).toBeVisible();
      await check("Where it went");
      await openPart(page, "Needs a category");
      await expect(page.getByText(/left without a category/)).toBeVisible();
      await check("Needs a category");
      await openPart(page, "Family transfers");
      await check("Family transfers");
      await page.getByRole("button", { name: "Show as table: money in and out by month" }).click();
      await check("Months as a table");
      await openPart(page, "Transactions");
      await page.getByRole("button", { name: /SWIGGY/ }).first().click();
      await expect(page.getByText(/aarav-bank\.xlsx, row \d+/)).toBeVisible();
      await check("Transactions");
      await openPart(page, "Accounts");
      await expect(page.getByText("Balances add up").first()).toBeVisible();
      await check("Accounts");
      await openFiles(page, "bank");
      await expect(page.getByRole("button", { name: "Choose files" })).toBeVisible();
      await check("Adding statements");
    }
  }
  expect(failures).toEqual([]);
});

test("a payee's payments are filed together, undone, and filed with the keyboard", async ({ page }) => {
  await page.goto(`${server.url}/bank`);
  await openPart(page, "Needs a category");
  const left = page.getByText(/left without a category/);
  await expect(left).toBeVisible();
  const before = await left.innerText();
  const picker = page.getByRole("combobox", { name: "Category for ROHAN VERMA" });
  await picker.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("option", { name: "Food & groceries" }).press("Enter");
  await expect(page.getByText("2 payments: Food & groceries.")).toBeVisible();
  await expect(picker).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(picker).toBeVisible();
  await expect(left).toHaveText(before);
});

test("three equal payments are three lines, with their three investments shown once", async ({ page }) => {
  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${server.url}/bank`);
    await page.getByRole("textbox", { name: "Find a transaction" }).fill("clearing corp 40000");
    const group = page.getByRole("button", { name: /3 payments, ₹1,20,000\.00 in total, paid for 3 investments/ });
    await expect(group).toBeVisible();
    await expect(page.getByText("3 bank rows")).toBeVisible();
    await expect(page.getByRole("button", { name: /Money out/ })).toHaveCount(3);
    await group.press("Enter");
    await expect(page.getByText(/^Sample (Index|Midcap|Gilt) Fund$/)).toHaveCount(3);
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await page.getByRole("button", { name: /^View row \d+ in the original$/ }).click();
    await expect(page.getByRole("dialog").getByRole("row", { name: /40000/ }).first()).toBeVisible();
    const failures: string[] = [];
    await addOverflowFailures(page, `Original at ${width}`, failures);
    await addAxeFailures(page, `Original at ${width}`, failures);
    expect(failures).toEqual([]);
  }
});

test("privacy mode hides amounts, names, references and account digits everywhere", async ({ page }) => {
  await page.goto(`${server.url}/bank`);
  await expect(page.getByRole("heading", { name: "Where the money went" })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await openPart(page, "Needs a category");
  await expect(page.getByText(/left without a category/)).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "Privacy" }).click();
  const said = () =>
    page.evaluate(() =>
      [
        document.body.innerText,
        ...[...document.querySelectorAll("*")].flatMap((el) =>
          ["title", "aria-label"].map((name) => el.getAttribute(name) ?? "")
        ),
      ].join("\n")
    );
  expect(await said()).not.toMatch(SECRETS);
  await openPart(page, "Where it went");
  expect(await said()).not.toMatch(SECRETS);
  await openPart(page, "Family transfers");
  expect(await said()).not.toMatch(SECRETS);
  await openPart(page, "Transactions");
  await page.getByRole("button", { name: /Name hidden/ }).first().click();
  await expect(page.getByText("Where this came from")).toBeVisible();
  expect(await said()).not.toMatch(SECRETS);
  await openPart(page, "Accounts");
  await page.getByText(/^Statement files/).first().click();
  expect(await said()).not.toMatch(SECRETS);
  await page.getByRole("textbox", { name: "Find a transaction" }).fill("clearing corp 40000");
  await page.getByRole("button", { name: /3 payments/ }).click();
  await page.getByRole("button", { name: /Name hidden/ }).first().click();
  await expect(page.getByText("Where this came from")).toBeVisible();
  expect(await said()).not.toMatch(SECRETS);
  await page.getByRole("button", { name: /^View row \d+ in the original$/ }).click();
  await expect(page.getByRole("dialog").getByText("Hidden in privacy mode", { exact: true })).toBeVisible();
});

test("a family transfer is rent for tax once marked, or by a rule, until undone", async ({ page }) => {
  test.setTimeout(120_000);
  const tax = page.getByRole("region", { name: "Rent within the family" });
  const openTransfer = async () => {
    await page.goto(`${server.url}/bank`);
    await page.getByRole("textbox", { name: "Find a transaction" }).fill("meera 12000");
    await page.getByRole("button", { name: /MEERA/i }).filter({ hasText: "12,000" }).first().click();
    await expect(page.getByText("Rent for tax:")).toBeVisible();
  };
  const openTax = async () => {
    await page.goto(`${server.url}/#tax`);
    await page.getByRole("tab", { name: "Tax returns" }).click();
  };
  await openTransfer();
  const failures: string[] = [];
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await addOverflowFailures(page, `Rent for tax at ${width}`, failures);
    await addAxeFailures(page, `Rent for tax at ${width}`, failures);
  }
  await page.getByRole("button", { name: "Rent for tax", exact: true }).press("Enter");
  await expect(page.getByText("Yes, you said so")).toBeVisible();
  await openTax();
  await expect(tax).toContainText("12,000");
  await openTransfer();
  await page.getByRole("button", { name: "Not rent", exact: true }).click();
  await expect(page.getByText("No, you said so")).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByText("Yes, you said so")).toBeVisible();

  // A rule from the first day covers every one of the four payments.
  await page.getByRole("button", { name: /^Every payment from/ }).click();
  await page.getByLabel("From", { exact: true }).fill("2020-04-01");
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await addOverflowFailures(page, `Rule at ${width}`, failures);
    await addAxeFailures(page, `Rule at ${width}`, failures);
  }
  await page.getByRole("button", { name: "Save rule" }).click();
  await expect(page.getByText(/^Rule saved\. It fits \d payments so far\.$/)).toBeVisible();
  await openTax();
  await expect(tax).toBeVisible();
  await tax.getByRole("button", { name: "Show details" }).click();
  await expect(tax.getByRole("heading", { name: "Your rules" })).toBeVisible();
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await addOverflowFailures(page, `Tax card at ${width}`, failures);
    await addAxeFailures(page, `Tax card at ${width}`, failures);
  }
  await expectPrivacyHidesAmounts(page);
  await tax.getByRole("button", { name: /^Remove the rule/ }).click();
  await expect(tax.getByRole("heading", { name: "Your rules" })).toHaveCount(0);
  await tax.getByRole("button", { name: "Undo" }).click();
  await expect(tax.getByRole("heading", { name: "Your rules" })).toBeVisible();
  expect(failures).toEqual([]);
});
