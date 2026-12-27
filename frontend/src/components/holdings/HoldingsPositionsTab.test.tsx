// @vitest-environment jsdom
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { HoldingsPositionsTab, type PosFilter } from "./HoldingsPositionsTab";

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

type HoldingDto = components["schemas"]["HoldingDto"];

function renderHolding(over: Record<string, unknown>, codes: string[]) {
  const holding = {
    instrument_id: 1,
    name: "Sample Share",
    kind: "equity",
    units: "10",
    avg_cost: null,
    cost_basis: null,
    market_value: null,
    latest_price: null,
    unrealized_gain: null,
    fx_missing_date: null,
    quality: {
      state: "unknown",
      label: "Unknown",
      reasons: codes.map((code) => ({ code, count: 1 })),
    },
    ...over,
  } as unknown as HoldingDto;
  return render(
    <HoldingsPositionsTab
      holdings={[holding]}
      unmatchedSales={[]}
      privacy={false}
      onSelectInstrument={vi.fn()}
      posFilter="all"
      onPosFilter={vi.fn()}
    />
  );
}

describe("HoldingsPositionsTab unknown figures", () => {
  it.each([
    ["a saved price with no rate", { fx_missing_date: "2019-07-01" }, ["fx_rate_missing"], "an exchange rate"],
    ["no price", {}, ["price_missing"], "a price"],
    ["a cost waiting on a rate", { market_value: "100" }, ["fx_rate_missing"], "an exchange rate"],
    ["an unknown cost", { market_value: "100" }, ["cost_unknown", "fx_rate_missing"], "the cost"],
  ])("says what %s is waiting on", (_case, over, codes, need) => {
    renderHolding(over, codes);
    expect(screen.getAllByTitle(`Needs ${need}: not guessed`).length).toBeGreaterThan(0);
  });
});

describe("HoldingsPositionsTab total weight", () => {
  function totalWeight(posFilter: PosFilter, search = "") {
    const holding = (id: number, name: string, value: string | null, gain: string | null) =>
      ({
        instrument_id: id,
        name,
        kind: "mutual_fund",
        units: "10",
        avg_cost: null,
        cost_basis: null,
        market_value: value,
        latest_price: null,
        unrealized_gain: gain,
        quality: { state: "complete", label: "Complete", reasons: [] },
      }) as unknown as HoldingDto;
    render(
      <HoldingsPositionsTab
        holdings={[
          holding(1, "Sample Liquid Fund", "1000", "50"),
          holding(2, "Sample Gilt Fund", "1500", "-50"),
          holding(3, "Sample Flexi Cap Fund", "7500", "500"),
          holding(4, "Sample Unpriced Fund", null, null),
        ]}
        unmatchedSales={[]}
        privacy={false}
        onSelectInstrument={vi.fn()}
        posFilter={posFilter}
        onPosFilter={vi.fn()}
      />
    );
    fireEvent.change(screen.getByRole("textbox"), { target: { value: search } });
    const totalRow = within(screen.getByRole("table")).getByRole("row", { name: /^Total \(/ });
    return within(totalRow).getAllByRole("cell")[1].textContent;
  }

  it.each<[string, PosFilter, string, string]>([
    ["every holding", "all", "", "100.0%"],
    ["a search", "all", "liquid", "10.0%"],
    ["a profit filter", "profit", "", "85.0%"],
    ["a search within a filter", "profit", "flexi", "75.0%"],
    ["only holdings with no price", "all", "unpriced", "—"],
  ])("shows the share of the whole portfolio for %s", (_case, posFilter, search, expected) => {
    expect(totalWeight(posFilter, search)).toBe(expected);
  });
});
