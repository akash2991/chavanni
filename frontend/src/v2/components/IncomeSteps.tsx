import type { EChartsOption } from "echarts";
import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { useTheme } from "../../theme/store";
import { OWN_CURRENCIES, tableRupees } from "../lib/currency";

type Step = components["schemas"]["TaxReturnLineDto"];

const rupees = (amount: string | null, privacy: boolean) =>
  amount === null ? "—" : privacy ? "₹ •••••" : `₹${tableRupees(amount, false, OWN_CURRENCIES)}`;

/** A waterfall from everything earned, less each exemption and deduction, to the taxable income and its tax. */
export const IncomeSteps: React.FC<{ steps: Step[]; tax: string | null; privacy: boolean }> = ({ steps, tax, privacy }) => {
  const { key: themeKey } = useTheme();
  const lines = useMemo(
    () => (tax === null ? steps : [...steps, { code: "tax", label: "Tax", amount: tax }]),
    [steps, tax]
  );
  // Rounding is a few rupees: only the table has it.
  const bars = useMemo(() => {
    let left = 0;
    return lines.filter((l) => l.code !== "rounding").map((l) => {
      const size = Number(l.amount);
      const from = l.code === "less" ? left - size : 0;
      left = l.code === "less" ? from : size;
      return { ...l, from, size };
    });
  }, [lines]);
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => ({
      grid: { left: 8, right: 88, top: 0, bottom: 0, containLabel: true },
      xAxis: { type: "value", show: false, max: "dataMax" },
      yAxis: {
        type: "category",
        inverse: true,
        data: bars.map((b) => b.label),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: tokens.ink, fontSize: 12, width: 128, overflow: "break", lineHeight: 14 },
      },
      series: [
        { type: "bar", stack: "steps", silent: true, itemStyle: { color: "transparent" }, data: bars.map((b) => b.from) },
        {
          type: "bar",
          stack: "steps",
          silent: true,
          barMaxWidth: 22,
          data: bars.map((b) => ({
            value: b.size,
            itemStyle: { color: b.code === "tax" ? tokens.loss : b.code === "less" ? tokens.compare : tokens.main },
          })),
          label: {
            show: true,
            position: "right",
            color: tokens.ink,
            fontSize: 12,
            formatter: ({ dataIndex }) => `${bars[dataIndex].code === "less" ? "−" : ""}${rupees(bars[dataIndex].amount, privacy)}`,
          },
        },
      ],
    }),
    [bars, privacy]
  );
  return (
    <LedgerChart
      title="From income to tax"
      subtitle="Gross Total Income is the computation's own line. The return itself calls the taxable income “Total income”."
      ariaSummary="Waterfall chart from total income, less each exemption and deduction, to taxable income and tax."
      height={bars.length * 36 + 8}
      themeKey={`${themeKey}-${privacy}-${lines.map((l) => l.amount).join()}`}
      buildOption={option}
      tableHeaders={["Step", "Amount (₹)"]}
      tableRows={lines.map((l) => [
        l.code === "less" ? `Less: ${l.label}` : l.label,
        l.amount === null ? "—" : tableRupees(l.amount, privacy, OWN_CURRENCIES),
      ])}
    />
  );
};
