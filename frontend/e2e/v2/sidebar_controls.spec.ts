// The controls that work on every page are in the sidebar; on a phone, in its top bar and More menu.

import type { Page } from "@playwright/test";
import { disposeServer, expect, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures, choiceIn, choices, closeThemePicker, openAddForm, openThemePicker, stylesSettled } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer({ dataset: "default" });
});
test.afterAll(async () => disposeServer(server));
test.beforeEach(async ({ context }) => signInWithCreateSession(server, context));

const rail = (page: Page) => page.getByRole("complementary", { name: "Left navigation rail" });

async function open(page: Page, width: number, height: number, path = "/holdings") {
  await page.setViewportSize({ width, height });
  await page.goto(`${server.url}${path}`);
  await expect(page.locator("main").getByRole("tab").first()).toBeVisible();
}

test("on a desktop every control is in the sidebar and nothing is above the page", async ({ page }) => {
  await open(page, 1280, 720);
  const side = rail(page);
  for (const name of [/^Search ⌘K/, "Privacy", "Original", "Rupees", /^Theme:/, "Sync feeds", "Keyboard shortcuts", "Sign out"]) {
    await expect(side.getByRole("button", { name }).or(side.getByRole("radio", { name }))).toBeInViewport({ ratio: 1 });
  }
  await expect(side.getByRole("combobox", { name: "PAN scope" })).toBeInViewport({ ratio: 1 });
  // Above the page is only the strip of Investments' pages, and on a page without one, nothing.
  const above = async () => (await page.getByRole("banner").boundingBox())?.height ?? 0;
  await expect(page.getByRole("navigation", { name: "Investments pages" }).getByRole("button")).toHaveText(["Holdings", "Look-through", "Quality"]);
  expect(await above()).toBe((await page.getByRole("navigation", { name: "Investments pages" }).boundingBox())!.height);
  expect(await above()).toBeLessThanOrEqual(44);
  await side.getByRole("button", { name: "Tax", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Investments pages" })).toHaveCount(0);
  expect(await above()).toBe(0);
  await side.getByRole("button", { name: /^Investments/ }).click();
  await expect(page.locator("main").getByRole("tab").first()).toBeVisible();

  // The scope and search come before the screens for the keyboard too, and the rest after them.
  const order = await side.locator("button").evaluateAll((all) => all.map((b) => b.getAttribute("aria-label") ?? b.textContent ?? ""));
  const at = (text: string) => order.findIndex((name) => name.includes(text));
  expect(at("PAN scope")).toBeLessThan(at("Search"));
  expect(at("Search")).toBeLessThan(at("To do"));
  expect(at("Settings")).toBeLessThan(at("Privacy"));

  await side.getByRole("button", { name: "Privacy" }).click();
  await expect(page.locator("main")).toContainText("•••••");
  await expect(side.getByRole("button", { name: "Masked" })).toHaveAttribute("aria-pressed", "true");
});

test("the sidebar stays usable while a panel is open over the page", async ({ page }) => {
  await open(page, 1280, 720);
  await openAddForm(page);
  const panel = page.locator("aside.cv-panel-slide");
  await expect(panel).toBeVisible();
  // Right under the strip of pages, which stays in reach.
  expect((await panel.boundingBox())!.y).toBe((await page.getByRole("banner").boundingBox())!.height);
  await rail(page).getByRole("button", { name: "Privacy" }).click();
  await expect(panel).toBeVisible();
  await expect(rail(page).getByRole("button", { name: "Masked" })).toBeVisible();
});

test("syncing says it is running, then that it failed and where to look", async ({ page }) => {
  await open(page, 1280, 720);
  const side = rail(page);
  let finish = () => {};
  const held = new Promise<void>((resolve) => (finish = resolve));
  await page.route("**/api/jobs/sync-all/run", async (route) => {
    await held;
    await route.fulfill({ status: 500, json: { detail: "A made-up feed error" } });
  });
  await side.getByRole("button", { name: "Sync feeds" }).click();
  await expect(side.getByText("Syncing prices and rates…")).toBeVisible();
  finish();
  await side.getByRole("button", { name: "Some feeds failed: see which" }).click();
  await expect(page).toHaveURL(/#settings\?tab=system/);
});

test("a narrow sidebar names every icon and picks a person from a list", async ({ page }) => {
  await open(page, 1000, 720);
  const side = rail(page);
  const unnamed = await side.locator("button").evaluateAll((all) => all.filter((b) => !b.title).map((b) => b.outerHTML));
  expect(unnamed).toEqual([]);
  await side.getByRole("button", { name: "PAN scope: Family (All PANs)" }).click();
  await page.getByRole("menuitem").nth(1).click();
  await expect(side.getByRole("button", { name: /^PAN scope: .*••••/ })).toBeVisible();
  await side.getByRole("button", { name: /^Currency:/ }).click();
  await expect(page.getByRole("dialog", { name: "Show amounts in" })).toBeInViewport({ ratio: 1 });
  await expect(side.getByRole("button", { name: "Sync feeds" })).toBeInViewport({ ratio: 1 });
});

test("every screen in the menu shows without scrolling from a height of 800 px, in every theme", async ({ page }) => {
  await open(page, 1280, 800);
  const menu = page.getByRole("navigation", { name: "Primary" });
  const hidden: string[] = [];
  for (const look of ["passbook", "graphite", "quartz", "glaze", "lime", "sodium", "contrast"]) {
    await page.evaluate((l) => localStorage.setItem("chavanni_look", l), look);
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-look", look);
    await expect(menu).toBeVisible();
    // A theme's own buttons load after the page, and in some themes they are taller.
    await page.waitForLoadState("networkidle");
    for (const [width, height] of [[1280, 800], [1280, 840], [1280, 860], [1280, 900], [1500, 1000], [1500, 1001], [1000, 800], [1000, 1001]]) {
      await page.setViewportSize({ width, height });
      await stylesSettled(page);
      const over = await menu.evaluate((el) => el.scrollHeight - el.clientHeight);
      if (over > 0) hidden.push(`${look} at ${width} x ${height}: ${over}px`);
    }
  }
  expect(hidden).toEqual([]);
});

test("the menu names the pages under each entry, and opens them", async ({ page }) => {
  await open(page, 1440, 900);
  const menu = page.getByRole("navigation", { name: "Primary" });
  for (const name of ["Look-through", "Credit cards", "Missing files"]) {
    await menu.getByRole("button", { name, exact: true }).click();
    await expect(menu.getByRole("button", { name, exact: true })).toHaveAttribute("aria-current", "true");
  }
  // A short window keeps those of the open entry.
  await page.setViewportSize({ width: 1440, height: 800 });
  await expect(menu.getByRole("button", { name: "Inbox" })).toBeVisible();
  await expect(menu.getByRole("button", { name: "Credit cards" })).toBeHidden();
});

test("in a short window the screens scroll and the other controls stay reachable", async ({ page }) => {
  await open(page, 1280, 440);
  await expect(rail(page).getByRole("button", { name: "Sign out" })).toBeInViewport({ ratio: 1 });
  const settings = page.getByRole("navigation", { name: "Primary" }).getByRole("button", { name: "Settings" });
  await settings.scrollIntoViewIfNeeded();
  await settings.click();
  await expect(settings).toHaveAttribute("aria-current", "page");
});

test("a phone keeps person, search and privacy at the top and the rest under More", async ({ page, context }) => {
  // Its own sign-in, because it signs out.
  await signInWithCreateSession(server, context, { fresh: true });
  await open(page, 360, 700);
  const top = page.getByRole("banner");
  await expect(top.getByRole("combobox", { name: "PAN scope" })).toBeVisible();
  await expect(top.getByRole("button", { name: /^Search/ })).toBeVisible();
  await expect(top.getByRole("button", { name: "Privacy" })).toBeVisible();

  await openThemePicker(page);
  await choiceIn(page.getByRole("dialog", { name: "Theme" }), "Dark").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await closeThemePicker(page);

  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("button", { name: "More", exact: true }).click();
  const extra = page.getByRole("group", { name: "Display and account" });
  await expect(choices(extra, "Show amounts in")).toBeInViewport({ ratio: 1 });
  await expect(extra.getByRole("button", { name: "Sync feeds" })).toBeVisible();
  await extra.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});

test("the controls fit and pass the accessibility checks in every theme", async ({ page }) => {
  test.setTimeout(240_000);
  const failures: string[] = [];
  await open(page, 1280, 720);
  for (const look of ["passbook", "graphite", "quartz", "glaze", "lime", "sodium", "contrast"]) {
    for (const mode of ["light", "dark"]) {
      await page.evaluate(([l, m]) => {
        localStorage.setItem("chavanni_look", l);
        localStorage.setItem("chavanni_theme", m);
      }, [look, mode]);
      await page.reload();
      await expect(page.locator("html")).toHaveAttribute("data-look", look);
      await expect(page.locator("main")).toBeVisible();
      for (const width of [1280, 800, 360]) {
        const label = `${look} ${mode} at ${width}`;
        await page.setViewportSize({ width, height: 720 });
        const more = page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("button", { name: "More", exact: true });
        if (width < 768) await more.click();
        // Words cut off by their button, which a sideways scroll check doesn't see.
        const cut = await page.locator("aside button:visible, header button:visible, [role=group] button:visible").evaluateAll((all) =>
          all
            .filter((b) => b.closest("aside, header, [aria-label='Display and account']") && b.getAttribute("aria-label") !== "PAN scope")
            .filter((b) => b.scrollWidth > b.clientWidth + 1)
            .map((b) => b.textContent)
        );
        if (cut.length) failures.push(`${label}: cut off ${cut.join(", ")}`);
        await addOverflowFailures(page, label, failures);
        await addAxeFailures(page, label, failures);
        if (width < 768) await page.keyboard.press("Escape");
      }
    }
  }
  expect(failures).toEqual([]);
});
