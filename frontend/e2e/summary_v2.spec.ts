// Our own Summary. Upstream's specs run against the original (see signInWithCreateSession).

import { expect, signInWithCreateSession, test } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { expectFiguresLineUp } from "./columnEdges";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

test("our Summary works on a phone and a desktop, and gives way to the original", async ({
  appServer,
  context,
  page,
}) => {
  test.setTimeout(120_000);
  await signInWithCreateSession(appServer, context, { newScreens: true });
  const failures: string[] = [];
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${appServer.url}/#overview`);
    await expect(page.getByRole("heading", { name: "Needs attention" })).toBeVisible();
    await expect(page.getByText("Checking…")).toHaveCount(0);
    const more = page.getByRole("region", { name: "More" }).getByRole("button", { name: "More" });
    if ((await more.getAttribute("aria-expanded")) === "false") await more.click();
    await expect(page.getByRole("heading", { name: "Recent activity" })).toBeVisible();
    await addOverflowFailures(page, `Summary at ${width}`, failures);
    await addAxeFailures(page, `Summary at ${width}`, failures);
  }
  expect(failures).toEqual([]);
  await page.getByRole("button", { name: "Show as table: By asset type" }).click();
  await expectFiguresLineUp(page.getByRole("table", { name: "By asset type" }), ["Gain"]);
  await expectPrivacyHidesAmounts(page);
  await page.getByRole("button", { name: "Show as cards: By asset type" }).click();
  await expectPrivacyHidesAmounts(page);

  await page.getByRole("button", { name: "Show original screen" }).click();
  await expect(page.getByText("Invested Capital")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Invested Capital")).toBeVisible();
  await page.getByRole("button", { name: "Show new screen" }).click();
  await expect(page.getByRole("heading", { name: "Needs attention" })).toBeVisible();
});
