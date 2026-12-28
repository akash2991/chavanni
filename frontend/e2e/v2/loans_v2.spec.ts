// Our Loans screen, with a made-up house, home loan and family loan of the demo family.

import fs from "node:fs";
import path from "node:path";
import { disposeServer, expect, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

const OWNERS = [{ person: "Aarav (Primary)", share: "60" }, { person: "Meera (Spouse)", share: "40" }];
const FILE = {
  properties: [
    {
      name: "Sample Flat", price: "6000000", owners: OWNERS,
      parts: [{ date: "2026-06-10", amount: "6000000" }],
      costs: [{ kind: "Stamp duty", amount: "300000" }],
    },
  ],
  loans: [
    {
      lender: "Sample Bank", kind: "home", amount: "5000000", start_date: "2026-06-10", borrowers: OWNERS,
      property: "Sample Flat", emi: "43000", balances: [{ as_of: "2026-09-30", balance: "4950000" }],
    },
    {
      lender: "Meera (Spouse)", family_lender: "Meera (Spouse)", kind: "family", amount: "100000", start_date: "2026-06-01",
      rate: "0", borrowers: [{ person: "Aarav (Primary)", share: "100" }],
    },
  ],
};

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  const file = path.join(server.temp.root, "loans.json");
  fs.writeFileSync(file, JSON.stringify(FILE));
  server.runCli(["loans", "load", file, "--apply"]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("it fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1280]) {
      const what = `Loans at ${width}, ${colorScheme}`;
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${server.url}/loans`);
      await expect(page.getByRole("group", { name: /Sample Bank/ })).toContainText("₹");
      await addOverflowFailures(page, what, failures);
      await addAxeFailures(page, what, failures);
    }
  }
  expect(failures).toEqual([]);
});

test("privacy mode hides amounts", async ({ page }) => {
  await page.goto(`${server.url}/loans`);
  await expect(page.getByRole("group", { name: /Sample Bank/ })).toBeVisible();
  await expectPrivacyHidesAmounts(page);
});

test("a phone finds it under More", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto(server.url);
  await page.getByRole("button", { name: /^More/ }).click();
  await page.getByRole("menuitem", { name: "Loans" }).click();
  await expect(page.getByRole("heading", { name: "Loans", level: 1 })).toBeVisible();
});
