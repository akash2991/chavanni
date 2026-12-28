// Import & export is the one place for what goes in and comes out, so the other pages stay clean.

import type { Page } from "@playwright/test";
import { disposeServer, expect, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, openFiles } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer({ dataset: "default" });
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

const nav = (page: Page) => page.getByRole("navigation", { name: "Primary" });
const TABS = ["import", "bank", "add", "export"] as const;

test("no other page has a button that imports, adds, exports or syncs", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  for (const path of ["overview", "holdings", "health", "overlap", "bank", "reconcile", "tax", "inbox"]) {
    await page.goto(`${server.url}/${path}`);
    const main = page.locator("main");
    await expect(main.getByRole("heading").first()).toBeVisible();
    await expect(main.locator('[aria-busy="true"]')).toHaveCount(0);
    const names = await main
      .locator("button:visible, a:visible")
      .evaluateAll((all) => all.map((el) => (el.getAttribute("aria-label") ?? el.textContent ?? "").trim()));
    expect(names.length, path).toBeGreaterThan(0);
    // Quality's fix for one file that is out of date is a link here ("Import statement→").
    expect(names.filter((name) => !name.endsWith("→") && /^(import|upload|add (transaction|statement)|export|download|sync feeds)/i.test(name)), path).toEqual([]);
    await expect(main.locator('input[type="file"]'), path).toHaveCount(0);
  }
});

test("the page opens from the sidebar, the keyboard, search and an old link", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${server.url}/inbox?tab=upload`);
  await expect(page).toHaveURL(/files\?tab=import/);
  await expect(page.locator('input[type="file"]')).toHaveCount(1);

  await nav(page).getByRole("button", { name: "Tax", exact: true }).click();
  await expect(page).toHaveURL(/#tax/);
  await page.keyboard.press("g");
  await page.keyboard.press("e");
  await expect(nav(page).getByRole("button", { name: "Import & export" })).toHaveAttribute("aria-current", "page");

  await page.keyboard.press("Control+k");
  await expect(page.getByLabel("Search commands, holdings and actions")).toBeFocused();
  await page.keyboard.type("tax pack");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#files\?tab=export/);

  await page.getByRole("tab", { name: "Export", exact: true }).focus();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Add transaction / asset" })).toBeVisible();
});

test("a chosen file waits while another page is open", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${server.url}/files`);
  await page.locator('input[type="file"]').setInputFiles({
    name: "waiting.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2\n"),
  });
  await expect(page.getByText("waiting.csv")).toBeVisible();
  await nav(page).getByRole("button", { name: "Holdings" }).click();
  await expect(page.getByText("waiting.csv")).toBeHidden();
  await nav(page).getByRole("button", { name: "Import & export" }).click();
  await expect(page.getByText("waiting.csv")).toBeVisible();
});

test("downloads follow the person and year that are chosen", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${server.url}/files?tab=export`);
  const ledger = page.getByRole("link", { name: "Download: Transactions" });
  await expect(ledger).toHaveAttribute("href", "/api/export/ledger.csv");
  await page.getByLabel("PAN scope").first().click();
  await page.getByRole("option").nth(1).click();
  await expect(ledger).toHaveAttribute("href", /pan_id=\w+$/);
  const waiting = page.waitForEvent("download");
  await ledger.click();
  expect((await waiting).suggestedFilename()).toMatch(/\.csv$/);
});

test("every tab fits and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(240_000);
  const failures: string[] = [];
  await page.goto(`${server.url}/files`);
  for (const mode of ["light", "dark"]) {
    await page.evaluate((m) => localStorage.setItem("chavanni_theme", m), mode);
    await page.reload();
    for (const tab of TABS) {
      await openFiles(page, tab);
      await expect(page.locator('main [aria-busy="true"]')).toHaveCount(0);
      for (const width of [360, 1280, 1920]) {
        await page.setViewportSize({ width, height: 900 });
        await addOverflowFailures(page, `${tab} ${mode} at ${width}`, failures);
        await addAxeFailures(page, `${tab} ${mode} at ${width}`, failures);
      }
    }
  }
  expect(failures).toEqual([]);
});
