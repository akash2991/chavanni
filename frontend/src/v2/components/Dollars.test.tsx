// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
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
  top_holdings: [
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
  <AssetTypes by="investment" data={data} breakdown={breakdown} privacy={false} onNavigate={vi.fn()} onSelectBucket={vi.fn()} />
);

describe("US holdings on the new Summary", () => {
  it("shows an asset type in dollars and the total in rupees", () => {
    render(types);
    const card = screen.getByRole("group", { name: "US stocks & ETFs" }).textContent;
    expect(card).toContain("$1,500.00");
    expect(card).toContain("▲ +$500.00 (+50.0%)");
    fireEvent.click(screen.getByRole("button", { name: "Show as table: By investment type" }));
    const row = screen.getByText("US stocks & ETFs").closest("tr")?.textContent;
    expect(row).toContain("$1,500.00");
    expect(row).toContain("▲ +$500.00 +50.0%");
    expect(screen.getByText("Total").closest("tr")?.textContent).not.toContain("$");
  });

  it("follows the currency switch", () => {
    render(<CurrencyContext.Provider value={IN_DOLLARS}>{types}</CurrencyContext.Provider>);
    expect(screen.getByText("$1.5K")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show as table: By investment type" }));
    expect(screen.getByText("Total").closest("tr")?.textContent).toContain("$1,500.00");
  });

  it("shows a listed holding in dollars", () => {
    const { container } = render(
      <HoldingList
        title="Largest holdings"
        empty="None"
        holdings={data.top_holdings ?? []}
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
          data: { range: YEAR, months: [], net: null, us_cashflow_basis: basis, us_cashflow_errors: errors },
          failed: null, retry: vi.fn(), loading: false, period: "1Y", setPeriod: vi.fn(),
        }}
        privacy={false}
        themeKey="t"
      />
    );
    if (words) expect(container.textContent).toMatch(words);
    else expect(container.textContent).not.toMatch(/US (figures|money|trades)/);
  });
});
