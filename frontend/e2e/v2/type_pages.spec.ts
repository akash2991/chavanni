// Each asset type has one page, whose header stays where it is.

import type { Page } from "@playwright/test";
import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, choices, choose, expectChosen, stylesSettled } from "./uiChecks";

test.beforeEach(async ({ appServer, context, page }) => {
  await signInWithCreateSession(appServer, context);
  await page.setViewportSize({ width: 1500, height: 900 });
});

const filter = (page: Page) => choices(page, "Asset type filter");
const totals = (page: Page) => page.getByRole("group", { name: "Totals", exact: true });
const title = (page: Page, name: string) => page.getByRole("heading", { level: 1, name, exact: true });
const tab = (page: Page, name: RegExp) => page.getByRole("tab", { name });
const nav = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Primary" }).getByRole("button", { name }).click();
const loaded = async (page: Page) => {
  await expect(totals(page).getByText("Loading")).toHaveCount(0);
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
  await stylesSettled(page);
};

test("a type chosen on Summary opens its page, and Summary is always about everything", async ({ appServer, page }) => {
  await page.goto(`${appServer.url}/#overview`);
  await choose(page.getByLabel("PAN scope"), "Aarav");
  await choiceIn(filter(page), "MFs").click();
  await expect(title(page, "Mutual funds")).toBeVisible();
  await expect(page).toHaveURL(/#holdings\?.*bucket=funds/);
  await tab(page, /^Performance/).click();
  await expect(page.getByRole("heading", { name: "Value over time" })).toBeVisible();

  // Another type keeps the tab, and Back returns to each.
  await choiceIn(filter(page), "India stocks").click();
  await expect(title(page, "India stocks")).toBeVisible();
  await expect(tab(page, /^Performance/)).toHaveAttribute("aria-selected", "true");
  await page.goBack();
  await expect(title(page, "Mutual funds")).toBeVisible();
  await expect(tab(page, /^Performance/)).toHaveAttribute("aria-selected", "true");
  await page.goBack();
  await expect(tab(page, /^Holdings/)).toHaveAttribute("aria-selected", "true");

  await nav(page, "Summary");
  await expect(page.getByRole("heading", { name: "What you own" })).toBeVisible();
  await expectChosen(choiceIn(filter(page), "All"));
  await expect(page.getByLabel("PAN scope")).toContainText("Aarav");
  await expect(page).not.toHaveURL(/bucket=/);
  await page.goBack();
  await expect(title(page, "Mutual funds")).toBeVisible();

  // All, on Holdings, stays there.
  await choiceIn(filter(page), "All").click();
  await expect(tab(page, /^Positions/)).toBeVisible();
  await expect(totals(page)).toHaveCount(0);
});

test("an old address of Summary with a type opens the type's page", async ({ appServer, page }) => {
  await page.goto(`${appServer.url}/#overview?bucket=mutual_funds`);
  await expect(title(page, "Mutual funds")).toBeVisible();
  await expect(page).toHaveURL(/#holdings\?.*bucket=funds/);
  await page.evaluate(() => (window.location.hash = "#overview?bucket=india_stocks"));
  await expect(title(page, "India stocks")).toBeVisible();
});

test("the header has the same place, height and figures on every tab", async ({ appServer, page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const width of [390, 1500]) {
    await page.setViewportSize({ width, height: 900 });
    let figuresPlace: unknown = null;
    for (const type of ["funds", "india_stocks"]) {
      await page.goto(`${appServer.url}/#holdings?bucket=${type}`);
      await expect(title(page, type === "funds" ? "Mutual funds" : "India stocks")).toBeVisible();
      await loaded(page);
      const figures = await totals(page).innerText();
      // A type with gold and silver has one more line under its figures, which are in the same place for every type.
      const place = await totals(page).boundingBox();
      const figuresBox = () => totals(page).locator("dl").boundingBox();
      figuresPlace ??= await figuresBox();
      expect(await figuresBox(), `${type} at ${width}`).toEqual(figuresPlace);
      for (const name of [/^Performance/, /^Open lots/, /^Ledger events/, /^Holdings/]) {
        await tab(page, name).click();
        await expect(tab(page, name)).toHaveAttribute("aria-selected", "true");
        await loaded(page);
        expect(await totals(page).innerText(), `${type} ${name} at ${width}`).toBe(figures);
        expect(await totals(page).boundingBox(), `${type} ${name} at ${width}`).toEqual(place);
        if (String(name) === "/^Performance/") {
          await expect(page.getByRole("heading", { name: "Value over time" })).toBeVisible();
          await addOverflowFailures(page, `${type} at ${width}`, failures);
          await addAxeFailures(page, `${type} at ${width}`, failures);
        }
      }
    }
  }
  expect(failures).toEqual([]);
  await tab(page, /^Performance/).click();
  await expect(page.getByRole("heading", { name: "Value over time" })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
});
