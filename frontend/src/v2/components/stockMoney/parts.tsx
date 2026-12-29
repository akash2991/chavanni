import type { EChartsOption } from "echarts";
import React from "react";
import type { components } from "../../../api/schema";
import type { ChartTokens } from "../../../charts/theme";
import { formatIndianNumber } from "../../../components/money/Money";
import { Button, Card, cx } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import type { RangedReport } from "../../hooks/useRangedReport";
import { fmtCompact } from "../../lib/compact";
import { fromRupees, rupeesShownIn, showsNative, type CurrencyView } from "../../lib/currency";
import { fyLabel } from "../FlowCharts";
import { LoadError } from "../LoadError";
import { DualMoney } from "../money/DualMoney";
import { PanelRange, rangeText, type DateRange } from "../PanelRange";

export type Amount = components["schemas"]["StockAmountDto"];
type Shown = "INR" | "USD";

interface Dated {
  range: DateRange;
  partial_fy: string | null;
  current_fy: string;
}

/** What every one of these panels is told about the page. */
export interface PanelProps {
  panId: string;
  /** Changes when the page's own data is loaded again. */
  refreshToken: unknown;
  privacy: boolean;
  themeKey: string;
}

export const yearName = (fy: string, data: Dated) =>
  `${fyLabel(fy, data)}${fy === data.current_fy ? " so far" : ""}`;

export const several = (n: number, one: string) => `${n.toLocaleString("en-IN")} ${one}${n === 1 ? "" : "s"}`;

/** An amount as the currency switch asks for it. One that isn't known is "—", with the reason beside it or on hover. */
export const StockMoney: React.FC<{ of: Amount | null; currency: string | null; privacy: boolean; why?: string }> = ({
  of,
  currency,
  privacy,
  why,
}) =>
  of === null ? (
    <span className="text-ink-muted" title={why}>—</span>
  ) : (
    <DualMoney value={of.inr} native={of.native} nativeCurrency={currency} privacy={privacy} decimals={2} />
  );

/** The currency a chart of these amounts is in. */
export const shownIn = (currency: string | null, view: CurrencyView): Shown =>
  currency === "USD" && showsNative(currency, view) ? "USD" : rupeesShownIn(view);

/** The same amount as a chart's number; null when it isn't known. */
export function chartValue(of: Amount | null, currency: string | null, view: CurrencyView): number | null {
  if (of === null) return null;
  if (of.native !== null && showsNative(currency, view)) return Number(of.native);
  return of.inr === null ? null : fromRupees(Number(of.inr), view);
}

/** A number of a chart, as its table shows it. */
export function tableCell(value: number | null, privacy: boolean, currency: Shown): string {
  if (value === null) return "—";
  if (privacy) return `${currency === "USD" ? "$" : "₹"} •••••`;
  return currency === "USD"
    ? value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : formatIndianNumber(value);
}

/** The heading with the panel's dates, and what to say while there are no figures. */
export function Panel<T extends { range: DateRange }>({
  title,
  report,
  children,
}: {
  title: string;
  report: RangedReport<T>;
  children: (data: T) => React.ReactNode;
}) {
  const { data, failed, retry } = report;
  return (
    <section aria-label={title} aria-busy={report.loading} className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        <PanelRange of={title} range={report} />
      </div>
      {data && <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>}
      {failed && <LoadError title={`${title}: couldn't be loaded`} message={failed} onRetry={retry} />}
      {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      {data && children(data)}
    </section>
  );
}

/** The few figures to see first. */
export const Figures: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <Card>
    <dl aria-label={label} className="grid grid-cols-2 gap-x-6 gap-y-4 p-4 lg:flex lg:flex-wrap lg:gap-x-12">
      {children}
    </dl>
  </Card>
);

export const Figure: React.FC<{ name: string; note?: React.ReactNode; children: React.ReactNode }> = ({
  name,
  note,
  children,
}) => (
  <div className="min-w-0">
    <dt className="text-sm text-ink-muted">{name}</dt>
    <dd>
      <span className="block text-xl font-semibold tabular-nums sm:text-2xl">{children}</span>
      {note && <span className="block text-sm text-ink-muted">{note}</span>}
    </dd>
  </div>
);

/** A table whose rows open. Tight on a phone, where its four columns have to fit. */
export const OpeningTable: React.FC<{
  name: string;
  columns: string[];
  footer?: React.ReactNode;
  children: React.ReactNode;
}> = ({ name, columns, footer, children }) => (
  <Card>
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${name} table`}>
      <table className="cv-ledger-table max-sm:text-xs max-sm:[&_:is(td,th)]:px-1.5!" aria-label={name}>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={c} className={i > 0 ? "num" : ""}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
        {footer && <tfoot>{footer}</tfoot>}
      </table>
    </div>
  </Card>
);

/** The first cell of a row, which opens the rows under it when `onToggle` is given. */
export const NameCell: React.FC<{
  name: React.ReactNode;
  note?: React.ReactNode;
  level?: 0 | 1 | 2;
  open?: boolean;
  /** What the button says to a screen reader. */
  about?: string;
  onToggle?: () => void;
}> = ({ name, note, level = 0, open = false, about, onToggle }) => (
  <td className={cx("whitespace-normal!", level === 1 && "pl-4! sm:pl-6!", level === 2 && "pl-7! sm:pl-12!")}>
    {onToggle ? (
      <Button
        variant="ghost"
        size="sm"
        className="h-auto! min-h-7 px-1! text-left whitespace-normal!"
        aria-expanded={open}
        aria-label={about}
        onClick={onToggle}
        icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
      >
        <span className="font-semibold whitespace-normal">{name}</span>
      </Button>
    ) : (
      <span className={level === 0 ? "font-semibold" : ""}>{name}</span>
    )}
    {note && <div className={cx("text-xs font-normal text-ink-muted", onToggle && "pl-1")}>{note}</div>}
  </td>
);

export const Sub: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="text-xs font-normal text-ink-muted">{children}</div>
);

/** Which rows of a table are open, by any key. */
export function useOpen(): [(key: string) => boolean, (key: string) => void] {
  const [open, setOpen] = React.useState<ReadonlySet<string>>(new Set());
  const toggle = (key: string) =>
    setOpen((now) => {
      const next = new Set(now);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  return [(key) => open.has(key), toggle];
}

export interface Stack {
  name: string;
  values: Array<number | null>;
}

/** Stacked bars with a legend, one bar for each label. */
export function stackedBars(
  labels: string[],
  stacks: Stack[],
  { currency, privacy, colours }: { currency: Shown; privacy: boolean; colours?: (t: ChartTokens) => string[] }
) {
  return (tokens: ChartTokens): EChartsOption => {
    const palette = colours?.(tokens) ?? tokens.palette;
    return {
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        confine: true,
        backgroundColor: tokens.surfaceRaised,
        borderColor: tokens.rule,
        textStyle: { color: tokens.ink, fontSize: 12 },
        valueFormatter: (v) => (typeof v === "number" ? fmtCompact(v, privacy, currency) : "—"),
      },
      legend: {
        show: stacks.length > 1,
        bottom: 0,
        itemWidth: 10,
        itemHeight: 10,
        textStyle: { color: tokens.inkMuted, fontSize: 11 },
      },
      grid: { left: 8, right: 24, top: 12, bottom: stacks.length > 1 ? 32 : 8, containLabel: true },
      xAxis: {
        type: "category",
        data: labels,
        axisLine: { lineStyle: { color: tokens.rule } },
        axisTick: { show: false },
        axisLabel: { color: tokens.inkMuted, fontSize: 11, hideOverlap: true },
      },
      yAxis: {
        type: "value",
        splitNumber: 4,
        axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompact(v, privacy, currency) },
        splitLine: { lineStyle: { color: tokens.rule, type: "dashed" } },
      },
      series: stacks.map(({ name, values }, i) => ({
        name,
        type: "bar",
        stack: "all",
        barMaxWidth: 56,
        itemStyle: { color: palette[i % palette.length], borderColor: tokens.surfaceRaised, borderWidth: 1 },
        data: values.map((v) => v ?? "-"),
      })),
    };
  };
}
