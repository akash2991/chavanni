// Our Bank screen, on made-up statements for the demo family.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/seed_bank.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context, { newScreens: true }));

const SECRETS = /KIRAN|ROHAN|SWIGGY|SAMPLE INTERIORS|50000000\d|••\s*\d|\.xlsx/;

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
      await expect(page.getByRole("heading", { name: "Where the money went" })).toBeVisible();
      await expect(page.getByText(/left without a category/)).toBeVisible();
      await check("Overview");
      await page.getByRole("tab", { name: "Transactions" }).click();
      await page.getByRole("button", { name: /SWIGGY/ }).first().click();
      await expect(page.getByText(/aarav-bank\.xlsx, row \d+/)).toBeVisible();
      await check("Transactions");
      await page.getByRole("tab", { name: "Accounts" }).click();
      await expect(page.getByText("Balances add up").first()).toBeVisible();
      await page.getByRole("button", { name: "Add statements" }).click();
      await check("Accounts");
    }
  }
  expect(failures).toEqual([]);
});

test("a payee's payments are filed together, undone, and filed with the keyboard", async ({ page }) => {
  await page.goto(`${server.url}/bank`);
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

test("privacy mode hides amounts, names, references and account digits everywhere", async ({ page }) => {
  await page.goto(`${server.url}/bank`);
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
  await page.getByRole("tab", { name: "Transactions" }).click();
  await page.getByRole("button", { name: /Name hidden/ }).first().click();
  await expect(page.getByText("Where this came from")).toBeVisible();
  expect(await said()).not.toMatch(SECRETS);
  await page.getByRole("tab", { name: "Accounts" }).click();
  await page.getByText(/^Statement files/).first().click();
  expect(await said()).not.toMatch(SECRETS);
});
