// Money sent to a US broker, dividends and trading fees, under the holdings of the two stock filters.

import path from "node:path";
import type { Page } from "@playwright/test";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, choiceIn, choose } from "./uiChecks";
import { expectPrivacyHidesAmounts } from "./privacyChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_stock_money.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context, page }) => {
  await signInWithCreateSession(server, context);
  await page.setViewportSize({ width: 1500, height: 1000 });
});

const SENT = "Money sent to the US account";
const FEES = "Fees on buying and selling";
const panel = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const table = (page: Page, name: string) => page.getByRole("table", { name, exact: true });
const filter = (page: Page, name: string) => choiceIn(page.getByRole("region", { name: "Asset type filter" }), name).click();

async function open(page: Page, stocks: "US stocks" | "India stocks") {
  await filter(page, stocks);
  await expect(panel(page, "Dividends")).toBeVisible();
  await expect(panel(page, FEES).locator("dl").first()).toBeVisible();
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
}

test("transfers, dividends and fees follow the person, the dates and the currency", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto(`${server.url}/#holdings`);
  await open(page, "US stocks");

  await expect(table(page, "Money sent back to the bank")).toContainText("$50.00");
  await table(page, SENT).getByRole("button", { name: /^Meera, .*show each one/ }).first().click();
  const payment = table(page, SENT).getByRole("button", { name: /^Bank payment: .*Meera/ });
  await payment.click();
  await expect(table(page, SENT)).toContainText("USD100.00@90");
  await expect(table(page, SENT)).toContainText("₹9,045.00");

  await panel(page, "Dividends").getByRole("button", { name: "Aarav: show each share" }).click();
  await panel(page, "Dividends").getByRole("button", { name: /^Sample US Company, Aarav/ }).click();
  await choiceIn(panel(page, "Dividends"), "Year").click();
  await panel(page, "Dividends").getByRole("button", { name: "Show as table" }).click();
  await expect(panel(page, "Dividends").getByRole("columnheader", { name: "Tax withheld ($)" })).toBeVisible();

  const total = table(page, SENT).getByRole("row", { name: /^Total/ });
  const family = await total.innerText();
  await choose(page.getByLabel("PAN scope"), "Meera");
  await expect(total).toContainText("4 transfers");
  await expect(total).toContainText("$2,620.50");
  expect(await total.innerText()).not.toBe(family);
  await choiceIn(panel(page, SENT), "1Y").click();
  await expect(total).toContainText("2 transfers");

  await open(page, "India stocks");
  await expect(panel(page, SENT)).toHaveCount(0);
  await expect(panel(page, FEES)).toContainText("₹300.00");
  await expect(table(page, FEES)).not.toContainText(/₹0(\D|$)/);
});

test("they fit on a phone and a wide page in two themes, and privacy mode hides them", async ({ page }) => {
  test.setTimeout(240_000);
  const failures: string[] = [];
  await page.goto(`${server.url}/#holdings`);
  for (const [look, mode] of [["sodium", "dark"], ["lime", "light"]]) {
    await page.evaluate(([l, m]) => {
      localStorage.setItem("chavanni_look", l);
      localStorage.setItem("chavanni_theme", m);
    }, [look, mode]);
    await page.reload();
    for (const width of [390, 1500]) {
      await page.setViewportSize({ width, height: 1000 });
      for (const stocks of ["US stocks", "India stocks"] as const) {
        await open(page, stocks);
        const place = `${stocks} in ${look} ${mode} at ${width}`;
        await addOverflowFailures(page, place, failures);
        await addAxeFailures(page, place, failures);
      }
    }
  }
  expect(failures).toEqual([]);
  await open(page, "US stocks");
  await expectPrivacyHidesAmounts(page);
});
