// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OverviewAllocationTable } from "./OverviewAllocationTable";
import { OverviewTopHoldings } from "./OverviewTopHoldings";

vi.mock("../../charts/LedgerChart", () => ({ LedgerChart: () => null }));

const data = {
  allocation_rows: [
    {
      label: "US Stocks & ETFs",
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

describe("US holdings on Summary", () => {
  it("shows an allocation row in dollars first and the total in rupees", () => {
    render(<OverviewAllocationTable data={data} privacy={false} />);
    const row = screen.getByText("US Stocks & ETFs").closest("tr")?.textContent;
    expect(row).toContain("$1,000.00₹80,000");
    expect(row).toContain("$1,500.00₹1,35,000");
    expect(row).toContain("▲ +$500.00 (+50.0%)+₹55,000 (+68.8%)");
    expect(screen.getByText("Total").closest("tr")?.textContent).not.toContain("$");
  });

  it("shows a top holding in dollars first as bars and as a table", () => {
    const { container } = render(
      <OverviewTopHoldings data={data} privacy={false} themeKey="t" onNavigate={vi.fn()} />
    );
    expect(container.textContent).toContain("$1,500.00₹1.35 L");
    fireEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(container.textContent).toContain("$1,500.00₹1,35,000");
  });

  it.each([
    ["deposits", /US figures are bank deposits to the broker/],
    ["left_out", /shown under All and US stocks/],
    ["unknown", /US money is missing from this chart.*Deposit 3: date is in the future\./],
    [null, null],
  ])("says how the cashflow chart treats US money: %s", (basis, words) => {
    const errors = basis === "unknown" ? ["Deposit 3: date is in the future."] : [];
    const { container } = render(
      <OverviewTopHoldings
        data={
          { ...data, us_cashflow_basis: basis, us_cashflow_errors: errors } as typeof data
        }
        privacy={false}
        themeKey="t"
        onNavigate={vi.fn()}
      />
    );
    if (words) expect(container.textContent).toMatch(words);
    else expect(container.textContent).not.toMatch(/US (figures|money)/);
  });
});
