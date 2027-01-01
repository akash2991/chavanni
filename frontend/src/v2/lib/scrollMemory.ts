/**
 * Back and Forward return to where the page was scrolled. The browser tries at once, before a page
 * that loads its own figures is tall enough, and so lands at the top; this waits for the page to
 * grow, and gives up as soon as the reader scrolls. Browsers that can't tell Back from a link
 * (no Navigation API) keep their own behaviour.
 */
const places = new Map<string, number>();
const WAIT_MS = 5000;

const address = () => window.location.pathname + window.location.search + window.location.hash;

interface Navigation {
  addEventListener: (name: "navigate", heard: (event: { navigationType: string }) => void) => void;
}

export function rememberScroll() {
  const navigation = typeof window === "undefined" ? undefined : (window as { navigation?: Navigation }).navigation;
  if (!navigation || !("ResizeObserver" in window)) return;
  let stop = () => {};
  let returning = false;
  window.addEventListener("scroll", () => places.set(address(), window.scrollY), { passive: true });
  navigation.addEventListener("navigate", (event) => {
    returning = event.navigationType === "traverse";
  });
  window.addEventListener("popstate", () => {
    stop();
    const wanted = returning ? (places.get(address()) ?? 0) : 0;
    returning = false;
    if (wanted <= 0) return;
    // The page before is still drawn now, and the one returned to grows as its figures arrive.
    const go = () => {
      if (document.documentElement.scrollHeight - window.innerHeight >= wanted) window.scrollTo(0, wanted);
    };
    const grown = new ResizeObserver(go);
    grown.observe(document.body);
    const timer = window.setTimeout(() => stop(), WAIT_MS);
    const byHand = () => stop();
    const hands = ["wheel", "touchstart", "keydown", "mousedown"] as const;
    hands.forEach((name) => window.addEventListener(name, byHand, { passive: true, once: true }));
    stop = () => {
      grown.disconnect();
      window.clearTimeout(timer);
      hands.forEach((name) => window.removeEventListener(name, byHand));
      stop = () => {};
    };
  });
}
