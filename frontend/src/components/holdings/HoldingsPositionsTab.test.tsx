// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { HoldingsPositionsTab } from "./HoldingsPositionsTab";

const holding = (over: object) =>
  ({
    kind: "equity",
    isin: null,
    units: "10",
    price_date: "2020-12-22",
    xirr_pct: null,
    quality: { state: "exact", label: "Exact", reasons: [] },
    ...over,
  }) as unknown as components["schemas"]["HoldingDto"];

const us = holding({
  instrument_id: 1,
  name: "Test Corp",
  ticker: "TEST",
  currency: "USD",
  avg_cost: "8000",
  latest_price: "13500",
  cost_basis: "80000",
  market_value: "135000",
  unrealized_gain: "55000",
  unrealized_gain_pct: "68.8",
  native_avg_cost: "100.00",
  native_latest_price: "150.00",
  native_cost_basis: "1000.00",
  native_market_value: "1500.00",
  native_unrealized_gain: "500.00",
  native_unrealized_gain_pct: "50.0",
  fx_rate: "90.0000",
  fx_rate_date: "2020-12-23",
});
const indian = holding({
  instrument_id: 2,
  name: "Test India Ltd",
  ticker: "TESTIN",
  currency: "INR",
  avg_cost: "500",
  latest_price: "600",
  cost_basis: "5000",
  market_value: "6000",
  unrealized_gain: "1000",
  unrealized_gain_pct: "20.0",
});

function show(privacy: boolean) {
  return render(
    <HoldingsPositionsTab
      holdings={[us, indian]}
      unmatchedSales={[]}
      privacy={privacy}
      onSelectInstrument={vi.fn()}
      posFilter="all"
      onPosFilter={vi.fn()}
    />
  );
}

/** The holding's table row, or its card on a phone-width layout. */
function entry(name: string): string {
  const el = screen.getAllByText(name)[0].closest("tr, article");
  return el?.textContent ?? "";
}

describe("HoldingsPositionsTab foreign holdings", () => {
  it("shows dollars before rupees with the rate once, and leaves rupee holdings alone", () => {
    const { container } = show(false);
    const row = entry("Test Corp");
    expect(row).toContain("$1,500.00₹1,35,000");
    expect(row).toContain("▲ +$500.00 (+50.0%)+₹55,000 (+68.8%)");
    expect(row.split("$1 = ₹90.00 · 23 Dec 2020")).toHaveLength(2);
    expect(entry("Test India Ltd")).not.toContain("$");
    // Totals add rupees only.
    expect(container.textContent).toContain("₹1,41,000");
  });

  it("masks both currencies in privacy mode", () => {
    const { container } = show(true);
    expect(entry("Test Corp")).toContain("$ •••••₹ •••••");
    expect(container.textContent).not.toMatch(/1,500|1,35,000|55,000/);
  });
});
