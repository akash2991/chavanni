import { expect, it } from "vitest";
import type { components } from "../../api/schema";
import type { ChartTokens } from "../../charts/theme";
import { OWN_CURRENCIES } from "../lib/currency";
import { netWorthOption } from "./netWorthOption";

const point = { as_of: "2026-12-28", portfolio_value: "10.00", invested: "9.00", twr_pct: "1.0", benchmark_pct: "2.0" };
const lines = (data: object, mode: "wealth" | "twr") => {
  const overview = { twr_series: [{ ...point, second_benchmark_pct: "3.0" }], ...data };
  const build = netWorthOption(
    overview as unknown as components["schemas"]["OverviewResponse"], mode, false, "Nifty 50 TRI", OWN_CURRENCIES,
    false
  );
  return build({} as ChartTokens).series.map((s) => [s.name, s.data[0]]);
};

it("draws the second index only where two are compared, and only for growth", () => {
  const two = { second_benchmark_label: "S&P 500 TRI in ₹" };
  expect(lines(two, "twr").slice(1)).toEqual([
    ["Nifty 50 TRI", ["2026-12-28", 2]],
    ["S&P 500 TRI in ₹", ["2026-12-28", 3]],
  ]);
  expect(lines({ second_benchmark_label: null }, "twr")).toHaveLength(2);
  expect(lines(two, "wealth").map(([name]) => name)).toEqual(["Net worth", "Net Invested"]);
});
