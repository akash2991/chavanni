// The charts of how much of a tab each stock is, with more stocks than a theme has colours.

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
  test(`${tab} are drawn as a pie and as bars, whose parts open the stock`, async ({ page }) => {
    test.setTimeout(120_000);
    const failures: string[] = [];
    const charts = page.getByRole("region", { name: `Allocation of ${tab}` });
    const pie = charts.getByRole("img", { name: /^Pie chart/ });
    const bars = charts.getByRole("img", { name: /^Bar chart/ });
    for (const width of [390, 1500]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/#holdings`);
      const short = tab.replace(" stocks", "");
      await choiceIn(choices(page, "Asset type filter"), width < 500 ? new RegExp(`^${short}`) : tab).click();
      await expect(pie.locator("svg text").filter({ hasText: "Amber" }).or(pie.locator("svg text").filter({ hasText: "AMBE" })).first()).toBeVisible();
      await expect(charts.getByRole("note")).toContainText("without a price");
      // No label lies over another.
      await expect.poll(() => overlaps(pie)).toEqual([]);
      await addOverflowFailures(page, `${tab} at ${width}`, failures);
      await addAxeFailures(page, `${tab} at ${width}`, failures);
    }
    expect(failures).toEqual([]);
    await expectPrivacyHidesAmounts(page);

    await charts.getByRole("button", { name: "Show as table" }).last().click();
    const rows = charts.getByRole("row");
    const shares = await rows.locator("td:nth-child(2)").allInnerTexts();
    expect(shares.length).toBeGreaterThanOrEqual(17);
    const sum = shares.reduce((total, s) => total + parseFloat(s), 0);
    expect(Math.abs(sum - 100)).toBeLessThan(0.2);

    // Just right of the top is always the largest slice.
    const box = (await pie.boundingBox())!;
    await pie.hover({ position: { x: box.width / 2 + 20, y: box.height / 2 - 40 } });
    await expect(pie.getByText(/^\d+\.\d\d% · [$₹]/)).toBeVisible();
    await pie.click({ position: { x: box.width / 2 + 20, y: box.height / 2 - 40 } });
    await expect(page.getByRole("dialog").or(page.getByRole("complementary")).filter({ hasText: name }).first()).toBeVisible();
    await expect(bars).toHaveCount(0);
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
