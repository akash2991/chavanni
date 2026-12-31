// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import type { LedgerChartProps } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { YEAR } from "../testRange";
import { CashflowChart } from "./FlowCharts";

let drawn: LedgerChartProps;
vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: (props: LedgerChartProps) => {
    drawn = props;
    return (
      <section aria-label={props.title}>
        {props.subtitle}
        {props.headerExtra}
      </section>
    );
  },
}));

type Overview = components["schemas"]["OverviewResponse"];

const year = (fy: string, inflow: string, outflow: string, net: string, more: object = {}) => ({
  fy, label: `FY ${fy}`, inflow, outflow, net, is_current: false, unclear: false, note: null, ...more,
});
const LEFT_OUT = "Some costs in this financial year aren't known; those amounts are left out.";
const YEARS = [
  year("2020-21", "100.00", "0.00", "100.00"),
  year("2021-22", "200.00", "0.00", "200.00"),
  year("2022-23", "300.00", "0.00", "300.00", { unclear: true, note: LEFT_OUT }),
  year("2023-24", "400.00", "500.00", "-100.00", { unclear: true, note: LEFT_OUT }),
  year("2024-25", "500.00", "0.00", "500.00"),
  year("2025-26", "600.00", "0.00", "600.00"),
  year("2026-27", "700.00", "50.00", "650.00", { is_current: true }),
];
const MONTHS = [{ month_key: "x", label: "Nov 26", inflow: "10.00", outflow: "4.00", net: "6.00", unclear: false }];

const show = (years = YEARS, privacy = false, failed: string | null = null) => {
  const report = {
    data: failed ? null : { range: YEAR, months: MONTHS, net: "6.00", switched_between_funds: "3.00", us_cashflow_basis: null, us_cashflow_errors: [], notes: [] },
    failed, retry: vi.fn(), loading: false, period: "1Y", setPeriod: vi.fn(),
  };
  const overview = { range: YEAR, annual_cashflows: years, cashflow_notes: ["1 row has no date."], switched_between_funds: "90000.00" } as unknown as Overview;
  return render(<CashflowChart report={report} overview={overview} privacy={privacy} themeKey="t" />);
};
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const option = () =>
  drawn.buildOption({ gain: "green", loss: "red" } as ChartTokens) as unknown as {
    xAxis: { data: string[] };
    series: { data: { value: number; itemStyle: { opacity?: number; color?: string } }[] }[];
  };

describe("money put in and taken out", () => {
  beforeEach(() => localStorage.clear());
  afterEach(cleanup);

  it("starts by month, over a period", () => {
    show();
    expect(drawn.title).toBe("Invested and taken out, by month");
    expect(drawn.tableRows).toEqual([["Nov 26", "10", "4", "6"]]);
    expect(screen.getByRole("group", { name: /^Date range/ })).toBeTruthy();
  });

  it("names what only moved between funds, in the period and over every year", () => {
    const { container } = show();
    expect(container.textContent).toContain("₹3 of the money in was moved from another fund");
    press("By year");
    expect(container.textContent).toContain("Over all years, ₹90,000 of the money in was moved");
  });

  it("shows the server's last five financial years, then all, and marks the running one", () => {
    const { container } = show();
    press("By year");
    expect(drawn.title).toBe("Invested and taken out, by year");
    // Dates are for months only.
    expect(screen.queryByRole("group", { name: /^Date range/ })).toBeNull();
    expect(drawn.subtitle).toBe("1 Apr 2022 to 28 Dec 2026");
    expect(drawn.tableRows.map((row) => row[0])).toEqual([
      "2022-23 (unclear)", "2023-24 (unclear)", "2024-25", "2025-26", "2026-27 so far",
    ]);
    expect(option().xAxis.data).toEqual(["'22-23 *", "'23-24 *", "'24-25", "'25-26", "'26-27\nso far"]);
    const [ins] = option().series;
    expect(ins.data.map((d) => d.value)).toEqual([300, 400, 500, 600, 700]);
    expect(ins.data.map((d) => d.itemStyle.opacity !== undefined)).toEqual([false, false, false, false, true]);
    // One reason is said once, for both of its years.
    expect(container.textContent).toContain(`2022-23, 2023-24: ${LEFT_OUT}`);
    expect(container.textContent).toContain("1 row has no date.");
    press("All");
    expect(drawn.tableRows).toHaveLength(7);
  });

  it("shows only the net, in the chart, the heading and the table", () => {
    show();
    press("By year");
    press("Net");
    expect(drawn.title).toBe("Net invested, by year");
    expect(drawn.tableHeaders).toEqual(["Financial year", "Net (₹)"]);
    expect(drawn.tableRows[1]).toEqual(["2023-24 (unclear)", "-100"]);
    const [net, ...others] = option().series;
    expect(others).toEqual([]);
    expect(net.data.map((d) => d.itemStyle.color)).toEqual(["green", "red", "green", "green", "green"]);
    press("By month");
    expect(drawn.title).toBe("Net invested, by month");
    expect(drawn.tableRows).toEqual([["Nov 26", "6"]]);
  });

  it("remembers the choice, and has no years to choose from when there are only a few", () => {
    const { unmount } = show();
    press("By year");
    press("Net");
    unmount();
    show(YEARS.slice(-3));
    expect(drawn.title).toBe("Net invested, by year");
    expect(screen.queryByRole("group", { name: /^Years/ })).toBeNull();
  });

  it("hides amounts in privacy mode, and still shows years when the months don't load", () => {
    show(YEARS, true, "The server did not answer.");
    expect(screen.getByRole("alert").textContent).toContain("couldn't be loaded");
    press("By year");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(drawn.tableRows.at(-1)).toEqual(["2026-27 so far", "₹ •••••", "₹ •••••", "₹ •••••"]);
  });
});
