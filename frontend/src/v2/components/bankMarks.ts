import type { components } from "../../api/schema";
import type { ChartTokens } from "../../charts/theme";
import { fromRupees, type CurrencyView } from "../lib/currency";
import type { buildHeroChartOption } from "../adapted/lib/overviewCharts";

type Overview = components["schemas"]["OverviewResponse"];
type Build = ReturnType<typeof buildHeroChartOption>;

export const MARK_NAME = "Bank account added";

/** The first point on or after each day an account's statements begin. */
export function bankMarks(series: Overview["twr_series"], bank: Overview["bank"]) {
  const days = new Set(
    (bank?.starts ?? []).map((s) => series.find((p) => p.as_of >= s.day)?.as_of).filter(Boolean)
  );
  return series.filter((p) => days.has(p.as_of));
}

/** The chart with a dot where net worth steps because a bank account joins it. */
export function withBankMarks(build: Build, data: Overview, view: CurrencyView) {
  const marks = bankMarks(data.twr_series, data.bank);
  if (marks.length === 0) return build;
  return (tokens: ChartTokens) => {
    const option = build(tokens);
    const dots = {
      name: MARK_NAME,
      type: "line" as const,
      showSymbol: true,
      symbol: "circle" as const,
      symbolSize: 9,
      lineStyle: { width: 0 },
      itemStyle: { color: tokens.compare },
      tooltip: { show: false },
      data: marks.map((p) => [p.as_of, fromRupees(Number(p.portfolio_value), view)]),
    };
    return { ...option, series: [...option.series, dots] };
  };
}
