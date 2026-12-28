import React from "react";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { DualMoney } from "./money/DualMoney";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { useCurrency } from "../lib/currency";
import { chartSwatches } from "../../lib/overview";
import { fmtCompactInr } from "../lib/compact";
import { ShareRing } from "./drawings";
import { CardsOrTable, FigureCard } from "./FigureCard";
import { UpdatedOn } from "./UpdatedOn";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type Row = components["schemas"]["AllocationRowDto"];

const swatch = (i: number) => chartSwatches[i % chartSwatches.length];

const share = (row: Row) => (row.pct === null ? "—" : `${row.pct}%`);

const Gain: React.FC<{ row: Row; privacy: boolean; inColumn?: boolean }> = ({ row, privacy, inColumn = false }) => (
  <DualMoney
    value={row.unrealized_gain}
    native={row.native_unrealized_gain}
    nativePct={row.native_unrealized_gain_pct}
    nativeCurrency={row.native_currency}
    privacy={privacy}
    signed
    showArrow
    pct={row.unrealized_gain_pct}
    inColumn={inColumn}
    wrapPct={!inColumn}
  />
);

const Name: React.FC<{ row: Row; filter?: string; onOpen: (filter: string) => void }> = ({ row, filter, onOpen }) =>
  filter ? (
    <Button
      variant="link"
      size="sm"
      className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
      aria-label={`${row.label}: open Holdings`}
      onClick={() => onOpen(filter)}
    >
      {/* Some themes keep plain button text on one line. */}
      <span className="whitespace-normal">{row.label}</span>
    </Button>
  ) : (
    <>{row.label}</>
  );

const Dot: React.FC<{ at: number }> = ({ at }) => (
  <span aria-hidden className={`size-2 shrink-0 rounded-full ${swatch(at)}`} />
);

interface AssetTypesProps {
  data: OverviewResponse;
  /** The asset filter that shows each type, by its label. A type without one can't be opened. */
  filters: Record<string, string>;
  privacy: boolean;
  onOpen: (filter: string) => void;
}

/** Where the money is: a ring of shares, with a card for each type in the same colour. */
export const AssetTypes: React.FC<AssetTypesProps> = (props) => {
  const { data, filters, privacy, onOpen } = props;
  const view = useCurrency();
  const rows = data.allocation_rows;
  return (
    <CardsOrTable title="By asset type" table={<AssetTypeTable {...props} />}>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,4fr)]">
        <Card className="flex items-center p-4">
          <ShareRing
            label="Ring chart of each asset type's share. The cards beside it give the figures."
            parts={rows.map((row) => ({ label: row.label, pct: Math.max(0, Number(row.pct ?? 0)) }))}
          >
            <span className="text-xs text-ink-muted">Net worth</span>
            <span className="text-lg font-semibold tabular-nums">
              {data.net_worth === null ? "—" : fmtCompactInr(Number(data.net_worth), privacy, view)}
            </span>
          </ShareRing>
        </Card>
        <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
          {rows.map((row, i) => (
            <li key={row.label} className="min-w-0">
              <FigureCard
                label={row.label}
                className="h-full"
                title={
                  <span className="flex min-w-0 items-center gap-2">
                    <Dot at={i} />
                    <Name row={row} filter={filters[row.label]} onOpen={onOpen} />
                  </span>
                }
                figure={
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-lg font-semibold">
                    <DualMoney
                      value={row.market_value}
                      native={row.native_market_value}
                      nativeCurrency={row.native_currency}
                      privacy={privacy}
                    />
                    <span className="text-base tabular-nums text-ink-muted">{share(row)}</span>
                  </div>
                }
              >
                <div className="text-sm">
                  <Gain row={row} privacy={privacy} />
                </div>
                <UpdatedOn of="asset_types" id={row.label} subject={row.label} />
                <QualityBadge quality={row.quality} subject={row.label} compact />
              </FigureCard>
            </li>
          ))}
        </ul>
      </div>
    </CardsOrTable>
  );
};

const AssetTypeTable: React.FC<AssetTypesProps> = ({ data, filters, privacy, onOpen }) => {
  const rows = data.allocation_rows;
  return (
    <Card className="overflow-x-auto">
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
                    <Dot at={i} />
                    <Name row={row} filter={filters[row.label]} onOpen={onOpen} />
                  </span>
                  <QualityBadge quality={row.quality} subject={row.label} compact />
                </span>
                <UpdatedOn of="asset_types" id={row.label} subject={row.label} />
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
                <Gain row={row} privacy={privacy} inColumn />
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
  );
};
