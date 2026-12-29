// Import & export is the one place for what goes in and comes out, so the other pages stay clean.

import type { Page } from "@playwright/test";
import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, openFiles } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer({ dataset: "default" });
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_bank.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

const nav = (page: Page) => page.getByRole("navigation", { name: "Primary" });
const TABS = ["import", "bank", "add", "export", "files"] as const;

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

test("every old way to the list of imports or the files check opens Files", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const isOpen = async () => {
    await expect(page).toHaveURL(/#files\?tab=files$/);
    await expect(page.getByRole("table", { name: "Files" })).toBeVisible();
  };
  for (const old of ["inbox?tab=history", "#inbox?tab=history", "reconcile?view=files", "#reconcile?view=files"]) {
    await page.goto("about:blank");
    await page.goto(`${server.url}/${old}`);
    await isOpen();
  }
  for (const words of ["source files", "import history", "undo import"]) {
    await nav(page).getByRole("button", { name: "Tax", exact: true }).click();
    await page.keyboard.press("Control+k");
    await expect(page.getByLabel("Search commands, holdings and actions")).toBeFocused();
    await page.keyboard.type(words);
    await page.getByRole("dialog").getByText("Imported files", { exact: true }).click();
    await isOpen();
  }
  await nav(page).getByRole("button", { name: /^Inbox/ }).click();
  await expect(page.getByRole("tab", { name: /History/ })).toHaveCount(0);
  await page.getByRole("link", { name: /Imported files/ }).click();
  await isOpen();
});

test("a file is checked, undone, read again and added back from its row", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const name = "made-up-trades.csv";
  await page.goto(`${server.url}/files?tab=import`);
  await page.locator('input[type="file"]').setInputFiles({
    name, mimeType: "text/csv",
    buffer: Buffer.from(
      "account,pan,kind,isin,ticker,name,event_type,trade_date,quantity,price,amount,fees\n" +
        "Made Up Broker,ABCDE1234F,equity,,MADEUP,Made Up Ltd,BUY,2025-06-02,5,100.00,500.00,0\n"
    ),
  });
  await page.getByRole("button", { name: "Preview diff" }).click();
  await page.getByRole("button", { name: /^Commit 1 transaction/ }).click();
  await expect(page.getByText(/Committed 1 file: 1 transaction inserted/)).toBeVisible();

  await page.getByRole("tab", { name: "Files", exact: true }).click();
  const row = page.getByRole("row", { name: new RegExp(name) });
  await expect(row).toContainText("Not checked yet");
  await page.getByRole("button", { name: "Check all files" }).click();
  await expect(row).toContainText("Verified", { timeout: 60_000 });
  await expect(page.getByText(/of \d+ files verified/)).toBeVisible();

  await row.getByRole("button", { name: "Undo this import" }).click();
  await page.getByRole("button", { name: "Undo import" }).click();
  await expect(page.getByText(/The import was undone: 1 event reversed/)).toBeVisible();
  await expect(row).toContainText("Undone");
  await expect(row.getByRole("button", { name: "Undo this import" })).toHaveCount(0);

  await row.getByRole("button", { name: "Read this file again" }).click();
  await expect(page).toHaveURL(/#files\?tab=import$/);
  await page.getByRole("button", { name: /^Commit 1 transaction/ }).click();
  await expect(page.getByText(/Committed 1 file: 1 transaction inserted/)).toBeVisible();
  await page.getByRole("tab", { name: "Files", exact: true }).click();
  // The last check was of the import before this one.
  await expect(row).toContainText("Not checked yet");

  await row.getByRole("button", { name: "View original" }).click();
  await expect(page.getByRole("dialog", { name })).toContainText("MADEUP");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: new RegExp(`^${name}`) }).click();
  await page.getByLabel("Search by file name").fill("nothing like this");
  await expect(page.getByText("No file fits these filters.")).toBeVisible();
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
