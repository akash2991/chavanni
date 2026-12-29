import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OverviewTopHoldings } from "./OverviewTopHoldings";

type OverviewResponse = components["schemas"]["OverviewResponse"];

function makeData(overrides: Partial<OverviewResponse> = {}): OverviewResponse {
  return {
    scope_label: "Family",
    top_holdings: [],
    monthly_cashflows: [
      {
        month_key: "2026-11",
        label: "Nov 26",
        inflow: "10000.00",
        outflow: "2000.00",
        net: "8000.00",
        unclear: true,
        note: "An exchange rate is missing for a foreign transaction in this month; its amount is left out.",
      },
    ],
    annual_cashflows: [
      { fy: "2020-21", label: "FY 2020-21", inflow: "50000.00", outflow: "0.00", net: "50000.00", is_current: false, unclear: false, note: null },
      { fy: "2021-22", label: "FY 2021-22", inflow: "60000.00", outflow: "10000.00", net: "50000.00", is_current: false, unclear: false, note: null },
      { fy: "2022-23", label: "FY 2022-23", inflow: "70000.00", outflow: "0.00", net: "70000.00", is_current: false, unclear: false, note: null },
      { fy: "2023-24", label: "FY 2023-24", inflow: "80000.00", outflow: "5000.00", net: "75000.00", is_current: false, unclear: false, note: null },
      { fy: "2024-25", label: "FY 2024-25", inflow: "90000.00", outflow: "0.00", net: "90000.00", is_current: false, unclear: false, note: null },
      { fy: "2025-26", label: "FY 2025-26", inflow: "100000.00", outflow: "20000.00", net: "80000.00", is_current: false, unclear: true, note: "An inflow in this financial year has no known cost; its amount is left out." },
      { fy: "2026-27", label: "FY 2026-27", inflow: "10000.00", outflow: "2000.00", net: "8000.00", is_current: true, unclear: false, note: null },
    ],
    cashflow_notes: [
      "1 holding row has an unknown purchase date; their amounts are left out of cashflow totals rather than assigned to the statement date.",
    ],
    ...overrides,
  } as unknown as OverviewResponse;
}

describe("OverviewTopHoldings unified Cashflows card", () => {
  it("uses title Cashflows, shows backend unclear notes (not hardcoded text), and qualifies subtitle", () => {
    render(
      <OverviewTopHoldings
        data={makeData()}
        privacy={false}
        themeKey="passbook"
        onNavigate={vi.fn()}
      />
    );

    expect(screen.getByRole("heading", { name: "Cashflows" })).toBeTruthy();
    expect(screen.getByText(/excludes unplaced or unclear items/)).toBeTruthy();
    expect(screen.getByText(/exchange rate is missing/)).toBeTruthy();
    expect(screen.queryByText(/could not be matched between family members/)).toBeNull();
    expect(screen.getByText(/unknown purchase date/)).toBeTruthy();
    // 5Y/All range toggle is hidden in 12M mode.
    expect(screen.queryByRole("button", { name: "5Y" })).toBeNull();
  });

  it("toggles to By FY, shows 5Y/All when >5 FYs, marks current FY as (YTD), and keeps Total out of tableRows", () => {
    render(
      <OverviewTopHoldings
        data={makeData()}
        privacy={false}
        themeKey="passbook"
        onNavigate={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "By FY" }));
    expect(screen.getByRole("button", { name: "5Y" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "All" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "In / Out" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Net" })).toBeTruthy();
    expect(screen.getByText(/All-time net flow:/)).toBeTruthy();
    expect(screen.getByText(/no known cost/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Show as table" }));
    expect(screen.getByText("FY 2026-27 (YTD)")).toBeTruthy();
    expect(screen.getByText("FY 2025-26 (unclear)")).toBeTruthy();
    // Default 5Y range shows the last 5 FYs in both chart and table, with no Total row appended.
    expect(screen.getByRole("button", { name: "Chart (5)" })).toBeTruthy();
    expect(screen.queryByText("FY 2020-21")).toBeNull();

    // Switching to All updates the table to all 7 FYs.
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByRole("button", { name: "Chart (7)" })).toBeTruthy();
    expect(screen.getByText("FY 2020-21")).toBeTruthy();
  });

  it("hides 5Y/All when <=5 FYs, omits ₹0 subtitle, and shows emptyMessage when annual_cashflows is empty", () => {
    render(
      <OverviewTopHoldings
        data={makeData({ annual_cashflows: [], cashflow_notes: [] })}
        privacy={false}
        themeKey="passbook"
        onNavigate={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "By FY" }));
    expect(screen.queryByRole("button", { name: "5Y" })).toBeNull();
    expect(screen.queryByText(/All-time net flow/)).toBeNull();
    expect(screen.getByText("No financial-year cashflows recorded yet.")).toBeTruthy();
  });

  it("qualifies subtitle when a period is unclear even with no scope-level notes", () => {
    render(
      <OverviewTopHoldings
        data={makeData({ cashflow_notes: [] })}
        privacy={false}
        themeKey="passbook"
        onNavigate={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "By FY" }));
    expect(screen.getByText(/excludes unclear items/)).toBeTruthy();
  });
});
