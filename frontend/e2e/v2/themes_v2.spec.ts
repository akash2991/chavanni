// Our screens keep their layout in the themes that bring their own stylesheet.

import path from "node:path";
import { disposeServer, expect, REPO_ROOT, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import type { Page } from "@playwright/test";
import { addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer();
  server.runPython([path.join(REPO_ROOT, "frontend/e2e/v2/seed_loans.py")]);
});
test.afterAll(async () => disposeServer(server));

/** The address, a heading, and what to open there. */
const SCREENS: Array<[string, RegExp, string?]> = [
  ["/#overview", /^What you own/],
  ["/#holdings?view=list", /^Mutual funds/],
  ["/bank", /^Where the money went/],
  ["/recurring", /./],
  ["/insurance", /./],
  ["/cards", /./],
  ["/loans", /^Loans/],
  ["/loans", /^Loans/, "Add a loan"],
  ["/#holdings?view=list", /^Mutual funds/, "Sample Flat"],
  // Once its returns were opened, Tax opens on them, under their own title.
  ["/#tax", /^Tax (& Schedule|returns)/, "Tax returns"],
];

const LOOKS = [
  ["passbook", "light"], ["sodium", "light"], ["sodium", "dark"], ["lime", "light"], ["glaze", "light"], ["quartz", "light"],
];

/** How many columns each grid has, and which lines and texts a rule for this width takes away or shows. */
const layout = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>("main *")]
      // Only the words that change the layout: a theme's own parts bring other classes along.
      .map((el) => {
        const words = (el.getAttribute("class") ?? "").split(/\s+/);
        return { el, rules: words.filter((w) => /^((?!\[)\S+:)?(grid-cols-\S+|hidden)$|^(?!\[)\S+:(block|flex)$|^first:border-t-0$/.test(w)) };
      })
      .filter(({ rules }) => rules.some((w) => w.includes(":")))
      .map(({ el, rules }) => {
        const style = getComputedStyle(el);
        const columns = style.display === "grid" ? style.gridTemplateColumns.split(" ").length : 0;
        const line = el.matches(".first\\:border-t-0:first-child") ? style.borderTopWidth : "";
        return `${style.display === "none" ? "hidden" : "shown"} ${columns} ${line} ${rules.join(" ")}`;
      })
      .sort()
  );

for (const width of [390, 1280, 1920]) {
  test(`every theme has the same columns at ${width} px, and nothing runs off the page`, async ({ page, context }) => {
    test.setTimeout(300_000);
    await signInWithCreateSession(server, context);
    await page.setViewportSize({ width, height: 900 });
    const failures: string[] = [];
    for (const [place, heading, opens] of SCREENS) {
      let usual: string[] = [];
      for (const [theme, mode] of LOOKS) {
        await page.goto(`${server.url}/#settings`);
        await page.evaluate(([look, light]) => {
          localStorage.setItem("chavanni_look", look);
          localStorage.setItem("chavanni_theme", light);
        }, [theme, mode]);
        await page.goto(`${server.url}${place}`);
        await page.reload();
        await expect(page.locator("html")).toHaveAttribute("data-look", theme);
        await expect(page.locator("main").getByRole("heading", { name: heading }).first()).toBeVisible();
        if (opens) await page.getByRole("button", { name: opens }).or(page.getByRole("tab", { name: opens })).first().click();
        await expect(page.getByText(/^(Loading|Adding up|Checking).*…$/)).toHaveCount(0);
        await page.waitForLoadState("networkidle");
        if (process.env.THEME_SHOTS) {
          const file = `${`${place} ${opens ?? ""}`.replace(/\W/g, "")}-${theme}-${mode}-${width}.png`;
          await page.screenshot({ path: path.join(process.env.THEME_SHOTS, file), fullPage: true });
        }
        const now = await layout(page);
        if (theme === "passbook") usual = now;
        else for (const row of now.filter((r) => !usual.includes(r))) failures.push(`${place} in ${theme} ${mode}: ${row}`);
        if (place === "/#holdings?view=list" && width === 1280) {
          const cut = await page.locator(".v2-holdings-table").evaluateAll((tables) =>
            tables.map((t) => t.parentElement!.scrollWidth - t.parentElement!.clientWidth).filter((by) => by > 0)
          );
          if (cut.length > 0) failures.push(`${place} in ${theme} ${mode}: tables wider than their card by ${cut.join(", ")} px`);
        }
        await addOverflowFailures(page, `${place} in ${theme} ${mode} at ${width}`, failures);
      }
    }
    expect([...new Set(failures)]).toEqual([]);
  });
}
