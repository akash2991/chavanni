import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { DualMoney } from "../../components/money/DualMoney";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { chartSwatches } from "../../lib/overview";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type Row = components["schemas"]["AllocationRowDto"];

const swatch = (i: number) => chartSwatches[i % chartSwatches.length];

const share = (row: Row) => (row.pct === null ? "—" : `${row.pct}%`);

const Gain: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => (
  <DualMoney
    value={row.unrealized_gain}
    native={row.native_unrealized_gain}
    nativePct={row.native_unrealized_gain_pct}
    nativeCurrency={row.native_currency}
    privacy={privacy}
    signed
    showArrow
    pct={row.unrealized_gain_pct}
    inColumn
  />
);

/** Where the money is. Names, amounts and shares all come from the server. */
export const AssetTypes: React.FC<{
  data: OverviewResponse;
  /** The asset filter that shows each type, by its label. A type without one can't be opened. */
  filters: Record<string, string>;
  privacy: boolean;
  onOpen: (filter: string) => void;
}> = ({ data, filters, privacy, onOpen }) => {
  const rows = data.allocation_rows;
  return (
    <section className="min-w-0 space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">By asset type</h2>
      <Card className="overflow-x-auto">
        <div aria-hidden className="flex h-2 overflow-hidden">
          {rows.map((row, i) => (
            <div key={row.label} className={swatch(i)} style={{ width: `${row.pct ?? 0}%` }} />
          ))}
        </div>
        <table className="cv-ledger-table" aria-label="By asset type">
          <thead>
            <tr>
              <th>Type</th>
              <th className="num">Value</th>
              <th className="num hidden sm:table-cell">Share</th>
              <th className="num hidden sm:table-cell">Gain, not sold yet</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={row.label}>
                <td>
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="flex min-w-0 items-center gap-2">
                      <span aria-hidden className={`size-2 shrink-0 rounded-full ${swatch(i)}`} />
                      {filters[row.label] ? (
                        <Button
                          variant="link"
                          size="sm"
                          className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
                          aria-label={`${row.label}: open Holdings`}
                          onClick={() => onOpen(filters[row.label])}
                        >
                          {row.label}
                        </Button>
                      ) : (
                        row.label
                      )}
                    </span>
                    <QualityBadge quality={row.quality} subject={row.label} compact />
                  </span>
                </td>
                <td className="num font-semibold">
                  <DualMoney
                    value={row.market_value}
                    native={row.native_market_value}
                    nativeCurrency={row.native_currency}
                    privacy={privacy}
                  />
                  <div className="text-xs font-normal text-ink-muted sm:hidden">{share(row)}</div>
                </td>
                <td className="num hidden sm:table-cell">{share(row)}</td>
                <td className="num hidden sm:table-cell">
                  <Gain row={row} privacy={privacy} />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td>Total</td>
              <td className="num">
                <Money value={data.net_worth} privacy={privacy} />
              </td>
              <td className="num hidden sm:table-cell" />
              <td className="num hidden sm:table-cell">
                <Money
                  value={data.total_gain}
                  privacy={privacy}
                  signed
                  showArrow
                  pct={data.total_gain_pct}
                  inColumn
                />
              </td>
            </tr>
          </tfoot>
        </table>
      </Card>
    </section>
  );
};
