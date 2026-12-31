import type { components } from "../../api/schema";
import type { ChartTokens } from "../../charts/theme";
import { buildHeroChartOption } from "../adapted/lib/overviewCharts";
import type { CurrencyView } from "../lib/currency";
import { withBankMarks } from "./bankMarks";

/** What the net worth chart draws: the value with its bank marks, or the growth beside one or two indexes. An asset type has a value, not a net worth. */
export function netWorthOption(
  data: components["schemas"]["OverviewResponse"],
  mode: "wealth" | "twr",
  privacy: boolean,
  benchmark: string,
  view: CurrencyView,
  ofType: boolean
) {
  const build = buildHeroChartOption(data.twr_series, mode, privacy, benchmark, view);
  if (mode === "wealth") {
    if (!ofType) return withBankMarks(build, data, view);
    return (tokens: ChartTokens) => {
      const option = build(tokens);
      const [value, ...others] = option.series;
      return { ...option, series: [{ ...value, name: "Value" }, ...others] };
    };
  }
  const second = data.second_benchmark_label;
  if (!second) return build;
  return (tokens: ChartTokens) => {
    const option = build(tokens);
    const line = {
      name: second,
      type: "line" as const,
      smooth: false,
      connectNulls: true,
      showSymbol: false,
      lineStyle: { color: tokens.ink, width: 1.8, type: "dotted" as const },
      itemStyle: { color: tokens.ink },
      data: data.twr_series.map((p) => [p.as_of, p.second_benchmark_pct ? Number(p.second_benchmark_pct) : null]),
    };
    return { ...option, series: [...option.series, line] };
  };
}
