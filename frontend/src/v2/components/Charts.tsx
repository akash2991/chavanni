import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import { InfoTip } from "../../components/common/InfoTip";
import { ReturnBadge } from "../../components/money/Money";
import { Button, Callout, SegmentedControl } from "../../components/ui";
import { pastAmountsNote, rupeeSymbol, tableRupees, useCurrency } from "../../lib/currency";
import { fmtCompactInr, PERIODS, type OverviewNavigate } from "../../lib/overview";
import { buildHeroChartOption, buildMonthlyCashflowOption } from "../../lib/overviewCharts";

type OverviewResponse = components["schemas"]["OverviewResponse"];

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
    () => buildHeroChartOption(series, mode, privacy, benchmark, view),
    [series, mode, privacy, benchmark, view]
  );
  const leftOut = [
    data.us_wallet_value && "cash at US brokers",
    data.fd_snapshot_value && "fixed deposits with only a balance",
  ].filter(Boolean);
  return (
    <div className="min-w-0">
      <LedgerChart
        title={mode === "wealth" ? "Net worth over time" : `Growth compared with ${benchmark}`}
        subtitle={
          mode === "wealth"
            ? `Value of your holdings, and what they cost${pastAmountsNote(view)}`
            : "Growth of what you hold, leaving out when money came and went"
        }
        ariaSummary={
          mode === "wealth"
            ? "Line chart of the value of your holdings and their cost."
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
      {leftOut.length > 0 && (
        <p className="text-sm text-ink-muted">The chart leaves out {leftOut.join(" and ")}.</p>
      )}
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
