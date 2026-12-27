import React from "react";
import type { components } from "../../api/schema";
import { DualMoney } from "../../components/money/DualMoney";

type Period = components["schemas"]["RealizedPeriodDto"];

/** One realized figure, in dollars first when every sale behind it was in dollars. */
export const RealizedMoney: React.FC<{
  period: Period;
  currency: string | null;
  figure?: "gain" | "sale_value" | "cost";
  privacy: boolean;
}> = ({ period, currency, figure = "gain", privacy }) => (
  <DualMoney
    value={period.inr[figure]}
    native={period.native?.[figure]}
    nativeCurrency={currency}
    privacy={privacy}
    signed={figure === "gain"}
    showArrow={figure === "gain"}
  />
);
