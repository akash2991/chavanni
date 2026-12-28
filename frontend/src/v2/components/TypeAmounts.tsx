import React from "react";
import type { components } from "../../api/schema";
import { DualMoney } from "./money/DualMoney";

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

export const TypeValue: React.FC<{ of: Pick<Amounts, "market_value" | "native_currency" | "native_market_value">; privacy: boolean; compact?: boolean }> = ({ of, privacy, compact }) => (
  <DualMoney
    value={of.market_value}
    native={of.native_market_value}
    nativeCurrency={of.native_currency}
    privacy={privacy}
    compact={compact}
  />
);

export const TypeGain: React.FC<{ of: Amounts; privacy: boolean; inColumn?: boolean; compact?: boolean }> = ({
  of,
  privacy,
  compact,
  inColumn = false,
}) => (
  <DualMoney
    value={of.unrealized_gain}
    native={of.native_unrealized_gain}
    nativePct={of.native_unrealized_gain_pct}
    nativeCurrency={of.native_currency}
    privacy={privacy}
    compact={compact}
    signed
    showArrow
    pct={of.unrealized_gain_pct}
    inColumn={inColumn}
    wrapPct={!inColumn && !compact}
  />
);
