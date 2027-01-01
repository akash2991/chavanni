import React, { useEffect, useRef } from "react";
import { cx } from "../../components/ui/cx";
import { STAYS_IN_REACH, usePartStart } from "../lib/partStart";

export interface StripItem<V extends string> {
  value: V;
  label: string;
  /** Shown after the name when above zero, such as what waits on that page. */
  count?: number;
  /** `warning` for a count that needs someone to act. */
  tone?: "warning" | "info";
  /** What the count means, for a screen reader and on hover: "3 to review". */
  countLabel?: string;
}

export interface SectionStripProps<V extends string> {
  /** Names the set for screen readers: "Bank pages". */
  label: string;
  items: ReadonlyArray<StripItem<V>>;
  current: V;
  onChoose: (value: V) => void;
  /** `page` for the pages of one menu entry, `inner` for the parts of one page, which is smaller. */
  level?: "page" | "inner";
  className?: string;
}

/**
 * The pages under one menu entry, or the parts of one page, as a strip of names with a line under the
 * current one. The parts of a page stay in reach while it scrolls, show a new part from its start, and
 * are left out when there is only one. It draws itself with the shared colours only, so it is the same in every theme. Left and
 * Right move along it, Home and End go to its ends.
 */
export function SectionStrip<V extends string>({
  label, items, current, onChoose, level = "page", className,
}: SectionStripProps<V>) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const at = list.current?.querySelector<HTMLElement>("[aria-current]");
    const box = list.current;
    if (!at || !box || box.scrollWidth <= box.clientWidth) return;
    // Only sideways: the page itself must not move.
    if (at.offsetLeft < box.scrollLeft) box.scrollLeft = at.offsetLeft;
    else if (at.offsetLeft + at.offsetWidth > box.scrollLeft + box.clientWidth) {
      box.scrollLeft = at.offsetLeft + at.offsetWidth - box.clientWidth;
    }
  }, [current]);
  const onKey = (e: React.KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowLeft: -1, Home: -items.length, End: items.length }[e.key];
    if (!step) return;
    const buttons = [...(list.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    e.preventDefault();
    buttons[Math.max(0, Math.min(buttons.length - 1, at + step))]?.focus();
  };
  const page = level === "page";
  const { bar, chosen } = usePartStart<HTMLElement>(current);
  if (!page && items.length < 2) return null;
  return (
    <nav
      ref={bar}
      aria-label={label}
      data-testid={page ? undefined : "section-strip"}
      className={cx("cv-strip min-w-0 border-b border-rule bg-surface", !page && STAYS_IN_REACH, className)}
    >
      <div
        ref={list}
        onKeyDown={onKey}
        className={cx("flex max-w-full items-stretch overflow-x-auto [scrollbar-width:none]", page ? "gap-1 px-1 sm:px-4" : "gap-0.5")}
      >
        {items.map((item) => {
          const on = item.value === current;
          const count = item.count ?? 0;
          return (
            <button
              key={item.value}
              type="button"
              aria-current={on ? (page ? "page" : "true") : undefined}
              title={count > 0 && item.countLabel ? `${item.label} — ${item.countLabel}` : undefined}
              onClick={() => {
                chosen();
                onChoose(item.value);
              }}
              className={cx(
                "relative inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap motion-colors focus-visible:outline-offset-[-2px]",
                page ? "h-10 px-2.5 text-md" : "h-9 px-2.5 text-sm",
                on ? "font-semibold text-ink" : "text-ink-muted hover:text-ink",
              )}
            >
              {item.label}
              {count > 0 && (
                <span
                  className={cx(
                    "inline-flex h-4 min-w-4 items-center justify-center rounded-badge px-1 font-mono-figure text-2xs font-semibold",
                    item.tone === "warning" ? "bg-warning-soft text-warning" : "bg-surface-track text-ink-muted",
                  )}
                >
                  {page && count > 99 ? "99+" : count}
                  {item.countLabel && <span className="sr-only"> {item.countLabel.replace(/^\d+\s*/, "")}</span>}
                </span>
              )}
              {on && <span aria-hidden className="absolute inset-x-1.5 bottom-[-1px] h-0.5 bg-indicator forced-colors:bg-[Highlight]" />}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
