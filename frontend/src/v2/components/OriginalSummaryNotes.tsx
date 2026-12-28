import React from "react";
import type { components } from "../../api/schema";
import { Money } from "../../components/money/Money";
import { Callout } from "../../components/ui";

/** What upstream's Summary can't say about figures our server counts differently. */
export const OriginalSummaryNotes: React.FC<{
  data: components["schemas"]["OverviewResponse"];
  privacy: boolean;
}> = ({ data, privacy }) => {
  const { us_wallet_value: wallet, us_cashflow_basis: basis, bank } = data;
  if (!wallet && !basis && !bank) return null;
  return (
    <div role="note" className="mb-4 space-y-1 text-sm text-ink-muted">
      {wallet && (
        <p>
          Net worth includes <Money value={wallet} privacy={privacy} /> of cash at US brokers. Invested
          capital, gain and returns count it in rupees, with the US shares.
        </p>
      )}
      {bank && (
        <p>
          Net worth, its chart and the allocation include <Money value={bank.value} privacy={privacy} /> in bank
          accounts
          {bank.old_value && (
            <>
              {" "}(<Money value={bank.old_value} privacy={privacy} /> from old statements)
            </>
          )}
          . Invested capital, gain and returns leave it out.
        </p>
      )}
      {basis === "deposits" && (
        <p>Monthly cashflows count what was sent to a US broker, not the trades made there.</p>
      )}
      {basis === "left_out" && (
        <p>Monthly cashflows leave out US trades. Bank deposits to a US broker show under All and US stocks.</p>
      )}
      {basis === "unknown" && (
        <Callout tone="error" title="US money is missing from monthly cashflows: the saved deposit list has a problem">
          {(data.us_cashflow_errors ?? []).join(" ")}
        </Callout>
      )}
    </div>
  );
};
