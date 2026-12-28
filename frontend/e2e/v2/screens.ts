import type { BrowserContext } from "@playwright/test";

/** Where src/v2/choice.ts keeps which screens to show. */
const KEY = "chavanni_screens";

/**
 * Upstream's specs run on upstream's own app. CHAVANNI_E2E_SCREENS=ours runs them on ours, to see
 * whether a new one also holds there.
 */
export async function openOriginalScreens(context: BrowserContext): Promise<void> {
  if (process.env.CHAVANNI_E2E_SCREENS === "ours") return;
  await context.addInitScript((key) => {
    try {
      if (localStorage.getItem(key) === null) localStorage.setItem(key, "original");
    } catch {
      // A page without storage, such as about:blank.
    }
  }, KEY);
}

/** Starts each tab on our app; a choice made in the tab then stays. CHAVANNI_E2E_LOOK="sodium dark" starts in that theme. */
export async function openOurScreens(context: BrowserContext): Promise<void> {
  const [look, mode] = (process.env.CHAVANNI_E2E_LOOK ?? "").split(" ");
  await context.addInitScript(([key, look, mode]) => {
    try {
      if (sessionStorage.getItem(key) !== null) return;
      sessionStorage.setItem(key, "chosen");
      localStorage.setItem(key, "ours");
      if (look) localStorage.setItem("chavanni_look", look);
      if (mode) localStorage.setItem("chavanni_theme", mode);
    } catch {
      // A page without storage, such as about:blank.
    }
  }, [KEY, look, mode]);
}
