import React, { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { useCurrency } from "../../lib/currency";
import { DualMoney } from "../money/DualMoney";
import { Money } from "../money/Money";
import { Button, Callout, Card } from "../ui";

type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type Split = components["schemas"]["ContributionSplitDto"];

const FIGURES = ["sip", "lump_sum", "total"] as const;

interface Row {
  key: string;
  label: string;
  inr: Split;
  usd?: Split;
}

const FigureCells: React.FC<{ row: Omit<Row, "key" | "label">; privacy: boolean }> = ({
  row,
  privacy,
}) => {
  const inDollars = useCurrency().choice === "USD";
  return (
    <>
      {FIGURES.map((figure) => (
        <td key={figure} className="num">
          {row.usd && inDollars ? (
            <DualMoney
              value={row.inr[figure]}
              native={row.usd[figure]}
              nativeCurrency="USD"
              privacy={privacy}
            />
          ) : (
            <>
              <Money value={row.inr[figure]} privacy={privacy} />
              {row.usd && (
                <div className="text-sm font-normal text-ink-muted">
                  <Money
                    value={row.usd[figure]}
                    privacy={privacy}
                    currency="USD"
                    decimals={2}
                    keepCurrency
                  />
                </div>
              )}
            </>
          )}
        </td>
      ))}
    </>
  );
};

const SplitTable: React.FC<{
  title: string;
  rows: Row[];
  total: Omit<Row, "key" | "label">;
  privacy: boolean;
  children: React.ReactNode;
}> = ({ title, rows, total, privacy, children }) => (
  <Card>
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${title} table`}>
      <table className="cv-ledger-table" aria-label={title}>
        <thead>
          <tr>
            <th>{title}</th>
            <th className="num">SIP</th>
            <th className="num">Lump sum</th>
            <th className="num">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <td className="font-semibold">{row.label}</td>
              <FigureCells row={row} privacy={privacy} />
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td>Total</td>
            <FigureCells row={total} privacy={privacy} />
          </tr>
        </tfoot>
      </table>
    </div>
    <div className="space-y-1 px-3 py-2 text-sm text-ink-muted">{children}</div>
  </Card>
);

const rowKey = (row: { pan_id: string | null; label: string }) => row.pan_id ?? row.label;

/** How much new money went in as SIPs and as lump sums: into funds, and to a US broker. */
export const OverviewContributions: React.FC<{
  panId: string;
  bucket: string;
  /** Changes when the page's own data is loaded again, so this follows an import or an edit. */
  refreshToken: unknown;
  privacy: boolean;
}> = ({ panId, bucket, refreshToken, privacy }) => {
  const scope = `${panId}|${bucket}`;
  const [loaded, setLoaded] = useState<{ scope: string; data: ContributionsResponse } | null>(null);
  const [error, setError] = useState<{ scope: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const qs = new URLSearchParams({ bucket });
    if (panId) qs.set("pan_id", panId);
    apiJson<ContributionsResponse>(`/api/contributions?${qs}`, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoaded({ scope, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ scope, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [scope, panId, bucket, refreshToken, attempt]);

  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = error?.scope === scope ? error.message : null;
  const data = !failed && loaded?.scope === scope ? loaded.data : null;
  const funds = data?.mutual_funds;
  const deposits = data?.us_deposits;
  const listErrors = data?.us_deposits_errors ?? [];
  if (!failed && !funds && !deposits && listErrors.length === 0) return null;

  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">SIP and lump sum</h2>
      {failed && (
        <Callout
          tone="error"
          title="SIP and lump sum totals couldn't be loaded"
          action={
            <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          }
        >
          {failed}
        </Callout>
      )}
      {funds && (
        <SplitTable
          title="Mutual funds"
          rows={funds.rows.map((r) => ({ key: rowKey(r), label: r.label, inr: r.split }))}
          total={{ inr: funds.total }}
          privacy={privacy}
        >
          {funds.total.sip_by_pattern_count > 0 && (
            <p>
              <Money value={funds.total.sip_by_pattern} privacy={privacy} /> of the SIP total is an
              estimate: the statement didn't mark those purchases as SIP, but the same amount went
              into the same fund at regular dates.
            </p>
          )}
          {funds.total.unknown_count > 0 && (
            <p>
              {funds.total.unknown_count === 1
                ? "1 purchase has no known amount and is"
                : `${funds.total.unknown_count} purchases have no known amount and are`}{" "}
              left out.
            </p>
          )}
          <p>
            Everything paid in, stamp duty included, also for units sold since. Switches, reinvested
            dividends, transfers and opening balances aren't counted.
          </p>
        </SplitTable>
      )}
      {deposits && (
        <SplitTable
          title="US deposits"
          rows={deposits.rows.map((r) => ({ key: rowKey(r), label: r.label, inr: r.inr, usd: r.usd }))}
          total={{ inr: deposits.total_inr, usd: deposits.total_usd }}
          privacy={privacy}
        >
          {deposits.total_inr.sip_by_pattern_count > 0 && (
            <p>
              <Money value={deposits.total_inr.sip_by_pattern} privacy={privacy} /> of the SIP total is
              an estimate, worked out from the same amount being sent at regular dates.
            </p>
          )}
          <p>
            Rupees paid, including <Money value={deposits.gst_inr} privacy={privacy} keepCurrency /> GST
            {deposits.gst_inr !== null &&
              deposits.gst_unknown_count > 0 &&
              ` (not known for ${deposits.gst_unknown_count} of them)`}
            , and the dollars received
            {deposits.total_usd.unknown_count > 0 &&
              ` (not known for ${deposits.total_usd.unknown_count} of them)`}
            .
          </p>
        </SplitTable>
      )}
      {listErrors.length > 0 && (
        <Callout tone="error" title="US deposits aren't shown: the saved list has a problem">
          <ul className="list-disc pl-5">
            {listErrors.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </Callout>
      )}
    </section>
  );
};
