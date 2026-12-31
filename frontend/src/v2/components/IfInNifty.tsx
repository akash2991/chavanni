import React from "react";
import type { components } from "../../api/schema";
import { ShortMoney } from "./money/ShortMoney";

type Compared = components["schemas"]["OverviewResponse"]["benchmark_equivalent"];

/**
 * Beside XIRR: the same money on the same dates in the Nifty 50, dividends included, and how far
 * apart the two are. `reasonElsewhere`: another place says why it isn't known.
 */
export const IfInNifty: React.FC<{ compared: Compared; privacy: boolean; reasonElsewhere?: boolean }> = ({
  compared,
  privacy,
  reasonElsewhere = false,
}) => {
  if (!compared || compared.reason_code === "no_cashflows") return null;
  const { benchmark_xirr_pct: rate, diff_amount: gap } = compared;
  if (gap === null || gap === undefined) {
    return (
      <p className="text-sm text-ink-muted">
        If invested in Nifty 50: —
        {compared.reason && !reasonElsewhere && <span className="block">{compared.reason}</span>}
      </p>
    );
  }
  const ahead = Number(gap);
  return (
    <p className="text-sm text-ink-muted">
      If invested in Nifty 50:{" "}
      <span className="font-mono-figure text-ink">
        {rate ? `${rate}%${compared.benchmark_annualised ? " p.a." : ""}` : "—"}
      </span>
      {" · "}
      {ahead === 0 ? (
        "the same"
      ) : (
        <span className={`whitespace-nowrap ${ahead > 0 ? "text-gain" : "text-loss"}`}>
          <ShortMoney reach value={gap.replace("-", "")} privacy={privacy} /> {ahead > 0 ? "ahead" : "behind"}
        </span>
      )}
    </p>
  );
};
