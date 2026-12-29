// Cash in banks, at US brokers and in hand is one amount wherever it is shown.

import path from "node:path";
import type { Locator, Page } from "@playwright/test";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, choiceIn, choose } from "./uiChecks";
import { expectPrivacyHidesAmounts } from "./privacyChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_cash.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context, page }) => {
  await signInWithCreateSession(server, context);
  await page.setViewportSize({ width: 1280, height: 900 });
});

const filter = (page: Page, name: string) => choiceIn(page.getByRole("region", { name: "Asset type filter" }), name).click();
const hand = (page: Page) => page.getByRole("region", { name: "Cash in hand" });

/** The first exact amount in it, once nothing on the page is still loading. */
async function amount(page: Page, place: Locator): Promise<string> {
  await expect(place).toContainText(/[₹$][\d,]/);
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0);
  const said = await place.evaluate((el) => {
    const copy = el.cloneNode(true) as HTMLElement;
    // A short amount is only to look at.
    copy.querySelectorAll("[aria-hidden]").forEach((short) => short.remove());
    return copy.textContent ?? "";
  });
  return said.match(/[₹$][\d,]+(\.\d+)?/)![0];
}

async function addCash(page: Page, rupees: string) {
  await hand(page).getByRole("button", { name: "Add cash in hand" }).click();
  await hand(page).getByLabel(/Cash there is now/).fill(rupees);
  await hand(page).getByRole("button", { name: "Save" }).click();
  await expect(hand(page)).toContainText(`₹${rupees}`);
}

test("a form opened for the family isn't saved for someone else, and Summary, Holdings and Cash agree", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto(`${server.url}/#overview`);
  await filter(page, "Cash");
  await hand(page).getByRole("button", { name: "Add cash in hand" }).click();
  await choose(page.getByLabel("PAN scope"), "Meera");
  await expect(hand(page)).toContainText("None entered yet.");
  await expect(hand(page).getByRole("form")).toHaveCount(0);
  await addCash(page, "4,321");
  await choose(page.getByLabel("PAN scope"), "Aarav");
  await expect(hand(page)).toContainText("None entered yet.");
  await addCash(page, "12,345");

  const seen = new Set<string>();
  const rail = page.getByRole("complementary", { name: "Left navigation rail" });
  for (const currency of ["Original", "Rupees", "US dollars"]) {
    await choiceIn(rail, currency).click();
    for (const person of ["Family", "Aarav", "Meera"]) {
      const of = `${person}, ${currency}`;
      await choose(page.getByLabel("PAN scope"), person);
      await page.goto(`${server.url}/#overview`);
      const total = page.getByRole("group", { name: "Total cash" });
      const cash = await amount(page, total);
      expect(cash[0], of).toBe(currency === "US dollars" ? "$" : "₹");
      await expect(page.getByRole("region", { name: "US wallet" }), of).toContainText(/[₹$][\d,]/);
      await page.goto(`${server.url}/#holdings`);
      expect(await amount(page, total), of).toBe(cash);

      await filter(page, "All");
      await page.goto(`${server.url}/#overview`);
      await choiceIn(page.getByLabel("Group by"), "Asset type").click();
      await page.getByRole("button", { name: "Liquid: show what it is made of" }).click();
      const liquid = page.getByRole("table", { name: "Liquid, by investment type" });
      // Someone without liquid funds has only cash in it, so the total is the cash.
      expect(await amount(page, liquid.getByRole("row", { name: /^(Cash|Total) [₹$]/ }).first()), of).toBe(cash);
      await filter(page, "Cash");
      seen.add(cash);
    }
  }
  // Every one of them is somebody's own: only Original and Rupees say the same.
  expect(seen.size).toBe(6);
});

test("Cash and what Liquid is made of fit in every theme, and privacy mode hides them", async ({ page }) => {
  test.setTimeout(240_000);
  const failures: string[] = [];
  await page.goto(`${server.url}/#overview`);
  for (const [look, mode] of [["passbook", "light"], ["sodium", "dark"], ["sodium", "light"], ["lime", "light"], ["glaze", "light"], ["quartz", "light"]]) {
    await page.evaluate(([l, m]) => {
      localStorage.setItem("chavanni_look", l);
      localStorage.setItem("chavanni_theme", m);
      localStorage.setItem("chavanni_summary_group_by", "asset");
    }, [look, mode]);
    await page.reload();
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const place = `in ${look} ${mode} at ${width}`;
      await filter(page, "Cash");
      await hand(page).getByRole("button", { name: "Add cash in hand" }).click();
      await amount(page, page.getByRole("group", { name: "Total cash" }));
      await addOverflowFailures(page, `Cash ${place}`, failures);
      await addAxeFailures(page, `Cash ${place}`, failures);
      await filter(page, "All");
      await page.getByRole("button", { name: "Liquid: show what it is made of" }).click();
      await amount(page, page.getByRole("table", { name: "Liquid, by investment type" }));
      await addOverflowFailures(page, `Liquid ${place}`, failures);
      await addAxeFailures(page, `Liquid ${place}`, failures);
      await page.getByRole("button", { name: "← All assets" }).click();
    }
  }
  expect(failures).toEqual([]);
  await filter(page, "Cash");
  await expectPrivacyHidesAmounts(page);
});
