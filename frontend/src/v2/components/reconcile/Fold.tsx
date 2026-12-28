import React, { useState } from "react";
import { cx } from "../../../components/ui";
import { ChevronDown } from "../../../components/ui/icons";

/** A line that opens to show what is under it. The contents are made only once it is open. */
export const Fold: React.FC<{
  title: React.ReactNode;
  detail?: React.ReactNode;
  end?: React.ReactNode;
  children: React.ReactNode;
}> = ({ title, detail, end, children }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-t border-rule first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="motion-colors flex w-full cursor-pointer items-start gap-2 px-3 py-2 text-left hover:bg-surface-hover focus-visible:outline-offset-[-2px] sm:px-4"
      >
        <ChevronDown aria-hidden className={cx("mt-1 size-3.5 shrink-0 text-ink-muted", !open && "-rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="block font-semibold break-words">{title}</span>
          {detail && <span className="block text-sm text-ink-muted">{detail}</span>}
        </span>
        {end && <span className="shrink-0 text-right">{end}</span>}
      </button>
      {open && <div className="border-t border-rule bg-surface-sunken">{children}</div>}
    </div>
  );
};

/** The first few rows of a list, with a button for the rest. */
export function useFirst<T>(rows: T[], few: number): { shown: T[]; more: string | null; showAll: () => void } {
  const [all, setAll] = useState(false);
  return {
    shown: all ? rows : rows.slice(0, few),
    more: all || rows.length <= few ? null : `Show all ${rows.length}`,
    showAll: () => setAll(true),
  };
}
