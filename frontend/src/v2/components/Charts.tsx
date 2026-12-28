import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import type { ScopedReport } from "../hooks/useScopedReport";
import { InfoTip } from "../../components/common/InfoTip";
import { Button, Callout, SegmentedControl } from "../../components/ui";
import { formatIndianNumber, ReturnBadge } from "../../components/money/Money";
import { fromRupees, pastAmountsNote, rupeeSymbol, rupeesShownIn, showsNative, tableRupees, useCurrency } from "../lib/currency";
import { PERIODS } from "../../lib/overview";
import type { OverviewNavigate } from "../lib/navigate";
import { fmtCompact, fmtCompactInr } from "../lib/compact";
import { buildHeroChartOption, buildMonthlyCashflowOption } from "../adapted/lib/overviewCharts";
import { withBankMarks } from "./bankMarks";
import { BankOnChart } from "./NetWorthParts";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

const PERIOD_ITEMS = PERIODS.map((p) => ({ value: p, label: p }));

export const NetWorthChart: React.FC<{
  data: OverviewResponse;
  selectedPeriod: string;
  onSelectPeriod: (period: string) => void;
  themeKey: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ data, selectedPeriod, onSelectPeriod, themeKey, privacy, onNavigate }) => {
  const [mode, setMode] = useState<"wealth" | "twr">("wealth");
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const benchmark = data.benchmark_label ?? "Nifty 50";
  const series = data.twr_series;
  const splitDateShares = data.twr_split_date_shares ?? [];
  const option = useMemo(
    () => {
      const build = buildHeroChartOption(series, mode, privacy, benchmark, view);
      return mode === "wealth" ? withBankMarks(build, data, view) : build;
    },
    [data, series, mode, privacy, benchmark, view]
  );
  return (
    <div className="min-w-0">
      <LedgerChart
        title={mode === "wealth" ? "Net worth over time" : `Growth compared with ${benchmark}`}
        subtitle={
          mode === "wealth"
            ? `Holdings, cash at US brokers and bank money, and what the investments cost${pastAmountsNote(view)}`
            : "Growth of what you invested, leaving out bank money and when money came and went"
        }
        ariaSummary={
          mode === "wealth"
            ? "Line chart of your net worth and the cost of what you invested."
            : `Line chart of your growth and ${benchmark}.`
        }
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-${mode}-${privacy}-${selectedPeriod}`}
        buildOption={option}
        headerExtra={
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedControl
              label="Time period"
              size="sm"
              value={selectedPeriod}
              onValueChange={onSelectPeriod}
              items={PERIOD_ITEMS}
            />
            <SegmentedControl
              label="Show"
              size="sm"
              value={mode}
              onValueChange={setMode}
              items={[
                { value: "wealth", label: "Value" },
                { value: "twr", label: "Growth %" },
              ]}
            />
          </div>
        }
        emptyMessage="No values to draw for this period yet."
        tableHeaders={["Date", `Value (${symbol})`, `Cost (${symbol})`, "Growth %", `${benchmark} %`]}
        tableRows={series.map((p) => [
          p.as_of,
          tableRupees(p.portfolio_value, privacy, view),
          tableRupees(p.invested, privacy, view),
          p.twr_pct !== null ? `${p.twr_pct}%` : "—",
          p.benchmark_pct !== null ? `${p.benchmark_pct}%` : "—",
        ])}
      />
      <p className="mt-1.5 text-sm text-ink-muted">
        Growth in this period (TWR) <InfoTip term="TWR" />{" "}
        <ReturnBadge kind="TWR" ratePct={data.twr_pct} annualised={data.twr_annualised} compact /> ·{" "}
        {data.benchmark_twr_pct === null ? (
          `${benchmark}: not known`
        ) : (
          <>
            {benchmark}{" "}
            <ReturnBadge kind="TWR" ratePct={data.benchmark_twr_pct} annualised={data.twr_annualised} compact />
          </>
        )}
      </p>
      {splitDateShares.length > 0 && (
        <p className="text-sm text-warning">
          Split date needs checking, so TWR leaves out{" "}
          {splitDateShares.map((share, i) => (
            <React.Fragment key={share.instrument_id}>
              {i > 0 && ", "}
              <Button
                variant="link"
                size="sm"
                onClick={() => onNavigate("holdings", { instrumentId: share.instrument_id })}
              >
                <span className="whitespace-normal text-left">{share.name}</span>
              </Button>
            </React.Fragment>
          ))}
          .
        </p>
      )}
      {data.fd_snapshot_value && (
        <p className="text-sm text-ink-muted">
          {mode === "wealth" ? "Cost" : "Growth"} leaves out fixed deposits with only a balance.
        </p>
      )}
      {mode === "wealth" && <BankOnChart bank={data.bank} privacy={privacy} />}
    </div>
  );
};

export const CashflowChart: React.FC<{ data: OverviewResponse; themeKey: string; privacy: boolean }> = ({
  data,
  themeKey,
  privacy,
}) => {
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const months = useMemo(() => data.monthly_cashflows ?? [], [data.monthly_cashflows]);
  const option = useMemo(() => buildMonthlyCashflowOption(months, privacy, view), [months, privacy, view]);
  const net = months.reduce((sum, m) => sum + Number(m.net || 0), 0);
  const unclear = months.filter((m) => m.unclear);
  return (
    <div className="min-w-0">
      <LedgerChart
        title="Money in and out, by month"
        subtitle={`Last 12 months, net: ${fmtCompactInr(net, privacy, view)}${pastAmountsNote(view)}`}
        ariaSummary="Bar chart of money invested and taken out in each of the past 12 months."
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-cf-${privacy}`}
        buildOption={option}
        tableHeaders={["Month", `In (${symbol})`, `Out (${symbol})`, `Net (${symbol})`]}
        tableRows={months.map((m) => [
          m.unclear ? `${m.label} (unclear)` : m.label,
          tableRupees(m.inflow, privacy, view),
          tableRupees(m.outflow, privacy, view),
          tableRupees(m.net, privacy, view),
        ])}
      />
      {data.us_cashflow_basis === "deposits" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US figures are what was sent to the broker and back to the bank, not the trades made there.
        </p>
      )}
      {data.us_cashflow_basis === "left_out" && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          US trades aren&apos;t counted here. Bank deposits to a US broker show under All and US stocks.
        </p>
      )}
      {data.us_cashflow_basis === "unknown" && (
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
    </div>
  );
};

/** What sales made or lost in each financial year. A year without a sale has no bar. */
export const RealizedChart: React.FC<{
  report: ScopedReport<RealizedProfitResponse>;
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
        label: `FY ${fy}`,
        gain: (native ? p.native!.gain : p.inr.gain) === null ? null : amount(p),
        unknown: p.inr.unknown_count,
      })),
    };
  }, [row, view]);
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
  if (report.failed || (data && years.length === 0)) return null;
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <div className="min-w-0">
      <LedgerChart
        title="Profit on what you sold, by year"
        subtitle={`Before tax${currency === "USD" ? pastAmountsNote(view) : ""}`}
        ariaSummary="Bar chart of the profit or loss on sales in each financial year."
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-sold-${privacy}-${currency}`}
        buildOption={option}
        emptyMessage="Loading…"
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
