import React from "react";
import { compactUsd, convertAmount, useCurrency, usdRateText } from "../../v2/lib/currency";

export function formatIndianNumber(
  num: number,
  options: { decimals?: number; compact?: boolean } = {}
): string {
  const decimals = options.decimals ?? 0;
  const abs = Math.abs(num);

  if (options.compact) {
    if (abs >= 1e7) {
      return `${(abs / 1e7).toFixed(2)} Cr`;
    }
    if (abs >= 1e5) {
      return `${(abs / 1e5).toFixed(2)} L`;
    }
  }

  return abs.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export interface MoneyProps {
  value: string | number | null | undefined;
  privacy: boolean;
  compact?: boolean;
  decimals?: number;
  signed?: boolean;
  showArrow?: boolean;
  pct?: string | number | null;
  /** Let the percentage move to its own line when the amount is too wide for one line. */
  wrapPct?: boolean;
  /** In a table column: give the percentage a fixed width, so the amounts line up row to row. */
  inColumn?: boolean;
  currency?: string;
  /** Never convert, whatever the header's currency switch says. */
  keepCurrency?: boolean;
  neutralZero?: boolean;
  className?: string;
}

export const Money: React.FC<MoneyProps> = ({
  value,
  privacy,
  compact = false,
  decimals = 0,
  signed = false,
  showArrow = false,
  pct,
  wrapPct = false,
  inColumn = false,
  currency = "INR",
  keepCurrency = false,
  neutralZero = false,
  className = "",
}) => {
  const view = useCurrency();
  if (value === null || value === undefined || value === "") {
    return (
      <span
        className={`text-ink-muted whitespace-nowrap ${className}`}
        title="Price or value unavailable"
      >
        —
      </span>
    );
  }

  const own = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(own)) {
    return <span className={`text-ink-muted whitespace-nowrap ${className}`}>—</span>;
  }

  const ownCurrency = (currency || "INR").toUpperCase();
  const {
    amount: num,
    currency: currencyCode,
    converted,
  } = keepCurrency
    ? { amount: own, currency: ownCurrency, converted: false }
    : convertAmount(own, ownCurrency, view);
  const isInr = currencyCode === "INR";
  const symbol = isInr ? "₹" : currencyCode === "USD" ? "$" : `${currencyCode} `;
  const isPos = num > 0.0001;
  const isNeg = num < -0.0001;
  const isZero = !isPos && !isNeg;

  const pctNum = pct !== null && pct !== undefined && pct !== "" ? Number(pct) : null;
  const pctText =
    pctNum !== null && Number.isFinite(pctNum)
      ? `${pctNum > 0 ? "+" : pctNum < 0 ? "−" : ""}${Math.abs(pctNum).toFixed(1)}%`
      : "";
  const pctStr = pctText && ` (${pctText})`;

  const toneClass =
    neutralZero && isZero
      ? "text-ink-muted"
      : signed
      ? isPos
        ? "text-gain"
        : isNeg
        ? "text-loss"
        : "text-ink-muted"
      : "";

  /* tabular-nums is set here because a theme's `font` shorthand turns off what the page set. */
  const lineClass = `tabular-nums ${
    wrapPct ? "inline-flex flex-wrap gap-x-1.5" : "whitespace-nowrap"
  }`;
  const join = (amount: string): React.ReactNode =>
    wrapPct ? (
      <>
        <span className="whitespace-nowrap">{amount}</span>{" "}
        {pctStr && <span className="whitespace-nowrap">{pctStr.trim()}</span>}
      </>
    ) : inColumn ? (
      <>
        {amount} <span className="inline-block min-w-15 text-right">{pctText}</span>
      </>
    ) : (
      amount + pctStr
    );

  const arrow = showArrow ? (isPos ? "▲ " : isNeg ? "▼ " : "") : "";

  if (privacy) {
    const privacyClass = wrapPct ? "font-mono-figure" : "inline-block font-mono-figure";
    return (
      <span
        className={`${privacyClass} ${lineClass} ${toneClass} ${className}`}
        aria-label="amount hidden"
      >
        {join(`${arrow}${symbol} •••••`)}
      </span>
    );
  }

  const signPrefix = signed ? (isPos ? "+" : isNeg ? "−" : "") : isNeg ? "−" : "";
  // Cents, as a US holding's own dollars have them.
  const places = converted && !isInr ? Math.max(decimals, 2) : decimals;
  const formatted = isInr
    ? formatIndianNumber(num, { decimals, compact })
    : compact && currencyCode === "USD" && Math.abs(num) >= 10_000
      ? compactUsd(Math.abs(num))
      : Math.abs(num).toLocaleString("en-US", {
          minimumFractionDigits: places,
          maximumFractionDigits: places,
        });
  const conversionNote = converted
    ? `Approximate for past amounts: converted at today's rate, ${usdRateText(view.usdRate!)}`
    : undefined;

  return (
    <span className={`${lineClass} ${toneClass} ${className}`} title={conversionNote}>
      {join(`${arrow}${signPrefix}${symbol}${formatted}`)}
    </span>
  );
};

export interface ReturnBadgeProps {
  kind: "TWR" | "XIRR";
  ratePct: string | null | undefined;
  annualised?: boolean;
  compact?: boolean;
  /** In a table column: keep the room "p.a." takes on rows without it, so the percentages line up. */
  inColumn?: boolean;
  /** Why the return is missing, when it is left out on purpose (see `xirr_note`). */
  leftOutNote?: string | null;
}

export const ReturnBadge: React.FC<ReturnBadgeProps> = ({
  kind,
  ratePct,
  annualised = true,
  compact = false,
  inColumn = false,
  leftOutNote = null,
}) => {
  if (ratePct === null || ratePct === undefined || ratePct === "") {
    if (leftOutNote) {
      return (
        <span
          className="text-sm text-warning whitespace-nowrap"
          title={leftOutNote}
          aria-label={`${kind} left out. ${leftOutNote}`}
        >
          Left out
        </span>
      );
    }
    return <span className="text-ink-muted whitespace-nowrap">—</span>;
  }
  const num = Number(ratePct);
  const pos = num > 0;
  const neg = num < 0;
  const tone = pos
    ? "text-gain"
    : neg
    ? "text-loss"
    : "text-ink-muted";
  const glyph = pos ? "▲ " : neg ? "▼ " : "";
  const sign = pos ? "+" : neg ? "−" : "";
  const subLabel = kind === "TWR" ? "portfolio" : "your money";

  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-1.5">
      <span className={`font-semibold tabular-nums whitespace-nowrap ${tone}`}>
        {glyph}
        {sign}
        {Math.abs(num).toFixed(1)}%
        {annualised || inColumn ? " " : ""}
        {annualised ? (
          <span className={inColumn ? "text-xs font-normal" : ""}>p.a.</span>
        ) : inColumn ? (
          <span className="invisible text-xs font-normal after:content-['p.a.']" />
        ) : null}
      </span>
      {!compact && (
        <span className="text-xs text-ink-muted whitespace-nowrap">
          {kind} · {subLabel}
        </span>
      )}
    </span>
  );
};
