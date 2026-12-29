import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import { Money } from "../money/Money";
import type { OverviewNavigate } from "../../lib/overview";
import { fmtCompactInr } from "../../lib/overview";
import { buildAnnualCashflowOption, buildMonthlyCashflowOption } from "../../lib/overviewCharts";
import { Button, Card, SegmentedControl } from "../ui";

const CASHFLOW_VIEW_ITEMS = [
  { value: "12m", label: "12M" },
  { value: "fy", label: "By FY" },
] as const;

const FY_RANGE_ITEMS = [
  { value: "5y", label: "5Y" },
  { value: "all", label: "All" },
] as const;

const CASHFLOW_MODE_ITEMS = [
  { value: "inout", label: "In / Out" },
  { value: "net", label: "Net" },
] as const;

type OverviewResponse = components["schemas"]["OverviewResponse"];

export const OverviewTopHoldings: React.FC<{
  data: OverviewResponse;
  privacy: boolean;
  themeKey: string;
  onNavigate: OverviewNavigate;
}> = ({ data, privacy, themeKey, onNavigate }) => {
  const [topHoldingsShowTable, setTopHoldingsShowTable] = useState(false);
  const [cashflowView, setCashflowView] = useState<"12m" | "fy">("12m");
  const [cashflowMode, setCashflowMode] = useState<"inout" | "net">("inout");
  const [fyRange, setFyRange] = useState<"5y" | "all">("5y");
  const topHoldings = useMemo(() => data.top_holdings || [], [data.top_holdings]);
  const monthlyCfs = useMemo(() => data.monthly_cashflows || [], [data.monthly_cashflows]);
  const annualCfs = useMemo(() => data.annual_cashflows || [], [data.annual_cashflows]);
  const cashflowNotes = useMemo(() => data.cashflow_notes || [], [data.cashflow_notes]);
  const visibleAnnualCfs = useMemo(
    () => (fyRange === "5y" && annualCfs.length > 5 ? annualCfs.slice(-5) : annualCfs),
    [annualCfs, fyRange]
  );
  const net12mInflow = useMemo(
    () => monthlyCfs.reduce((sum, m) => sum + Number(m.net || 0), 0),
    [monthlyCfs]
  );
  const netAllTimeInflow = useMemo(
    () => annualCfs.reduce((sum, y) => sum + Number(y.net || 0), 0),
    [annualCfs]
  );
  const maxTopWeight = Math.max(1, ...topHoldings.map((h) => Number(h.weight_pct || 0)));
  const cashflowOption = useMemo(
    () =>
      cashflowView === "fy"
        ? buildAnnualCashflowOption(visibleAnnualCfs, privacy, cashflowMode)
        : buildMonthlyCashflowOption(monthlyCfs, privacy, cashflowMode),
    [cashflowView, visibleAnnualCfs, monthlyCfs, privacy, cashflowMode]
  );
  const unclearPeriods = useMemo(() => {
    if (cashflowView === "fy") {
      return annualCfs
        .filter((y) => y.unclear)
        .map((y) => ({
          key: y.fy,
          label: `${y.label}${y.is_current ? " (YTD)" : ""}`,
          note: y.note || "Some amounts in this financial year could not be determined.",
        }));
    }
    return monthlyCfs
      .filter((m) => m.unclear)
      .map((m) => ({
        key: m.month_key,
        label: m.label,
        note: m.note || "Some amounts in this month could not be determined.",
      }));
  }, [cashflowView, annualCfs, monthlyCfs]);
  const subtitleCaveat =
    cashflowNotes.length > 0 && unclearPeriods.length > 0
      ? " (excludes unplaced or unclear items)"
      : cashflowNotes.length > 0
        ? " (excludes unplaced items)"
        : unclearPeriods.length > 0
          ? " (excludes unclear items)"
          : "";
  const cashflowSubtitle =
    cashflowView === "fy"
      ? annualCfs.length === 0
        ? undefined
        : `All-time net flow: ${fmtCompactInr(netAllTimeInflow, privacy)}${subtitleCaveat}`
      : monthlyCfs.length === 0
        ? undefined
        : `Net 12M flow: ${fmtCompactInr(net12mInflow, privacy)}${subtitleCaveat}`;
  const cashflowTableHeaders =
    cashflowView === "fy"
      ? ["Financial Year", "Inflows (₹)", "Outflows (₹)", "Net (₹)"]
      : ["Month", "Inflows (₹)", "Outflows (₹)", "Net (₹)"];
  const fmtTableInr = (val: string) =>
    privacy
      ? "₹ •••••"
      : Number(val).toLocaleString("en-IN", {
          minimumFractionDigits: 0,
          maximumFractionDigits: 2,
        });
  const cashflowTableRows = useMemo(() => {
    if (cashflowView === "fy") {
      return visibleAnnualCfs.map((y) => [
        `${y.label}${y.is_current ? " (YTD)" : ""}${y.unclear ? " (unclear)" : ""}`,
        fmtTableInr(y.inflow),
        fmtTableInr(y.outflow),
        fmtTableInr(y.net),
      ]);
    }
    return monthlyCfs.map((m) => [
      m.unclear ? `${m.label} (unclear)` : m.label,
      fmtTableInr(m.inflow),
      fmtTableInr(m.outflow),
      fmtTableInr(m.net),
    ]);
  }, [cashflowView, visibleAnnualCfs, monthlyCfs, privacy]);
  return (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card as="section" className="p-4 flex flex-col justify-between">
              <div className="flex items-center justify-between gap-2 mb-3">
                <div>
                  <h3 className="text-base font-semibold tracking-tight">
                    Top Holdings by Weight
                  </h3>
                  <p className="text-xs text-ink-muted">
                    Click any row to inspect lots &amp; transactions
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button variant="link" size="sm" onClick={() => onNavigate("holdings")}>
                    All →
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-pressed={topHoldingsShowTable}
                    onClick={() => setTopHoldingsShowTable((v) => !v)}
                  >
                    {topHoldingsShowTable ? "Bars" : "Table"}
                  </Button>
                </div>
              </div>

              {topHoldingsShowTable ? (
                <div className="overflow-auto max-h-[240px] border border-rule rounded-box" tabIndex={0}>
                  <table className="cv-ledger-table cv-ledger-table-compact">
                    <thead>
                      <tr>
                        <th>Holding</th>
                        <th className="num">Weight</th>
                        <th className="num">Value</th>
                        <th className="num">P&amp;L %</th>
                      </tr>
                    </thead>
                    <tbody>
                      {topHoldings.map((h) => (
                        <tr
                          key={h.instrument_id}
                          onClick={() =>
                            onNavigate("holdings", { instrumentId: h.instrument_id })
                          }
                          className="cursor-pointer"
                        >
                          <td className="font-semibold max-w-[180px]">
                            <div className="truncate">{h.name}</div>
                            {h.pending_bonus_note && (
                              <div className="text-2xs font-normal text-warning whitespace-normal leading-snug">
                                {h.pending_bonus_note}
                              </div>
                            )}
                          </td>
                          <td className="num">{h.weight_pct}%</td>
                          <td className="num">
                            <Money value={h.market_value} privacy={privacy} />
                          </td>
                          <td className="num">
                            {h.unrealized_gain_pct !== null ? `${h.unrealized_gain_pct}%` : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="space-y-2">
                  {topHoldings.map((h) => {
                    const barPct = Math.min(
                      100,
                      (Number(h.weight_pct || 0) / maxTopWeight) * 100
                    );
                    const gainNum =
                      h.unrealized_gain_pct !== null ? Number(h.unrealized_gain_pct) : null;
                    return (
                      <button
                        key={h.instrument_id}
                        type="button"
                        onClick={() => onNavigate("holdings", { instrumentId: h.instrument_id })}
                        className="w-full text-left p-1.5 -mx-1.5 rounded-item hover:bg-surface-hover motion-colors space-y-1"
                      >
                        <div className="flex items-center justify-between gap-2 text-sm">
                          <span className="font-semibold truncate text-ink">
                            {h.name}
                          </span>
                          <div className="flex items-center gap-2 shrink-0">
                            <span className="text-xs text-ink-muted">
                              <Money value={h.market_value} privacy={privacy} compact />
                            </span>
                            <span className="font-semibold w-11 text-right">{h.weight_pct}%</span>
                          </div>
                        </div>
                        {h.pending_bonus_note && (
                          <div className="text-2xs text-warning leading-snug">
                            {h.pending_bonus_note}
                          </div>
                        )}
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-1.5 rounded-full bg-surface-track overflow-hidden">
                            <div
                              className="h-full rounded-full bg-indicator"
                              style={{ width: `${barPct}%` }}
                            />
                          </div>
                          {gainNum !== null && (
                            <span
                              className={`text-2xs font-semibold w-12 text-right ${
                                gainNum >= 0 ? "text-gain" : "text-loss"
                              }`}
                            >
                              {gainNum >= 0 ? "+" : "−"}
                              {Math.abs(gainNum).toFixed(1)}%
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </Card>

            <div>
              <LedgerChart
                title="Cashflows"
                subtitle={cashflowSubtitle}
                ariaSummary={
                  cashflowView === "fy"
                    ? "Bar chart of inflows and outflows by Indian financial year."
                    : "Bar chart of monthly inflows and outflows over the past 12 months."
                }
                height={236}
                headingLevel={2}
                themeKey={`${themeKey}-cf-${cashflowView}-${cashflowMode}-${fyRange}-${privacy}`}
                buildOption={cashflowOption}
                headerExtra={
                  <div className="flex flex-wrap items-center gap-2">
                    <SegmentedControl
                      label="Cashflow series"
                      size="sm"
                      value={cashflowMode}
                      onValueChange={setCashflowMode}
                      items={CASHFLOW_MODE_ITEMS}
                    />
                    <SegmentedControl
                      label="Cashflow grouping"
                      size="sm"
                      value={cashflowView}
                      onValueChange={setCashflowView}
                      items={CASHFLOW_VIEW_ITEMS}
                    />
                    {cashflowView === "fy" && annualCfs.length > 5 && (
                      <SegmentedControl
                        label="Financial year range"
                        size="sm"
                        value={fyRange}
                        onValueChange={setFyRange}
                        items={FY_RANGE_ITEMS}
                      />
                    )}
                  </div>
                }
                emptyMessage={
                  cashflowView === "fy"
                    ? "No financial-year cashflows recorded yet."
                    : "No cashflows recorded in the last 12 months."
                }
                tableHeaders={cashflowTableHeaders}
                tableRows={cashflowTableRows}
              />
              {unclearPeriods.length > 0 && (
                <div role="note" className="mt-1.5">
                  <ul className="space-y-0.5 text-xs text-warning leading-snug">
                    {unclearPeriods.map((u) => (
                      <li key={u.key}>
                        <strong>{u.label}:</strong> {u.note}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {cashflowNotes.length > 0 && (
                <div role="note" className="mt-1">
                  <ul className="space-y-0.5 text-xs text-ink-muted leading-snug">
                    {cashflowNotes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
  );
};
