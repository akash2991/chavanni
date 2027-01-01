// Our own Summary. Upstream's specs run against the original (see signInWithCreateSession).

import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { expectFiguresLineUp } from "./columnEdges";
import { addAxeFailures, addOverflowFailures, choiceIn, choices, openPart } from "./uiChecks";
import { openPage } from "./menu";

test("our Summary works on a phone and a desktop, and gives way to the original", async ({
  appServer,
  context,
  page,
}) => {
  test.setTimeout(120_000);
  await signInWithCreateSession(appServer, context);
  const failures: string[] = [];
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${appServer.url}/#overview`);
    await expect(page.getByRole("heading", { name: "What you own" })).toBeVisible();
    await addOverflowFailures(page, `Summary at ${width}`, failures);
    await addAxeFailures(page, `Summary at ${width}`, failures);
    await openPart(page, "More");
    await expect(page.getByRole("heading", { name: "Down the most" })).toBeVisible();
    await addOverflowFailures(page, `More at ${width}`, failures);
    await addAxeFailures(page, `More at ${width}`, failures);
    await openPart(page, "What you own");
  }
  expect(failures).toEqual([]);
  // Net worth is short until it is reached by the keyboard or a tap.
  const worth = page.getByRole("heading", { level: 1 }).filter({ hasText: "₹" });
  await expect(worth.getByText(/^₹[\d.]+ (L|Cr)$/)).toBeVisible();
  await worth.locator("[tabindex='0']").click();
  await expect(worth.getByText(/^₹[\d.]+ (L|Cr)$/)).toBeHidden();
  await expect(worth.getByText(/^₹[\d,]{6,}$/)).toBeVisible();
  const bars = page.getByRole("table", { name: "By investment type" });
  await expect(bars.getByRole("row", { name: /^Total/ })).toContainText("₹");
  await expectPrivacyHidesAmounts(page);

  // The ring answers where its colour is, not only in its middle.
  await page.evaluate(() => document.querySelector("main")?.scrollTo(0, 0));
  const ring = page.getByRole("img", { name: /^Ring chart of each investment type/ });
  await ring.scrollIntoViewIfNeeded();
  const box = (await ring.boundingBox())!;
  const first = page.getByRole("button", { name: /: show what it is made of$/ }).first();
  const name = ((await first.textContent()) ?? "").trim();
  // Just past twelve o'clock, on the coloured band.
  const at = { x: box.width * 0.53, y: box.height * 0.09 };
  await ring.hover({ position: at });
  await expect(ring.locator("xpath=..")).toContainText(name);
  await ring.click({ position: at });
  const split = page.getByRole("table", { name: new RegExp(`^${name}, by (person|holding)$`) });
  await expect(split).toBeVisible();
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    // The charts follow the window a moment later.
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await addOverflowFailures(page, `Split at ${width}`, failures);
    await addAxeFailures(page, `Split at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectFiguresLineUp(split, ["Value"]);
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "← All investment types" }).click();
  await expect(split).toHaveCount(0);

  // The same chart by month and by financial year, and as the difference.
  await openPart(page, "Money in and out");
  await expect(page.getByRole("heading", { name: "Invested and taken out, by month" })).toBeVisible();
  await choiceIn(choices(page, "Money in and out by"), "By year").click();
  await choiceIn(choices(page, "Money in and out shown as"), "Net").click();
  await expect(page.getByRole("heading", { name: "Net invested, by year" })).toBeVisible();
  await expect(choices(page, "Date range: Net invested, by year")).toHaveCount(0);
  const chart = page.locator("section").filter({ has: page.getByRole("heading", { name: "Net invested, by year" }) }).last();
  await chart.getByRole("button", { name: "Show as table" }).click();
  const byYear = page.getByLabel("Net invested, by year data table");
  await expect(byYear.getByRole("columnheader")).toHaveText(["Financial year", "Net (₹)"]);
  await expect(byYear.getByRole("row", { name: / so far/ })).toHaveCount(1);
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await addOverflowFailures(page, `By year at ${width}`, failures);
    await addAxeFailures(page, `By year at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectPrivacyHidesAmounts(page);

  // Each chart has a switch: realized profit in this one, and net worth by year in the first.
  await choiceIn(choices(page, "Money chart"), "Realized profit").click();
  await expect(page.getByRole("heading", { name: "Realized profit and loss, by year" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Net invested, by year" })).toHaveCount(0);
  await choiceIn(choices(page, "Show"), "By year").click();
  await expect(page.getByRole("heading", { name: "Net worth by year" })).toBeVisible();
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await addOverflowFailures(page, `Other charts at ${width}`, failures);
    await addAxeFailures(page, `Other charts at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectPrivacyHidesAmounts(page);

  // Gold, however it is held, by the keyboard alone.
  await openPart(page, "What you own");
  await choiceIn(page.getByLabel("Group by"), "Asset type").click();
  await page.getByRole("button", { name: "Gold: show what it is made of" }).press("Enter");
  const gold = page.getByRole("table", { name: "Gold, by investment type" });
  await expect(gold).toBeVisible();
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await addOverflowFailures(page, `Gold at ${width}`, failures);
    await addAxeFailures(page, `Gold at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "← All assets" }).press("Enter");
  await expect(gold).toHaveCount(0);

  await page.getByRole("button", { name: "Show original screen" }).click();
  await expect(page.getByText("Invested Capital")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Invested Capital")).toBeVisible();
  await page.getByRole("button", { name: "Show new screens" }).click();
  await expect(page.getByRole("heading", { name: "What you own" })).toBeVisible();
});

test("Tax counts every asset type, whatever another page is filtered by", async ({ appServer, context, page }) => {
  await signInWithCreateSession(appServer, context);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`${appServer.url}/#holdings`);
  const filter = page.getByRole("region", { name: "Asset type filter" });
  await choiceIn(filter, "Metals").click();
  await expect(page.getByRole("region", { name: "Metal filter" })).toBeVisible();
  const income = page.waitForRequest((r) => r.url().includes("/api/income?"));
  await page.getByRole("button", { name: "Tax", exact: true }).first().click();
  expect((await income).url()).not.toContain("bucket=");
  await expect(page.getByRole("heading", { name: "Tax & Schedule 112A" })).toBeVisible();
  await expect(filter).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Metal filter" })).toHaveCount(0);
});

test("To do has what the app found and the notes, on a phone too", async ({ appServer, context, page }) => {
  test.setTimeout(90_000);
  await signInWithCreateSession(appServer, context);
  const failures: string[] = [];
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${appServer.url}/#overview`);
    await openPage(page, "To do");
    await expect(page.getByRole("heading", { name: "To do", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: /^From the app/ })).toBeVisible();
    await expect(page.getByText("Checking…")).toHaveCount(0);
    await page.getByRole("button", { name: /^Worth knowing/ }).click();
    await expect(page.getByRole("heading", { name: "Worth knowing" })).toBeVisible();
    await addOverflowFailures(page, `To do at ${width}`, failures);
    await addAxeFailures(page, `To do at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.locator("main")).toContainText("₹••••");
  await expect(page.locator("main")).not.toContainText(/[₹$]\s?\d/);
});

test("cash in hand is added and updated under the Cash filter", async ({ appServer, context, page }) => {
  test.setTimeout(90_000);
  await signInWithCreateSession(appServer, context);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`${appServer.url}/#overview`);
  await choiceIn(page, "Cash").click();
  const hand = page.getByRole("region", { name: "Cash in hand" });
  await hand.getByRole("button", { name: "Add cash in hand" }).click();
  await hand.getByLabel(/Cash there is now/).fill("12,500");
  await page.keyboard.press("Enter");
  await expect(hand).toContainText("₹12,500");
  await hand.getByRole("button", { name: /^Enter a new amount/ }).click();
  await hand.getByLabel(/Cash there is now/).fill("9000");
  const failures: string[] = [];
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await addOverflowFailures(page, `Cash at ${width}`, failures);
    await addAxeFailures(page, `Cash at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await hand.getByRole("button", { name: "Save" }).click();
  await expect(hand).toContainText("₹9,000");
  await expect(page.getByRole("group", { name: "Total cash" })).toContainText("₹9,000");
  await expectPrivacyHidesAmounts(page);
});
