import React, { useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { components } from "../../api/schema";
import { QualityBadge } from "../../components/common/QualityBadge";
import { LoadError } from "./LoadError";
import { DualMoney } from "./money/DualMoney";
import { Money } from "../../components/money/Money";
import { Button, Card } from "../../components/ui";
import { useCurrency } from "../lib/currency";
import type { ScopedReport } from "../hooks/useLoaded";
import { chartSwatches } from "../../lib/overview";
import type { OverviewNavigate } from "../lib/navigate";
import { fmtCompactInr } from "../lib/compact";
import { AssetTypeSplit, TypeGain } from "./AssetTypeSplit";
import { ShareRing } from "./drawings";
import { CardsOrTable, FigureCard } from "./FigureCard";
import { UpdatedOn } from "./UpdatedOn";

type OverviewResponse = components["schemas"]["OverviewResponse"];

/** What the types add up to: net worth before loans. */
const assetsOf = (data: OverviewResponse) => (data.loans ? (data.total_assets ?? null) : data.net_worth);
type Row = components["schemas"]["AllocationRowDto"];

const swatch = (i: number) => chartSwatches[i % chartSwatches.length];

const Amount: React.FC<{ row: Row; privacy: boolean }> = ({ row, privacy }) => (
  <DualMoney
    value={row.market_value}
    native={row.native_market_value}
    nativeCurrency={row.native_currency}
    privacy={privacy}
  />
);

const share = (row: Row) => (row.pct === null ? "—" : `${row.pct}%`);

/** Opens the type. Pointing at it, or reaching it with the keyboard, brings it out in the ring. */
const Name: React.FC<{ row: Row; onOpen: () => void; onPoint?: (label: string | null) => void }> = ({
  row,
  onOpen,
  onPoint,
}) => (
  <Button
    variant="link"
    size="sm"
    className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
    aria-label={`${row.label}: show what it is made of`}
    onClick={onOpen}
    onFocus={() => onPoint?.(row.label)}
    onBlur={() => onPoint?.(null)}
  >
    {/* Some themes keep plain button text on one line. */}
    <span className="whitespace-normal">{row.label}</span>
  </Button>
);

const Dot: React.FC<{ at: number }> = ({ at }) => (
  <span aria-hidden className={`size-2 shrink-0 rounded-full ${swatch(at)}`} />
);

interface AssetTypesProps {
  data: OverviewResponse;
  breakdown: ScopedReport<components["schemas"]["SummaryV2Response"]>;
  privacy: boolean;
  onNavigate: OverviewNavigate;
  onSelectBucket: (bucket: string) => void;
}

/** Where the money is: a ring of shares, with a card for each type. One opens to who has it. */
export const AssetTypes: React.FC<AssetTypesProps> = ({
  data,
  breakdown,
  privacy,
  onNavigate,
  onSelectBucket,
}) => {
  const [opened, setOpened] = useState<string | null>(null);
  const [pointed, setPointed] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const view = useCurrency();
  const rows = data.allocation_rows;
  const at = rows.findIndex((row) => row.label === opened);
  const row = at < 0 ? null : rows[at];
  const shown = rows.find((r) => r.label === pointed) ?? row;

  // The card that was pressed is gone, so the keyboard goes on from the heading.
  const open = (label: string) => {
    flushSync(() => {
      setPointed(null);
      setOpened(label);
    });
    title.current?.focus({ preventScroll: true });
  };
  const close = () => {
    const label = opened;
    flushSync(() => setOpened(null));
    const names = [...(list.current?.querySelectorAll<HTMLElement>("[data-type]") ?? [])];
    names.find((el) => el.dataset.type === label)?.querySelector("button")?.focus({ preventScroll: true });
  };
  const isBank = row?.label === "Bank";
  const openHoldings = (panId?: string) => {
    if (isBank) {
      onNavigate("bank", panId ? { panId } : undefined);
      return;
    }
    onSelectBucket((row && breakdown.data?.asset_type_filters[row.label]) ?? "all");
    onNavigate("holdings", panId ? { panId } : undefined);
  };

  const split = row && breakdown.data?.asset_type_splits?.[row.label];
  const detail = row && (
    <div className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 ref={title} tabIndex={-1} className="flex items-center gap-2 text-md font-semibold">
          <Dot at={at} />
          {row.label}
        </h3>
        <span className="flex flex-wrap gap-2">
          <Button variant="link" size="sm" onClick={() => openHoldings()}>
            {isBank ? "Open Bank →" : "Open in Holdings →"}
          </Button>
          <Button size="sm" onClick={close}>
            ← All asset types
          </Button>
        </span>
      </div>
      {breakdown.failed ? (
        <LoadError title="This couldn't be loaded" message={breakdown.failed} onRetry={breakdown.retry} />
      ) : split ? (
        <AssetTypeSplit
          row={row}
          split={split}
          colour={swatch(at)}
          privacy={privacy}
          onNavigate={onNavigate}
          onOpenType={openHoldings}
        />
      ) : (
        <p role="status" className="text-sm text-ink-muted">
          Working out who has it…
        </p>
      )}
    </div>
  );
  return (
    <CardsOrTable
      title="By asset type"
      table={<div ref={list}>{detail ?? <AssetTypeTable data={data} privacy={privacy} onOpen={open} />}</div>}
    >
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,4fr)]">
        <Card className="flex items-center p-4">
          <ShareRing
            label="Ring chart of each asset type's share. The figures are beside it."
            active={shown?.label ?? null}
            onPoint={setPointed}
            onPick={(label) => (label === opened ? setOpened(null) : setOpened(label))}
            parts={rows.map((row) => ({ label: row.label, pct: Math.max(0, Number(row.pct ?? 0)) }))}
          >
            <span className="max-w-32 text-xs text-ink-muted">{shown ? shown.label : data.loans ? "Assets" : "Net worth"}</span>
            <span className="text-lg font-semibold tabular-nums">
              {shown ? (
                <Amount row={shown} privacy={privacy} />
              ) : assetsOf(data) === null ? (
                "—"
              ) : (
                fmtCompactInr(Number(assetsOf(data)), privacy, view)
              )}
            </span>
            {shown && <span className="text-sm tabular-nums text-ink-muted">{share(shown)}</span>}
          </ShareRing>
        </Card>
        {detail ?? (
        <div ref={list}>
        <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
          {rows.map((row, i) => (
            <li
              key={row.label}
              data-type={row.label}
              className="min-w-0"
              onPointerEnter={() => setPointed(row.label)}
              onPointerLeave={() => setPointed(null)}
            >
              <FigureCard
                label={row.label}
                className="h-full"
                title={
                  <span className="flex min-w-0 items-center gap-2">
                    <Dot at={i} />
                    <Name row={row} onOpen={() => open(row.label)} onPoint={setPointed} />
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
                  <TypeGain of={row} privacy={privacy} />
                </div>
                <UpdatedOn of="asset_types" id={row.label} subject={row.label} />
                <QualityBadge quality={row.quality} subject={row.label} compact />
              </FigureCard>
            </li>
          ))}
        </ul>
        </div>
        )}
      </div>
    </CardsOrTable>
  );
};

const AssetTypeTable: React.FC<{
  data: OverviewResponse;
  privacy: boolean;
  onOpen: (label: string) => void;
}> = ({ data, privacy, onOpen }) => {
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
            <tr key={row.label} data-type={row.label}>
              <td>
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="flex min-w-0 items-center gap-2">
                    <Dot at={i} />
                    <Name row={row} onOpen={() => onOpen(row.label)} />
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
                <TypeGain of={row} privacy={privacy} inColumn />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td>Total</td>
            <td className="num">
              <Money value={assetsOf(data)} privacy={privacy} />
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
