// Our own Holdings. Upstream's specs run against the original (see signInWithCreateSession).

import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { expectFiguresLineUp } from "./columnEdges";
import { addAxeFailures, addOverflowFailures, choiceIn, choices, expectChosen } from "./uiChecks";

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
    await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeVisible();
    await addOverflowFailures(page, `Holdings at ${width}`, failures);
    await addAxeFailures(page, `Holdings at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectFiguresLineUp(page.getByRole("table", { name: "Mutual funds" }), ["Value", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);
  const funds = page.getByRole("group", { name: "Mutual funds" });
  await expect(funds.getByText("XIRR")).toBeVisible();
  await funds.getByRole("button", { name: "Mutual funds: go to its holdings" }).press("Enter");
  await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeFocused();
  await page.getByRole("button", { name: "Show as table: By investment type" }).click();
  await expectFiguresLineUp(page.getByRole("table", { name: "By investment type" }), ["Share", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);

  // Under the MFs filter, one card and one table follow the chosen fund type.
  await choiceIn(choices(page, "Asset type filter"), "MFs").click();
  await expect(page.getByRole("heading", { name: "By investment type" })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "All mutual funds" })).toBeVisible();
  const types = choices(page, "Fund type");
  await choiceIn(types, /^All/).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  await expectChosen(choiceIn(types, /^Index/));
  await expect(page.getByRole("heading", { name: "Mutual funds: Index (1)" })).toBeVisible();
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(page.getByRole("group", { name: "Index", exact: true })).toContainText("% of mutual funds");
    await addOverflowFailures(page, `Index funds at ${width}`, failures);
    await addAxeFailures(page, `Index funds at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await expectPrivacyHidesAmounts(page);

  await page.getByRole("tab", { name: /^Open lots/ }).click();
  await expect(page.getByRole("tab", { name: /^Open lots/ })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Show original screen" }).click();
  await expect(page.getByText("Current Value", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show new screens" }).click();
  await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeVisible();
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
  await expect(page.getByRole("group", { name: "All mutual funds" })).toBeVisible();
  await page.evaluate(() => (window.location.hash = "#tax"));
  await taxReady();
  await expect.poll(() => main.innerText()).toBe(whole);
  await page.goBack();
  await expectChosen(choiceIn(filter, "MFs"));
  await page.goForward();
  await taxReady();
  await expect.poll(() => main.innerText()).toBe(whole);
});
