import React, { useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import { EmptyState } from "../../components/common/EmptyState";
import { LoadError } from "./LoadError";
import type { PosFilter } from "../../components/holdings/HoldingsPositionsTab";
import { Button, Card, IconButton, Input, SegmentedControl, Select } from "../../components/ui";
import { Search, X } from "../../components/ui/icons";
import { useLoaded } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { useCurrency, type CurrencyView } from "../lib/currency";
import { holdingName } from "../lib/holdingName";
import { isStockBucket } from "../lib/holdingsView";
import { latestRate, rateText } from "../lib/rateText";
import { formatDayMonth } from "../../lib/istDate";
import { takesTyping } from "../../lib/keyboard";
import { eventTypeLabel, instrumentKindLabel } from "../../lib/labels";
import { bucketLabel, FUNDS_BUCKET, hasPrices } from "../lib/buckets";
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
  RUPEES,
  shownFigure,
  totalsFor,
  type FundType,
  type Group,
  type Holding,
  type Row,
} from "./holdingFigures";
import { GroupCards, HoldingsHeadline, openGroup } from "./HoldingsCards";
import Allocation, { byShare } from "./stockMoney/Allocation";
import { useGroupColours } from "./stockMoney/Drawing";
import { MOST } from "./stockMoney/drawings";

type HoldingsV2Response = components["schemas"]["HoldingsV2Response"];
type HoldingsSummary = components["schemas"]["HoldingsSummaryResponse"];
type UnmatchedSale = components["schemas"]["UnmatchedSaleDto"];

const LEFT_OVER: Omit<Group, "rows"> = { id: "other", label: "Other assets", prices_as_of: null, xirr: null, spent_dollars_gain: null, totals: null, principal: null, interest: null };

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

const Rate: React.FC<{ holdings: Holding[] }> = ({ holdings }) => {
  const rate = rateText(holdings, useCurrency());
  return rate && <p className="text-sm text-ink-muted">{rate}</p>;
};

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
  /**
   * On a long page of every type: the figures of each type, or the list of holdings. Both when left out.
   * `head` is the totals alone, for the other views of the page.
   */
  part?: "types" | "list" | "head";
  /** The views of the page, which go under the totals of every type so the totals stay first. */
  strip?: React.ReactNode;
  /** Opens the list from the figures of each type. */
  onList?: () => void;
}> = ({
  holdings,
  unmatchedSales,
  panId,
  bucket,
  privacy,
  summary,
  ownerByAccount,
  filter: chosenFilter,
  onFilter,
  fundType,
  onFundType,
  selectedInstrumentId,
  onSelectInstrument,
  part,
  strip,
  onList,
}) => {
  const showTypes = part !== "list" && part !== "head";
  const showList = part !== "types" && part !== "head";
  const view = useCurrency();
  // One chosen on another type stays chosen there.
  const filter = hasPrices(bucket) ? chosenFilter : "all";
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<Sort>({ id: "value", desc: true });
  const [openIds, setOpenIds] = useState<ReadonlySet<number>>(new Set());
  const searchRef = useRef<HTMLInputElement>(null);
  // A type pressed among the figures: its holdings are in the list, so that opens first.
  const [wanted, setWanted] = useState<string | null>(null);
  const toList = (groupId: string) => {
    setWanted(groupId);
    onList?.();
  };
  useEffect(() => {
    if (part !== "list" || !wanted) return;
    openGroup(wanted);
    setWanted(null);
  }, [part, wanted]);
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

  const added = split.data?.totals ?? summary?.totals;
  const totals = useMemo(() => totalsFor(holdings, view, added), [holdings, view, added]);
  const rupeeValue = useMemo(() => totalsFor(holdings, RUPEES, added).netWorth, [holdings, added]);
  const pageRate = useMemo(() => latestRate(holdings)?.fx_rate ?? null, [holdings]);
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
  const onlyFunds = bucket === FUNDS_BUCKET;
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
    // With the strip inside, this box is left out of the layout, so the strip stays in reach over the whole page.
    <div className={strip ? "contents space-y-5" : "space-y-5"}>
      {holdings.length > 0 && isStockBucket(bucket) && (
        <Allocation
          of={bucketLabel(bucket)}
          rows={shares}
          colours={colours}
          privacy={privacy}
          onSelect={onSelectInstrument}
        />
      )}
      {holdings.length > 0 && onlyFunds && (
        <FundBand
          holdings={holdings}
          totalValue={rupeeValue}
          choice={byColumn}
          loading={!split.data && !split.failed}
          onBy={(by) => {
            setFundsBy(by);
            onFundType(ALL_FUNDS);
          }}
          onChoose={onFundType}
          privacy={privacy}
        />
      )}
      {/* An asset type has its figures at the top of its page. */}
      {holdings.length > 0 && bucket === "all" && (
        <HoldingsHeadline
          totals={totals}
          count={holdings.length}
          xirr={split.data?.xirr ?? null}
          xirrFailed={split.failed !== null}
          summary={summary}
          balanceOnly={holdings.some((h) => h.xirr_left_out_reasons?.includes("fd_snapshot_only"))}
          rate={<Rate holdings={holdings} />}
          privacy={privacy}
        />
      )}

      {strip}

      {showTypes && allGroups.length > 1 && (
        <GroupCards groups={allGroups} totalValue={rupeeValue} privacy={privacy} onOpen={part === "types" ? toList : undefined} />
      )}

      {showList && <div className="flex flex-wrap items-center gap-2">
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
        {hasPrices(bucket) && <SegmentedControl label="Show holdings" value={filter} onValueChange={onFilter} items={filters} />}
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
      </div>}

      {split.failed && (
        <LoadError title="Holdings couldn't be loaded" message={split.failed} onRetry={split.retry} />
      )}
      {part !== "head" && !split.failed && !split.data && (
        <p role="status" className="text-sm text-ink-muted">
          Loading holdings…
        </p>
      )}
      {showList && split.data && holdings.length > 0 && groups.length === 0 && (
        <p className="text-base text-ink-muted">No holdings match.</p>
      )}
      {showList && groups.map(({ group, rows }) => (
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
          pageRate={pageRate}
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
