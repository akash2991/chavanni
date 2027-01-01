import { useLayoutEffect, useRef } from "react";

/** A strip of parts stays in reach under the top bar while its page scrolls. */
export const STAYS_IN_REACH = "sticky top-(--cv-top-bar) z-(--z-lifted) bg-surface";

/**
 * For a strip that stays in reach: once a part is chosen on a page scrolled past the strip, the new
 * part shows from its start. Nothing above the strip moves. Put `bar` on the strip, whose next
 * element is the part, and call `chosen` as the part changes.
 */
export function usePartStart<E extends HTMLElement>(value: string) {
  const bar = useRef<E>(null);
  const toStart = useRef(false);
  useLayoutEffect(() => {
    if (!toStart.current) return;
    toStart.current = false;
    const strip = bar.current;
    // A strip inside a box that is left out of the layout has its part after that box.
    const part = strip?.nextElementSibling ?? strip?.parentElement?.nextElementSibling;
    if (!strip || !part) return;
    const gap = parseFloat(getComputedStyle(part).marginTop) || 0;
    const hidden = part.getBoundingClientRect().top - gap - strip.getBoundingClientRect().bottom;
    if (hidden < 0) window.scrollBy(0, hidden);
  }, [value]);
  return { bar, chosen: () => void (toStart.current = true) };
}
