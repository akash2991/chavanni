import type { Locator, Page } from "@playwright/test";

/** The menu entry each page is under, when it isn't an entry itself. Its own name is then a tab of the strip. */
const UNDER: Record<string, string> = {
  Holdings: "Investments", "Look-through": "Investments", Quality: "Investments",
  Payments: "Bank", Recurring: "Bank", Reconcile: "Bank",
  "Credit cards": "Loans",
  "Import & export": "Files", "Missing files": "Files", Inbox: "Files",
};
const ENTRIES = ["To do", "Summary", "Investments", "Bank", "Loans", "Insurance", "Tax", "Answers", "Files", "Settings"];
/** The phone's bottom bar names Investments shortly. */
const ON_PHONE: Record<string, string> = { Investments: "Invest" };

const starts = (name: string) => new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);

function place(name: string | RegExp): { entry: string; tab: string | null } {
  const known = [...Object.keys(UNDER), ...ENTRIES].find((label) => (typeof name === "string" ? label === name : name.test(label)));
  if (!known) throw new Error(`No page called ${name}`);
  // "Bank" is the entry; its first tab is Payments.
  return known in UNDER ? { entry: UNDER[known], tab: known } : { entry: known, tab: null };
}

/** The entry of the sidebar that the page called `name` is under. */
export function menuEntry(page: Page, name: string | RegExp): Locator {
  // A wide sidebar lists each entry's pages after it, and Loans has a page of the same name.
  return page.getByRole("navigation", { name: "Primary" }).getByRole("button", { name: starts(place(name).entry) }).first();
}

/** The tab of the strip at the top for a page that shares its menu entry. */
export function pageTab(page: Page, name: string | RegExp): Locator {
  const { entry, tab } = place(name);
  return page.getByRole("navigation", { name: `${entry} pages` }).getByRole("button", { name: starts(tab ?? entry) });
}

/**
 * Open a page by the name it had in the menu: its entry, then its tab in the strip when it has one. With
 * `keys`, by focus and Enter. On a phone, through the bottom bar or More.
 */
export async function openPage(page: Page, name: string | RegExp, how: "click" | "keys" = "click"): Promise<void> {
  const { entry, tab } = place(name);
  const press = async (target: Locator) => {
    if (how === "click") return target.click();
    await target.focus();
    await page.keyboard.press("Enter");
  };
  // By the window's width, as the menu may not be drawn yet.
  if ((page.viewportSize()?.width ?? 1280) >= 768) await press(menuEntry(page, name));
  else {
    const bar = page.getByRole("navigation", { name: "Mobile navigation" });
    await bar.getByRole("button", { name: "More", exact: true }).waitFor();
    const first = bar.getByRole("button", { name: starts(ON_PHONE[entry] ?? entry) });
    if (await first.count()) await press(first);
    else {
      await bar.getByRole("button", { name: "More", exact: true }).click();
      await press(page.getByRole("menu", { name: "More screens" }).getByRole("menuitem", { name: starts(entry) }));
    }
  }
  if (tab) await press(pageTab(page, name));
}
