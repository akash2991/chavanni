import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import { buildHeroChartOption } from "../../lib/overviewCharts";
import { pastAmountsNote, rupeeSymbol, tableRupees, useCurrency } from "../../lib/currency";
import { PERIODS } from "../../lib/overview";
import { SegmentedControl } from "../ui";

const PERIOD_ITEMS = PERIODS.map((p) => ({ value: p, label: p }));

type OverviewResponse = components["schemas"]["OverviewResponse"];

export const OverviewPerformanceChart: React.FC<{
  series: OverviewResponse["twr_series"];
  selectedPeriod: string;
  onSelectPeriod: (period: string) => void;
  themeKey: string;
  privacy: boolean;
  benchmarkLabel?: string | null;
}> = ({ benchmarkLabel, series, selectedPeriod, onSelectPeriod, themeKey, privacy }) => {
  const [perfMode, setPerfMode] = useState<"twr" | "wealth">("twr");
  const view = useCurrency();
  const symbol = rupeeSymbol(view);
  const benchmark = benchmarkLabel ?? "Nifty 50";
  const heroChartOption = useMemo(
    () => buildHeroChartOption(series, perfMode, privacy, benchmark, view),
    [series, perfMode, privacy, benchmark, view]
  );
  return (
          <LedgerChart
            title={
              perfMode === "twr"
                ? `Time-Weighted Return vs ${benchmark}`
                : "Portfolio Growth vs Net Invested"
            }
            subtitle={`Period: ${selectedPeriod} · Daily mark-to-market replay${perfMode === "wealth" ? pastAmountsNote(view) : ""}`}
            ariaSummary={`Chart comparing portfolio performance against ${benchmark} and invested capital.`}
            height={265}
            headingLevel={2}
            themeKey={`${themeKey}-${perfMode}-${privacy}-${selectedPeriod}`}
            buildOption={heroChartOption}
            headerExtra={
              <div className="flex flex-wrap items-center gap-2">
                <SegmentedControl
                  label="Chart period"
                  size="sm"
                  value={selectedPeriod}
                  onValueChange={onSelectPeriod}
                  items={PERIOD_ITEMS}
                />

                <SegmentedControl
                  label="Chart measure"
                  size="sm"
                  value={perfMode}
                  onValueChange={setPerfMode}
                  items={[
                    { value: "twr", label: "Returns vs Nifty 50" },
                    { value: "wealth", label: `Wealth Growth (${symbol})` },
                  ]}
                />
              </div>
            }
            tableHeaders={["Date", `Portfolio Value (${symbol})`, `Invested (${symbol})`, "TWR %", `${benchmark} %`]}
            tableRows={series.map((p) => [
              p.as_of,
              tableRupees(p.portfolio_value, privacy, view),
              tableRupees(p.invested, privacy, view),
              p.twr_pct !== null ? `${p.twr_pct}%` : "—",
              p.benchmark_pct !== null ? `${p.benchmark_pct}%` : "—",
            ])}
          />
  );
};
