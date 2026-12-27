import React from "react";
import { formatDayMonth } from "../../lib/istDate";
import { useCurrency } from "../../lib/currency";
import { Money, type MoneyProps } from "./Money";

export interface DualMoneyProps extends Omit<MoneyProps, "currency"> {
  /** The same amount in the holding's own currency. Without it only the rupee figure shows. */
  native: string | null | undefined;
  nativePct?: string | null;
  nativeCurrency: string | null | undefined;
}

/**
 * A foreign holding's amount: its own currency first, with the rupee figure small under it. The
 * header's switch to rupees puts them the other way round. Both figures are real, never converted.
 */
export const DualMoney: React.FC<DualMoneyProps> = ({
  native,
  nativePct,
  nativeCurrency,
  ...rupees
}) => {
  const { choice } = useCurrency();
  const currency = (nativeCurrency || "INR").toUpperCase();
  if (currency === "INR" || native === null || native === undefined) {
    return <Money {...rupees} />;
  }
  const own: MoneyProps = { ...rupees, value: native, pct: nativePct, currency, decimals: 2 };
  // Switched to dollars, a holding in a third currency still leads with dollars.
  const ownFirst = choice === "original" || (choice === "USD" && currency === "USD");
  const [first, second] = ownFirst ? [own, rupees] : [rupees, own];
  return (
    <span className="inline-block">
      <span className="block">
        <Money {...first} keepCurrency={currency === "USD" || choice !== "USD"} />
      </span>
      <span className="block text-xs font-normal text-ink-muted">
        <Money
          {...second}
          keepCurrency
          showArrow={false}
          className={`${rupees.className ?? ""} !text-ink-muted`}
        />
      </span>
    </span>
  );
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
