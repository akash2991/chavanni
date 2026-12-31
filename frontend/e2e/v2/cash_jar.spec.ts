// The jar of cash in and out: its streams, its list and what isn't known, at both widths.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, choose } from "./uiChecks";
import { expectPrivacyHidesAmounts } from "./privacyChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_cash_jar.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("the jar opens from Cash, narrows to a stream, a year and a person, and hides its amounts", async ({ page }) => {
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${server.url}/#holdings?bucket=cash`);
  await page.getByRole("tab", { name: "Cash in and out" }).click();
  await expect(page).toHaveURL(/view=jar/);
  const jar = page.getByRole("region", { name: "Cash in and out" });
  const list = page.getByRole("region", { name: "Every entry" });
  // 2,500 left and 1,63,000 out, against 1,43,000 in.
  await expect(jar).toContainText("Unknown source");
  await expect(jar).toContainText("₹22,500");
  // Three of the flat, one of them partly from the wedding gifts, which went there past the jar.
  await jar.getByRole("list", { name: "Cash out" }).getByRole("button", { name: /^Sample Flat/ }).click();
  await expect(list.getByRole("listitem")).toHaveCount(4);
  await list.getByRole("button", { name: "Show all" }).click();
  await expect(list.getByRole("listitem")).toHaveCount(8);
  await choose(page.getByLabel("PAN scope"), "Meera");
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(jar).toContainText("everyone, all years");
  await expectPrivacyHidesAmounts(page);
});

test("the jar fits in light and dark, on a phone and a wide screen", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  await page.goto(`${server.url}/#holdings?bucket=cash&view=jar`);
  for (const [look, mode] of [["passbook", "light"], ["sodium", "dark"], ["glaze", "light"]]) {
    await page.evaluate(([l, m]) => {
      localStorage.setItem("chavanni_look", l);
      localStorage.setItem("chavanni_theme", m);
    }, [look, mode]);
    await page.reload();
    for (const width of [390, 1500]) {
      await page.setViewportSize({ width, height: 900 });
      const list = page.getByRole("region", { name: "Every entry" });
      await expect(list).toBeVisible();
      await list.getByRole("button", { name: /^Cash out: Silver coins/ }).click();
      await expect(list).toContainText("Bought at the market.");
      await addOverflowFailures(page, `${look} ${mode} at ${width}`, failures);
      await addAxeFailures(page, `${look} ${mode} at ${width}`, failures);
      await list.getByRole("button", { name: /^Cash out: Silver coins/ }).click();
    }
  }
  expect(failures).toEqual([]);
});
