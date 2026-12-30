import React from "react";
import type { components } from "../../api/schema";
import { fmtCompactInr } from "../lib/compact";
import { useCurrency } from "../lib/currency";
import { DualMoney } from "./money/DualMoney";
import { ShortMoney } from "./money/ShortMoney";

type Row = components["schemas"]["AllocationRowDto"];
type Amounts = Pick<
  Row,
  | "market_value"
  | "unrealized_gain"
  | "unrealized_gain_pct"
  | "native_currency"
  | "native_market_value"
  | "native_unrealized_gain"
  | "native_unrealized_gain_pct"
>;

export const TypeValue: React.FC<{
  of: Pick<Amounts, "market_value" | "native_currency" | "native_market_value">;
  privacy: boolean;
  /** Short, for Summary. The exact amount is in what the type opens to. */
  short?: boolean;
}> = ({ of, privacy, short = false }) => {
  const Shown = short ? ShortMoney : DualMoney;
  return (
    <Shown value={of.market_value} native={of.native_market_value} nativeCurrency={of.native_currency} privacy={privacy} />
  );
};

export const TypeGain: React.FC<{ of: Amounts; privacy: boolean; inColumn?: boolean; short?: boolean }> = ({
  of,
  privacy,
  short = false,
  inColumn = false,
}) => {
  const Shown = short ? ShortMoney : DualMoney;
  return (
    <Shown
      value={of.unrealized_gain}
      native={of.native_unrealized_gain}
      nativePct={of.native_unrealized_gain_pct}
      nativeCurrency={of.native_currency}
      privacy={privacy}
      signed
      showArrow
      pct={of.unrealized_gain_pct}
      inColumn={inColumn}
      wrapPct={!inColumn && !short}
    />
  );
};

/** Upstream's words for what a type's gain leaves out, for under the gain. Nothing where it covers all of it. */
export const GainLeavesOut: React.FC<{
  of: Pick<Row, "cost_unknown_count" | "cost_unknown_value" | "quality">;
  privacy: boolean;
}> = ({ of, privacy }) => {
  const view = useCurrency();
  const count = of.cost_unknown_count ?? 0;
  if (count === 0) return null;
  const codes = (of.quality?.reasons ?? []).map((r) => r.code);
  const onlyBalances =
    codes.includes("fd_snapshot_only") && !codes.includes("cost_unknown") && !codes.includes("provident_invested_unknown");
  const amount = of.cost_unknown_value == null ? null : fmtCompactInr(Number(of.cost_unknown_value), privacy, view);
  return (
    <span className="block text-balance text-xs font-normal text-ink-muted">
      {amount === null
        ? `Leaves out ${count} ${count === 1 ? "holding" : "holdings"}`
        : `Leaves out ${amount} ${onlyBalances ? "of FD snapshot balance" : "with unknown cost"}`}
    </span>
  );
};
