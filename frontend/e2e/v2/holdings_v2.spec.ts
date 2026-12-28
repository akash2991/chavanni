// Our own Holdings. Upstream's specs run against the original (see signInWithCreateSession).

import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { expectFiguresLineUp } from "./columnEdges";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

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
  await expectFiguresLineUp(page.getByRole("table", { name: "Mutual funds" }), ["Units", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);
  const funds = page.getByRole("group", { name: "Mutual funds" });
  await expect(funds.getByText("XIRR")).toBeVisible();
  await funds.getByRole("button", { name: "Mutual funds: go to its holdings" }).press("Enter");
  await expect(page.getByRole("heading", { name: /^Mutual funds/ })).toBeFocused();
  await page.getByRole("button", { name: "Show as table: By asset type" }).click();
  await expectFiguresLineUp(page.getByRole("table", { name: "By asset type" }), ["Share", "Gain", "XIRR"]);
  await expectPrivacyHidesAmounts(page);

  // Under the MFs filter, one card and one table follow the chosen fund type.
  await page.getByRole("group", { name: "Asset type filter" }).getByRole("button", { name: "MFs" }).click();
  await expect(page.getByRole("heading", { name: "By asset type" })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "All mutual funds" })).toBeVisible();
  const types = page.getByRole("group", { name: "Fund type" });
  await types.getByRole("button", { name: /^All/ }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  await expect(types.getByRole("button", { name: /^Index/ })).toHaveAttribute("aria-pressed", "true");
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
