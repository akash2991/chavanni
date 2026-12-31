import type { components } from "../../api/schema";
import type { ChartTokens } from "../../charts/theme";
import { buildHeroChartOption } from "../adapted/lib/overviewCharts";
import type { CurrencyView } from "../lib/currency";
import { withBankMarks } from "./bankMarks";

/** What the net worth chart draws: the value with its bank marks, or the growth. An asset type has a value, not a net worth. */
export function netWorthOption(
  data: components["schemas"]["OverviewResponse"],
  mode: "wealth" | "twr",
  privacy: boolean,
  benchmark: string,
  view: CurrencyView,
  ofType: boolean
) {
  const build = buildHeroChartOption(data.twr_series, mode, privacy, benchmark, view);
  if (mode !== "wealth") return build;
  if (!ofType) return withBankMarks(build, data, view);
  return (tokens: ChartTokens) => {
    const option = build(tokens);
    const [value, ...others] = option.series;
    return { ...option, series: [{ ...value, name: "Value" }, ...others] };
  };
}
