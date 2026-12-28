import { useSyncExternalStore } from "react";

/**
 * Which version of a page to show. A page listed here has our own screen beside upstream's, and
 * ours is the default. The choice is kept per page in this browser.
 *
 * To add one: list its route and name here, wrap both screens with versioned() in App.tsx, say in
 * upstream.json which upstream files ours replaces, and add its route to NEW_SCREENS in e2e/fixtures.ts.
 */
const PAGES = { overview: "Summary", holdings: "Holdings", reconcile: "Reconcile units" } as const;
export type VersionedPage = keyof typeof PAGES;
type ScreenVersion = "new" | "original";

const listeners = new Set<() => void>();
const storageKey = (page: VersionedPage) => `chavanni_screen_${page}`;
/** Holds the choice when the browser doesn't let us save it. */
const unsaved: Partial<Record<VersionedPage, ScreenVersion>> = {};

export function screenVersion(page: VersionedPage): ScreenVersion {
  if (unsaved[page]) return unsaved[page];
  try {
    return localStorage.getItem(storageKey(page)) === "original" ? "original" : "new";
  } catch {
    return "new";
  }
}

function setScreenVersion(page: VersionedPage, version: ScreenVersion) {
  try {
    localStorage.setItem(storageKey(page), version);
    delete unsaved[page];
  } catch {
    unsaved[page] = version;
  }
  listeners.forEach((tell) => tell());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function useScreenVersion(page: VersionedPage) {
  const version = useSyncExternalStore(subscribe, () => screenVersion(page));
  const other: ScreenVersion = version === "new" ? "original" : "new";
  return { version, switchLabel: `Show ${other} screen`, switchScreen: () => setScreenVersion(page, other) };
}

/** One quick-jump entry per page that has two versions. */
export function screenSwitchItems(onNavigate: (path: string) => void) {
  return (Object.keys(PAGES) as VersionedPage[]).map((page) => {
    const other = screenVersion(page) === "new" ? "original" : "new";
    return {
      id: `screen-${page}`,
      section: "Actions",
      label: `Show ${other} screen: ${PAGES[page]}`,
      sub: other === "new" ? "Our own version of this page" : "The page as Chavanni ships it",
      onSelect: () => {
        setScreenVersion(page, other);
        onNavigate(`/${page}`);
      },
    };
  });
}
