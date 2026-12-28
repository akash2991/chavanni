import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";

export interface OverflowResult {
  scrollWidth: number;
  innerWidth: number;
  offenders: string[];
}

/** Elements sticking out of the viewport that are not clipped inside their own scroll box. */
export async function measureSidewaysOverflow(page: Page): Promise<OverflowResult> {
  return await page.evaluate(() => {
    const vw = window.innerWidth;
    const offenders: string[] = [];
    for (const el of Array.from(document.querySelectorAll("body *"))) {
      if (
        el.closest(".sr-only") ||
        el.classList.contains("sr-only") ||
        el.tagName === "SCRIPT" ||
        el.tagName === "STYLE" ||
        el.tagName === "LINK"
      ) {
        continue;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      if (rect.right <= vw + 1 && rect.left >= -1) continue;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      let insideScrollBox = false;
      let p = el.parentElement;
      while (p && p !== document.body) {
        const ps = getComputedStyle(p);
        const clipsX = ps.overflowX !== "visible";
        const clipsY = ps.overflowY !== "visible";
        if (clipsX || clipsY) {
          const pr = p.getBoundingClientRect();
          if (pr.right <= vw + 1 && pr.left >= -1) {
            insideScrollBox = true;
            break;
          }
        }
        p = p.parentElement;
      }
      if (insideScrollBox) continue;
      const cls = typeof (el as HTMLElement).className === "string" ? (el as HTMLElement).className : "";
      offenders.push(
        `${el.tagName.toLowerCase()} ${cls.slice(0, 100)} left=${Math.round(rect.left)} right=${Math.round(rect.right)} text=${(el.textContent || "").trim().slice(0, 70)}`
      );
    }
    return {
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: vw,
      offenders: offenders.slice(0, 12),
    };
  });
}

export async function addOverflowFailures(
  page: Page,
  label: string,
  failures: string[]
): Promise<void> {
  const result = await measureSidewaysOverflow(page);
  if (result.scrollWidth > result.innerWidth + 1) {
    failures.push(
      `${label}: page scrolls sideways (scrollWidth ${result.scrollWidth} > innerWidth ${result.innerWidth})`
    );
  }
  for (const offender of result.offenders) {
    failures.push(`${label}: element sticks out: ${offender}`);
  }
}

/** Waits until colours stop changing, for example after a switch to dark: axe would measure one mid-fade. */
async function coloursSettled(page: Page): Promise<void> {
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

const PAGE_STRUCTURE = ["heading-order", "landmark-one-main"];

export async function addAxeFailures(
  page: Page,
  label: string,
  failures: string[]
): Promise<void> {
  await coloursSettled(page);
  const results = await new AxeBuilder({ page })
    // Base UI's invisible focus guards: they take focus only to pass it to the next control.
    .exclude("[data-base-ui-focus-guard]")
    .options({
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
      },
      // Not WCAG failures, but how people who can't see the page find their way around it.
      rules: Object.fromEntries(PAGE_STRUCTURE.map((id) => [id, { enabled: true }])),
    })
    .analyze();
  const serious = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical" || PAGE_STRUCTURE.includes(v.id)
  );
  for (const violation of serious) {
    const targets = violation.nodes
      .slice(0, 3)
      .map((n) => n.target.join(" "))
      .join("; ");
    failures.push(
      `${label}: axe ${violation.impact} ${violation.id} (${violation.nodes.length} node${
        violation.nodes.length === 1 ? "" : "s"
      }): ${targets}`
    );
  }
}

/** Some of our dropdowns are the browser's own select, whose options are in the page already. */
async function isNativeSelect(dropdown: Locator): Promise<boolean> {
  return dropdown.evaluate((el) => el instanceof HTMLSelectElement);
}

/** The words of every option in one of our dropdowns. A popup one is opened, read and closed. */
export async function optionNames(dropdown: Locator): Promise<string[]> {
  if (await isNativeSelect(dropdown)) {
    return (await dropdown.locator("option").allTextContents()).map((name) => name.trim());
  }
  const options = dropdown.page().getByRole("listbox").getByRole("option");
  await dropdown.click();
  await options.first().waitFor();
  const names = (await options.allTextContents()).map((name) => name.trim());
  await dropdown.page().keyboard.press("Escape");
  await options.first().waitFor({ state: "hidden" });
  return names;
}

/** Picks an option in one of our dropdowns by its words or its position, as a person does. */
export async function choose(dropdown: Locator, option: string | RegExp | number): Promise<void> {
  if (await isNativeSelect(dropdown)) {
    const index =
      typeof option === "number"
        ? option
        : (await optionNames(dropdown)).findIndex((name) =>
            typeof option === "string" ? name.includes(option) : option.test(name)
          );
    if (index < 0) throw new Error(`The dropdown has no option ${String(option)}.`);
    await dropdown.selectOption({ index });
    return;
  }
  const options = dropdown.page().getByRole("listbox").getByRole("option");
  await dropdown.click();
  await (typeof option === "number"
    ? options.nth(option)
    : options.filter({ hasText: option }).first()
  ).click();
  await options.first().waitFor({ state: "hidden" });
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
export async function openFiles(page: Page, tab: "import" | "bank" | "add" | "export"): Promise<void> {
  await page.evaluate((name) => {
    window.location.hash = `#files?tab=${name}`;
  }, tab);
  await expect(page.getByRole("heading", { name: "Import & export", level: 1 })).toBeVisible();
}

export async function openAddForm(page: Page): Promise<void> {
  await openFiles(page, "add");
  await page.getByRole("button", { name: "Add transaction / asset" }).click();
}

/** Goes to Holdings without loading the app again, for a form that was opened from another page. */
export async function openHoldings(page: Page): Promise<void> {
  await page.evaluate(() => (window.location.hash = "#holdings"));
  await expect(page.getByRole("tab", { name: /Positions \(/ })).toBeVisible();
}
