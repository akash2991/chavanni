import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { Money } from "../../components/money/Money";
import { Button } from "../../components/ui";
import { showsNative, useCurrency, type CurrencyView } from "../lib/currency";
import { TypeGain, TypeValue } from "./TypeAmounts";
import "./typeBars.css";

type Row = components["schemas"]["AllocationRowDto"];

/** The percentage that `TypeGain` writes beside it: a foreign type's own, or in rupees. */
const gainPct = (row: Row, view: CurrencyView) =>
  Number(
    (row.native_currency && row.native_unrealized_gain != null && showsNative(row.native_currency, view)
      ? row.native_unrealized_gain_pct
      : row.unrealized_gain_pct) ?? 0
  );

/** Right of the line is a gain, left of it a loss. */
const GainBar: React.FC<{ pct: number; most: number }> = ({ pct, most }) => {
  const width = most === 0 ? 0 : (Math.abs(pct) / most) * 50;
  return (
    <span aria-hidden className="relative h-5 w-16 shrink-0">
      <span className="absolute inset-y-0 left-1/2 w-px bg-ink-muted" />
      {width > 0 && (
        <span
          className={`absolute inset-y-1 min-w-0.5 ${pct > 0 ? "left-1/2 rounded-r bg-gain" : "right-1/2 rounded-l bg-loss"}`}
          style={{ width: `${width}%` }}
        />
      )}
    </span>
  );
};

/** Short to look at, and in full for a screen reader. */
const Short: React.FC<{ children: (compact: boolean) => React.ReactNode }> = ({ children }) => (
  <>
    <span aria-hidden>{children(true)}</span>
    <span className="sr-only">{children(false)}</span>
  </>
);

/**
 * Every type as a thick bar in its colour of the ring, the longest being the largest. A table to a
 * screen reader. Pointing at a row, or reaching it with the keyboard, brings it out in the ring.
 */
export const TypeBars: React.FC<{
  title: string;
  /** What a row is, such as "Asset". */
  column: string;
  rows: Row[];
  /** The colour of a row, by its place. */
  colour: (at: number) => string;
  total: { value: string | null; gain: string | null; gainPct: string | null };
  active: string | null;
  privacy: boolean;
  onPoint: (label: string | null) => void;
  onOpen: (label: string) => void;
}> = ({ title, column, rows, colour, total, active, privacy, onPoint, onOpen }) => {
  const view = useCurrency();
  const largest = Math.max(...rows.map((row) => Number(row.pct ?? 0)), 0);
  const most = Math.max(...rows.map((row) => Math.abs(gainPct(row, view))), 0);
  return (
    <div role="table" aria-label={title} className="v2-type-bars min-w-0" onPointerLeave={() => onPoint(null)}>
      <div role="row" className="v2-type-row v2-type-head text-xs text-ink-muted">
        <span role="columnheader">{column}</span>
        <span role="columnheader" className="v2-type-amount">Value</span>
        <span role="columnheader" className="v2-type-share">Share</span>
        <span role="columnheader" className="v2-type-gain">Gain, not sold yet</span>
      </div>
      {rows.map((row, i) => (
        <div
          key={row.label}
          role="row"
          data-type={row.label}
          className={`v2-type-row cursor-pointer rounded-field ${active === row.label ? "bg-surface-hover" : ""}`}
          onPointerEnter={() => onPoint(row.label)}
          // The name is the button, for the keyboard. The rest of the row is only a larger place to press.
          onClick={(e) => {
            const at = e.target as Element;
            if (e.currentTarget.contains(at) && !at.closest("button, a")) onOpen(row.label);
          }}
        >
          <span role="rowheader" className="v2-type-name flex min-w-0 items-center gap-1.5">
            <Button
              variant="link"
              size="sm"
              className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
              aria-label={`${row.label}: show what it is made of`}
              onClick={() => onOpen(row.label)}
              onFocus={() => onPoint(row.label)}
              onBlur={() => onPoint(null)}
            >
              {/* Some themes keep plain button text on one line. */}
              <span className="whitespace-normal">{row.label}</span>
            </Button>
            <span className="v2-type-mark flex shrink-0">
              <QualityBadge quality={row.quality} subject={row.label} compact />
            </span>
          </span>
          <span role="cell" className="v2-type-amount text-base font-semibold tabular-nums">
            <Short>{(compact) => <TypeValue of={row} privacy={privacy} compact={compact} />}</Short>
          </span>
          <span role="cell" className="v2-type-share text-sm tabular-nums text-ink-muted">
            {row.pct === null ? "—" : `${row.pct}%`}
          </span>
          <span role="cell" className="v2-type-gain flex items-center gap-2 text-sm">
            {/* On a phone no heading above says so. */}
            <span aria-hidden className="v2-type-word text-ink-muted">Gain</span>
            {row.unrealized_gain !== null && <GainBar pct={gainPct(row, view)} most={most} />}
            <span className="v2-type-figure">
              <Short>{(compact) => <TypeGain of={row} privacy={privacy} compact={compact} />}</Short>
            </span>
          </span>
          {Number(row.pct ?? 0) > 0 && (
            <span aria-hidden className="v2-type-bar">
              <span
                className={`block h-full min-w-1.5 rounded-r ${colour(i)}`}
                style={{ width: `${(Number(row.pct) / largest) * 100}%` }}
              />
            </span>
          )}
        </div>
      ))}
      <div role="row" className="v2-type-row border-t border-rule font-semibold">
        <span role="rowheader" className="v2-type-name">Total</span>
        <span role="cell" className="v2-type-amount v2-type-total text-base tabular-nums">
          <Money value={total.value} privacy={privacy} />
        </span>
        <span role="cell" className="v2-type-share" />
        <span role="cell" className="v2-type-gain flex items-center gap-2 text-sm">
          <span aria-hidden className="v2-type-word font-normal text-ink-muted">Gain</span>
          <Money value={total.gain} privacy={privacy} signed showArrow pct={total.gainPct} />
        </span>
      </div>
    </div>
  );
};
