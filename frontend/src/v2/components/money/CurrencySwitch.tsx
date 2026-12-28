import React from "react";
import type { CurrencySwitchState } from "../../hooks/useCurrencyChoice";
import {
  CurrencyContext,
  OWN_CURRENCIES,
  useCurrency,
  usdRateText,
  type CurrencyChoice,
} from "../../lib/currency";
import { Button, Popover, SegmentedControl } from "../../../components/ui";

const ABOUT: Record<CurrencyChoice, string> = {
  original: "Indian holdings in rupees, US holdings in dollars. Totals of both are in rupees.",
  INR: "Everything in rupees.",
  USD: "Everything in dollars. US holdings show their own dollar figures; the rest is converted.",
};

const SHORT: Record<CurrencyChoice, string> = { original: "₹/$", INR: "₹", USD: "$" };
const NAMES: Record<CurrencyChoice, string> = {
  original: "original currencies",
  INR: "rupees",
  USD: "US dollars",
};

const symbolLabel = (symbol: string, name: string) => (
  <>
    <span aria-hidden="true">{symbol}</span>
    <span className="sr-only">{name}</span>
  </>
);

/** Original · ₹ · $ in a full-width row, or a button that opens the same choice where there's no room. */
export const CurrencySwitch: React.FC<
  CurrencySwitchState & { layout: "row" | "button"; side?: "bottom" | "right" }
> = ({ view, noRateReason, choose, layout, side }) => {
  const rate = view.usdRate ? usdRateText(view.usdRate) : noRateReason ?? "";
  const control = (
    <SegmentedControl
      label="Show amounts in"
      size="sm"
      // The full width, with more of it for the longer word than for the two signs.
      className="w-full *:grow"
      value={view.choice}
      onValueChange={choose}
      items={[
        { value: "original", label: "Original" },
        { value: "INR", label: symbolLabel("₹", "Rupees") },
        { value: "USD", label: symbolLabel("$", "US dollars"), disabled: !view.usdRate },
      ]}
    />
  );
  if (layout === "row") {
    return (
      <div title={`${ABOUT[view.choice]} ${rate}`}>
        {control}
        <span className="sr-only">{rate}</span>
      </div>
    );
  }
  return (
    <Popover
      title="Show amounts in"
      side={side}
      align="end"
      trigger={
        <Button
          size="sm"
          title={`Change the currency amounts are shown in. ${rate}`}
          aria-label={`Currency: ${NAMES[view.choice]}`}
        >
          {SHORT[view.choice]}
        </Button>
      }
    >
      <div className="space-y-2">
        {control}
        <p>{ABOUT[view.choice]}</p>
        <p className={view.usdRate ? undefined : "text-warning"}>{rate}</p>
      </div>
    </Popover>
  );
};

/** A screen whose amounts must not be converted. The note says so while the switch is in use. */
export const KeepsCurrency: React.FC<{ note?: string; children: React.ReactNode }> = ({
  note,
  children,
}) => {
  const { choice } = useCurrency();
  return (
    <>
      {note && choice !== "original" && (
        <p role="note" className="mb-3 text-sm text-ink-muted">
          {note}
        </p>
      )}
      <CurrencyContext.Provider value={OWN_CURRENCIES}>{children}</CurrencyContext.Provider>
    </>
  );
};
