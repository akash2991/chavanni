import type { components } from "../../api/schema";
import { showsNative, type CurrencyView } from "../lib/currency";
import { holdingTotals, type HoldingsTotals, type HoldingTotalsInput } from "../../lib/holdingsTotals";

export type Holding = components["schemas"]["HoldingDto"];
export type Person = components["schemas"]["HoldingPersonDto"];
export type Deposit = components["schemas"]["DepositFiguresDto"];
export type FundType = components["schemas"]["FundTypeDto"];
export type Xirr = components["schemas"]["ReturnDto"];
/** `xirr` is null for holdings the server hasn't grouped yet. */
export type Group = Omit<components["schemas"]["HoldingGroupDto"], "xirr"> & { xirr: Xirr | null };
/** The fund type that is on. `ALL_FUNDS` shows every fund. */
export const ALL_FUNDS = "all";
export const FUNDS_GROUP = "mutual_funds";
export const groupTitleId = (groupId: string) => `holdings-${groupId}`;

/** A holding with what `/api/holdings-v2` adds to it. */
export interface Row {
  holding: Holding;
  hasUnits: boolean;
  deposit: Deposit | null;
  people: Person[];
  gaps: Record<string, string>;
  /** Who runs a PMS account. */
  manager?: string | null;
  /** What kind of mutual fund it is; null for anything else. */
  fundType?: FundType | null;
  /** Share of everything in view; null without a price. */
  sharePct?: string | null;
}

/** The amounts a holding and one person's part of it both have. */
export type Amounts = Pick<
  Holding,
  | "avg_cost"
  | "cost_basis"
  | "market_value"
  | "unrealized_gain"
  | "unrealized_gain_pct"
  | "native_avg_cost"
  | "native_cost_basis"
  | "native_market_value"
  | "native_unrealized_gain"
  | "native_unrealized_gain_pct"
  | "xirr_pct"
  | "xirr_annualised"
  | "xirr_note"
>;

type Figure = "avg_cost" | "cost_basis" | "market_value" | "unrealized_gain" | "latest_price";

/** The figure as the currency switch shows it, before any conversion. */
export function shownFigure(h: Holding, figure: Figure, view: CurrencyView): string | null {
  const native = showsNative(h.currency, view) ? h[`native_${figure}`] : null;
  return native ?? h[figure];
}

/** The rows' own currency when all of them share one foreign currency that is on show; else INR. */
function totalsCurrency(rows: readonly Holding[], view: CurrencyView): string {
  const [first, ...others] = new Set(rows.map((h) => (h.currency || "INR").toUpperCase()));
  return first && others.length === 0 && showsNative(first, view) ? first : "INR";
}

/**
 * The server leaves a gain out where value less cost isn't one: a flat still at the price paid would
 * show its stamp duty as a loss. The total then covers the others.
 */
function totalsOf(rows: readonly HoldingTotalsInput[]): HoldingsTotals {
  const { gain, gainPct } = holdingTotals(rows.filter((r) => r.unrealized_gain !== null));
  return { ...holdingTotals(rows), gain, gainPct };
}

export function rowTotals(
  rows: readonly Holding[],
  view: CurrencyView
): HoldingsTotals & { currency: string } {
  const currency = totalsCurrency(rows, view);
  if (currency === "INR") return { ...totalsOf(rows), currency };
  return {
    ...totalsOf(
      rows.map((h) => ({
        cost_basis: h.native_cost_basis ?? null,
        market_value: h.native_market_value ?? null,
        unrealized_gain: h.native_unrealized_gain ?? null,
      }))
    ),
    currency,
  };
}

/** Adds what is known; null when nothing is. */
export function sumKnown(values: ReadonlyArray<string | null | undefined>): number | null {
  const known = values.filter((v): v is string => v !== null && v !== undefined);
  return known.length > 0 ? known.reduce((sum, v) => sum + Number(v), 0) : null;
}

/** First names, unless two people share one. */
export function shortNames(labels: readonly string[]): string[] {
  const first = labels.map((l) => l.trim().split(/\s+/)[0]);
  return labels.map((label, i) => (first.filter((f) => f === first[i]).length > 1 ? label : first[i]));
}
