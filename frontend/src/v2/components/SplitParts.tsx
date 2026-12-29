import React from "react";
import type { components } from "../../api/schema";
import { ShortMoney } from "./money/ShortMoney";

type NewMoney = components["schemas"]["NewMoneyDto"];

/** SIP and lump sum side by side, with a thin bar of their shares. */
export const SplitParts: React.FC<{
  money: NewMoney;
  privacy: boolean;
  /** Large figures, for the card's headline. */
  large?: boolean;
}> = ({ money, privacy, large = false }) => {
  const { split, sip_pct, lump_sum_pct } = money;
  if (!split) return null;
  const parts = [
    { label: "SIP", value: split.sip, pct: sip_pct, tone: "bg-chart-1" },
    { label: "Lump sum", value: split.lump_sum, pct: lump_sum_pct, tone: "bg-chart-2" },
  ];
  return (
    <div className="space-y-1.5">
      <dl className={`flex flex-wrap ${large ? "gap-x-8 gap-y-2" : "gap-x-4 gap-y-1 text-sm"}`}>
        {parts.map((part) => (
          <div
            key={part.label}
            className={large ? undefined : "flex flex-wrap items-baseline gap-x-1.5"}
          >
            <dt className="flex items-center gap-1.5 text-sm text-ink-muted">
              <span aria-hidden className={`size-2 rounded-full ${part.tone}`} />
              {part.label}
            </dt>
            <dd className={`tabular-nums ${large ? "text-2xl font-semibold" : "font-semibold text-ink"}`}>
              <ShortMoney reach value={part.value} privacy={privacy} />
              {part.pct !== null && (
                <span className="text-sm font-normal text-ink-muted"> {part.pct}%</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      {sip_pct !== null && (
        <div aria-hidden className="flex h-1.5 overflow-hidden rounded-full bg-chart-2">
          <div className="h-full bg-chart-1" style={{ width: `${sip_pct}%` }} />
        </div>
      )}
    </div>
  );
};
