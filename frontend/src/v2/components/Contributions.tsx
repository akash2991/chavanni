import React from "react";
import type { components } from "../../api/schema";
import type { RangedReport } from "../hooks/useRangedReport";
import { DualMoney } from "./money/DualMoney";
import { Money } from "../../components/money/Money";
import { Button, Callout, Card } from "../../components/ui";
import { CONTRIBUTIONS_CARD_ID } from "./cards";
import { PanelRange, rangeText } from "./PanelRange";
import { SplitParts } from "./SplitParts";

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
}) => (
  <>
    {FIGURES.map((figure) => (
      <td key={figure} className="num">
        <DualMoney
          value={row.inr[figure]}
          native={row.usd?.[figure]}
          nativeCurrency={row.usd ? "USD" : null}
          privacy={privacy}
        />
      </td>
    ))}
  </>
);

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
export const Contributions: React.FC<{
  report: RangedReport<ContributionsResponse>;
  privacy: boolean;
}> = ({ report, privacy }) => {
  const { data, failed, retry } = report;
  const funds = data?.mutual_funds;
  const deposits = data?.us_deposits;
  const listErrors = data?.us_deposits_errors ?? [];
  if (data && data.range.data_from === null && listErrors.length === 0) return null;

  return (
    <section id={CONTRIBUTIONS_CARD_ID} tabIndex={-1} className="space-y-2 outline-none">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">SIP and lump sum</h2>
        <PanelRange of="SIP and lump sum" range={report} />
      </div>
      {data && <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>}
      {!data && !failed && (
        <p role="status" className="text-sm text-ink-muted">
          Loading…
        </p>
      )}
      {data && !funds && !deposits && listErrors.length === 0 && (
        <p className="text-sm text-ink-muted">Nothing was put in during this period.</p>
      )}
      {failed && (
        <Callout
          tone="error"
          title="SIP and lump sum totals couldn't be loaded"
          action={
            <Button size="sm" onClick={retry}>
              Try again
            </Button>
          }
        >
          {failed}
        </Callout>
      )}
      {data?.total.split && (
        <Card className="p-3">
          <SplitParts money={data.total} privacy={privacy} large />
        </Card>
      )}
      {funds && (
        <SplitTable
          title="Fund purchases"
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
          {funds.metal_total !== null && (
            <p>
              <Money value={funds.metal_total} privacy={privacy} /> of this is in gold and silver funds, which
              Holdings has under Gold &amp; silver.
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
            In dollars, this is what the broker received
            {deposits.total_usd.unknown_count > 0 &&
              ` (not known for ${deposits.total_usd.unknown_count} of them)`}
            . In rupees, it's what was paid, including{" "}
            <Money value={deposits.gst_inr} privacy={privacy} keepCurrency /> GST
            {deposits.gst_inr !== null &&
              deposits.gst_unknown_count > 0 &&
              ` (not known for ${deposits.gst_unknown_count} of them)`}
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
