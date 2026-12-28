import React, { useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { LoadError } from "../../components/common/LoadError";
import { QualityBadge } from "../../components/common/QualityBadge";
import type { PosFilter } from "../../components/holdings/HoldingsPositionsTab";
import { Money } from "../../components/money/Money";
import { Button, Card, IconButton, Input, SegmentedControl, Select } from "../../components/ui";
import { Search, X } from "../../components/ui/icons";
import { useLoaded } from "../../hooks/useLoaded";
import { useCurrency, usdRateText, type CurrencyView } from "../../lib/currency";
import { holdingName } from "../../lib/holdingName";
import { formatDayMonth } from "../../lib/istDate";
import { takesTyping } from "../../lib/keyboard";
import { eventTypeLabel, instrumentKindLabel } from "../../lib/labels";
import { bucketLabel } from "../../lib/buckets";
import { accountNameWithOwner } from "../../lib/pan";
import { unmatchedSectionTitle } from "../../lib/unmatched";
import { COLUMN_NAMES, columnsOf, sortValue, type ColumnId } from "./holdingColumns";
import { HoldingGroup, type Sort } from "./HoldingGroup";
import { rowTotals, shownFigure, type Group, type Holding, type Row } from "./holdingFigures";
import { UsWallet } from "./UsWallet";

type HoldingsV2Response = components["schemas"]["HoldingsV2Response"];
type HoldingsSummary = components["schemas"]["HoldingsSummaryResponse"];
type UnmatchedSale = components["schemas"]["UnmatchedSaleDto"];

const LEFT_OVER: Omit<Group, "rows"> = { id: "other", label: "Other assets", prices_as_of: null };

/** Every holding once, in the server's groups. One it hasn't grouped yet still shows, at the end. */
function groupRows(holdings: Holding[], groups: Group[]): Array<{ group: Group; rows: Row[] }> {
  const left = new Map(holdings.map((h) => [h.instrument_id, h]));
  const out = groups.map((group) => ({
    group,
    rows: group.rows.flatMap((r): Row[] => {
      const holding = left.get(r.instrument_id);
      left.delete(r.instrument_id);
      return holding
        ? [{ holding, hasUnits: r.has_units, deposit: r.deposit, people: r.people, gaps: r.gaps }]
        : [];
    }),
  }));
  const extra = [...left.values()].map(
    (holding): Row => ({ holding, hasUnits: !holding.us_wallet, deposit: null, people: [], gaps: {} })
  );
  if (extra.length > 0) {
    const other = out.find((g) => g.group.id === LEFT_OVER.id);
    if (other) other.rows.push(...extra);
    else out.push({ group: { ...LEFT_OVER, rows: [] }, rows: extra });
  }
  return out.filter((g) => g.rows.length > 0);
}

function sorted(rows: Row[], { id, desc }: Sort, view: CurrencyView): Row[] {
  const keyed = rows.map((row) => ({ row, key: sortValue(id, row, holdingName(row.holding), view) }));
  keyed.sort((a, b) => {
    if (a.key === null || b.key === null) return Number(a.key === null) - Number(b.key === null);
    const order =
      typeof a.key === "string" ? a.key.localeCompare(String(b.key)) : a.key - Number(b.key);
    return desc ? -order : order;
  });
  return keyed.map((k) => k.row);
}

const matches = (h: Holding, words: string[]): boolean => {
  const text = [holdingName(h), h.name, h.full_name, h.isin, h.ticker, h.sub_category]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return words.every((word) => text.includes(word));
};

/** The exchange rate behind the figures on the page, said once. */
const RateNote: React.FC<{ holdings: Holding[]; rate: Holding | undefined }> = ({ holdings, rate }) => {
  const view = useCurrency();
  const isForeign = (h: Holding) => (h.currency || "INR").toUpperCase() !== "INR";
  const foreign = holdings.some(isForeign);
  const rupees = holdings.some((h) => !isForeign(h));
  const own = rate?.fx_rate && rate.fx_rate_date
    ? `$1 = ₹${Number(rate.fx_rate).toFixed(2)} · ${formatDayMonth(rate.fx_rate_date)}`
    : null;
  let text: string | null = null;
  if (view.choice === "USD" && view.usdRate) {
    if (rupees) {
      text = `Rupee holdings and totals are converted at ${usdRateText(view.usdRate)}, also for past amounts.`;
    }
  } else if (foreign && own && (view.choice === "INR" || rupees)) {
    text =
      view.choice === "INR"
        ? `US holdings are valued at ${own}. Invested uses the rate of each purchase.`
        : `Totals of both currencies are in rupees, at ${own}.`;
  }
  return text ? <p className="text-sm text-ink-muted">{text}</p> : null;
};

const Total: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="min-w-0">
    <dt className="text-sm font-semibold text-ink-muted">{label}</dt>
    <dd className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-lg font-semibold tabular-nums">{children}</dd>
  </div>
);

const SoldOut: React.FC<{
  sales: UnmatchedSale[];
  accountName: (sale: UnmatchedSale) => string;
  onSelectInstrument: (id: number) => void;
}> = ({ sales, accountName, onSelectInstrument }) => (
  <Card as="section" className="space-y-2 p-3.5">
    <h2 className="text-lg font-semibold">{unmatchedSectionTitle(sales)}</h2>
    <p className="text-sm text-ink-muted">
      Sold-out holdings whose units have no earlier purchase on record. No total counts them until the
      purchase is added.
    </p>
    <ul>
      {sales.map((sale) => (
        <li key={`${sale.event_id}-${sale.instrument_id}`} className="border-t border-rule py-2 text-sm">
          <Button
            variant="link"
            size="sm"
            className="h-auto! min-h-7 whitespace-normal! text-left"
            onClick={() => onSelectInstrument(sale.instrument_id)}
          >
            {sale.instrument_name}
          </Button>
          <div className="text-ink-muted">
            {eventTypeLabel(sale.event_type)} of{" "}
            {Number(sale.units).toLocaleString("en-IN", { maximumFractionDigits: 4 })} units on{" "}
            {formatDayMonth(sale.sell_date)} · {accountName(sale)} ·{" "}
            {sale.isin || (sale.kind ? instrumentKindLabel(sale.kind) : "")}
          </div>
          <div className="text-ink-muted">{sale.cause}</div>
        </li>
      ))}
    </ul>
  </Card>
);

/** What the family holds, by asset type: one row per holding, opening to one line per person. */
export const Positions: React.FC<{
  holdings: Holding[];
  unmatchedSales: UnmatchedSale[];
  panId: string;
  bucket: string;
  privacy: boolean;
  summary: HoldingsSummary | null;
  ownerByAccount: Map<number, string | null>;
  filter: PosFilter;
  onFilter: (filter: PosFilter) => void;
  selectedInstrumentId: number | null;
  onSelectInstrument: (id: number) => void;
}> = ({
  holdings,
  unmatchedSales,
  panId,
  bucket,
  privacy,
  summary,
  ownerByAccount,
  filter,
  onFilter,
  selectedInstrumentId,
  onSelectInstrument,
}) => {
  const view = useCurrency();
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<Sort>({ id: "value", desc: true });
  const [openIds, setOpenIds] = useState<ReadonlySet<number>>(new Set());
  const searchRef = useRef<HTMLInputElement>(null);
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const split = useLoaded<HoldingsV2Response>(`/api/holdings-v2?${qs}`, holdings);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || takesTyping(document.activeElement)) return;
      e.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const totals = useMemo(() => rowTotals(holdings, view), [holdings, view]);
  const rupeeValue = useMemo(
    () => rowTotals(holdings, { choice: "INR", usdRate: null }).netWorth,
    [holdings]
  );
  const latestRate = useMemo(
    () =>
      holdings
        .filter((h) => h.fx_rate && h.fx_rate_date)
        .sort((a, b) => b.fx_rate_date!.localeCompare(a.fx_rate_date!))[0],
    [holdings]
  );
  const groups = useMemo(() => {
    if (!split.data) return [];
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return groupRows(holdings, split.data.groups)
      .map(({ group, rows }) => ({
        group,
        rows: sorted(
          rows.filter(({ holding: h }) => {
            const gain = Number(shownFigure(h, "unrealized_gain", view) ?? 0);
            if (filter === "profit" && !(gain > 0)) return false;
            if (filter === "loss" && !(gain < 0)) return false;
            if (filter === "regular" && h.plan_type !== "regular") return false;
            return matches(h, words);
          }),
          sort,
          view
        ),
      }))
      .filter((g) => g.rows.length > 0);
  }, [split.data, holdings, search, filter, sort, view]);

  const accountName = (s: UnmatchedSale) =>
    accountNameWithOwner(s.account_label, ownerByAccount.get(s.account_id));
  const soldOut = unmatchedSales.filter((s) => !s.still_held);
  if (holdings.length === 0 && soldOut.length === 0) {
    return (
      <EmptyState title={bucket === "all" ? "No holdings yet" : `No ${bucketLabel(bucket)} yet`}>
        <p>Import a statement or add a transaction to see units, cost, value and returns here.</p>
      </EmptyState>
    );
  }

  const money = {
    currency: totals.currency,
    decimals: totals.currency === "INR" ? 0 : 2,
    privacy,
  };
  const shownCount = groups.reduce((n, g) => n + g.rows.length, 0);
  const columns = [...new Set<ColumnId>(["value", "name", ...groups.flatMap((g) => columnsOf(g.group.id))])];
  const filters: Array<{ value: PosFilter; label: string }> = [
    { value: "all", label: "All" },
    { value: "profit", label: "In profit" },
    { value: "loss", label: "In loss" },
    ...(holdings.some((h) => h.plan_type === "regular")
      ? [{ value: "regular" as const, label: "Regular plans" }]
      : []),
  ];

  return (
    <div className="space-y-5">
      {holdings.length > 0 && (
        <Card className="space-y-2 px-4 py-3">
          <dl className="grid grid-cols-1 gap-x-6 gap-y-3 min-[360px]:grid-cols-2 lg:grid-cols-4">
            <Total label="Value">
              <Money value={totals.netWorth} {...money} />
              <QualityBadge quality={summary?.market_value_quality} subject="Value" compact />
            </Total>
            <Total label="Invested">
              <Money value={totals.invested} {...money} />
              <QualityBadge quality={summary?.invested_quality} subject="Invested" compact />
            </Total>
            <Total label="Gain, not sold yet">
              <Money value={totals.gain} pct={totals.gainPct} signed showArrow wrapPct {...money} />
              <QualityBadge quality={summary?.gain_quality} subject="Gain" compact />
            </Total>
            <Total label="Holdings">{holdings.length}</Total>
          </dl>
          <RateNote holdings={holdings} rate={latestRate} />
          {holdings.some((h) => h.xirr_left_out_reasons?.includes("fd_snapshot_only")) && (
            <p className="text-sm text-ink-muted">
              Value includes fixed deposits with only a bank balance. Invested and gain leave them out.
            </p>
          )}
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="w-full md:max-w-xs">
          <Input
            ref={searchRef}
            type="text"
            aria-label="Search holdings"
            placeholder="Search holdings"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            icon={<Search />}
            end={
              search ? (
                <IconButton label="Clear search" size="sm" onClick={() => setSearch("")}>
                  <X />
                </IconButton>
              ) : undefined
            }
          />
        </div>
        <SegmentedControl label="Show holdings" value={filter} onValueChange={onFilter} items={filters} />
        <div className="md:hidden">
          <Select
            label="Sort holdings by"
            size="sm"
            value={`${sort.id}:${sort.desc ? "desc" : "asc"}`}
            onValueChange={(value) => {
              const [id, direction] = value.split(":");
              setSort({ id: id as ColumnId, desc: direction === "desc" });
            }}
            options={columns.flatMap((id) => [
              { value: `${id}:desc`, label: `${COLUMN_NAMES[id]} (${id === "name" ? "Z–A" : "high to low"})` },
              { value: `${id}:asc`, label: `${COLUMN_NAMES[id]} (${id === "name" ? "A–Z" : "low to high"})` },
            ])}
          />
        </div>
        {split.data && shownCount < holdings.length && (
          <span role="status" className="text-sm text-ink-muted">
            {shownCount} of {holdings.length} shown
          </span>
        )}
      </div>

      {split.failed && (
        <LoadError title="Holdings couldn't be loaded" message={split.failed} onRetry={split.retry} />
      )}
      {!split.failed && !split.data && (
        <p role="status" className="text-sm text-ink-muted">
          Loading holdings…
        </p>
      )}
      {split.data && holdings.length > 0 && shownCount === 0 && (
        <p className="text-base text-ink-muted">No holdings match.</p>
      )}
      {groups.map(({ group, rows }) => (
        <HoldingGroup
          key={group.id}
          group={group}
          rows={rows}
          totalValue={rupeeValue}
          pageRate={latestRate?.fx_rate ?? null}
          family={!panId}
          privacy={privacy}
          sort={sort}
          onSort={(id) =>
            setSort((now) => ({ id, desc: now.id === id ? !now.desc : id !== "name" && id !== "maturity" }))
          }
          openIds={openIds}
          onToggle={(id) =>
            setOpenIds((now) => {
              const next = new Set(now);
              if (!next.delete(id)) next.add(id);
              return next;
            })
          }
          selectedInstrumentId={selectedInstrumentId}
          onSelectInstrument={onSelectInstrument}
          accountName={accountName}
        />
      ))}
      {bucket === "rsus" && (
        <p className="text-sm text-ink-muted">
          Shares of any company you have an RSU vest from. Ones you bought yourself are counted too.
        </p>
      )}
      {bucket === "us_stocks" && (
        <UsWallet panId={panId} bucket={bucket} refreshToken={holdings} privacy={privacy} />
      )}
      {soldOut.length > 0 && (
        <SoldOut sales={soldOut} accountName={accountName} onSelectInstrument={onSelectInstrument} />
      )}
    </div>
  );
};
