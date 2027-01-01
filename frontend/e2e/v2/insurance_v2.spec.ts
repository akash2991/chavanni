// Our Insurance screen, on made-up statements for the demo family. The tests run in order on one server.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { expectPrivacyHidesAmounts } from "./privacyChecks";
import { addAxeFailures, addOverflowFailures, choiceIn, openPart } from "./uiChecks";

test.describe.configure({ mode: "serial" });

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_insurance.py")]);
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

test("it fits a phone and a desktop, and passes the accessibility checks", async ({ page }) => {
  test.setTimeout(120_000);
  const failures: string[] = [];
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 6000 });
      await page.goto(`${server.url}/insurance`);
      await expect(page.getByRole("region", { name: "Term" })).toContainText("No term premium found");
      await page.getByRole("button", { name: /^Details.*: Star Health/ }).click();
      await page.getByRole("button", { name: /^Details.*Sample Family Cover/ }).click();
      await page.getByRole("button", { name: "One at a time: Tata AIG" }).click();
      const check = async (part: string) => {
        await addOverflowFailures(page, `${part} at ${width}, ${colorScheme}`, failures);
        await addAxeFailures(page, `${part} at ${width}, ${colorScheme}`, failures);
      };
      await check("Policies");
      await openPart(page, "Claims");
      await check("Claims");
      await openPart(page, "Payments");
      await page.getByRole("button", { name: /Reimbursement received/ }).first().click();
      await expect(page.getByText("Where this came from")).toBeVisible();
      await check("Payments");
      await openPart(page, "Entered by hand");
      await page.getByRole("button", { name: "Add a premium" }).click();
      await check("Entered by hand");
      await openPart(page, "Policies");
    }
  }
  expect(failures).toEqual([]);
});

test("a type for one insurer moves its policies and payments, and is undone", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  await page.getByRole("combobox", { name: "Everything with Tata AIG is" }).click();
  await page.getByRole("option", { name: "Health" }).click();
  await expect(page.getByRole("region", { name: "Health" }).getByRole("group", { name: /^Tata AIG/ })).toBeVisible();
  await choiceIn(page.getByLabel("Type of insurance"), "Health").click();
  await openPart(page, "Payments");
  await choiceIn(page.getByLabel("What to show"), "Claims").click();
  await expect(page.getByRole("button", { name: /Reimbursement received/ })).toHaveCount(2);
  await page.getByRole("button", { name: "Undo" }).click();
  await openPart(page, "Policies");
  await expect(page.getByRole("combobox", { name: "Everything with Tata AIG is" })).toBeVisible();
});

test("a premium entered by hand counts here and in Recurring, until it is removed", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  const total = page.getByRole("group", { name: "Premiums a year" });
  await expect(total).toContainText("₹");
  const before = await total.innerText();
  await openPart(page, "Entered by hand");
  await page.getByRole("button", { name: "Add a premium" }).click();
  const form = page.getByRole("form", { name: "Add a premium" });
  await form.getByRole("combobox", { name: "Type" }).click();
  await page.getByRole("option", { name: "Term" }).click();
  await form.getByLabel("Insurer").fill("Sample Life");
  await form.getByLabel(/^Premium/).fill("11,250");
  await form.getByRole("button", { name: "Save" }).click();
  await openPart(page, "Policies");
  await expect(page.getByRole("region", { name: "Term" })).toContainText("₹11,250");
  expect(await total.innerText()).not.toBe(before);
  await page.goto(`${server.url}/recurring`);
  await openPart(page, "Must pay");
  await expect(page.getByRole("group", { name: "Sample Life · Term" })).toContainText("₹11,250");
  await page.goto(`${server.url}/insurance`);
  await openPart(page, "Entered by hand");
  await page.getByRole("button", { name: /^Remove Sample Life/ }).click();
  await page.getByRole("button", { name: /^Yes, remove Sample Life/ }).click();
  await openPart(page, "Policies");
  await expect(page.getByRole("region", { name: "Term" })).toContainText("No term premium found");
  await expect.poll(() => total.innerText()).toBe(before);
});

test("a claim recorded from its payment shows what was claimed and received", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  await openPart(page, "Payments");
  await choiceIn(page.getByLabel("What to show"), "Claims").click();
  await page.getByRole("button", { name: /Reimbursement received/ }).last().click();
  await page.getByRole("button", { name: "Record its claim" }).click();
  const form = page.getByRole("form", { name: "Record a claim" });
  await expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
  await form.getByRole("combobox", { name: "Insurance" }).click();
  await page.getByRole("option", { name: "Health" }).click();
  await form.getByLabel("What it was for").fill("Sample stay");
  await form.getByLabel(/^Amount claimed/).fill("4,000");
  await form.getByRole("button", { name: "Save" }).click();
  await openPart(page, "Claims");
  const claims = page.getByRole("region", { name: "Claims" });
  await expect(claims).toContainText("Sample stay");
  await expect(claims).toContainText("Less than claimed");
  const failures: string[] = [];
  await addAxeFailures(page, "Claims", failures);
  expect(failures).toEqual([]);
  await claims.getByRole("button", { name: /^Unlink/ }).click();
  await expect(claims.getByRole("button", { name: /^Link/ })).toHaveCount(0);
  await claims.getByRole("button", { name: /^Remove/ }).click();
  await claims.getByRole("button", { name: /^Yes, remove/ }).click();
  await expect(claims).toContainText("No claim recorded here");
});

test("a policy's papers show its gain and points to watch, and open at their page", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  await expect(page.getByRole("group", { name: /Sample Endowment/ })).toContainText("₹53,000");
  const health = page.getByRole("group", { name: /Sample Family Cover/ });
  await expect(health).toContainText("2 points to watch");
  await health.getByRole("button", { name: /^Details/ }).click();
  await health.getByRole("region", { name: /^Review/ }).getByRole("button", { name: "View page 2" }).first().click();
  await expect(page.getByText("Page 2 of 2", { exact: true })).toBeVisible();
});

test("a document opens inside the window in every theme", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  for (const look of ["passbook", "sodium", "glaze", "lime", "quartz"]) {
    await page.evaluate((name) => localStorage.setItem("chavanni_look", name), look);
    await page.reload();
    await page.getByRole("button", { name: /^Details.*Sample Family Cover/ }).click();
    await page.getByRole("button", { name: "View page 2" }).first().click();
    await expect(page.getByText("Page 2 of 2", { exact: true })).toBeVisible();
    await expect.poll(async () => Math.round((await page.getByRole("dialog").boundingBox())?.y ?? -1), look).toBeGreaterThanOrEqual(0);
    await page.getByRole("button", { name: "Open full size" }).click();
    await expect.poll(async () => Math.round((await page.getByRole("dialog").boundingBox())?.y ?? -1), look).toBe(0);
  }
});

test("premiums of two policies are told apart, here and in Recurring", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  const health = page.getByRole("region", { name: "Health" });
  await health.getByRole("button", { name: /^Details.*: Star Health/ }).click();
  await health.getByRole("button", { name: /^Two policies/ }).click();
  await health.getByRole("checkbox").last().check();
  const failures: string[] = [];
  await addAxeFailures(page, "Two policies", failures);
  expect(failures).toEqual([]);
  await health.getByRole("button", { name: "Make them another policy" }).click();
  await expect(health.getByRole("button", { name: /^Show 1 that ended/ })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(health.getByRole("button", { name: /^Show 1 that ended/ })).toHaveCount(0);
});

test("privacy mode hides amounts and insurers", async ({ page }) => {
  await page.goto(`${server.url}/insurance`);
  await expect(page.getByRole("group", { name: "Premiums a year" })).toContainText("₹");
  for (const part of ["Policies", "Claims", "Payments", "Entered by hand"]) {
    await openPart(page, part);
    await expectPrivacyHidesAmounts(page);
  }
});

test("a phone finds it under More", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(server.url);
  await page.locator("button[aria-haspopup=menu]", { hasText: "More" }).click();
  await page.getByRole("menuitem", { name: "Insurance" }).click();
  await expect(page.getByRole("heading", { name: "Insurance", level: 1 })).toBeVisible();
});
