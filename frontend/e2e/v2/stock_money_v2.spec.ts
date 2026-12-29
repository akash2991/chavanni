// Money sent to a US broker, dividends and trading fees: views of the two stock filters.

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

const VIEWS = { "US stocks": ["Money sent", "Dividends", "Fees"], "India stocks": ["Dividends", "Fees"] } as const;
const view = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const table = (page: Page, name: string) => page.getByRole("table", { name, exact: true });
const filter = (page: Page, name: string | RegExp) => choiceIn(page.getByRole("region", { name: "Asset type filter" }), name).click();
const chartOf = (page: Page, name: string) => view(page, name).getByRole("img", { name: /chart of/i });
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

async function open(page: Page, name: string) {
  await tab(page, name).click();
  await expect(view(page, name).locator("dl").first()).toBeVisible();
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
}

test("each view groups its chart and table alike, and follows the person, the dates and the address", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto(`${server.url}/#holdings`);
  await filter(page, "US stocks");
  await open(page, "Money sent");
  await expect(table(page, "Sent back to the bank")).toContainText("$50.00");
  await expect(page.getByRole("region", { name: "US wallet" }).or(page.getByRole("heading", { name: "US wallet" })).first()).toBeVisible();

  const sent = table(page, "Money sent");
  const total = sent.getByRole("row", { name: /^Total/ });
  const family = await total.innerText();
  await choiceIn(view(page, "Money sent"), "Person").click();
  await expect(sent.getByRole("columnheader", { name: "Person" })).toBeVisible();
  expect(await total.innerText()).toBe(family);
  await choiceIn(view(page, "Money sent"), "Type").click();
  expect(await total.innerText()).toBe(family);
  await expect(sent.getByRole("button", { name: "SIP", exact: true })).toBeVisible();
  await sent.getByRole("button", { name: "Lump sum", exact: true }).click();
  await sent.getByRole("button", { name: /^Meera ·/ }).last().click();
  await sent.getByRole("button", { name: /^Bank payment: / }).click();
  await expect(sent).toContainText("USD100.00@90");
  await expect(sent).toContainText("₹9,045.00");

  await open(page, "Dividends");
  await expect(page).toHaveURL(/bucket=us_stocks&view=dividends/);
  await choiceIn(view(page, "Dividends"), "Stock").click();
  await choiceIn(view(page, "Dividends"), "Bars").click();
  await expect(chartOf(page, "Dividends")).toBeVisible();
  await table(page, "Dividends").getByRole("button", { name: "Sample US Company" }).click();
  await expect(table(page, "By person")).toContainText("Meera");
  await expect(table(page, "Payments").first()).toContainText("$");

  await page.reload();
  await expect(tab(page, "Dividends")).toHaveAttribute("aria-selected", "true");
  await expect(table(page, "Dividends").getByRole("columnheader", { name: "Stock" })).toBeVisible();
  await page.goBack();
  await expect(tab(page, "Money sent")).toHaveAttribute("aria-selected", "true");

  await choose(page.getByLabel("PAN scope"), "Meera");
  await expect(view(page, "Money sent").locator("dl").first()).toContainText("$2,620.50");
  await choiceIn(view(page, "Money sent"), "1Y").click();
  await expect(view(page, "Money sent").locator("dl").first()).not.toContainText("$2,620.50");

  await filter(page, "India stocks");
  await expect(tab(page, "Money sent")).toHaveCount(0);
  await open(page, "Fees");
  await expect(view(page, "Fees")).toContainText("₹300.00");
  // A fee that isn't known is never ₹0.
  await expect(table(page, "Fees")).not.toContainText(/₹0(\D|$)/);
});

test("a view's number, choices and chart fit on the first screen, in two themes", async ({ page }) => {
  test.setTimeout(240_000);
  const failures: string[] = [];
  await page.goto(`${server.url}/#holdings`);
  for (const [look, mode] of [["graphite", "dark"], ["lime", "light"]]) {
    await page.evaluate(([l, m]) => {
      localStorage.setItem("chavanni_look", l);
      localStorage.setItem("chavanni_theme", m);
    }, [look, mode]);
    await page.reload();
    for (const [width, height] of [[390, 900], [1500, 900]]) {
      await page.setViewportSize({ width, height });
      for (const [stocks, names] of Object.entries(VIEWS)) {
        await filter(page, width < 500 ? new RegExp(`^${stocks.replace(" stocks", "")}`) : stocks);
        for (const name of names) {
          await open(page, name);
          const place = `${stocks}, ${name} in ${look} ${mode} at ${width}`;
          const chart = chartOf(page, name);
          if (width === 1500 && (await chart.count()) > 0) {
            const box = (await chart.boundingBox())!;
            if (box.y + box.height > height) failures.push(`${place}: the chart ends below the first screen`);
          }
          await addOverflowFailures(page, place, failures);
          await addAxeFailures(page, place, failures);
        }
      }
    }
  }
  expect(failures).toEqual([]);
  await filter(page, "US stocks");
  for (const name of VIEWS["US stocks"]) {
    await open(page, name);
    await expectPrivacyHidesAmounts(page);
  }
});
