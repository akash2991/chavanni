import { useLayoutEffect, useRef } from "react";
import { Tabs } from "../../components/ui";
import type { TabItem } from "../../components/ui/Tabs";

interface Props<V extends string> {
  /** Names the strip for screen readers, such as "Parts of Loans". */
  label: string;
  value: V;
  onChange: (next: V) => void;
  items: ReadonlyArray<TabItem<V>>;
}

/**
 * The parts of a long page, one shown at a time, under the figures that stay. It stays in reach
 * while the page scrolls. Nothing above it moves when the part changes; a page scrolled past its
 * start shows the new part from the top.
 */
export function SectionStrip<V extends string>({ label, value, onChange, items }: Props<V>) {
  const strip = useRef<HTMLDivElement>(null);
  const toStart = useRef(false);
  useLayoutEffect(() => {
    if (!toStart.current) return;
    toStart.current = false;
    const bar = strip.current;
    const part = bar?.nextElementSibling;
    if (!bar || !part) return;
    const gap = parseFloat(getComputedStyle(part).marginTop) || 0;
    const hidden = part.getBoundingClientRect().top - gap - bar.getBoundingClientRect().bottom;
    if (hidden < 0) window.scrollBy(0, hidden);
  }, [value]);
  if (items.length < 2) return null;
  return (
    <div ref={strip} data-testid="section-strip" className="cv-section-strip sticky top-(--cv-top-bar) z-(--z-lifted) -mx-1 bg-surface px-1 pt-1">
      <Tabs
        label={label}
        value={value}
        onValueChange={(next) => {
          toStart.current = true;
          onChange(next);
        }}
        items={items}
      />
    </div>
  );
}
