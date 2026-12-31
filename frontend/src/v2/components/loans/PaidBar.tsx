import React from "react";
import { Money } from "../../../components/money/Money";

const Part: React.FC<{ name: string; tone: string; value: string | null; privacy: boolean; end?: boolean }> = ({
  name, tone, value, privacy, end = false,
}) => (
  <div className={end ? "text-right" : undefined}>
    <dt className={`flex items-center gap-1.5 text-xs text-ink-muted ${end ? "justify-end" : ""}`}>
      <span aria-hidden className={`size-2 rounded-full ${tone}`} />
      {name}
    </dt>
    <dd className="font-semibold tabular-nums">
      <Money value={value} privacy={privacy} />
    </dd>
  </div>
);

/** What was paid back against what is left. The bar is dashed when what is left isn't known. */
export const PaidBar: React.FC<{
  paidName: string;
  paid: string | null;
  leftName?: string;
  left: string | null;
  /** From the server; null when it can't be told. */
  pct: string | null;
  /** The part that came back in cash, which only the person's word proves; `pct` is without it. */
  cash?: { amount: string; pct: string | null };
  privacy: boolean;
}> = ({ paidName, paid, leftName = "Still owed", left, pct, cash, privacy }) => (
  <div className="space-y-1.5">
    {pct === null ? (
      <div aria-hidden className="h-3 rounded-full border border-dashed border-ink-muted" />
    ) : (
      <div aria-hidden className="flex h-3 overflow-hidden rounded-full bg-chart-2">
        <div className="h-full bg-chart-1" style={{ width: `${pct}%` }} />
        {cash?.pct && <div className="h-full bg-chart-3" style={{ width: `${cash.pct}%` }} />}
      </div>
    )}
    <dl className="flex justify-between gap-3">
      <Part name={paidName} tone="bg-chart-1" value={paid} privacy={privacy} />
      {cash && <Part name="In cash, you said so" tone="bg-chart-3" value={cash.amount} privacy={privacy} />}
      <Part name={leftName} tone={left === null ? "border border-dashed border-ink-muted" : "bg-chart-2"} value={left} privacy={privacy} end />
    </dl>
  </div>
);
