import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import { usdRateText, type CurrencyView } from "./currency";

type Holding = components["schemas"]["HoldingDto"];

/** The newest exchange rate any of these holdings is valued at. */
export const latestRate = (holdings: Holding[]): Holding | undefined =>
  holdings
    .filter((h) => h.fx_rate && h.fx_rate_date)
    .sort((a, b) => b.fx_rate_date!.localeCompare(a.fx_rate_date!))[0];

/** The exchange rate behind the figures on the page, said once. */
export function rateText(holdings: Holding[], view: CurrencyView): string | null {
  const rate = latestRate(holdings);
  const isForeign = (h: Holding) => (h.currency || "INR").toUpperCase() !== "INR";
  const foreign = holdings.some(isForeign);
  const rupees = holdings.some((h) => !isForeign(h));
  const own = rate
    ? `$1 = ₹${Number(rate.fx_rate).toFixed(2)} · ${formatDayMonth(rate.fx_rate_date!)}`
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
