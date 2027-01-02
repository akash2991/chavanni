// Our own Holdings. Upstream's specs run against the original (see signInWithCreateSession).

import { HOLDING } from "../testData";
import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { expectFiguresLineUp } from "./columnEdges";
import { addAxeFailures, addOverflowFailures, choiceIn, choices, expectChosen, openPart } from "./uiChecks";

test("our Holdings works on a phone and a desktop, and gives way to the original", async ({
  appServer,
  context,
  page,
}) => {
  test.setTimeout(120_000);
  await signInWithCreateSession(appServer, context);
  const failures: string[] = [];
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${appServer.url}/#holdings`);
    // Each type's figures first; the holdings are the next part.
    await expect(page.getByRole("group", { name: "Mutual funds" })).toBeVisible();
    await addOverflowFailures(page, `By type at ${width}`, failures);
    await addAxeFailures(page, `By type at ${width}`, failures);
    await openPart(page, "All holdings");
    await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeVisible();
    await addOverflowFailures(page, `Holdings at ${width}`, failures);
    await addAxeFailures(page, `Holdings at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectFiguresLineUp(page.getByRole("table", { name: "Mutual funds" }), ["Value", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);
  await openPart(page, "By type");
  const funds = page.getByRole("group", { name: "Mutual funds" });
  await expect(funds.getByText("XIRR")).toBeVisible();
  // A type's name opens the list at that type.
  await funds.getByRole("button", { name: "Mutual funds: go to its holdings" }).press("Enter");
  await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeFocused();
  await expect(page).toHaveURL(/view=list/);
  await openPart(page, "By type");
  await page.getByRole("button", { name: "Show as table: By investment type" }).click();
  await expectFiguresLineUp(page.getByRole("table", { name: "By investment type" }), ["Share", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);

  // Under the MFs filter, a picture has a column for each type or fund house, and they filter the table.
  await choiceIn(choices(page, "Asset type filter"), "MFs").click();
  await expect(page.getByRole("heading", { name: "By investment type" })).toHaveCount(0);
  const band = page.getByRole("region", { name: "Mutual funds by type or fund house" });
  await expect(page.getByRole("heading", { level: 1, name: "Mutual funds" })).toBeVisible();
  const types = band.getByRole("group", { name: /^By type/ });
  const index = types.getByRole("button", { name: /^Index/ });
  await index.focus();
  await page.keyboard.press("Enter");
  await expect(index).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Mutual funds: Index (1)" })).toBeVisible();
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(band.getByRole("heading", { name: "Index" })).toBeVisible();
    await addOverflowFailures(page, `Index funds at ${width}`, failures);
    await addAxeFailures(page, `Index funds at ${width}`, failures);
    const all = await types.getByRole("button").all();
    for (const [i, box] of (await Promise.all(all.map((c) => c.boundingBox()))).entries()) {
      if (box!.width < 24 || box!.height < 24) failures.push(`column ${i} at ${width} is ${box!.width} by ${box!.height}`);
    }
  }
  await index.press("Space");
  await expect(page.getByRole("heading", { name: "Mutual funds (8)" })).toBeVisible();
  await choiceIn(choices(band, "Show funds"), "By fund house").click();
  await band.getByRole("button", { name: /^HDFC/ }).click();
  await expect(page.getByRole("heading", { name: "Mutual funds: HDFC (2)" })).toBeVisible();
  await addAxeFailures(page, "One fund house", failures);
  await page.reload();
  // The address keeps the type, and the browser the switch.
  await expect(band.getByRole("group", { name: /^By fund house/ })).toBeVisible();
  expect(failures).toEqual([]);
  await expectPrivacyHidesAmounts(page);

  await page.getByRole("tab", { name: /^Open lots/ }).click();
  await expect(page.getByRole("tab", { name: /^Open lots/ })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Show original screen" }).click();
  await expect(page.getByText("Current Value", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show new screens" }).click();
  // The original has no pages by type, so ours opens on every type again: the figures of each first.
  await expect(page.getByRole("group", { name: "Mutual funds" })).toBeVisible();
});

test("the totals keep their whole figures beside an open holding", async ({ appServer, context, page }) => {
  await signInWithCreateSession(appServer, context);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${appServer.url}/#holdings?view=list`);
  const cards = page.getByRole("region", { name: "Totals" }).getByRole("group");
  await expect(cards).toHaveCount(4);
  const rows = () => cards.evaluateAll((all) => new Set(all.map((el) => el.getBoundingClientRect().top)).size);
  await expect.poll(rows).toBe(1);
  await page.getByRole("row", { name: new RegExp(HOLDING.name) }).click();
  await expect(page.getByRole("complementary", { name: HOLDING.name })).toBeVisible();
  const cutOff = () =>
    cards.evaluateAll((all) =>
      all.filter((card) => {
        const edge = card.getBoundingClientRect().right;
        return Array.from(card.querySelectorAll("*")).some((el) => el.getBoundingClientRect().right > edge + 1);
      }).length
    );
  await expect.poll(cutOff).toBe(0);
});

test("Tax covers every asset type when it is opened from a filtered Holdings, by a link or with Back", async ({
  appServer,
  context,
  page,
}) => {
  await signInWithCreateSession(appServer, context);
  await page.goto(`${appServer.url}/#tax`);
  const main = page.locator("main");
  const taxReady = async () => {
    await expect(page.getByRole("heading", { name: /^Tax & Schedule/ })).toBeVisible();
    // Counted over every asset type.
    await expect(page.getByRole("tab", { name: /^Dividends & Interest \([1-9]/ })).toBeVisible();
    await page.waitForLoadState("networkidle");
  };
  await taxReady();
  const whole = await main.innerText();
  await page.evaluate(() => (window.location.hash = "#holdings"));
  const filter = choices(page, "Asset type filter");
  await choiceIn(filter, "MFs").click();
  await expect(page.getByRole("heading", { level: 1, name: "Mutual funds" })).toBeVisible();
  await page.evaluate(() => (window.location.hash = "#tax"));
  await taxReady();
  await expect.poll(() => main.innerText()).toBe(whole);
  await page.goBack();
  await expectChosen(choiceIn(filter, "MFs"));
  await page.goForward();
  await taxReady();
  await expect.poll(() => main.innerText()).toBe(whole);
});
