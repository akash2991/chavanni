// Rebalance, on Mutual funds: the funds held on the left, where each group goes on the right, and the steps.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_funds.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("a group's money flows to the fund that is chosen, and the steps follow", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  const group = page.getByRole("region", { name: "3 funds with many of the same shares" });
  const steps = page.getByRole("region", { name: "Steps" });
  for (const width of [390, 1280, 1500]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${server.url}/#holdings?bucket=funds&view=rebalance`);
    await expect(page.getByRole("tab", { name: "Rebalance" })).toHaveAttribute("aria-selected", "true");
    await expect(group.getByRole("heading", { name: "Choose one to keep" })).toBeVisible();
    // The bands are drawn beside the boxes, and on a phone the boxes are stacked without them.
    await expect(group.locator("path.rb-band")).toHaveCount(width < 768 ? 0 : 3);
    await addOverflowFailures(page, `Rebalance at ${width}`, failures);
    await addAxeFailures(page, `Rebalance at ${width}`, failures);
    // Everything that can be pressed is at least 24 px each way.
    const small = await page.getByRole("region", { name: "Rebalance", exact: true }).locator("button:visible, select:visible, input:visible").evaluateAll((els) =>
      els.map((el) => [el.getAttribute("aria-label") ?? el.textContent, el.getBoundingClientRect()] as const)
        .filter(([, box]) => box.width < 24 || box.height < 24)
        .map(([name, box]) => `${name}: ${Math.round(box.width)}×${Math.round(box.height)}`)
    );
    failures.push(...small.map((s) => `Rebalance at ${width}: small target ${s}`));
  }
  expect(failures).toEqual([]);

  // The tax saver can't be the fund to keep while its money is to leave.
  await expect(group.getByRole("button", { name: /^Keep / })).toHaveText(["Keep", "Keep"]);
  await expect(group.getByRole("button", { name: "Keep Maple ELSS Tax Saver Fund" })).toHaveCount(0);
  await expect(steps).toContainText("Maple ELSS Tax Saver Fund ₹7,200 → a fund not chosen yet");
  await expect(steps).toContainText("check the ₹12 lakh line");

  await group.getByRole("button", { name: "Keep Maple Nifty 50 Index Fund" }).click();
  await expect(group.getByText("Goes to", { exact: true })).toBeVisible();
  await expect(steps).toContainText("Maple Large Cap Fund ₹36,000 → Maple Nifty 50 Index Fund");
  await page.reload();
  await expect(group.getByText("Goes to", { exact: true })).toBeVisible();

  // With the income said, the warning goes for that person. Next year's is given beside it, and kept.
  await page.getByRole("button", { name: "Income" }).click();
  const income = page.getByRole("combobox", { name: /^Income of / });
  const later = page.getByRole("textbox", { name: /^Rupees a year from 1 Apr / }).first();
  await later.fill("3,00,000");
  await income.first().selectOption("above");
  await expect(income.first()).toHaveValue("above");
  await expect(later).toHaveValue("300000");

  await expectPrivacyHidesAmounts(page, /₹12 lakh/g);

  // The choice is taken back with the keyboard.
  const change = group.getByRole("button", { name: /^Change the choice/ });
  await change.focus();
  await page.keyboard.press("Enter");
  await expect(group.getByRole("heading", { name: "Choose one to keep" })).toBeVisible();

  // With the setting off, a tax saver is a fund like the others.
  await page.getByRole("switch", { name: /Move ELSS out/ }).click();
  await expect(group.getByRole("button", { name: "Keep Maple ELSS Tax Saver Fund" })).toBeVisible();
  await expect(group.getByRole("button", { name: "Keep all 3" })).toBeVisible();
});
