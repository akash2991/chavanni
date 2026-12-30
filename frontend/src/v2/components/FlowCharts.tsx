import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { Callout } from "../../components/ui";
import { formatIndianNumber } from "../../components/money/Money";
import { formatDayMonth } from "../../lib/istDate";
import { buildMonthlyCashflowOption } from "../adapted/lib/overviewCharts";
import type { RangedReport } from "../hooks/useRangedReport";
import { fmtCompact, fmtCompactInr } from "../lib/compact";
import { fromRupees, pastAmountsNote, rupeeSymbol, rupeesShownIn, showsNative, tableRupees, useCurrency } from "../lib/currency";
import { LoadError } from "./LoadError";
import { PanelRange, rangeText } from "./PanelRange";

type CashflowsResponse = components["schemas"]["CashflowsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

export const CashflowChart: React.FC<{
  report: RangedReport<CashflowsResponse>;
  themeKey: string;
  privacy: boolean;
}> = ({ report, themeKey, privacy }) => {
  const { data } = report;
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const months = useMemo(() => data?.months ?? [], [data]);
  const option = useMemo(() => buildMonthlyCashflowOption(months, privacy, view), [months, privacy, view]);
  const unclear = months.filter((m) => m.unclear);
  if (report.failed) {
    return (
      <LoadError title="Money invested and taken out couldn't be loaded" message={report.failed} onRetry={report.retry} />
    );
  }
  const net = data?.net == null ? "" : ` · Net: ${fmtCompactInr(Number(data.net), privacy, view)}`;
  return (
    <div className="min-w-0" aria-busy={report.loading}>
      <LedgerChart
        title="Invested and taken out, by month"
        subtitle={data ? `${rangeText(data.range)}${net}${pastAmountsNote(view)}` : undefined}
        ariaSummary="Bar chart of money invested and taken out in each month."
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-cf-${privacy}`}
        buildOption={option}
        headerExtra={<PanelRange of="Invested and taken out, by month" range={report} />}
        emptyMessage={data ? "No money has gone in or out under this filter." : "Loading…"}
        tableHeaders={["Month", `In (${symbol})`, `Out (${symbol})`, `Net (${symbol})`]}
        tableRows={months.map((m) => [
          m.unclear ? `${m.label} (unclear)` : m.label,
          tableRupees(m.inflow, privacy, view),
          tableRupees(m.outflow, privacy, view),
          tableRupees(m.net, privacy, view),
        ])}
      />
      <p role="note" className="mt-1.5 text-sm text-ink-muted">
        From your investment records. Bank has the money in and out of your accounts.
      </p>
      {data?.us_cashflow_basis === "deposits" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US figures are what was sent to the broker and back to the bank, not the trades made there.
        </p>
      )}
      {data?.us_cashflow_basis === "left_out" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US trades aren&apos;t counted here. Bank deposits to a US broker show under All and US stocks.
        </p>
      )}
      {data?.us_cashflow_basis === "unknown" && (
        <Callout
          tone="error"
          className="mt-1.5"
          title="US money is missing from this chart: the saved deposit list has a problem"
        >
          {(data.us_cashflow_errors ?? []).join(" ")}
        </Callout>
      )}
      {unclear.map((m) => (
        <p key={m.month_key} role="note" className="mt-1.5 text-sm text-warning">
          {m.label}: {m.note ?? "Some amounts are left out."}
        </p>
      ))}
      {(data?.notes ?? []).map((note) => (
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
}> = ({ report, themeKey, privacy }) => {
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
        axisLabel: { color: tokens.inkMuted, fontSize: 10 },
      },
      yAxis: {
        type: "value" as const,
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
      <LoadError title="Profit on what you sold couldn't be loaded" message={report.failed} onRetry={report.retry} />
    );
  }
  if (data && data.range.data_from === null) return null;
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <div className="min-w-0" aria-busy={report.loading}>
      <LedgerChart
        title="Profit on what you sold, by year"
        subtitle={`${data ? `${rangeText(data.range)} · ` : ""}Before tax${currency === "USD" ? pastAmountsNote(view) : ""}`}
        ariaSummary="Bar chart of the profit or loss on sales in each financial year."
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-sold-${privacy}-${currency}`}
        buildOption={option}
        headerExtra={<PanelRange of="Profit on what you sold, by year" range={report} />}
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
