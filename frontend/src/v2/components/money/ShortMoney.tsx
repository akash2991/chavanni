import React from "react";
import { convertAmount, showsNative, useCurrency } from "../../lib/currency";
import { DualMoney, type DualMoneyProps } from "./DualMoney";

type ShortMoneyProps = Omit<DualMoneyProps, "native" | "nativeCurrency" | "compact"> &
  Partial<Pick<DualMoneyProps, "native" | "nativeCurrency">> & {
    /** The keyboard stops at it, and a tap reaches it. Leave out where a button beside it opens the exact amount. */
    reach?: boolean;
  };

/** Upstream's short amount, "₹3.52 Cr". The exact one shows on hover, on focus and after a tap, and is what a screen reader says. */
export const ShortMoney: React.FC<ShortMoneyProps> = ({ native, nativeCurrency, reach = false, ...rupees }) => {
  const view = useCurrency();
  const money = { ...rupees, native, nativeCurrency };
  const { amount, currency } = convertAmount(Number(rupees.value ?? 0), "INR", view);
  const own = native != null && showsNative(nativeCurrency, view);
  // From where `Money` shortens an amount. One in a holding's own dollars it never does.
  const isShort = !rupees.privacy && !own && Math.abs(amount) >= (currency === "INR" ? 1e5 : 1e4);
  if (!isShort) return <DualMoney {...money} />;
  return (
    <span className="group/short rounded-field" tabIndex={reach ? 0 : undefined}>
      <span aria-hidden className={reach ? "group-focus/short:hidden" : undefined}>
        <DualMoney {...money} compact />
      </span>
      <span className={`sr-only ${reach ? "group-focus/short:not-sr-only" : ""}`}>
        <DualMoney {...money} />
      </span>
    </span>
  );
};
