import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OverviewMovers } from "./OverviewMovers";

type OverviewResponse = components["schemas"]["OverviewResponse"];

describe("OverviewMovers with nothing below cost", () => {
  it.each([
    [2, 0, "unknown cost or no price"],
    [2, 2, "unknown cost or no exchange rate"],
    [3, 1, "unknown cost, no price or no exchange rate"],
  ])("names why %i holdings are left out when %i lack a rate", (unpriced, rateMissing, why) => {
    const { container } = render(
      <OverviewMovers
        data={
          {
            scope_label: "Family",
            top_gainers: [
              { instrument_id: 1, name: "Sample Share", kind: "equity", unrealized_gain: "10" },
            ],
            top_losers: [],
            cost_unknown_count: 0,
            unpriced_count: unpriced,
            rate_missing_count: rateMissing,
          } as unknown as OverviewResponse
        }
        privacy={false}
        onNavigate={vi.fn()}
      />
    );
    expect(container.textContent).toContain(`Holdings with ${why} are not included.`);
  });
});

const moversData = {
  scope_label: "Family",
  cost_unknown_count: 0,
  unpriced_count: 0,
  top_gainers: [
    {
      instrument_id: 1,
      name: "Sample Equity Fund",
      kind: "mutual_fund",
      market_value: "12500000",
      cost_basis: "9950000",
      weight_pct: "27.5",
      unrealized_gain: "2550000",
      unrealized_gain_pct: "25.6",
    },
  ],
  top_losers: [
    {
      instrument_id: 2,
      name: "Sample Midcap Fund",
      kind: "mutual_fund",
      market_value: "350000",
      cost_basis: "500000",
      weight_pct: "0.8",
      unrealized_gain: "-150000",
      unrealized_gain_pct: "-30.0",
    },
  ],
} as unknown as OverviewResponse;

describe("OverviewMovers", () => {
  it("compacts market value and gain with exact hover titles", () => {
    const { container } = render(
      <OverviewMovers data={moversData} privacy={false} onNavigate={vi.fn()} />
    );

    expect(screen.getByText("₹1.25 Cr").getAttribute("title")).toBe("₹1,25,00,000");
    expect(screen.getByText("▲ +₹25.50 L (+25.6%)").getAttribute("title")).toBe("+₹25,50,000");
    expect(screen.getByText("₹3.50 L").getAttribute("title")).toBe("₹3,50,000");
    expect(screen.getByText("▼ −₹1.50 L (−30.0%)").getAttribute("title")).toBe("−₹1,50,000");
    expect(container.querySelectorAll('[title*="₹"]').length).toBe(4);
  });
});
