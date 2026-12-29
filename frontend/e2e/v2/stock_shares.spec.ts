// The chart of how much of a tab each stock is, with more stocks than a theme has colours.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, choices } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_stocks.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

for (const [tab, name] of [["US stocks", "Amber Foods Inc"], ["India stocks", "Amber Foods Ltd"]]) {
  test(`${tab} are drawn as a pie or as bars, whose parts open the stock`, async ({ page }) => {
    test.setTimeout(120_000);
    const failures: string[] = [];
    const chart = page.getByRole("img", { name: new RegExp(`chart of each stock's share of ${tab}`) });
    for (const width of [390, 1500]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/#holdings`);
      const short = tab.replace(" stocks", "");
      await choiceIn(choices(page, "Asset type filter"), width < 500 ? new RegExp(`^${short}`) : tab).click();
      await expect(chart.locator("svg text").filter({ hasText: /Amber|AMBE/ }).first()).toBeVisible();
      // No label lies over another.
      await expect.poll(() => overlaps(chart)).toEqual([]);
      await addOverflowFailures(page, `${tab} at ${width}`, failures);
      await addAxeFailures(page, `${tab} at ${width}`, failures);
    }
    expect(failures).toEqual([]);
    const box = (await chart.boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(900);
    await expectPrivacyHidesAmounts(page);

    // Just right of the top is always the largest slice.
    const largest = { x: box.width / 2 + 20, y: box.height / 2 - 40 };
    await chart.hover({ position: largest });
    await expect(chart.getByText(/^\d+\.\d\d% · [$₹]/)).toBeVisible();

    await choiceIn(choices(page, "Draw the allocation as"), "Bars").click();
    await expect(page.getByRole("img", { name: /^Bar chart/ })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("img", { name: /^Bar chart/ })).toBeVisible();
    await choiceIn(choices(page, "Draw the allocation as"), "Pie").click();

    await chart.click({ position: largest });
    await expect(page.getByRole("dialog").or(page.getByRole("complementary")).filter({ hasText: name }).first()).toBeVisible();
  });
}

/** The labels that touch another one. */
const overlaps = (chart: import("@playwright/test").Locator) =>
  chart.locator("svg text").evaluateAll((all) => {
    const boxes = all.map((el) => ({ text: el.textContent, box: el.getBoundingClientRect() }));
    return boxes.flatMap((a, i) =>
      boxes.slice(i + 1).filter((b) =>
        Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left) > 1 &&
        Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top) > 3
      ).map((b) => `${a.text} / ${b.text}`)
    );
  });
