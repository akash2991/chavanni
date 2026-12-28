import React from "react";
import { formatDayMonth } from "../../../lib/istDate";
import { showsNative, useCurrency } from "../../lib/currency";
import { Money, type MoneyProps } from "../../../components/money/Money";

export interface DualMoneyProps extends Omit<MoneyProps, "currency"> {
  /** The same amount in the holding's own currency. Without it only the rupee figure shows. */
  native: string | null | undefined;
  nativePct?: string | null;
  nativeCurrency: string | null | undefined;
}

/**
 * A foreign holding's amount in one currency: its own, or rupees when the header's switch asks for
 * them. Both figures come from the server; neither is converted here.
 */
export const DualMoney: React.FC<DualMoneyProps> = ({
  native,
  nativePct,
  nativeCurrency,
  ...rupees
}) => {
  const view = useCurrency();
  if (!nativeCurrency || native === null || native === undefined) return <Money {...rupees} />;
  if (showsNative(nativeCurrency, view)) {
    return <Money {...rupees} value={native} pct={nativePct} currency={nativeCurrency} decimals={2} />;
  }
  if (rupees.value === null || rupees.value === undefined) {
    return (
      <span className="text-ink-muted whitespace-nowrap" title="No rupee amount: an exchange rate is missing">
        —
      </span>
    );
  }
  return <Money {...rupees} />;
};

/** The exchange rate a foreign holding's rupee figures use: "$1 = ₹92.48 · 23 Dec". */
export const FxRateNote: React.FC<{
  currency: string | null | undefined;
  rate: string | null | undefined;
  date: string | null | undefined;
}> = ({ currency, rate, date }) => {
  if (!rate || !date) return null;
  return (
    <span className="block text-2xs font-normal text-ink-muted whitespace-nowrap">
      <Money value="1" currency={currency ?? undefined} privacy={false} keepCurrency /> ={" "}
      <Money value={rate} privacy={false} decimals={2} keepCurrency /> · {formatDayMonth(date)}
    </span>
  );
};
