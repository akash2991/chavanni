import React from "react";
import type { components } from "../../api/schema";
import { DualMoney } from "./money/DualMoney";
import { ShortMoney } from "./money/ShortMoney";

type Period = components["schemas"]["RealizedPeriodDto"];

/** One realized figure, in dollars first when everything behind it was in dollars. */
export const RealizedMoney: React.FC<{
  period: Period;
  currency: string | null;
  figure?: "gain" | "sale_value" | "income" | "cost";
  privacy: boolean;
  /** For a headline. The tables keep the exact amount. */
  short?: boolean;
}> = ({ period, currency, figure = "gain", privacy, short = false }) => {
  const amount = {
    value: period.inr[figure],
    native: period.native?.[figure],
    nativeCurrency: currency,
    privacy,
    signed: figure === "gain",
    showArrow: figure === "gain",
  };
  return short ? <ShortMoney reach {...amount} /> : <DualMoney {...amount} />;
};
