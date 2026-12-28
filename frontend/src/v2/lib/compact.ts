import { fmtCompactInr as compactRupees } from "../../lib/overview";
import { compactUsd, fromRupees, OWN_CURRENCIES, rupeesShownIn, type CurrencyView } from "./currency";

/** An amount already in `currency`, short, such as a chart's axis label. */
export function fmtCompact(val: number, privacy: boolean, currency: "INR" | "USD"): string {
  if (currency === "INR") return compactRupees(val, privacy);
  return privacy ? "$••••" : `${val < 0 ? "−" : ""}$${compactUsd(Math.abs(val))}`;
}

/** A rupee amount, short, in the currency `view` shows rupees in. */
export function fmtCompactInr(
  val: number,
  privacy: boolean,
  view: CurrencyView = OWN_CURRENCIES
): string {
  return fmtCompact(fromRupees(val, view), privacy, rupeesShownIn(view));
}
