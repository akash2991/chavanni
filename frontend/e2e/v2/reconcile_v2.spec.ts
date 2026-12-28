// Our Reconcile, on made-up statements for the demo family, and the tax returns' cards on a phone.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_bank.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("every view fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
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
      await page.goto(`${server.url}/reconcile?view=bank`);
      await expect(page.getByRole("region", { name: "At a glance" })).toBeVisible();
      await page.getByRole("button", { name: /^Mutual funds/ }).first().click();
      await expect(page.getByText(/, HDFC Bank ••/).first()).toBeVisible();
      await page.getByRole("button", { name: /^Matched/ }).click();
      await expect(page.getByRole("button", { name: "Unlink" }).first()).toBeVisible();
      await check("Bank and investments");
      await page.getByRole("tab", { name: /^Units/ }).click();
      await expect(page.getByRole("button", { name: "Show original screen" })).toBeVisible();
      await check("Units");
      await page.getByRole("tab", { name: "Source files" }).click();
      const again = page.getByRole("button", { name: /^Check (all files|again)$/ });
      await again.click();
      await expect(page.getByText(/of \d+ files verified/)).toBeVisible({ timeout: 60_000 });
      // An earlier result stays in view while the files are read again.
      await expect(again).toBeEnabled({ timeout: 60_000 });
      await page.getByRole("button", { name: /^Verified files/ }).click();
      await check("Source files");
    }
  }
  expect(failures).toEqual([]);
});

test("a person's open groups are one press away, with the keyboard too", async ({ page }) => {
  await page.goto(`${server.url}/reconcile?view=bank`);
  const choose = page.getByRole("button", { name: "Show these: Aarav" });
  await choose.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "To look at · Aarav" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Show everyone", exact: true }).last()).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.locator("main [aria-expanded=true]")).toHaveCount(1);
});

test("privacy mode hides amounts, the bank's words and account digits", async ({ page }) => {
  await page.goto(`${server.url}/reconcile?view=bank`);
  await page.getByRole("button", { name: /^Mutual funds/ }).first().click();
  await expect(page.getByText(/INDIAN CLEARING/).first()).toBeVisible();
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.getByText("Name hidden").first()).toBeVisible();
  expect(await page.locator("main").innerText()).not.toMatch(/INDIAN CLEARING|(?<!•)••[ \u00a0]?\d/);
});

test("tax returns show the regime and its note on a phone without scrolling sideways", async ({ page }) => {
  const year = {
    id: 1, financial_year: "2024-25", assessment_year: "2025-26", status: "no_computation", filed_on: "2025-07-20",
    revised: false, form: "ITR-2", regime: "new", regime_note: "Worked out from the tax, as the papers don't say.",
    total_income: "1872500.00", tax: "183200.00", refund: "16000.00", payable: null,
    held: ["ITR acknowledgment", "TIS"], missing: ["AIS", "Form 26AS"], lower_lines: 1, not_adding_up: 0,
  };
  await page.route("**/api/tax-returns", (route) =>
    route.fulfill({ json: { owners: [{ pan_id: null, label: "Sample HUF", years: [year, { ...year, id: 2, financial_year: "2023-24" }] }] } })
  );
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(`${server.url}/#tax`);
  await page.getByRole("tab", { name: "Tax returns" }).click();
  const note = page.getByText(/Worked out from the tax/).filter({ visible: true }).first();
  await expect(note).toBeVisible();
  const box = (await note.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(360);
  const failures: string[] = [];
  await addOverflowFailures(page, "Tax returns", failures);
  await addAxeFailures(page, "Tax returns", failures);
  expect(failures).toEqual([]);
});
