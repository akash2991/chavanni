import type { components } from "../../api/schema";
import { buildHeroChartOption } from "../adapted/lib/overviewCharts";
import type { CurrencyView } from "../lib/currency";
import { withBankMarks } from "./bankMarks";

/** What the net worth chart draws: the value with its bank marks, or the growth. */
export function netWorthOption(
  data: components["schemas"]["OverviewResponse"],
  mode: "wealth" | "twr",
  privacy: boolean,
  benchmark: string,
  view: CurrencyView
) {
  const build = buildHeroChartOption(data.twr_series, mode, privacy, benchmark, view);
  return mode === "wealth" ? withBankMarks(build, data, view) : build;
}
