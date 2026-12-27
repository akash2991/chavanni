import React from "react";
import type { CurrencySwitchState } from "../../hooks/useCurrencyChoice";
import {
  CurrencyContext,
  OWN_CURRENCIES,
  useCurrency,
  usdRateText,
  type CurrencyChoice,
} from "../../lib/currency";
import { Button, Popover, SegmentedControl } from "../ui";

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

/** Original · ₹ · $, for the top bar. A button that opens the same choice where there's no room. */
export const CurrencySwitch: React.FC<CurrencySwitchState> = ({ view, noRateReason, choose }) => {
  const rate = view.usdRate ? usdRateText(view.usdRate) : noRateReason ?? "";
  const control = (fill: boolean) => (
    <SegmentedControl
      label="Show amounts in"
      size="sm"
      fill={fill}
      value={view.choice}
      onValueChange={choose}
      items={[
        { value: "original", label: "Original" },
        { value: "INR", label: symbolLabel("₹", "Rupees") },
        { value: "USD", label: symbolLabel("$", "US dollars"), disabled: !view.usdRate },
      ]}
    />
  );
  return (
    <>
      <div className="hidden min-[1440px]:block shrink-0" title={`${ABOUT[view.choice]} ${rate}`}>
        {control(false)}
        <span className="sr-only">{rate}</span>
      </div>
      <div className="min-[1440px]:hidden shrink-0">
        <Popover
          title="Show amounts in"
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
            {control(true)}
            <p>{ABOUT[view.choice]}</p>
            <p className={view.usdRate ? undefined : "text-warning"}>{rate}</p>
          </div>
        </Popover>
      </div>
    </>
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
