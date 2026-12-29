import React from "react";
import type { components } from "../../api/schema";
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
