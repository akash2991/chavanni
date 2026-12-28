import { createContext, useContext } from "react";
import { formatDayMonth } from "../../lib/istDate";

/** What the header switch asks for: each amount's own currency, or everything in one. */
export type CurrencyChoice = "original" | "INR" | "USD";

export interface UsdRate {
  /** Rupees for one dollar. */
  rate: number;
  date: string;
  source: string;
}

export interface CurrencyView {
  choice: CurrencyChoice;
  usdRate: UsdRate | null;
}

/** No conversion. Also what a screen gets when it must ignore the switch. */
export const OWN_CURRENCIES: CurrencyView = { choice: "original", usdRate: null };

/** Display only: saved amounts, and what is sent to the server, stay in their own currency. */
export const CurrencyContext = createContext<CurrencyView>(OWN_CURRENCIES);

export const useCurrency = (): CurrencyView => useContext(CurrencyContext);

/** "$1 = ₹92.48 · SBI · 23 Dec" */
export function usdRateText({ rate, source, date }: UsdRate): string {
  return `$1 = ₹${rate.toFixed(2)} · ${source} · ${formatDayMonth(date)}`;
}

/** The currency rupee amounts are shown in. */
export const rupeesShownIn = (view: CurrencyView): "INR" | "USD" =>
  view.choice === "USD" && view.usdRate ? "USD" : "INR";

export const rupeeSymbol = (view: CurrencyView): "₹" | "$" =>
  rupeesShownIn(view) === "USD" ? "$" : "₹";

/** A rupee amount in the currency rupees are shown in. */
export const fromRupees = (amount: number, view: CurrencyView): number =>
  rupeesShownIn(view) === "USD" ? amount / view.usdRate!.rate : amount;

/** The same amount in a sentence, with its sign and to the whole rupee. */
export function rupeeText(value: string, privacy: boolean, view: CurrencyView): string {
  if (privacy) return tableRupees(value, privacy, view);
  const amount = rupeesShownIn(view) === "USD" ? value : Math.round(Number(value));
  return `${rupeeSymbol(view)}${tableRupees(amount, privacy, view)}`;
}

/** The amount as the switch asks for it. Only rupees and dollars have a rate. */
export function convertAmount(
  amount: number,
  currency: string,
  view: CurrencyView
): { amount: number; currency: string; converted: boolean } {
  if (currency === "INR" && rupeesShownIn(view) === "USD") {
    return { amount: fromRupees(amount, view), currency: "USD", converted: true };
  }
  if (currency === "USD" && view.choice === "INR" && view.usdRate) {
    return { amount: amount * view.usdRate.rate, currency: "INR", converted: true };
  }
  return { amount, currency, converted: false };
}

/** Whether a holding's own foreign figure is shown, and not its rupees. */
export const showsNative = (currency: string | null | undefined, view: CurrencyView): boolean => {
  const own = (currency || "INR").toUpperCase();
  return own !== "INR" && (view.choice === "original" || view.choice === own);
};

/** For a chart of past rupee amounts: says that its dollars use today's rate, not each day's. */
export const pastAmountsNote = (view: CurrencyView): string =>
  rupeesShownIn(view) === "USD" ? " · Approximate dollars, converted at today's rate" : "";

/** Dollars, short: $1.2M, $45.3K, $850. */
export function compactUsd(abs: number): string {
  if (abs >= 999_950_000) return `${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 999_950) return `${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 999.5) return `${(abs / 1e3).toFixed(1)}K`;
  return abs.toFixed(abs >= 100 || Number.isInteger(abs) ? 0 : 2);
}

/** A rupee amount for a chart's data table, whose column heading gives the currency. */
export function tableRupees(
  value: string | number,
  privacy: boolean,
  view: CurrencyView
): string {
  if (privacy) return `${rupeeSymbol(view)} •••••`;
  const amount = fromRupees(Number(value), view);
  return rupeesShownIn(view) === "USD"
    ? amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : amount.toLocaleString("en-IN");
}
