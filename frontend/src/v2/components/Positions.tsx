import React, { useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { LoadError } from "./LoadError";
import type { PosFilter } from "../../components/holdings/HoldingsPositionsTab";
import { Button, Card, IconButton, Input, SegmentedControl, Select } from "../../components/ui";
import { Search, X } from "../../components/ui/icons";
import { useLoaded } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { useCurrency, usdRateText, type CurrencyView } from "../lib/currency";
import { holdingName } from "../lib/holdingName";
import { isStockBucket } from "../lib/holdingsView";
import { formatDayMonth } from "../../lib/istDate";
import { takesTyping } from "../../lib/keyboard";
import { eventTypeLabel, instrumentKindLabel } from "../../lib/labels";
import { bucketLabel } from "../lib/buckets";
import { accountNameWithOwner } from "../../lib/pan";
import { unmatchedSectionTitle } from "../../lib/unmatched";
import { COLUMN_NAMES, columnsOf, sortValue, type ColumnId } from "./holdingColumns";
import { HoldingGroup, type Sort } from "./HoldingGroup";
import { FundBand } from "./FundBand";
import { columnColour, fundChoice, type FundsBy } from "./fundParts";
import { FundTypeCard, FundTypeChoice } from "./FundTypes";
import {
  ALL_FUNDS,
  FUNDS_GROUP,
  rowTotals,
  shownFigure,
  type FundType,
  type Group,
  type Holding,
  type Row,
} from "./holdingFigures";
import { GroupCards, HoldingsHeadline } from "./HoldingsCards";
import Allocation, { byShare } from "./stockMoney/Allocation";
import { useGroupColours } from "./stockMoney/Drawing";
import { MOST } from "./stockMoney/drawings";

type HoldingsV2Response = components["schemas"]["HoldingsV2Response"];
type HoldingsSummary = components["schemas"]["HoldingsSummaryResponse"];
type UnmatchedSale = components["schemas"]["UnmatchedSaleDto"];

const LEFT_OVER: Omit<Group, "rows"> = { id: "other", label: "Other assets", prices_as_of: null, xirr: null };

/** Every holding once, in the server's groups. One it hasn't grouped yet still shows, at the end. */
function groupRows(
  holdings: Holding[],
  groups: Group[],
  types: FundType[]
): Array<{ group: Group; rows: Row[] }> {
  const typeOf = new Map<string, FundType>(types.map((t) => [t.id, t]));
  const left = new Map(holdings.map((h) => [h.instrument_id, h]));
  const out = groups.map((group) => ({
    group,
    rows: group.rows.flatMap((r): Row[] => {
      const holding = left.get(r.instrument_id);
      left.delete(r.instrument_id);
      return holding
        ? [{
            holding,
            hasUnits: r.has_units,
            deposit: r.deposit,
            people: r.people,
            gaps: r.gaps,
            manager: r.manager,
            fundType: typeOf.get(r.fund_type ?? "") ?? null,
            sharePct: r.share_pct,
          }]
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

const matches = ({ holding: h, fundType }: Row, words: string[]): boolean => {
  const text = [holdingName(h), h.name, h.full_name, h.isin, h.ticker, h.sub_category, fundType?.label]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return words.every((word) => text.includes(word));
};

/** The exchange rate behind the figures on the page, said once. */
function rateText(holdings: Holding[], rate: Holding | undefined, view: CurrencyView): string | null {
  const isForeign = (h: Holding) => (h.currency || "INR").toUpperCase() !== "INR";
  const foreign = holdings.some(isForeign);
  const rupees = holdings.some((h) => !isForeign(h));
  const own = rate?.fx_rate && rate.fx_rate_date
    ? `$1 = ₹${Number(rate.fx_rate).toFixed(2)} · ${formatDayMonth(rate.fx_rate_date)}`
    : null;
  if (view.choice === "USD" && view.usdRate) {
    if (rupees) {
      return `Rupee holdings and totals are converted at ${usdRateText(view.usdRate)}, also for past amounts.`;
    }
  } else if (foreign && own && (view.choice === "INR" || rupees)) {
    return view.choice === "INR"
      ? `US holdings are valued at ${own}. Invested uses the rate of each purchase.`
      : `Totals of both currencies are in rupees, at ${own}.`;
  }
  return null;
}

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
  /** The type or fund house that is on. Kept while a person who has none of it is chosen, who sees all funds. */
  fundType: string;
  onFundType: (id: string) => void;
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
  fundType,
  onFundType,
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
  const allGroups = useMemo(
    () => (split.data ? groupRows(holdings, split.data.groups, split.data.fund_types) : []),
    [split.data, holdings]
  );
  const funds = allGroups.find((g) => g.group.id === FUNDS_GROUP)?.rows;
  const fundTypes = useMemo(() => {
    const inGroup = new Set(funds?.map((r) => r.fundType?.id));
    const held = split.data?.fund_types.filter((t) => inGroup.has(t.id)) ?? [];
    return held.length > 1 ? held : [];
  }, [funds, split.data]);
  // The mutual funds tab filters by its columns, and has every fund, also one not grouped yet.
  const onlyFunds = bucket === FUNDS_GROUP;
  const [fundsBy, setFundsBy] = useRemembered<FundsBy>("funds_by", ["type", "house"], "type");
  const byColumn = useMemo(
    () => (onlyFunds ? fundChoice(allGroups.flatMap((g) => g.rows), fundsBy, fundType) : null),
    [onlyFunds, allGroups, fundsBy, fundType]
  );
  const type = onlyFunds ? null : (fundTypes.find((t) => t.id === fundType) ?? null);
  const chosen = byColumn?.chosen ?? type;
  const groups = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return allGroups
      .map(({ group, rows }) => ({
        group,
        rows: sorted(
          rows.filter((row) => {
            const h = row.holding;
            if (byColumn?.chosen && !byColumn.chosen.rows.includes(row)) return false;
            if (type && group.id === FUNDS_GROUP && row.fundType?.id !== type.id) return false;
            const gain = Number(shownFigure(h, "unrealized_gain", view) ?? 0);
            if (filter === "profit" && !(gain > 0)) return false;
            if (filter === "loss" && !(gain < 0)) return false;
            if (filter === "regular" && h.plan_type !== "regular") return false;
            return matches(row, words);
          }),
          sort,
          view
        ),
      }))
      // With no match in it, a fund type that is on still says so.
      .filter((g) => g.rows.length > 0 || (chosen && g.group.id === FUNDS_GROUP));
  }, [allGroups, search, filter, sort, view, chosen, byColumn, type]);

  const accountName = (s: UnmatchedSale) =>
    accountNameWithOwner(s.account_label, ownerByAccount.get(s.account_id));
  const soldOut = unmatchedSales.filter((s) => !s.still_held);
  const shares = useMemo(
    () => (isStockBucket(bucket) ? byShare(allGroups.flatMap((g) => g.rows)) : []),
    [bucket, allGroups]
  );
  const fundColumns = byColumn?.columns;
  const colours = useGroupColours(Math.min(shares.length, MOST));
  // Those past the last colour are one part of the chart, so they have its colour.
  const colourOf = useMemo(
    () =>
      new Map(
        fundColumns
          ? fundColumns.flatMap((p, i) => p.rows.map((r) => [r.holding.instrument_id, columnColour(p, i)] as const))
          : shares.map((r, i) => [r.holding.instrument_id, colours[Math.min(i, MOST - 1)]] as const)
      ),
    [fundColumns, shares, colours]
  );
  if (holdings.length === 0 && soldOut.length === 0) {
    return (
      <EmptyState title={bucket === "all" ? "No holdings yet" : `No ${bucketLabel(bucket)} yet`}>
        <p>Import a statement or add a transaction to see units, cost, value and returns here.</p>
      </EmptyState>
    );
  }

  const rate = rateText(holdings, latestRate, view);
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
      {holdings.length > 0 && isStockBucket(bucket) && (
        <Allocation
          of={bucketLabel(bucket)}
          count={holdings.length}
          rows={shares}
          colours={colours}
          totals={totals}
          xirr={split.data?.xirr ?? null}
          summary={summary}
          rate={rate}
          privacy={privacy}
          onSelect={onSelectInstrument}
        />
      )}
      {holdings.length > 0 && onlyFunds && (
        <FundBand
          holdings={holdings}
          choice={byColumn}
          loading={!split.data && !split.failed}
          onBy={(by) => {
            setFundsBy(by);
            onFundType(ALL_FUNDS);
          }}
          onChoose={onFundType}
          xirr={split.data?.xirr ?? null}
          summary={summary}
          rate={rate}
          privacy={privacy}
        />
      )}
      {holdings.length > 0 && !isStockBucket(bucket) && !onlyFunds && (
        <HoldingsHeadline
          totals={totals}
          count={holdings.length}
          xirr={split.data?.xirr ?? null}
          xirrFailed={split.failed !== null}
          summary={summary}
          balanceOnly={holdings.some((h) => h.xirr_left_out_reasons?.includes("fd_snapshot_only"))}
          rate={rate && <p className="text-sm text-ink-muted">{rate}</p>}
          privacy={privacy}
        />
      )}

      {allGroups.length > 1 && <GroupCards groups={allGroups} totalValue={rupeeValue} privacy={privacy} />}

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
      {split.data && holdings.length > 0 && groups.length === 0 && (
        <p className="text-base text-ink-muted">No holdings match.</p>
      )}
      {groups.map(({ group, rows }) => (
        <HoldingGroup
          key={group.id}
          group={group}
          rows={rows}
          only={group.id === FUNDS_GROUP ? chosen : null}
          choice={
            !onlyFunds && group.id === FUNDS_GROUP && funds && fundTypes.length > 0 ? (
              <>
                <FundTypeChoice
                  types={fundTypes}
                  count={funds.length}
                  elsewhere={allGroups.flatMap((g) => (g.group.id === group.id ? [] : g.rows)).filter((r) => r.fundType).length}
                  value={type?.id ?? ALL_FUNDS}
                  onChange={onFundType}
                />
                {type && <FundTypeCard group={group} rows={funds} type={type} privacy={privacy} />}
              </>
            ) : null
          }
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
          colours={fundColumns || shares.length > 1 ? colourOf : undefined}
        />
      ))}
      {bucket === "rsus" && (
        <p className="text-sm text-ink-muted">
          Shares of any company you have an RSU vest from. Ones you bought yourself are counted too.
        </p>
      )}
      {soldOut.length > 0 && (
        <SoldOut sales={soldOut} accountName={accountName} onSelectInstrument={onSelectInstrument} />
      )}
    </div>
  );
};
