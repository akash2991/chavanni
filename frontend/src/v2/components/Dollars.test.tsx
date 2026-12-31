// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { CurrencyContext, type CurrencyView } from "../lib/currency";
import { AssetTypes } from "./AssetTypes";
import { CashflowChart } from "./FlowCharts";
import { HoldingList } from "./HoldingList";
import { YEAR } from "../testRange";

vi.mock("../../charts/LedgerChart", () => ({ LedgerChart: () => null }));

const data = {
  investment_rows: [
    {
      label: "US stocks & ETFs",
      cost_basis: "80000",
      market_value: "135000",
      pct: "100.0",
      unrealized_gain: "55000",
      unrealized_gain_pct: "68.8",
      native_currency: "USD",
      native_cost_basis: "1000.00",
      native_market_value: "1500.00",
      native_unrealized_gain: "500.00",
      native_unrealized_gain_pct: "50.0",
      quality: { state: "exact", label: "Exact", reasons: [] },
    },
  ],
  top_gainers: [
    {
      instrument_id: 1,
      name: "Test Corp",
      market_value: "135000",
      weight_pct: "100.0",
      unrealized_gain_pct: "68.8",
      native_currency: "USD",
      native_market_value: "1500.00",
    },
  ],
  net_worth: "135000",
  total_invested: "80000",
  invested_quality: { state: "exact", label: "Exact", reasons: [] },
} as unknown as components["schemas"]["OverviewResponse"];

const IN_DOLLARS: CurrencyView = {
  choice: "USD",
  usdRate: { rate: 90, date: "2026-12-24", source: "SBI" },
};
const breakdown = { data: null, failed: null, retry: vi.fn() };
const types = (
  <AssetTypes data={data} breakdown={breakdown} privacy={false} onNavigate={vi.fn()} onSelectBucket={vi.fn()} />
);

describe("US holdings on the new Summary", () => {
  it("shows an asset type in dollars and the total in rupees", () => {
    render(types);
    const row = screen.getByRole("row", { name: /^US stocks & ETFs/ }).textContent;
    expect(row).toContain("$1,500.00");
    expect(row).toContain("▲ +$500.00 (+50.0%)");
    expect(screen.getByText("Total").closest("[role=row]")?.textContent).not.toContain("$");
  });

  it("follows the currency switch", () => {
    render(<CurrencyContext.Provider value={IN_DOLLARS}>{types}</CurrencyContext.Provider>);
    expect(screen.getAllByText("$1,500.00")).toBeTruthy();
    expect(screen.getByText("Total").closest("[role=row]")?.textContent).toContain("$1,500.00");
  });

  it("says in words what a type's gain leaves out, and only there", () => {
    const [us] = data.investment_rows;
    const other = { ...us, label: "Gold", native_currency: null, cost_unknown_count: 0 };
    const deposits = {
      ...other, label: "Fixed deposits", cost_unknown_count: 1, cost_unknown_value: "250000",
      quality: { ...us.quality, reasons: [{ code: "fd_snapshot_only" }] },
    };
    const rows = [{ ...us, cost_unknown_count: 2, cost_unknown_value: "900000" }, other, deposits];
    const show = (privacy: boolean, view?: CurrencyView) => {
      const { container, unmount } = render(
        <CurrencyContext.Provider value={view ?? { choice: "original", usdRate: null }}>
          <AssetTypes
            data={{ ...data, investment_rows: rows } as typeof data}
            breakdown={breakdown} privacy={privacy} onNavigate={vi.fn()} onSelectBucket={vi.fn()}
          />
        </CurrencyContext.Provider>
      );
      const said = container.textContent?.match(/Leaves out .*?(cost|balance)/g);
      unmount();
      return said;
    };
    expect(show(false)).toEqual(["Leaves out ₹9.00 L with unknown cost", "Leaves out ₹2.50 L of FD snapshot balance"]);
    expect(show(false, IN_DOLLARS)?.[0]).toBe("Leaves out $10.0K with unknown cost");
    expect(show(true)?.[0]).not.toMatch(/\d/);
  });

  it("shows a listed holding in dollars", () => {
    const { container } = render(
      <HoldingList
        title="Up the most"
        empty="None"
        holdings={data.top_gainers ?? []}
        privacy={false}
        onNavigate={vi.fn()}
      />
    );
    expect(container.textContent).toContain("$1,500.00");
    expect(container.textContent).not.toContain("₹");
  });

  it.each([
    ["deposits", /US figures are what was sent to the broker/],
    ["left_out", /show under All and US stocks/],
    ["unknown", /US money is missing from this chart.*Deposit 3: date is in the future\./],
    [null, null],
  ])("says how the cashflow chart treats US money: %s", (basis, words) => {
    const errors = basis === "unknown" ? ["Deposit 3: date is in the future."] : [];
    const { container } = render(
      <CashflowChart
        report={{
          data: { range: YEAR, months: [], net: null, switched_between_funds: "0.00", us_cashflow_basis: basis, us_cashflow_errors: errors, notes: [] },
          failed: null, retry: vi.fn(), loading: false, period: "1Y", setPeriod: vi.fn(),
        }}
        overview={data}
        privacy={false}
        themeKey="t"
      />
    );
    if (words) expect(container.textContent).toMatch(words);
    else expect(container.textContent).not.toMatch(/US (figures|money|trades)/);
  });
});
