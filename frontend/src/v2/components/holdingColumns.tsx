import React from "react";
import { InfoTip } from "../../components/common/InfoTip";
import { DualMoney, FxRateNote } from "./money/DualMoney";
import { Money, ReturnBadge } from "../../components/money/Money";
import { formatUnits } from "../../lib/units";
import type { CurrencyView } from "../lib/currency";
import { missingFigureNeed } from "../../lib/holdingsPanel";
import { formatDayMonth } from "../../lib/istDate";
import { maskInrText } from "../../lib/privacy";
import { shownFigure, type Amounts, type Deposit, type Group, type Row } from "./holdingFigures";

export type ColumnId =
  | "name"
  | "weight"
  | "units"
  | "avg_cost"
  | "price"
  | "invested"
  | "principal"
  | "rate"
  | "maturity"
  | "interest"
  | "as_of"
  | "value"
  | "gain"
  | "xirr";

const TRADED: ColumnId[] = ["value", "weight", "gain", "xirr", "units", "avg_cost", "price", "invested"];

const COLUMNS: Record<string, ColumnId[]> = {
  epf: ["value", "weight", "gain", "xirr", "invested"],
  ppf: ["value", "weight", "gain", "xirr", "invested"],
  pms: ["as_of", "value", "weight", "gain", "xirr", "invested"],
  property: ["value", "weight", "gain", "xirr", "invested"],
  fixed_deposits: ["weight", "principal", "rate", "maturity", "interest", "value"],
  cash: ["weight", "as_of", "value"],
};

export const columnsOf = (groupId: string): ColumnId[] => COLUMNS[groupId] ?? TRADED;

/** Those a table keeps for an open row, so that a closed one is quick to read. */
const INSIDE: readonly ColumnId[] = ["units", "avg_cost", "price", "invested"];
export const tableColumns = (groupId: string): ColumnId[] => columnsOf(groupId).filter((id) => !INSIDE.includes(id));
export const insideColumns = (groupId: string): ColumnId[] => columnsOf(groupId).filter((id) => INSIDE.includes(id));

/** Funds and NPS schemes have a NAV where a share has a price. */
export const hasNavs = (groupId: string): boolean => groupId === "mutual_funds" || groupId === "nps";

export const COLUMN_NAMES: Record<ColumnId, string> = {
  name: "Holding",
  weight: "Share",
  units: "Units",
  avg_cost: "Average cost",
  price: "Price",
  invested: "Invested",
  principal: "Principal",
  rate: "Rate",
  maturity: "Matures",
  interest: "Interest so far",
  as_of: "As of",
  value: "Value",
  gain: "Gain",
  xirr: "XIRR",
};

export function columnHeading(id: ColumnId, groupId: string): React.ReactNode {
  if (id === "price" && hasNavs(groupId)) {
    return (
      <span className="inline-flex items-center gap-1">
        NAV
        <InfoTip
          label="NAV"
          ariaLabel="What NAV means"
          explanation="Net asset value: the price of one unit of the fund, set once each working day from what the fund owns."
        />
      </span>
    );
  }
  if (id === "xirr") {
    return (
      <span className="inline-flex items-center gap-1">
        XIRR
        <InfoTip term="XIRR" />
      </span>
    );
  }
  if (id === "as_of" && groupId === "pms") return "Value entered for";
  return COLUMN_NAMES[id];
}

/** What a column sorts by. Null is not known, and stays last either way. */
export function sortValue(id: ColumnId, row: Row, name: string, view: CurrencyView): number | string | null {
  const h = row.holding;
  const number = (v: string | null | undefined) => (v === null || v === undefined ? null : Number(v));
  switch (id) {
    case "name":
      return name.toLowerCase();
    case "units":
      return row.hasUnits ? Number(h.units) : null;
    case "avg_cost":
      return row.hasUnits ? number(shownFigure(h, "avg_cost", view)) : null;
    case "price":
      return row.hasUnits ? number(shownFigure(h, "latest_price", view)) : null;
    case "invested":
      return number(shownFigure(h, "cost_basis", view));
    case "gain":
      return number(shownFigure(h, "unrealized_gain", view));
    case "principal":
      return number(row.deposit?.principal);
    case "rate":
      return number(row.deposit?.rate_pct);
    case "interest":
      return number(row.deposit?.interest);
    case "maturity":
      return row.deposit?.maturity_date ?? null;
    case "as_of":
      return h.price_date;
    case "xirr":
      return number(h.xirr_pct);
    case "weight":
    case "value":
      return number(shownFigure(h, "market_value", view));
  }
}

const Missing: React.FC<{ why?: string }> = ({ why }) => (
  <span className="text-ink-muted" title={why}>
    —
  </span>
);

const noGainNote = (row: Row): string =>
  row.holding.us_wallet && row.holding.market_value !== null
    ? "Its cost in rupees isn't known"
    : `Needs ${missingFigureNeed(row.holding)}: not guessed`;

export interface CellContext {
  row: Row;
  group: Pick<Group, "id" | "prices_as_of">;
  /** The whole portfolio's value in rupees, for the weight. */
  totalValue: number | null;
  /** Paisa and cents too, so that lines under a holding can be added up. */
  exact: boolean;
  /** In a table: keep room for the percentage and "p.a.", so the figures line up row to row. */
  inColumn: boolean;
  privacy: boolean;
}

/** The holding's own figure in a column, or one person's when their part is given. */
export function cell(
  id: ColumnId,
  { row, group, totalValue, exact, inColumn, privacy }: CellContext,
  person?: { amounts: Amounts; units: string | null; deposit: Deposit | null }
): React.ReactNode {
  const h = row.holding;
  const amounts = person?.amounts ?? h;
  const deposit = person ? person.deposit : row.deposit;
  const units = person ? person.units : h.units;
  const decimals = exact ? 2 : 0;
  switch (id) {
    case "weight": {
      if (person) return null;
      if (h.market_value === null) {
        return <Missing why={`Needs ${missingFigureNeed(h)}: share unavailable`} />;
      }
      if (!totalValue || totalValue <= 0) return <Missing why="The total value is ₹0" />;
      return `${((Number(h.market_value) / totalValue) * 100).toFixed(1)}%`;
    }
    case "units":
      return row.hasUnits && units !== null ? formatUnits(units, exact ? 4 : 3) : <Missing />;
    case "avg_cost":
      return row.hasUnits ? (
        <DualMoney
          value={amounts.avg_cost}
          native={amounts.native_avg_cost}
          nativeCurrency={h.currency}
          privacy={privacy}
          decimals={2}
        />
      ) : (
        <Missing />
      );
    case "price":
      if (person) return null;
      if (!row.hasUnits) return <Missing />;
      return (
        <>
          <DualMoney
            value={h.latest_price}
            native={h.native_latest_price}
            nativeCurrency={h.currency}
            privacy={privacy}
            decimals={2}
          />
          {h.price_date && group.prices_as_of && h.price_date < group.prices_as_of && (
            <div className="text-xs text-ink-muted whitespace-nowrap">{formatDayMonth(h.price_date)}</div>
          )}
        </>
      );
    case "invested":
      return (
        <>
          <DualMoney
            value={amounts.cost_basis}
            native={amounts.native_cost_basis}
            nativeCurrency={h.currency}
            privacy={privacy}
            decimals={decimals}
          />
          {!person && Number(h.bonus_stripping_adjustment ?? "0") > 0 && (
            <div
              className="text-xs text-ink-muted"
              title={
                (privacy && h.bonus_stripping_note
                  ? maskInrText(h.bonus_stripping_note)
                  : h.bonus_stripping_note) ?? "Bonus-stripping adjustment added to tax cost"
              }
            >
              +<Money value={h.bonus_stripping_adjustment} privacy={privacy} decimals={2} /> tax adjustment
            </div>
          )}
        </>
      );
    case "value":
      return (
        <span className={person ? undefined : "font-semibold"}>
          <DualMoney
            value={amounts.market_value}
            native={amounts.native_market_value}
            nativeCurrency={h.currency}
            privacy={privacy}
            decimals={decimals}
          />
        </span>
      );
    case "gain":
      return amounts.unrealized_gain === null && amounts.native_unrealized_gain == null ? (
        <Missing why={person ? "The cost or price isn't known" : noGainNote(row)} />
      ) : (
        <DualMoney
          value={amounts.unrealized_gain}
          native={amounts.native_unrealized_gain}
          nativePct={amounts.native_unrealized_gain_pct}
          nativeCurrency={h.currency}
          pct={amounts.unrealized_gain_pct}
          privacy={privacy}
          decimals={decimals}
          signed
          showArrow
          inColumn={inColumn}
        />
      );
    case "xirr":
      return (
        <ReturnBadge
          kind="XIRR"
          ratePct={amounts.xirr_pct}
          annualised={amounts.xirr_annualised}
          leftOutNote={amounts.xirr_note}
          compact
          inColumn={inColumn}
        />
      );
    case "principal":
      return <Money value={deposit?.principal} privacy={privacy} decimals={decimals} />;
    case "interest":
      return deposit?.interest ? (
        <Money value={deposit.interest} privacy={privacy} decimals={decimals} />
      ) : (
        <Missing why="No interest is recorded for this deposit" />
      );
    case "rate":
      return deposit?.rate_pct ? `${deposit.rate_pct}%` : <Missing why="No rate is saved" />;
    case "maturity":
      return deposit?.maturity_date ? (
        <span className="whitespace-nowrap">{formatDayMonth(deposit.maturity_date)}</span>
      ) : (
        <Missing why="No maturity date is saved" />
      );
    case "as_of":
      return h.price_date && !person ? formatDayMonth(h.price_date) : null;
    case "name":
      return null;
  }
}

/** A holding's own rate, only where it isn't the one named at the top of the page. */
export const OtherRate: React.FC<{ row: Row; pageRate: string | null; inRupees: boolean }> = ({
  row: { holding: h },
  pageRate,
  inRupees,
}) =>
  inRupees && h.fx_rate && h.fx_rate !== pageRate ? (
    <FxRateNote currency={h.currency} rate={h.fx_rate} date={h.fx_rate_date} />
  ) : null;
