import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { Callout, SegmentedControl } from "../../components/ui";
import { formatIndianNumber } from "../../components/money/Money";
import { formatDayMonth } from "../../lib/istDate";
import { buildAnnualCashflowOption, buildMonthlyCashflowOption, lastInInk } from "../adapted/lib/overviewCharts";
import type { RangedReport } from "../hooks/useRangedReport";
import { useRemembered } from "../hooks/useRemembered";
import { fmtCompact, fmtCompactInr } from "../lib/compact";
import { fromRupees, pastAmountsNote, rupeeSymbol, rupeesShownIn, showsNative, tableRupees, useCurrency } from "../lib/currency";
import { LoadError } from "./LoadError";
import { PanelRange, rangeText } from "./PanelRange";

type CashflowsResponse = components["schemas"]["CashflowsResponse"];
type OverviewResponse = components["schemas"]["OverviewResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

const BY = [
  { value: "month", label: "By month" },
  { value: "year", label: "By year" },
] as const;
const SHOWN = [
  { value: "inout", label: "In / Out" },
  { value: "net", label: "Net" },
] as const;
const YEARS = [
  { value: "5", label: "5 years" },
  { value: "all", label: "All" },
] as const;
/** The years shown at first. */
const FEW_YEARS = 5;

/** Periods whose amounts are left out for the same reason share one line. */
function byNote(periods: { label: string; note?: string | null }[]): [note: string, labels: string][] {
  const found = new Map<string, string[]>();
  for (const { label, note } of periods) {
    const text = note ?? "Some amounts are left out.";
    found.set(text, [...(found.get(text) ?? []), label]);
  }
  return [...found].map(([note, labels]) => [note, labels.join(", ")]);
}

/** Money put in and taken out, or only the difference, by month over a period or by financial year. */
export const CashflowChart: React.FC<{
  report: RangedReport<CashflowsResponse>;
  /** Has the financial years. */
  overview: OverviewResponse;
  themeKey: string;
  privacy: boolean;
  /** The switch to the other chart. */
  control?: React.ReactNode;
}> = ({ report, overview, themeKey, privacy, control }) => {
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const [by, setBy] = useRemembered("cash_flow_by", ["month", "year"], "month");
  const [shown, setShown] = useRemembered("cash_flow_shown", ["inout", "net"], "inout");
  const [span, setSpan] = useRemembered("cash_flow_years", ["5", "all"], "5");
  const byYear = by === "year";
  const { data } = report;
  const months = useMemo(() => data?.months ?? [], [data]);
  const everyYear = useMemo(() => overview.annual_cashflows ?? [], [overview]);
  const years = useMemo(() => (span === "5" ? everyYear.slice(-FEW_YEARS) : everyYear), [everyYear, span]);
  const option = useMemo(
    () =>
      byYear
        ? buildAnnualCashflowOption(years, privacy, shown, view)
        : buildMonthlyCashflowOption(months, privacy, shown, view),
    [byYear, years, months, privacy, shown, view]
  );
  const title = `${shown === "net" ? "Net invested" : "Invested and taken out"}, by ${by}`;
  const controls = (
    <>
      {control}
      <SegmentedControl label="Money in and out by" size="sm" value={by} onValueChange={setBy} items={BY} />
      <SegmentedControl label="Money in and out shown as" size="sm" value={shown} onValueChange={setShown} items={SHOWN} />
      {!byYear && <PanelRange of={title} range={report} />}
      {byYear && everyYear.length > FEW_YEARS && (
        <SegmentedControl label={`Years: ${title}`} size="sm" value={span} onValueChange={setSpan} items={YEARS} />
      )}
    </>
  );
  if (report.failed && !byYear) {
    return (
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap gap-2">{controls}</div>
        <LoadError title="Money invested and taken out couldn't be loaded" message={report.failed} onRetry={report.retry} />
      </div>
    );
  }
  const periods = byYear
    ? years.map((y) => ({ ...y, label: y.is_current ? `${y.fy} so far` : y.fy }))
    : months;
  const net = data?.net == null ? "" : ` · Net: ${fmtCompactInr(Number(data.net), privacy, view)}`;
  const range = overview.range ?? data?.range;
  const covers = byYear
    ? range && years.length > 0 && rangeText({ ...range, start: `${years[0].fy.slice(0, 4)}-04-01`, data_from: null })
    : data && `${rangeText(data.range)}${net}`;
  const about = byYear
    ? {
        usBasis: overview.us_cashflow_basis,
        usErrors: overview.us_cashflow_errors,
        notes: overview.cashflow_notes,
        switched: overview.switched_between_funds,
      }
    : {
        usBasis: data?.us_cashflow_basis,
        usErrors: data?.us_cashflow_errors,
        notes: data?.notes,
        switched: data?.switched_between_funds,
      };
  // Months of nothing but ₹0 would draw an empty frame.
  const moved = periods.some((p) => p.unclear || Number(p.inflow) || Number(p.outflow));
  const amounts = [
    ...(shown === "net" ? [] : ([["In", "inflow"], ["Out", "outflow"]] as const)),
    ["Net", "net"] as const,
  ];
  return (
    <div className="min-w-0" aria-busy={!byYear && report.loading}>
      <LedgerChart
        title={title}
        subtitle={covers ? `${covers}${pastAmountsNote(view)}` : undefined}
        ariaSummary={`Bar chart of ${shown === "net" ? "money invested less money taken out" : "money invested and taken out"} in each ${byYear ? "financial year. The running year isn't finished" : "month"}.`}
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-cf-${privacy}`}
        buildOption={option}
        headerExtra={controls}
        emptyMessage={byYear || data ? "No money went in or out in this period." : "Loading…"}
        tableHeaders={[byYear ? "Financial year" : "Month", ...amounts.map(([name]) => `${name} (${symbol})`)]}
        tableRows={(moved ? periods : []).map((p) => [
          p.unclear ? `${p.label} (unclear)` : p.label,
          ...amounts.map(([, amount]) => tableRupees(p[amount], privacy, view)),
        ])}
      />
      <p role="note" className="mt-1.5 text-sm text-ink-muted">
        From your investment records. Bank has the money in and out of your accounts.
      </p>
      {Number(about.switched ?? 0) > 0 && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          {byYear ? "Over all years, " : ""}
          {fmtCompactInr(Number(about.switched), privacy, view)} of the money in was moved from another fund
          (switches), so it is in money out too. Money put in leaves it out.
        </p>
      )}
      {about.usBasis === "deposits" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US figures are what was sent to the broker and back to the bank, not the trades made there.
        </p>
      )}
      {about.usBasis === "left_out" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US trades aren&apos;t counted here. Bank deposits to a US broker show under All and US stocks.
        </p>
      )}
      {about.usBasis === "unknown" && (
        <Callout
          tone="error"
          className="mt-1.5"
          title="US money is missing from this chart: the saved deposit list has a problem"
        >
          {(about.usErrors ?? []).join(" ")}
        </Callout>
      )}
      {byNote(periods.filter((p) => p.unclear)).map(([note, labels]) => (
        <p key={note} role="note" className="mt-1.5 text-sm text-warning">
          {labels}: {note}
        </p>
      ))}
      {(about.notes ?? []).map((note) => (
        <p key={note} role="note" className="mt-1.5 text-sm text-ink-muted">
          {note}
        </p>
      ))}
    </div>
  );
};

/** The financial year, and from which day when the range starts inside that year. */
export const fyLabel = (fy: string, data: Pick<RealizedProfitResponse, "partial_fy" | "range">) =>
  fy === data.partial_fy && data.range.start
    ? `FY ${fy}, from ${formatDayMonth(data.range.start)}`
    : `FY ${fy}`;

/** What sales made or lost in each financial year. A year without a sale has no bar. */
export const RealizedChart: React.FC<{
  report: RangedReport<RealizedProfitResponse>;
  themeKey: string;
  privacy: boolean;
  control?: React.ReactNode;
}> = ({ report, themeKey, privacy, control }) => {
  const view = useCurrency();
  const { data } = report;
  const row = data?.total?.row;
  const { currency, years } = useMemo(() => {
    const found = Object.entries(row?.by_fy ?? {}).sort(([a], [b]) => a.localeCompare(b));
    const native = showsNative(row?.native_currency, view) && found.every(([, p]) => p.native);
    const amount = (p: (typeof found)[number][1]) =>
      native ? Number(p.native!.gain) : fromRupees(Number(p.inr.gain), view);
    return {
      currency: native || rupeesShownIn(view) === "USD" ? ("USD" as const) : ("INR" as const),
      years: found.map(([fy, p]) => ({
        label: data ? fyLabel(fy, data) : fy,
        gain: (native ? p.native!.gain : p.inr.gain) === null ? null : amount(p),
        unknown: p.inr.unknown_count,
      })),
    };
  }, [data, row, view]);
  const option = useMemo(
    () => (tokens: ChartTokens) => ({
      tooltip: {
        trigger: "axis" as const,
        backgroundColor: tokens.surfaceRaised,
        borderColor: tokens.rule,
        textStyle: { color: tokens.ink, fontSize: 12 },
        valueFormatter: (v: unknown) => (typeof v === "number" ? fmtCompact(v, privacy, currency) : "—"),
      },
      grid: { left: 62, right: 12, top: 28, bottom: 24 },
      xAxis: {
        type: "category" as const,
        data: years.map((y) => (y.unknown > 0 ? `${y.label} *` : y.label)),
        axisLine: { onZero: false, lineStyle: { color: tokens.rule } },
        axisTick: { show: false },
        axisLabel: { color: lastInInk(tokens, years.length), fontSize: 11 },
      },
      yAxis: {
        type: "value" as const,
        splitNumber: 3,
        // Room for the amounts printed past the ends of the bars.
        boundaryGap: [years.some((y) => (y.gain ?? 0) < 0) ? "15%" : 0, "10%"] as [string | number, string],
        axisLabel: {
          color: tokens.inkMuted,
          fontSize: 10,
          formatter: (v: number) => fmtCompact(v, privacy, currency),
        },
        splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
      },
      series: [
        {
          name: "Profit",
          type: "bar" as const,
          barMaxWidth: 28,
          label: {
            show: true,
            position: "top" as const,
            color: tokens.ink,
            fontSize: 10,
            formatter: ({ value }: { value: unknown }) =>
              typeof value === "number" ? fmtCompact(value, privacy, currency) : "—",
          },
          data: years.map(({ gain }) => ({
            value: gain,
            label: { position: (gain ?? 0) < 0 ? ("bottom" as const) : ("top" as const) },
            itemStyle: {
              color: (gain ?? 0) < 0 ? tokens.loss : tokens.gain,
              borderRadius: (gain ?? 0) < 0 ? [0, 0, 4, 4] : [4, 4, 0, 0],
            },
          })),
        },
      ],
    }),
    [years, privacy, currency]
  );
  if (report.failed) {
    return (
      <div className="min-w-0 space-y-2">
        {control}
        <LoadError title="Realized profit and loss couldn't be loaded" message={report.failed} onRetry={report.retry} />
      </div>
    );
  }
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <div className="min-w-0" aria-busy={report.loading}>
      <LedgerChart
        title="Realized profit and loss, by year"
        subtitle={`${data ? `${rangeText(data.range)} · ` : ""}Before tax${currency === "USD" ? pastAmountsNote(view) : ""}`}
        ariaSummary="Bar chart of the realized profit or loss in each financial year."
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-sold-${privacy}-${currency}`}
        buildOption={option}
        headerExtra={<>{control}<PanelRange of="Realized profit and loss, by year" range={report} /></>}
        emptyMessage={data ? "Nothing was sold in this period." : "Loading…"}
        tableHeaders={["Year", `Profit (${symbol})`]}
        tableRows={years.map((y) => [
          y.label,
          y.gain === null
            ? "—"
            : privacy
              ? `${symbol} •••••`
              : `${y.gain < 0 ? "−" : ""}${formatIndianNumber(y.gain)}`,
        ])}
      />
      {years.some((y) => y.unknown > 0) && (
        <p role="note" className="mt-1.5 text-sm text-warning">
          * Some sales are left out: a cost, price or exchange rate isn&apos;t known.
        </p>
      )}
    </div>
  );
};
