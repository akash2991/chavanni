import { expect, type Locator, type Page } from "@playwright/test";
import { addAxeFailures as upstreamAxeFailures } from "../uiChecks";

export * from "../uiChecks";

/**
 * Waits until styles stop changing: axe would measure a colour mid-fade, and a size read at once is
 * still the old one, as reduced motion gives every change a transition of a hundredth of a millisecond.
 */
export async function stylesSettled(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const frame = () => new Promise((done) => requestAnimationFrame(done));
    // A fade starts in the frame after the change.
    await frame();
    await frame();
    // Not every animation ends: some are paused or follow scrolling.
    const until = performance.now() + 1000;
    const fading = () => document.getAnimations().some((a) => a instanceof CSSTransition && a.playState === "running");
    while (fading() && performance.now() < until) await frame();
  });
}

export async function addAxeFailures(...args: Parameters<typeof upstreamAxeFailures>): Promise<void> {
  await stylesSettled(args[0]);
  await upstreamAxeFailures(...args);
}

/** One of a few choices side by side: a button in the default theme, a radio button in the themes with their own parts. */
export function choiceIn(scope: Page | Locator, name: string | RegExp): Locator {
  const options = { name, exact: typeof name === "string" };
  return scope.getByRole("button", options).or(scope.getByRole("radio", options));
}

export async function expectChosen(choice: Locator): Promise<void> {
  await expect
    .poll(async () => (await choice.getAttribute("aria-pressed")) ?? (await choice.getAttribute("aria-checked")))
    .toBe("true");
}

/** The group of choices with this name. */
export function choices(scope: Page | Locator, name: string): Locator {
  return scope.getByRole("group", { name, exact: true }).or(scope.getByRole("radiogroup", { name, exact: true }));
}

/** Opens a part of a long page from the strip under its figures, by the start of its name. */
export async function openPart(page: Page, name: string): Promise<void> {
  const part = page.getByTestId("section-strip").locator("button, [role=tab]").filter({ hasText: new RegExp(`^${name}`) }).first();
  await part.click();
  await expect.poll(async () => (await part.getAttribute("aria-current")) ?? (await part.getAttribute("aria-selected"))).toBe("true");
}

/** The theme picker: in the sidebar, or in the More menu on a phone. */
export async function openThemePicker(page: Page): Promise<void> {
  if ((page.viewportSize()?.width ?? 1280) < 768) {
    await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("button", { name: "More", exact: true }).click();
  }
  await page.getByRole("button", { name: /^Theme:/ }).click();
}

export async function closeThemePicker(page: Page): Promise<void> {
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Theme" })).toHaveCount(0);
  if ((page.viewportSize()?.width ?? 1280) < 768) {
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu", { name: "More screens" })).toHaveCount(0);
  }
}

/** Opens a tab of Import & export from any page, as a link to it does. */
export async function openFiles(page: Page, tab: "import" | "bank" | "add" | "export" | "files"): Promise<void> {
  // The app follows the address only once it has started.
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.evaluate((name) => {
    window.location.hash = `#files?tab=${name}`;
  }, tab);
  await expect(page.getByRole("heading", { name: "Import & export", level: 1 })).toBeVisible();
}

export async function openAddForm(page: Page): Promise<void> {
  await openFiles(page, "add");
  await page.getByRole("button", { name: "Add transaction / asset" }).click();
}

/** Quality's lists of what the levels of confidence don't cover. They are closed at first. */
export async function openOtherChecks(page: Page): Promise<void> {
  const button = page.getByRole("button", { name: /^Other checks/ });
  await expect(button).toBeVisible();
  if ((await button.getAttribute("aria-expanded")) === "false") await button.click();
}

/** The tab of Holdings that lists the holdings: "Positions", or "All holdings" once a long list is a part of its own. */
export const positionsTab = (page: Page): Locator => page.getByRole("tab", { name: /^(Positions|All holdings) \(/ });

/** Waits for Holdings and shows its holdings: a long list is the part after the figures of each type. */
export async function showHoldings(page: Page): Promise<void> {
  const tab = positionsTab(page);
  await expect(tab).toBeVisible();
  if ((await tab.getAttribute("aria-selected")) !== "true") await tab.click();
  await expect(tab).toHaveAttribute("aria-selected", "true");
}

/** Goes to Holdings without loading the app again, for a form that was opened from another page. */
export async function openHoldings(page: Page): Promise<void> {
  await page.evaluate(() => (window.location.hash = "#holdings"));
  await showHoldings(page);
}

/** On a phone a holding is one short row, and its Details button shows once the row is open. */
export async function openRow(page: Page, name: string): Promise<void> {
  const phone = page.getByRole("article", { name });
  const row = phone.or(page.getByRole("row", { name: new RegExp(name) })).first();
  // A long list of every type's holdings is the part after the figures of each type.
  const list = page.getByRole("tab", { name: /^All holdings \(/ });
  await expect(row.or(list).first()).toBeVisible();
  if ((await list.count()) && (await list.getAttribute("aria-selected")) !== "true") await list.click();
  await expect(row).toBeVisible();
  if (await phone.isVisible()) await phone.getByRole("button", { expanded: false }).first().click();
}

/** The button that opens a holding's row on a wide screen. */
export const rowOpener = (row: Locator): Locator => row.first().getByRole("button", { name: /: dates and / });

/**
 * A holding's units and cost on a wide screen, and each must be exactly this. An open row shows every
 * decimal. Leaves the row open or closed, as it was.
 */
export async function expectFigures(row: Locator, figures: { units: number; invested?: string }): Promise<void> {
  // Once open, the line under it can answer to the same name.
  const main = row.first();
  const opener = rowOpener(row);
  const under = (heading: string) =>
    main.locator(`xpath=td[count(ancestor::table/thead/tr/th[normalize-space()="${heading}"]/preceding-sibling::th) + 1]`);
  const wasOpen = (await opener.getAttribute("aria-expanded")) === "true";
  if (!wasOpen) await opener.click();
  await expect(opener).toHaveAttribute("aria-expanded", "true");
  const units = figures.units.toLocaleString("en-IN", { minimumFractionDigits: 4 });
  await expect(under("Units")).toHaveText(units);
  if (figures.invested) await expect(under("Invested")).toHaveText(figures.invested);
  if (wasOpen) return;
  await opener.click();
  await expect(opener).toHaveAttribute("aria-expanded", "false");
}

/** Opens a holding's panel. */
export async function openDetails(page: Page, name: string): Promise<void> {
  await openRow(page, name);
  await page.getByRole("button", { name: `View details for ${name}` }).first().click();
}

/** What a screen reader says there. Summary shows short amounts, which are only to look at. */
export const exactText = (place: Locator): Promise<string> =>
  place.evaluate((el) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const said: string[] = [];
    while (walker.nextNode()) if (!walker.currentNode.parentElement?.closest("[aria-hidden=true]")) said.push(walker.currentNode.textContent ?? "");
    return said.join(" ");
  });
