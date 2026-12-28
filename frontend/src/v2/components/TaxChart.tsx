import type { EChartsOption } from "echarts";
import React, { useMemo, useState } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { SegmentedControl } from "../../components/ui";
import { maskPanText } from "../../lib/pan";
import { useTheme } from "../../theme/store";
import { fmtCompactInr } from "../lib/compact";
import { OWN_CURRENCIES, tableRupees } from "../lib/currency";

type Owner = components["schemas"]["TaxReturnOwnerDto"];

const FIGURES = [
  { value: "total_income", label: "Total income" },
  { value: "taxable_income", label: "Taxable income" },
  { value: "tax", label: "Tax" },
] as const;
type Figure = (typeof FIGURES)[number]["value"];

const startOf = (year: string) => Number(year.slice(0, 4));

/** Every year from the first to the last, so that one without papers is a gap. */
function everyYear(owners: Owner[]): string[] {
  const starts = owners.flatMap((o) => o.years.map((y) => startOf(y.financial_year)));
  const first = Math.min(...starts);
  return starts.length === 0
    ? []
    : Array.from({ length: Math.max(...starts) - first + 1 }, (_, i) => `${first + i}-${String(first + i + 1).slice(-2)}`);
}

/** Income and tax year on year: one person's three figures side by side, or one figure stacked by person. */
export const TaxChart: React.FC<{ owners: Owner[]; privacy: boolean }> = ({ owners, privacy }) => {
  const { key: themeKey } = useTheme();
  const [figure, setFigure] = useState<Figure>("total_income");
  const family = owners.length > 1;
  const years = useMemo(() => everyYear(owners), [owners]);
  const series = useMemo(() => {
    const of = (owner: Owner, code: Figure) =>
      years.map((year) => owner.years.find((y) => y.financial_year === year)?.[code] ?? null);
    return family
      ? owners.map((o) => ({ name: maskPanText(o.label), values: of(o, figure) }))
      : FIGURES.map((f) => ({ name: f.label, values: owners[0] ? of(owners[0], f.value) : [] }));
  }, [owners, years, family, figure]);
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => ({
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        confine: true,
        backgroundColor: tokens.surfaceRaised,
        borderColor: tokens.rule,
        textStyle: { color: tokens.ink, fontSize: 12 },
        valueFormatter: (v) => (typeof v === "number" ? fmtCompactInr(v, privacy) : "Not known"),
      },
      legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { color: tokens.inkMuted, fontSize: 11 } },
      grid: { left: 8, right: 8, top: 12, bottom: family ? 56 : 32, containLabel: true },
      xAxis: {
        type: "category",
        data: years.map((y) => `FY ${y}`),
        axisLine: { lineStyle: { color: tokens.rule } },
        axisTick: { show: false },
        axisLabel: { color: tokens.inkMuted, fontSize: 11 },
      },
      yAxis: {
        type: "value",
        splitNumber: 4,
        axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompactInr(v, privacy) },
        splitLine: { lineStyle: { color: tokens.rule, type: "dashed" } },
      },
      series: series.map(({ name, values }, i) => ({
        name,
        type: "bar",
        stack: family ? "people" : undefined,
        barMaxWidth: family ? 64 : 36,
        itemStyle: { color: tokens.palette[i % tokens.palette.length], borderColor: tokens.surfaceRaised, borderWidth: 1 },
        data: values.map((v) => (v === null ? "-" : Number(v))),
      })),
    }),
    [series, years, family, privacy]
  );
  if (years.length < 2) return null;
  return (
    <LedgerChart
      title="Year on year"
      ariaSummary={
        family
          ? "Stacked bar chart of the chosen figure for each financial year, by person."
          : "Bar chart of total income, taxable income and tax for each financial year."
      }
      height={320}
      headingLevel={2}
      themeKey={`${themeKey}-${owners.map((o) => o.label).join()}-${figure}-${privacy}`}
      buildOption={option}
      headerExtra={
        family && (
          <SegmentedControl label="Show" size="sm" value={figure} onValueChange={setFigure} items={[...FIGURES]} />
        )
      }
      tableHeaders={["Financial year", ...series.map((s) => `${s.name} (₹)`)]}
      tableRows={years.map((year, i) => [
        `FY ${year}`,
        ...series.map((s) => (s.values[i] === null ? "—" : tableRupees(s.values[i], privacy, OWN_CURRENCIES))),
      ])}
    />
  );
};
