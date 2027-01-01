import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { rememberScroll } from "./scrollMemory";

describe("where a page was scrolled", () => {
  let heard: Array<(event: { navigationType: string }) => void>;
  let grown: Array<() => void>;
  let height = 900;

  beforeEach(() => {
    heard = [];
    grown = [];
    height = 900;
    vi.useFakeTimers();
    (window as unknown as { navigation: unknown }).navigation = {
      addEventListener: (_: string, f: (event: { navigationType: string }) => void) => heard.push(f),
    };
    vi.stubGlobal("ResizeObserver", class {
      constructor(f: () => void) {
        grown.push(f);
      }
      observe() {}
      disconnect() {}
    });
    Object.defineProperty(document.documentElement, "scrollHeight", { configurable: true, get: () => height });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: 800 });
    window.scrollTo = vi.fn();
    rememberScroll();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  const scrolledTo = (y: number) => {
    Object.defineProperty(window, "scrollY", { configurable: true, value: y });
    window.dispatchEvent(new Event("scroll"));
  };
  const arrive = (hash: string, how: string) => {
    window.history.replaceState(null, "", hash);
    heard.forEach((f) => f({ navigationType: how }));
    window.dispatchEvent(new PopStateEvent("popstate"));
  };

  it("returns there on Back once the page is tall enough, and not on a link", () => {
    window.history.replaceState(null, "", "#bank");
    scrolledTo(1500);
    arrive("#loans", "push");
    scrolledTo(0);
    grown.forEach((f) => f());
    expect(window.scrollTo).not.toHaveBeenCalled();

    arrive("#bank", "traverse");
    // The page has yet to load its figures.
    grown.forEach((f) => f());
    expect(window.scrollTo).not.toHaveBeenCalled();
    height = 4000;
    grown.forEach((f) => f());
    expect(window.scrollTo).toHaveBeenLastCalledWith(0, 1500);
  });
});
