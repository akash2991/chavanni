import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import {
  disposeServer,
  expect,
  signInWithCreateSession,
  startServer,
  test,
  type AppServer,
} from "../fixtures";
import { addAxeFailures, addOverflowFailures, choose } from "../uiChecks";

const SHOTS = process.env.CHAVANNI_E2E_SHOTS;

// Every share went ex-dividend on 14 August 2025. Gamma has a dividend of another amount after it,
// Delta has the exact one, and Omega was sold after it with no purchase on record.
const CSV = [
  "account,pan,kind,ticker,isin,name,event_type,trade_date,quantity,price,amount,fees",
  "Demo,ABCDE1234F,equity,ALPHA,INE990A01014,Alpha Example Ltd,BUY,2025-06-02,100,100,10000,0",
  "Demo,ABCDE1234F,equity,BETA,INE991A01012,Beta Example Ltd,BUY,2025-06-02,40,100,4000,0",
  "Demo,ABCDE1234F,equity,GAMMA,INE992A01010,Gamma Example Ltd,BUY,2025-06-02,10,100,1000,0",
  "Demo,ABCDE1234F,equity,GAMMA,INE992A01010,Gamma Example Ltd,DIVIDEND,2025-09-02,0,0,45,0",
  "Demo,ABCDE1234F,equity,DELTA,INE993A01018,Delta Example Ltd,BUY,2025-06-02,20,100,2000,0",
  "Demo,ABCDE1234F,equity,DELTA,INE993A01018,Delta Example Ltd,DIVIDEND,2025-09-03,0,0,100,0",
  "Demo,ABCDE1234F,equity,OMEGA,INE994A01016,Omega Example Ltd,SELL,2025-10-01,30,100,3000,0",
  "",
].join("\n");

const ANNOUNCED = `
from datetime import date
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.feeds.dividend_announcements import DividendRow, store_dividend_rows

conn = connect_rw(Config.load().db_path)
isins = {r["ticker"]: frozenset({r["isin"]}) for r in conn.execute("SELECT ticker, isin FROM instruments")}
day = date(2025, 8, 14)
words = {"ALPHA": "INTDIV - RS 12.50 PER SH"}
store_dividend_rows(
    conn,
    [DividendRow(t, day, day, words.get(t, "DIV - RS 5 PER SH")) for t in isins],
    file_date=date(2025, 8, 11),
    isins=isins,
    source_file="made-up.csv",
    source_url="https://example.com/made-up.csv",
    read_in_full=True,
)
`;

let server: AppServer;

test.beforeAll(async () => {
  server = await startServer({ dataset: "empty" });
  const csv = path.join(server.temp.root, "dividends.csv");
  fs.writeFileSync(csv, CSV, { mode: 0o600 });
  server.runPython([path.resolve("e2e/prepare_dataset.py"), "--csv", csv]);
  server.runPython(["-c", ANNOUNCED]);
});

test.afterAll(async () => {
  if (!server) return;
  try {
    server.assertNoOutside("during announced dividends browser checks");
  } finally {
    await disposeServer(server);
  }
});

async function checkLooks(page: Page, issues: string[]): Promise<void> {
  for (const [size, width, height] of [["desktop", 1280, 900], ["phone", 360, 800]] as const) {
    for (const theme of ["light", "dark"] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme });
      await page.evaluate((t) => {
        document.documentElement.setAttribute("data-theme", t);
        // A field half under the top bar would count as too small to press.
        window.scrollTo(0, 0);
      }, theme);
      // The chart takes a frame to follow the new width. A page that stays too wide still fails below.
      await page
        .waitForFunction(() => document.documentElement.scrollWidth <= window.innerWidth + 1, null, { timeout: 2_000 })
        .catch(() => undefined);
      await addOverflowFailures(page, `${size} ${theme}`, issues);
      await addAxeFailures(page, `${size} ${theme}`, issues);
      if (SHOTS) {
        // Tall enough for the whole page, or the fixed bars would cover its middle.
        const tall = await page.evaluate(() => document.documentElement.scrollHeight);
        await page.setViewportSize({ width, height: tall });
        await page.screenshot({
          path: path.join(SHOTS, `v2-announced-${size}-${theme}.png`),
        });
      }
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("dividends announced on held shares are added, dismissed and confirmed from the list", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await signInWithCreateSession(server, page.context());
  await page.goto(`${server.url}/tax`);
  await choose(page.getByLabel("Financial Year"), "2025-26");
  await page.getByRole("tab", { name: "Dividends & Interest (2)" }).click();

  const list = page.getByRole("region", { name: "Dividends announced on shares you held" });
  const row = (name: string) => list.getByRole("row", { name: new RegExp(`^${name} Example`) });
  const received = (name: string) => row(name).getByLabel(/^Date received/);
  const add = list.getByRole("button", { name: /^Add / });
  const total = page.locator("[data-card]").filter({ hasText: "Total Income (FY 2025-26)" });

  await expect(received("Alpha")).toHaveValue("");
  await expect(add).toBeDisabled();
  await expect(total).toContainText("₹145.00");
  await expect(row("Omega")).toContainText("—");
  await expect(row("Omega")).toContainText(/so the units held before the ex-date aren't known/);

  await expect(row("Delta")).toHaveCount(0);
  await list.getByRole("button", { name: "Show recorded (1)" }).click();
  await expect(row("Delta")).toContainText("Recorded");
  await received("Gamma").fill("2025-09-10");
  const issues: string[] = [];
  await checkLooks(page, issues);
  expect(issues).toEqual([]);

  // Gamma may be recorded already, so its date alone isn't enough.
  await expect(row("Gamma")).toContainText("Possibly recorded");
  await expect(add).toBeDisabled();
  await row("Gamma").getByRole("checkbox", { name: /This is a different dividend/ }).click();
  await add.click();
  await expect(list.getByText(/^Added 1 dividend\./)).toBeVisible();
  await expect(total).toContainText("₹195.00");

  await received("Alpha").fill("2025-09-01");
  await received("Beta").fill("2025-09-01");
  await list.getByRole("button", { name: "Add 2 dividends" }).click();
  await expect(list.getByText(/^Added 2 dividends\./)).toBeVisible();
  await expect(total).toContainText("₹1,645.00");
  await expect(row("Alpha")).toContainText("Recorded");

  await row("Omega").getByRole("button", { name: /^Dismiss/ }).click();
  await expect(row("Omega")).toHaveCount(0);
  await list.getByRole("button", { name: "Show dismissed (1)" }).click();
  await row("Omega").getByRole("button", { name: /^Bring back/ }).click();
  await expect(received("Omega")).toBeVisible();
});
